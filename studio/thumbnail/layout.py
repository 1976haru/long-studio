"""Thumbnail typesetting (pure functions; takes Pillow font objects through a loader).

- Break units: Korean/English by words (a word longer than a line is split by characters),
  Japanese by characters with kinsoku rules. No line starts with `. , ! ? ) 」 』`.
- Auto shrink: size_max down by 2 px until it fits max_lines and the box (ink box checked).
- Balance: the narrowest width that keeps the same number of lines, then rewrap.
- Too long even at size_min -> `text_too_long` with "about N characters" (N measured).
"""

from __future__ import annotations

import functools
import math
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Callable

from ..errors import StudioError
from .markup import Chars, plain, spans

NO_START_JA = set("、。，．・：；？！ー」』）】〕〉》ゝゞぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ々")
NO_END_JA = set("「『（【〔〈《")
NO_START_ALL = set(".,!?)」』") | NO_START_JA
SIZE_STEP = 2

FontLoader = Callable[[int], Any]  # size -> ImageFont.FreeTypeFont


@dataclass
class Line:
    chars: Chars
    width: float = 0.0
    x: float = 0.0
    baseline: float = 0.0
    bbox: tuple[float, float, float, float] = (0, 0, 0, 0)

    @property
    def text(self) -> str:
        return plain(self.chars)

    @property
    def spans(self) -> list[tuple[str, bool]]:
        return spans(self.chars)


@dataclass
class Layout:
    size: int
    lines: list[Line]
    line_height: float
    ascent: int
    descent: int
    box: tuple[float, float, float, float]
    stroke: int = 0
    warnings: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {"size": self.size, "lines": [ln.text for ln in self.lines]}


# ------------------------------------------------------------------ text classes
def is_japanese(text: str) -> bool:
    has_kana = any(0x3040 <= ord(c) <= 0x30FF or 0x31F0 <= ord(c) <= 0x31FF for c in text)
    has_hangul = any(0xAC00 <= ord(c) <= 0xD7A3 or 0x1100 <= ord(c) <= 0x11FF or 0x3130 <= ord(c) <= 0x318F
                     for c in text)
    has_han = any(0x4E00 <= ord(c) <= 0x9FFF for c in text)
    return has_kana or (has_han and not has_hangul)


def _is_space(c: str) -> bool:
    return c.isspace() and c != "\n"


# ------------------------------------------------------------------ atoms
@dataclass
class Atom:
    chars: Chars
    space_before: bool = False


def _glue(atoms: list[Atom]) -> list[Atom]:
    """Kinsoku: a char that may not start a line joins the previous atom; one that may not end a
    line pulls the next atom in."""
    out: list[Atom] = []
    for a in atoms:
        if out and a.chars and a.chars[0][0] in NO_START_ALL:
            prev = out[-1]
            prev.chars = prev.chars + ([(" ", prev.chars[-1][1])] if a.space_before else []) + a.chars
            continue
        if out and out[-1].chars and out[-1].chars[-1][0] in NO_END_JA and not a.space_before:
            out[-1].chars = out[-1].chars + a.chars
            continue
        out.append(Atom(list(a.chars), a.space_before))
    return out


def _char_atoms(chars: Chars, first_space: bool = False) -> list[Atom]:
    atoms: list[Atom] = []
    pending_space = first_space
    for c in chars:
        if _is_space(c[0]):
            pending_space = True
            continue
        atoms.append(Atom([c], pending_space))
        pending_space = False
    return _glue(atoms)


def _word_atoms(chars: Chars) -> list[Atom]:
    atoms: list[Atom] = []
    cur: Chars = []
    space = False
    for c in chars:
        if _is_space(c[0]):
            if cur:
                atoms.append(Atom(cur, space))
                cur = []
            space = bool(atoms) or space
            continue
        cur.append(c)
    if cur:
        atoms.append(Atom(cur, space))
    return _glue(atoms)


# ------------------------------------------------------------------ wrapping
def _strip(chars: Chars) -> Chars:
    i, j = 0, len(chars)
    while i < j and _is_space(chars[i][0]):
        i += 1
    while j > i and _is_space(chars[j - 1][0]):
        j -= 1
    return chars[i:j]


def wrap(chars: Chars, measure: Callable[[str], float], width: float, japanese: bool | None = None) -> list[Chars]:
    """Greedy wrap honouring hard breaks. `measure(text) -> px`."""
    if japanese is None:
        japanese = is_japanese(plain(chars))
    paragraphs: list[Chars] = [[]]
    for c in chars:
        if c[0] == "\n":
            paragraphs.append([])
        else:
            paragraphs[-1].append(c)
    lines: list[Chars] = []
    for para in paragraphs:
        atoms = _char_atoms(para) if japanese else _word_atoms(para)
        cur: Chars = []

        def place(atom: Atom) -> None:
            nonlocal cur
            sep = [(" ", atom.chars[0][1])] if cur and atom.space_before else []
            if cur and measure(plain(cur + sep + atom.chars)) <= width:
                cur = cur + sep + atom.chars
                return
            if cur:
                lines.append(_strip(cur))
                cur = []
            if measure(plain(atom.chars)) <= width or len(atom.chars) == 1:
                cur = list(atom.chars)
                return
            subs = _char_atoms(atom.chars)  # a word wider than the line: split it by characters
            if len(subs) == 1:  # one glued group (kinsoku): cannot be split further
                cur = list(atom.chars)
                return
            for sub in subs:
                place(sub)

        for a in atoms:
            place(a)
        if cur:
            lines.append(_strip(cur))
    return [ln for ln in lines if ln]


