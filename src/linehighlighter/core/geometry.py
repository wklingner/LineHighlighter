"""Plain geometry types shared by every module (no Qt, no OpenCV).

All coordinates here are in *capture pixels* of one display unless a
docstring says otherwise.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace


@dataclass(frozen=True)
class Box:
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def w(self) -> float:
        return self.x1 - self.x0

    @property
    def h(self) -> float:
        return self.y1 - self.y0

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2

    def shifted(self, dx: float = 0.0, dy: float = 0.0) -> "Box":
        return Box(self.x0 + dx, self.y0 + dy, self.x1 + dx, self.y1 + dy)

    def scaled(self, s: float) -> "Box":
        return Box(self.x0 * s, self.y0 * s, self.x1 * s, self.y1 * s)

    def union(self, o: "Box") -> "Box":
        return Box(min(self.x0, o.x0), min(self.y0, o.y0), max(self.x1, o.x1), max(self.y1, o.y1))

    def x_overlap(self, o: "Box") -> float:
        return max(0.0, min(self.x1, o.x1) - max(self.x0, o.x0))

    def y_overlap(self, o: "Box") -> float:
        return max(0.0, min(self.y1, o.y1) - max(self.y0, o.y0))


@dataclass(frozen=True)
class TextLine:
    """One line of text: its box, the word boxes inside it and its place in the layout."""
    box: Box
    words: tuple[Box, ...] = ()
    paragraph: int = 0
    column: int = 0

    @property
    def x0(self): return self.box.x0

    @property
    def x1(self): return self.box.x1

    @property
    def y0(self): return self.box.y0

    @property
    def y1(self): return self.box.y1

    @property
    def cy(self): return self.box.cy

    @property
    def height(self): return self.box.h

    def shifted(self, dx: float, dy: float) -> "TextLine":
        return replace(self, box=self.box.shifted(dx, dy),
                       words=tuple(w.shifted(dx, dy) for w in self.words))


@dataclass
class Layout:
    """Text lines of one screen, in reading order (column, then top to bottom)."""
    lines: list[TextLine] = field(default_factory=list)
    width: int = 0
    height: int = 0
    generation: int = 0          # bumps every time the screen content changed

    def __len__(self):
        return len(self.lines)

    @property
    def typical_height(self) -> float:
        if not self.lines:
            return 16.0
        hs = sorted(l.height for l in self.lines)
        return float(hs[len(hs) // 2])

    def next_in_reading_order(self, i: int) -> int | None:
        return i + 1 if i + 1 < len(self.lines) else None
