"""Render synthetic text pages with known line boxes (test helper)."""
from __future__ import annotations

import random

import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONTS = {
    "sans": "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "serif": "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    "mono": "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
}
WORDS = ("the quick brown fox jumps over lazy dog reading tracker eye gaze line text screen "
         "paragraph window column simple model careful noise signal measure every word sentence "
         "people often skim pages while their attention drifts between ideas and details").split()


def render_page(width=1280, height=800, font="sans", size=16, fg=(20, 20, 20), bg=(250, 250, 250),
                columns=1, paragraphs=3, lines_per_para=5, line_spacing=1.5, margin=60, seed=0,
                scale=1.0):
    """Return (bgr image, list of (x0, y0, x1, y1) per line in reading order, para ids)."""
    rnd = random.Random(seed)
    W, H = int(width * scale), int(height * scale)
    img = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(FONTS[font], int(size * scale))
    gutter = 40 * scale
    col_w = (W - 2 * margin * scale - (columns - 1) * gutter) / columns
    truth, paras = [], []
    pid = 0
    for c in range(columns):
        x = margin * scale + c * (col_w + gutter)
        y = margin * scale
        for _ in range(paragraphs):
            for li in range(lines_per_para):
                target = col_w * (rnd.uniform(0.45, 0.8) if li == lines_per_para - 1 else rnd.uniform(0.9, 0.99))
                words = []
                while True:
                    w = rnd.choice(WORDS)
                    if d.textlength(" ".join(words + [w]), font=f) > target:
                        break
                    words.append(w)
                text = " ".join(words)
                d.text((x, y), text, font=f, fill=fg)
                bb = d.textbbox((x, y), text, font=f)
                truth.append(bb)
                paras.append(pid)
                y += size * scale * line_spacing
                if y > H - margin * scale:
                    break
            pid += 1
            y += size * scale * line_spacing
            if y > H - margin * scale:
                break
    arr = np.array(img)[:, :, ::-1].copy()
    return arr, truth, paras
