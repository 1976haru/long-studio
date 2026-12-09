"""ASS generation (S03 part C).

Font naming (measured with this PC's FFmpeg/libass, docs/evidence/S03.md): the style uses the
font's *legacy* family name (nameID 1) plus the Bold flag when the face is the Bold member of
that legacy family. libass then selects exactly the requested file for static weight families
(Pretendard Thin..Black) and TTC members (Gungsuh = batang.ttc index 2). Using the full name
(nameID 4) failed for "Pretendard Regular" / "Pretendard Bold" (libass fell back to Arial).

Public (S05 reuses, signature fixed):
    build_ass(segments, style, languages, width, height, extra_events=None) -> (ass_text, faces)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .. import fonts
from ..errors import StudioError
from ..fonts import FontFace
from ..settings import REPO_ROOT, Settings, read_json
from . import measure

STYLE_SCHEMA = "subtitle_style.v1"
ALIGN = {"bottom": 2, "middle": 5, "top": 8}
STYLE_NAME_RE = re.compile(r"^[A-Za-z0-9_\-]{1,60}$")
DEFAULT_SHADOW = "#00000080"
STYLE_FORMAT = ("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
                "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
                "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding")
EVENT_FORMAT = "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"


# ------------------------------------------------------------------ style templates
def style_dir():
    return REPO_ROOT / "templates" / "subtitle"


def load_style(style: str | dict) -> dict[str, Any]:
    """A `subtitle_style.v1` dict from a template name (or a dict, checked the same way)."""
    if isinstance(style, dict):
        data = style
    else:
        name = str(style or "").strip()
        if not STYLE_NAME_RE.match(name):
            raise StudioError("invalid_params", f"스타일 이름이 올바르지 않습니다: {style!r}",
                              "list_templates(kind=\"subtitle\")로 이름을 확인하세요.")
        p = style_dir() / f"{name}.json"
        if not p.exists():
            names = sorted(f.stem for f in style_dir().glob("*.json"))
            raise StudioError("invalid_params", f"자막 스타일을 찾지 못했습니다: {name}",
                              "사용 가능한 스타일: " + ", ".join(names))
        try:
            data = read_json(p)
        except (OSError, ValueError) as exc:
            raise StudioError("invalid_params", f"스타일 JSON을 읽지 못했습니다: {p.name}: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema") != STYLE_SCHEMA:
        raise StudioError("invalid_params", f"스타일 schema가 {STYLE_SCHEMA}가 아닙니다.")
    for key in ("lines", "dialogue", "key", "note"):
        if not isinstance(data.get(key), dict):
            raise StudioError("invalid_params", f"스타일에 {key} 항목이 없습니다.")
    if not isinstance(data.get("ref_height"), (int, float)) or data["ref_height"] <= 0:
        raise StudioError("invalid_params", "스타일의 ref_height가 올바르지 않습니다.")
    return data


# ------------------------------------------------------------------ colours
def parse_color(value: str) -> tuple[int, int, int, int]:
    """'#RRGGBB' or '#RRGGBBAA' (AA = opacity, FF = opaque) -> (r, g, b, a)."""
    m = re.fullmatch(r"#?([0-9A-Fa-f]{6})([0-9A-Fa-f]{2})?", str(value or "").strip())
    if not m:
        raise StudioError("invalid_params", f"색 형식이 올바르지 않습니다: {value!r} (#RRGGBB 또는 #RRGGBBAA)")
    rgb = m.group(1)
    a = int(m.group(2), 16) if m.group(2) else 255
    return int(rgb[0:2], 16), int(rgb[2:4], 16), int(rgb[4:6], 16), a


def ass_color(value: str, opacity: float | None = None) -> str:
    """ASS `&HAABBGGRR`; ASS alpha is inverted (00 = opaque)."""
    r, g, b, a = parse_color(value)
    if opacity is not None:
        a = round(max(0.0, min(1.0, float(opacity))) * 255)
    return f"&H{255 - a:02X}{b:02X}{g:02X}{r:02X}"


# ------------------------------------------------------------------ text & time
def escape_text(text: str) -> str:
    """ASS override characters become full-width look-alikes; newlines become \\N."""
    t = str(text).replace("\\", "＼").replace("{", "｛").replace("}", "｝")
    return t.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\N")


def ass_time(seconds: float) -> str:
    cs = max(0, int(round(float(seconds) * 100)))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, c = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def event_times(start: float, end: float) -> tuple[str, str]:
    s_cs = max(0, int(round(float(start) * 100)))
    e_cs = max(s_cs + 1, int(round(float(end) * 100)))
    return ass_time(s_cs / 100), ass_time(e_cs / 100)


# ------------------------------------------------------------------ font request
def is_legacy_bold(face: FontFace) -> bool:
    """True when the face is the Bold member of its legacy (nameID 1) family."""
    legacy = (face.legacy_family or face.family).casefold()
    if face.subfamily.casefold().startswith("bold"):
        return True
    return face.weight >= 600 and legacy == face.family.casefold()


def ass_font_request(face: FontFace) -> tuple[str, bool]:
    """(Fontname, Bold flag) written to the ASS style for this face."""
    return (face.legacy_family or face.family), is_legacy_bold(face)


# ------------------------------------------------------------------ resolved styles
@dataclass
class LineStyle:
    name: str
    face: FontFace
    size: float
    color: str
    outline: float = 0.0
    outline_color: str = "#000000"
    shadow: float = 0.0
    shadow_color: str = DEFAULT_SHADOW
    italic: bool = False
    align: int = 2
    margin_h: float = 0.0
    margin_v: float = 0.0
    box: dict[str, Any] | None = None
    max_lines: int = 2
    warnings: list[str] = field(default_factory=list)
    event_box: bool = False  # BorderStyle 4: one box around the whole event (cards)

    @property
    def box_padding(self) -> float:
        return float(self.box["padding"]) if self.box else 0.0

    def allowed_width(self, video_width: int) -> float:
        return measure.allowed_width(video_width, self.margin_h, self.box_padding)

    def ass_line(self) -> str:
        fontname, bold = ass_font_request(self.face)
        if "," in fontname:
            raise StudioError("invalid_params", f"쉼표가 들어간 폰트 이름은 ASS에 쓸 수 없습니다: {fontname}")
        primary = ass_color(self.color)
        if self.box and self.event_box:
            # BorderStyle 4 (libass 0.17+): one rectangle around all lines of the event, painted with
            # BackColour and padded by Outline; the glyph outline itself is made fully transparent.
            # Measured: docs/evidence/S03-fix1.md, studio/render/boxcaps.py.
            outline_c = "&HFF000000"
            back_c = ass_color(self.box["color"], self.box["opacity"])
            border, outline, shadow = 4, self.box_padding, 0.0
        elif self.box:
            # BorderStyle 3: the opaque box is drawn with OutlineColour, padded by Outline
            # (measured: docs/evidence/S03.md, tests/test_s03_ass.py::test_box_colour_field).
            outline_c = ass_color(self.box["color"], self.box["opacity"])
            back_c = outline_c
            border, outline, shadow = 3, self.box_padding, 0.0
        else:
            outline_c = ass_color(self.outline_color)
            back_c = ass_color(self.shadow_color)
            border, outline, shadow = 1, self.outline, self.shadow
        return (f"Style: {self.name},{fontname},{_num(self.size)},{primary},{primary},{outline_c},{back_c},"
                f"{-1 if bold else 0},{-1 if self.italic else 0},0,0,100,100,0,0,{border},{_num(outline)},"
                f"{_num(shadow)},{self.align},{round(self.margin_h)},{round(self.margin_h)},"
                f"{round(self.margin_v)},1")


def _num(v: float) -> str:
    v = round(float(v), 2)
    return str(int(v)) if v == int(v) else f"{v:g}"


def lang_style_name(lang: str) -> str:
    return "L_" + re.sub(r"[^A-Za-z0-9_]", "_", lang)


BOX_FALLBACK_WARNING = ("이 FFmpeg의 libass는 이벤트 전체 상자(BorderStyle 4)를 지원하지 않아 key·note 상자를 "
                        "줄마다 그립니다(계단 모양). FFmpeg를 최신 버전으로 바꾸면 한 상자로 그려집니다.")


def card_box_style(settings: Settings | None = None) -> tuple[int, str | None]:
    """(4, None) if libass draws event-wide boxes, else (3, warning). FFmpeg missing -> (3, None)."""
    from ..render import boxcaps

    sup = boxcaps.event_box_supported(settings)
    if sup:
        return 4, None
    return 3, (BOX_FALLBACK_WARNING if sup is False else None)


def _box(spec: Any, scale: float) -> dict[str, Any] | None:
    if not isinstance(spec, dict) or not spec.get("enabled"):
        return None
    return {"color": spec.get("color", "#000000"), "opacity": float(spec.get("opacity", 1.0)),
            "padding": float(spec.get("padding", 0)) * scale}


class StyleSet:
    """Fonts and pixel sizes of one style for one frame size (fonts resolved lazily)."""

    def __init__(self, style: dict[str, Any], width: int, height: int, settings: Settings | None = None,
                 faces: list[FontFace] | None = None, box_style: int | None = None) -> None:
        self.style = load_style(style)
        self.width, self.height = int(width), int(height)
        if self.width <= 0 or self.height <= 0:
            raise StudioError("invalid_params", f"영상 크기가 올바르지 않습니다: {width}x{height}")
        self.scale = self.height / float(self.style["ref_height"])
        self._faces = faces
        self._settings = settings
        self._cache: dict[str, LineStyle] = {}
        self._box_style = box_style  # card boxes: 4 (event-wide) | 3 (per line) | None = detect
        self.notes: list[str] = []

    def _resolve(self, font: str, weight: Any, italic: bool) -> FontFace:
        if self._faces is None:
            self._faces = fonts.get_index(self._settings)
        return fonts.resolve(font, weight or "Regular", italic, faces=self._faces)

    def line(self, lang: str) -> LineStyle:
        name = lang_style_name(lang)
        if name in self._cache:
            return self._cache[name]
        lines = self.style["lines"]
        spec = lines.get(lang) or lines.get("*")
        if not isinstance(spec, dict):
            raise StudioError("invalid_params", f"스타일에 {lang} 줄 설정(또는 \"*\")이 없습니다.")
        dia = self.style["dialogue"]
        sc = self.scale
        italic = bool(spec.get("italic"))
        face = self._resolve(spec["font"], spec.get("weight"), italic)
        st = LineStyle(
            name=name, face=face, size=float(spec["size"]) * sc, color=spec.get("color", "#FFFFFF"),
            outline=float(spec.get("outline", 0)) * sc, outline_color=spec.get("outline_color", "#000000"),
            shadow=float(spec.get("shadow", 0)) * sc, shadow_color=spec.get("shadow_color", DEFAULT_SHADOW),
            italic=italic, align=ALIGN.get(dia.get("align", "bottom"), 2),
            margin_h=float(dia.get("margin_h", 0)) * sc, margin_v=float(dia.get("margin_v", 0)) * sc,
            box=_box(dia.get("box"), sc), max_lines=int(dia.get("max_lines_per_language", 2)),
            warnings=[face.warning] if face.warning else [],
        )
        self._cache[name] = st
        return st

    def card_box_style(self) -> int:
        if self._box_style is None:
            self._box_style, note = card_box_style(self._settings)
            if note:
                self.notes.append(note)
        return self._box_style

    def card(self, kind: str, sub: bool = False) -> LineStyle:
        """`KEY` / `KEYSUB` / `NOTE`."""
        name = "NOTE" if kind == "note" else ("KEYSUB" if sub else "KEY")
        if name in self._cache:
            return self._cache[name]
        spec = self.style["note" if kind == "note" else "key"]
        sc = self.scale
        italic = bool(spec.get("italic"))
        face = self._resolve(spec.get("font", "Pretendard"), spec.get("weight"), italic)
        size = spec.get("sub_size", spec.get("size", 36) * 0.65) if sub else spec.get("size", 36)
        st = LineStyle(
            name=name, face=face, size=float(size) * sc, color=spec.get("color", "#FFFFFF"),
            outline=float(spec.get("outline", 0)) * sc, outline_color=spec.get("outline_color", "#000000"),
            shadow=float(spec.get("shadow", 0)) * sc, shadow_color=spec.get("shadow_color", DEFAULT_SHADOW),
            italic=italic, align=ALIGN.get(spec.get("align", "top"), 8),
            margin_h=float(spec.get("margin_h", 0)) * sc, margin_v=float(spec.get("margin_v", 0)) * sc,
            box=_box(spec.get("box"), sc), max_lines=int(spec.get("max_lines", 2)),
            warnings=[face.warning] if face.warning else [],
        )
        st.event_box = bool(st.box) and self.card_box_style() == 4
        self._cache[name] = st
        return st

    def used(self) -> list[LineStyle]:
        return list(self._cache.values())

    # -------------------------------------------------------------- per-segment layout
    def layout(self, seg: dict, languages: list[str]) -> list[tuple[LineStyle, str, list[str]]]:
        """[(style, lang, wrapped lines)] in display order; empty texts skipped."""
        text = seg.get("text") or {}
        kind = seg.get("kind", "dialogue")
        out = []
        first = True
        for lang in languages:
            t = str(text.get(lang) or "").strip()
            if not t:
                continue
            if kind == "dialogue":
                st = self.line(lang)
            elif kind == "key":
                st = self.card("key", sub=not first)
            else:
                st = self.card("note")
            first = False
            out.append((st, lang, measure.wrap_text(st.face, st.size, t, st.allowed_width(self.width))))
        return out


# ------------------------------------------------------------------ builder
def build_ass(segments: list[dict], style: dict, languages: list[str], width: int, height: int,
              extra_events: list[dict] | None = None, *, settings: Settings | None = None,
              faces: list[FontFace] | None = None, box_style: int | None = None) -> tuple[str, list[FontFace]]:
    """ASS text and the font faces it requests. `segments` are already in output time.
    `extra_events`: [{"start","end","kind":"key","text":{...}}] (S05 title cards).
    `box_style`: card boxes 4 (one box per event) | 3 (per line) | None = detect with FFmpeg once."""
    ss = StyleSet(style, width, height, settings=settings, faces=faces, box_style=box_style)
    langs = [str(x) for x in (languages or [])]
    if not langs:
        raise StudioError("invalid_params", "자막 언어 목록이 비어 있습니다.")
    events: list[tuple[float, float, int, str, str]] = []
    for seg in list(segments) + list(extra_events or []):
        kind = seg.get("kind", "dialogue")
        parts = ss.layout(seg, langs)
        if not parts:
            continue
        text = "\\N".join("{\\r" + st.name + "}" + "\\N".join(escape_text(x) for x in lines)
                          for st, _lang, lines in parts)
        layer = 0 if kind == "dialogue" else 1
        events.append((float(seg["start"]), float(seg["end"]), layer, parts[0][0].name, text))
    events.sort(key=lambda e: (e[0], e[2], e[1]))
    used = ss.used()
    out = [
        "[Script Info]",
        "; Generated by Long Studio",
        "ScriptType: v4.00+",
        f"PlayResX: {ss.width}",
        f"PlayResY: {ss.height}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        "",
        "[V4+ Styles]",
        STYLE_FORMAT,
    ]
    if not used:  # libass needs at least one style; keeps an empty document valid
        out.append("Style: Default,Arial,40,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,"
                   "1,2,0,2,10,10,10,1")
    out += [st.ass_line() for st in used]
    out += ["", "[Events]", EVENT_FORMAT]
    for start, end, layer, sname, text in events:
        a, b = event_times(start, end)
        out.append(f"Dialogue: {layer},{a},{b},{sname},,0,0,0,,{text}")
    faces_out: list[FontFace] = []
    for st in used:
        if not any(f.path == st.face.path and f.index == st.face.index for f in faces_out):
            faces_out.append(st.face)
    return "\n".join(out) + "\n", faces_out


def style_warnings(ss: StyleSet) -> list[str]:
    return sorted({w for st in ss.used() for w in st.warnings if w})


# ------------------------------------------------------------------ layout check (part B)
READING_SPEED = {"ko": 14.0, "ja": 14.0, "zh": 14.0, "en": 20.0}


def check_layout(segments: list[dict], style: dict, languages: list[str], width: int, height: int, *,
                 settings: Settings | None = None, faces: list[FontFace] | None = None,
                 box_style: int | None = None) -> list[dict]:
    """Issues: `line_overflow` (warning), `glyph_missing` (error), `reading_speed` (warning),
    `box_style` (warning: card boxes fall back to one box per line)."""
    ss = StyleSet(style, width, height, settings=settings, faces=faces, box_style=box_style)
    issues: list[dict] = []
    for seg in segments:
        sid = seg.get("id")
        parts = ss.layout(seg, languages)
        dur = max(0.001, float(seg["end"]) - float(seg["start"]))
        for st, lang, lines in parts:
            text = str((seg.get("text") or {}).get(lang) or "")
            miss = measure.missing_glyphs(st.face, text)
            if miss:
                issues.append({"type": "glyph_missing", "severity": "error", "id": sid, "lang": lang,
                               "chars": "".join(miss[:20]), "font": st.face.ps_name or st.face.family,
                               "message": f"{sid} {lang}: 폰트 {st.face.family}에 없는 글자 {''.join(miss[:20])}"})
            if len(lines) > st.max_lines:
                issues.append({"type": "line_overflow", "severity": "warning", "id": sid, "lang": lang,
                               "lines": len(lines), "max_lines": st.max_lines,
                               "message": f"{sid} {lang}: {len(lines)}줄(최대 {st.max_lines}줄). 문장을 줄이거나 구간을 나누세요."})
            if seg.get("kind", "dialogue") == "dialogue":
                base = lang.split("-")[0]
                limit = READING_SPEED.get(base)
                if limit:
                    cps = measure.count_chars(text) / dur
                    if cps > limit:
                        issues.append({"type": "reading_speed", "severity": "warning", "id": sid, "lang": lang,
                                       "cps": round(cps, 1), "limit": limit,
                                       "message": f"{sid} {lang}: 초당 {cps:.1f}자(기준 {limit:g}자)"})
    for w in style_warnings(ss):
        issues.append({"type": "font_weight", "severity": "warning", "id": None, "message": w})
    for w in ss.notes:
        issues.append({"type": "box_style", "severity": "warning", "id": None, "message": w})
    return issues
