"""Pixel-width measurement and line wrapping with Pillow (S03 part B).

libass sizes a font so that `usWinAscent + usWinDescent` (OS/2; hhea ascent - descent if missing)
equals the ASS `Fontsize` (measured on this PC, see docs/evidence/S03.md). Pillow takes an em size,
so `em_size()` converts. Both the validator and the ASS builder use `wrap_text`, so the line breaks
we check are exactly the `\\N` breaks we write (the ASS uses `WrapStyle: 2`, no libass wrapping).
"""

from __future__ import annotations

import functools
import re
import threading
from typing import Any

from ..fonts import FontFace

SAFETY = 0.03  # 3 % of the frame width kept free
_lock = threading.Lock()


@functools.lru_cache(maxsize=64)
def _metrics(path: str, index: int) -> tuple[int, int, frozenset[int]]:
    """(unitsPerEm, ascent+descent used by libass, cmap code points)."""
    from fontTools.ttLib import TTFont

    kw: dict[str, Any] = {"lazy": True}
    if path.lower().endswith((".ttc", ".otc")):
        kw["fontNumber"] = index
    font = TTFont(path, **kw)
    try:
        upem = int(font["head"].unitsPerEm)
        height = 0
        if "OS/2" in font:
            os2 = font["OS/2"]
            height = int(os2.usWinAscent) + int(os2.usWinDescent)
        if height <= 0 and "hhea" in font:
            height = int(font["hhea"].ascent) - int(font["hhea"].descent)
        if height <= 0:
            height = upem
        cmap = frozenset((font.getBestCmap() or {}).keys())
    finally:
        font.close()
    return upem, height, cmap


def em_size(face: FontFace, ass_size: float) -> float:
    upem, height, _ = _metrics(face.path, face.index)
    return ass_size * upem / height


def missing_glyphs(face: FontFace, text: str) -> list[str]:
    """Characters of `text` (except whitespace/control) that the font has no glyph for."""
    _, _, cmap = _metrics(face.path, face.index)
    out: list[str] = []
    for ch in text:
        if ch.isspace() or ord(ch) < 0x20 or ch in out:
            continue
        if ord(ch) not in cmap:
            out.append(ch)
    return out


@functools.lru_cache(maxsize=64)
def _pil_font(path: str, index: int, size: float):
    from PIL import ImageFont

    return ImageFont.truetype(path, size=size, index=index)


def text_width(face: FontFace, ass_size: float, text: str) -> float:
    if not text:
        return 0.0
    with _lock:  # FreeType objects are not thread-safe
        font = _pil_font(face.path, face.index, round(em_size(face, ass_size), 2))
        return float(font.getlength(text))


def _split_long_word(face: FontFace, size: float, word: str, max_w: float) -> list[str]:
    parts, cur = [], ""
    for ch in word:
        if cur and text_width(face, size, cur + ch) > max_w:
            parts.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        parts.append(cur)
    return parts


def wrap_text(face: FontFace, ass_size: float, text: str, max_width: float) -> list[str]:
    """Greedy word wrap (spaces), falling back to characters for a word that alone is too wide.
    Explicit newlines in the text are kept as breaks."""
    lines: list[str] = []
    for para in (text or "").split("\n"):
        words = [w for w in re.split(r"[ \t]+", para.strip()) if w]
        if not words:
            continue
        cur = ""
        for w in words:
            cand = f"{cur} {w}" if cur else w
            if text_width(face, ass_size, cand) <= max_width:
                cur = cand
                continue
            if cur:
                lines.append(cur)
                cur = ""
            if text_width(face, ass_size, w) <= max_width:
                cur = w
            else:
                pieces = _split_long_word(face, ass_size, w, max_width)
                lines.extend(pieces[:-1])
                cur = pieces[-1]
        if cur:
            lines.append(cur)
    return lines


def allowed_width(video_width: int, margin_h_px: float, box_padding_px: float = 0.0) -> float:
    return video_width - 2 * margin_h_px - 2 * box_padding_px - SAFETY * video_width


def count_chars(text: str) -> int:
    return sum(1 for ch in text if not ch.isspace())