# ------------------------------------------------------------------ fitting
def _measure_fn(font) -> Callable[[str], float]:
    @functools.lru_cache(maxsize=4096)
    def m(text: str) -> float:
        return float(font.getlength(text))

    return m


def _place(lines: list[Chars], font, size: int, box, align: str, valign: str, line_spacing: float,
           stroke: int) -> Layout:
    x0, y0, bw, bh = box
    asc, desc = font.getmetrics()
    lh = (asc + desc) * line_spacing
    block_h = lh * len(lines)
    top = y0 + {"top": 0.0, "middle": (bh - block_h) / 2, "bottom": bh - block_h}[valign]
    out = []
    for i, chars in enumerate(lines):
        text = plain(chars)
        w = float(font.getlength(text))
        if align == "left":
            x = x0 + stroke
        elif align == "right":
            x = x0 + bw - stroke - w
        else:
            x = x0 + (bw - w) / 2
        baseline = top + i * lh + (lh - (asc + desc)) / 2 + asc
        l, t, r, b = font.getbbox(text, anchor="ls", stroke_width=stroke)
        out.append(Line(chars, w, x, baseline, (x + l, baseline + t, x + r, baseline + b)))
    return Layout(size, out, lh, asc, desc, (x0, y0, bw, bh), stroke)


def _inside(lay: Layout) -> bool:
    x0, y0, bw, bh = lay.box
    eps = 0.5
    return all(ln.bbox[0] >= x0 - eps and ln.bbox[1] >= y0 - eps and ln.bbox[2] <= x0 + bw + eps
               and ln.bbox[3] <= y0 + bh + eps for ln in lay.lines)


def _try(chars: Chars, font, size: int, box, *, align, valign, line_spacing, max_lines, stroke,
         japanese: bool, balance: bool) -> Layout | None:
    x0, y0, bw, bh = box
    avail = bw - 2 * stroke
    if avail <= 0:
        return None
    m = _measure_fn(font)
    lines = wrap(chars, m, avail, japanese)
    if not lines or len(lines) > max_lines:
        return None
    if balance and len(lines) >= 2:
        k = len(lines)
        lo, hi = 1, int(math.ceil(avail))
        while lo < hi:  # narrowest width that still gives k lines
            mid = (lo + hi) // 2
            if len(wrap(chars, m, mid, japanese)) <= k:
                hi = mid
            else:
                lo = mid + 1
        balanced = wrap(chars, m, lo, japanese)
        if len(balanced) == k:
            lines = balanced
    lay = _place(lines, font, size, box, align, valign, line_spacing, stroke)
    asc, desc = font.getmetrics()
    if (asc + desc) * line_spacing * len(lines) > bh + 0.5 or not _inside(lay):
        return None
    return lay


def sizes(size_max: int, size_min: int) -> list[int]:
    out = list(range(int(size_max), int(size_min) - 1, -SIZE_STEP))
    if out[-1] != size_min:
        out.append(int(size_min))
    return out


def fit(chars: Chars, load_font: FontLoader, box, *, size_max: int, size_min: int, max_lines: int = 2,
        line_spacing: float = 1.1, align: str = "left", valign: str = "top", stroke: int = 0,
        balance: bool = True, role: str = "title") -> Layout:
    """Largest size (step 2 px) that fits; raises `text_too_long` with a measured character budget."""
    japanese = is_japanese(plain(chars))
    kw = dict(align=align, valign=valign, line_spacing=line_spacing, max_lines=max_lines, stroke=stroke,
              japanese=japanese)
    for size in sizes(size_max, size_min):
        lay = _try(chars, load_font(size), size, box, balance=balance, **kw)
        if lay is not None:
            return lay
    n = max_chars(chars, load_font(size_min), size_min, box, **kw)
    raise StudioError("text_too_long", f"{role} 글자가 너무 길어 최소 크기({size_min}px)로도 영역에 들어가지 않습니다.",
                      f"{role}은(는) 약 {n}자 이내로 줄이세요.", max_chars=n, role=role)


def max_chars(chars: Chars, font, size: int, box, **kw) -> int:
    """Largest n such that the first n characters of this text fit at `size`."""
    lo, hi = 0, len(chars)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _try(chars[:mid], font, size, box, balance=False, **kw) is not None:
            lo = mid
        else:
            hi = mid - 1
    return lo


# ------------------------------------------------------------------ glyphs
@functools.lru_cache(maxsize=64)
def _cmap(path: str, index: int) -> frozenset[int]:
    from fontTools.ttLib import TTFont

    kw: dict[str, Any] = {"lazy": True}
    if path.lower().endswith((".ttc", ".otc")):
        kw["fontNumber"] = index
    f = TTFont(path, **kw)
    try:
        return frozenset((f.getBestCmap() or {}).keys())
    finally:
        f.close()


def missing_glyphs(path: str, index: int, text: str) -> list[str]:
    cmap = _cmap(path, index)
    out: list[str] = []
    for ch in text:
        if ch.isspace() or ch in out or unicodedata.category(ch) in ("Cc", "Cf", "Mn"):
            continue
        if ord(ch) not in cmap:
            out.append(ch)
    return out
