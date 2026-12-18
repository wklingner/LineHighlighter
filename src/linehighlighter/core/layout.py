"""Finding words, lines, paragraphs and columns of text in a screenshot.

Why not OCR?  To highlight a line we need *where* text is, never *what* it
says. Character recognition (Tesseract, deep OCR) is 10-100x slower, needs
large models or system binaries, and adds nothing to line geometry. So this
is a classical, fully-local computer-vision pipeline:

1. Work at 1 pixel per point (Retina captures are downscaled first).
2. Morphological gradient = local max - local min. Glyph edges are strong
   whatever the colours, so dark-on-light, light-on-dark and coloured
   themes all work without guessing a background.
3. A small horizontal closing joins letters into word blobs; connected
   components give word boxes.
4. Words are chained into lines geometrically, with gaps measured relative
   to the line's own height, so any font size works without tuning.
5. Lines cut in two by a thin mark (em dash, '=', '+') are joined back
   together, unless the gap lines up with a column or table edge on the
   rows above and below.
6. Lines are grouped into blocks (columns) by horizontal overlap and
   vertical proximity, then split into paragraphs by unusually large gaps.

Typical cost: 15-40 ms for a 1440x900-point screen on one core.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .geometry import Box, Layout, TextLine


@dataclass
class LayoutParams:
    min_h_pt: float = 7.0         # smaller blobs are punctuation / noise
    max_h_pt: float = 64.0        # taller blobs are images, not text
    word_gap_px: int = 3          # closing width joining letters (at 1 px/pt)
    line_gap_h: float = 1.6       # max gap between words in a line, in line heights
    min_line_w_h: float = 2.0     # a line must be at least this many heights wide
    grad_min: int = 24            # gradient threshold floor
    block_gap_h: float = 3.5      # max vertical gap between lines in one block


def _components(mask: np.ndarray):
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    return stats[1:]               # x, y, w, h, area


def detect_layout(img_bgr: np.ndarray, dpr: float = 1.0, params: LayoutParams | None = None) -> Layout:
    """Return a `Layout` whose boxes are in the input image's pixels."""
    p = params or LayoutParams()
    if img_bgr is None or img_bgr.ndim < 2 or min(img_bgr.shape[:2]) < 8:
        return Layout()
    H, W = img_bgr.shape[:2]
    gray = img_bgr if img_bgr.ndim == 2 else cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    s = 1.0
    if dpr > 1.05:
        s = 1.0 / dpr
        gray = cv2.resize(gray, (max(8, round(W * s)), max(8, round(H * s))), interpolation=cv2.INTER_AREA)

    grad = cv2.morphologyEx(gray, cv2.MORPH_GRADIENT, np.ones((2, 2), np.uint8))
    thr, _ = cv2.threshold(grad, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    thr = float(np.clip(thr, p.grad_min, 90))
    edges = (grad > thr).astype(np.uint8)
    words_mask = cv2.morphologyEx(edges, cv2.MORPH_CLOSE,
                                  np.ones((1, p.word_gap_px + 1), np.uint8))
    words_mask = cv2.morphologyEx(words_mask, cv2.MORPH_CLOSE, np.ones((2, 1), np.uint8))

    stats = _components(words_mask)
    if not len(stats):
        return Layout(width=W, height=H)
    x, y, w, h, area = stats.T
    keep = (h >= p.min_h_pt) & (h <= p.max_h_pt) & (w >= 2)
    # very sparse boxes (frames, outlines) and very thin rules are not words
    fill = area / np.maximum(1, w * h)
    keep &= fill > 0.12
    words = sorted((Box(float(a), float(b), float(a + c), float(b + d))
                    for a, b, c, d in zip(x[keep], y[keep], w[keep], h[keep])), key=lambda b: b.x0)

    lines = _chain_words(words, p)
    lines = [l for l in lines if l[0].w >= p.min_line_w_h * l[0].h and len(l[1]) >= 1]
    lines = _merge_overlapping(lines)
    lines = _join_row_fragments(lines)
    if not lines:
        return Layout(width=W, height=H)

    text_lines = _blocks_and_paragraphs(lines, p)
    if s != 1.0:
        inv = 1.0 / s
        text_lines = [TextLine(l.box.scaled(inv), tuple(b.scaled(inv) for b in l.words),
                               l.paragraph, l.column) for l in text_lines]
    return Layout(text_lines, W, H)


def _chain_words(words: list[Box], p: LayoutParams):
    """Greedy left-to-right chaining of word boxes into lines."""
    open_lines: list[list] = []     # [box, words, core_y0, core_y1]
    done: list[list] = []
    max_reach = p.line_gap_h * p.max_h_pt
    for wb in words:
        still = []
        for ln in open_lines:
            (done if wb.x0 - ln[0].x1 > max_reach else still).append(ln)
        open_lines = still
        best, best_gap = None, None
        for ln in open_lines:
            box, _, cy0, cy1 = ln
            lh = cy1 - cy0
            ov = min(wb.y1, cy1) - max(wb.y0, cy0)
            if ov < 0.55 * min(wb.h, lh) or max(wb.h, lh) > 2.2 * min(wb.h, lh):
                continue
            gap = wb.x0 - box.x1
            if gap > p.line_gap_h * max(lh, wb.h) or gap < -0.5 * lh:
                continue
            if best is None or gap < best_gap:
                best, best_gap = ln, gap
        if best is None:
            open_lines.append([wb, [wb], wb.y0, wb.y1])
        else:
            best[0] = best[0].union(wb)
            best[1].append(wb)
            # the "core" band follows the median word so tall glyphs don't drag it
            ys0 = sorted(b.y0 for b in best[1])
            ys1 = sorted(b.y1 for b in best[1])
            best[2], best[3] = ys0[len(ys0) // 2], ys1[len(ys1) // 2]
    done.extend(open_lines)
    return [(ln[0], tuple(ln[1])) for ln in done]


def _merge_overlapping(lines):
    """Merge lines whose boxes overlap heavily (e.g. a split by an inline icon)."""
    lines = sorted(lines, key=lambda l: (l[0].cy, l[0].x0))
    out = []
    for box, ws in lines:
        merged = False
        for i, (ob, ow) in enumerate(out[-6:], start=max(0, len(out) - 6)):
            if box.y_overlap(ob) > 0.7 * min(box.h, ob.h) and box.x_overlap(ob) > 0:
                out[i] = (ob.union(box), ow + ws)
                merged = True
                break
        if not merged:
            out.append((box, ws))
    return out


def _join_row_fragments(lines, passes=3):
    """Run the joining until nothing changes: once neighbouring rows are repaired,
    their old pieces no longer look like a column edge for this row."""
    for _ in range(passes):
        joined = _join_once(lines)
        if len(joined) == len(lines):
            return joined
        lines = joined
    return lines


def _join_once(lines):
    """Paragraph-aware repair of split lines.

    A thin mark (em dash, '=', '+', a math symbol) is dropped as noise and can
    leave a hole wide enough to look like a column gap, cutting one line in two.
    A real column or table edge is a gap that *lines up* with gaps on the rows
    above or below. A gap found on one row only is just something inside that
    line, so the pieces are joined back together."""
    rows = []
    for box, ws in sorted(lines, key=lambda l: l[0].cy):
        for r in rows:
            b0 = r[0][0]
            if box.y_overlap(b0) > 0.5 * min(box.h, b0.h) and max(box.h, b0.h) < 1.8 * min(box.h, b0.h):
                r.append((box, ws))
                break
        else:
            rows.append([(box, ws)])
    for r in rows:
        r.sort(key=lambda l: l[0].x0)
    rows.sort(key=lambda r: r[0][0].cy)

    def starts_here(row, x, tol):
        """Does `row` have a piece that starts at about x? Real columns and table
        cells share a left edge on row after row; pieces cut off by a dash or an
        '=' start wherever that mark happened to be."""
        return any(abs(b.x0 - x) < tol for b, _ in row)

    out = []
    for i, row in enumerate(rows):
        h = sorted(b.h for b, _ in row)[len(row) // 2]
        near = [rows[j] for j in (i - 2, i - 1, i + 1, i + 2)
                if 0 <= j < len(rows) and abs(rows[j][0][0].cy - row[0][0].cy) < 3.0 * h]
        merged = [list(row[0])]
        for box, ws in row[1:]:
            g0, g1 = merged[-1][0].x1, box.x0
            hits = sum(starts_here(nr, box.x0, 0.8 * h) for nr in near)
            gutter = hits >= min(2, len(near)) and hits > 0
            if not gutter and g1 - g0 < 4.0 * h:
                merged[-1][0] = merged[-1][0].union(box)
                merged[-1][1] = tuple(merged[-1][1]) + tuple(ws)
            else:
                merged.append([box, ws])
        out.extend((m[0], tuple(m[1])) for m in merged)
    return out


def _blocks_and_paragraphs(lines, p: LayoutParams) -> list[TextLine]:
    n = len(lines)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    order = sorted(range(n), key=lambda i: lines[i][0].y0)
    for a_idx, i in enumerate(order):
        bi = lines[i][0]
        for j in order[a_idx + 1:]:
            bj = lines[j][0]
            gap = bj.y0 - bi.y1
            h = max(bi.h, bj.h)
            if gap > p.block_gap_h * h:
                break
            if bi.x_overlap(bj) > 0.3 * min(bi.w, bj.w) and abs(bi.h - bj.h) < 0.6 * h:
                parent[find(j)] = find(i)
    blocks: dict[int, list[int]] = {}
    for i in range(n):
        blocks.setdefault(find(i), []).append(i)

    # reading order of blocks: by column band, then top to bottom
    page_w = max(l[0].x1 for l in lines) or 1
    band = page_w / 6
    block_list = sorted(blocks.values(),
                        key=lambda idx: (int(min(lines[i][0].x0 for i in idx) // band),
                                         min(lines[i][0].y0 for i in idx)))
    out: list[TextLine] = []
    para = 0
    for col, idx in enumerate(block_list):
        idx.sort(key=lambda i: lines[i][0].y0)
        gaps = [lines[b][0].y0 - lines[a][0].y1 for a, b in zip(idx, idx[1:])]
        med = float(np.median(gaps)) if gaps else 0.0
        for k, i in enumerate(idx):
            if k > 0:
                g = gaps[k - 1]
                h = lines[i][0].h
                if g > max(0.6 * h, 1.7 * med + 1):
                    para += 1
            box, ws = lines[i]
            out.append(TextLine(box, tuple(sorted(ws, key=lambda b: b.x0)), para, col))
        para += 1
    return out
