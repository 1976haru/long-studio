"""Thumbnail templates `thumbnail_template.v1` (docs/CONTRACTS.md section 8): load, validate,
dotted-key overrides and variant expansion."""

from __future__ import annotations

import copy
import re
from typing import Any

from ..errors import StudioError
from ..settings import REPO_ROOT, read_json

SCHEMA = "thumbnail_template.v1"
NAME_RE = re.compile(r"^[A-Za-z0-9_\-]{1,60}$")
COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$")
GRADIENT_RE = re.compile(r"^linear:#[0-9A-Fa-f]{6},#[0-9A-Fa-f]{6}$")
FITS = ("cover", "contain")
SCRIMS = ("left", "bottom", "top", "full", "none")
ALIGNS = ("left", "center", "right")
VALIGNS = ("top", "middle", "bottom")
WEIGHTS = ("thin", "extralight", "light", "regular", "medium", "semibold", "bold", "extrabold", "black")
MAX_VARIANTS = 3
LETTERS = "ABCDEFGH"


def template_dir():
    return REPO_ROOT / "templates" / "thumbnail"


def _bad(field: str, msg: str) -> StudioError:
    return StudioError("invalid_params", f"템플릿 {field}: {msg}", "CONTRACTS §8 thumbnail_template.v1 형식을 확인하세요.",
                       field=field)


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _color(v: Any, field: str, gradient: bool = False) -> None:
    if not isinstance(v, str) or not (COLOR_RE.match(v) or (gradient and GRADIENT_RE.match(v))):
        raise _bad(field, f"색은 #RRGGBB 또는 #RRGGBBAA여야 합니다: {v!r}")


def _range(v: Any, field: str, lo: float, hi: float) -> None:
    if not _num(v) or not lo <= v <= hi:
        raise _bad(field, f"{lo}~{hi} 사이 숫자여야 합니다: {v!r}")


def validate(t: Any) -> dict[str, Any]:
    """Raise `invalid_params` naming the bad field (e.g. `blocks[0].size_min`)."""
    if not isinstance(t, dict):
        raise _bad("(root)", "JSON 객체가 아닙니다")
    if t.get("schema") != SCHEMA:
        raise _bad("schema", f"{SCHEMA}여야 합니다")
    canvas = t.get("canvas")
    if not (isinstance(canvas, list) and len(canvas) == 2 and all(isinstance(v, int) and 16 <= v <= 8192 for v in canvas)):
        raise _bad("canvas", "[너비, 높이] 정수 2개여야 합니다")
    bg = t.get("background", {})
    if not isinstance(bg, dict):
        raise _bad("background", "객체여야 합니다")
    if bg.get("fit", "cover") not in FITS:
        raise _bad("background.fit", "cover 또는 contain")
    _range(bg.get("blur", 0), "background.blur", 0, 100)
    _range(bg.get("darken", 0.0), "background.darken", 0, 1)
    focus = bg.get("focus", [0.5, 0.5])
    if not (isinstance(focus, list) and len(focus) == 2 and all(_num(v) and 0 <= v <= 1 for v in focus)):
        raise _bad("background.focus", "[x, y] (0~1)")
    sc = t.get("scrim", {"type": "none"})
    if not isinstance(sc, dict) or sc.get("type", "none") not in SCRIMS:
        raise _bad("scrim.type", " | ".join(SCRIMS))
    _range(sc.get("opacity", 0.5), "scrim.opacity", 0, 1)
    _color(sc.get("color", "#000000"), "scrim.color")
    sa = t.get("safe_area", {})
    if not isinstance(sa, dict):
        raise _bad("safe_area", "객체여야 합니다")
    abr = sa.get("avoid_bottom_right", [0, 0])
    if not (isinstance(abr, list) and len(abr) == 2 and all(_num(v) and 0 <= v <= 1 for v in abr)):
        raise _bad("safe_area.avoid_bottom_right", "[가로 비율, 세로 비율] (0~1)")
    _range(sa.get("avoid_bottom", 0), "safe_area.avoid_bottom", 0, 1)
    blocks = t.get("blocks")
    if not isinstance(blocks, list) or not blocks:
        raise _bad("blocks", "비어 있지 않은 목록이어야 합니다")
    roles = set()
    for i, b in enumerate(blocks):
        f = f"blocks[{i}]"
        if not isinstance(b, dict):
            raise _bad(f, "객체여야 합니다")
        if not isinstance(b.get("role"), str) or not b["role"]:
            raise _bad(f"{f}.role", "문자열이 필요합니다")
        if b["role"] in roles:
            raise _bad(f"{f}.role", f"중복된 role: {b['role']}")
        roles.add(b["role"])
        box = b.get("box")
        if not (isinstance(box, list) and len(box) == 4 and all(_num(v) for v in box) and box[2] > 0 and box[3] > 0):
            raise _bad(f"{f}.box", "[x, y, w, h] (w, h > 0)")
        if not isinstance(b.get("font"), str) or not b["font"].strip():
            raise _bad(f"{f}.font", "폰트 패밀리 이름이 필요합니다")
        w = b.get("weight", "Regular")
        if not ((isinstance(w, str) and w.replace(" ", "").lower() in WEIGHTS) or (isinstance(w, int) and 1 <= w <= 1000)):
            raise _bad(f"{f}.weight", "Thin|ExtraLight|Light|Regular|Medium|SemiBold|Bold|ExtraBold|Black")
        smax, smin = b.get("size_max"), b.get("size_min")
        if not isinstance(smax, int) or smax < 4:
            raise _bad(f"{f}.size_max", "4 이상의 정수")
        if not isinstance(smin, int) or not 4 <= smin <= smax:
            raise _bad(f"{f}.size_min", "4 이상, size_max 이하의 정수")
        for key in ("color", "accent_color", "fill", "dark_color"):
            if key in b:
                _color(b[key], f"{f}.{key}")
        if "stroke" in b:
            st = b["stroke"]
            if not isinstance(st, dict):
                raise _bad(f"{f}.stroke", "객체여야 합니다")
            _range(st.get("width", 0), f"{f}.stroke.width", 0, 60)
            _color(st.get("color", "#000000"), f"{f}.stroke.color")
        if "shadow" in b:
            sh = b["shadow"]
            if not isinstance(sh, dict):
                raise _bad(f"{f}.shadow", "객체여야 합니다")
            off = sh.get("offset", [0, 0])
            if not (isinstance(off, list) and len(off) == 2 and all(_num(v) for v in off)):
                raise _bad(f"{f}.shadow.offset", "[x, y]")
            _range(sh.get("blur", 0), f"{f}.shadow.blur", 0, 100)
            _color(sh.get("color", "#00000099"), f"{f}.shadow.color")
        if b.get("align", "left") not in ALIGNS:
            raise _bad(f"{f}.align", " | ".join(ALIGNS))
        if b.get("valign", "top") not in VALIGNS:
            raise _bad(f"{f}.valign", " | ".join(VALIGNS))
        _range(b.get("line_spacing", 1.1), f"{f}.line_spacing", 0.5, 3)
        if not isinstance(b.get("max_lines", 2), int) or b.get("max_lines", 2) < 1:
            raise _bad(f"{f}.max_lines", "1 이상의 정수")
        if not isinstance(b.get("auto_color", False), bool):
            raise _bad(f"{f}.auto_color", "true/false")
        pad = b.get("padding", [0, 0])
        if not (isinstance(pad, list) and len(pad) == 2 and all(_num(v) and v >= 0 for v in pad)):
            raise _bad(f"{f}.padding", "[가로, 세로] (0 이상)")
    variants = t.get("variants", [])
    if not isinstance(variants, list):
        raise _bad("variants", "목록이어야 합니다")
    for i, v in enumerate(variants):
        if not isinstance(v, dict) or not isinstance(v.get("overrides", {}), dict):
            raise _bad(f"variants[{i}]", '{"name", "overrides": {...}} 형식')
    return t


def load_template(name: str) -> dict[str, Any]:
    n = str(name or "").strip()
    if not NAME_RE.match(n):
        raise StudioError("invalid_params", f"템플릿 이름이 올바르지 않습니다: {name!r}",
                          "list_templates(kind=\"thumbnail\")로 이름을 확인하세요.")
    p = template_dir() / f"{n}.json"
    if not p.exists():
        names = sorted(f.stem for f in template_dir().glob("*.json"))
        raise StudioError("invalid_params", f"썸네일 템플릿을 찾지 못했습니다: {n}", "사용 가능: " + ", ".join(names))
    try:
        data = read_json(p)
    except (OSError, ValueError) as exc:
        raise StudioError("invalid_params", f"템플릿 JSON을 읽지 못했습니다: {p.name}: {exc}") from exc
    return validate(data)


def block(t: dict, role: str) -> dict | None:
    return next((b for b in t["blocks"] if b.get("role") == role), None)


def apply_overrides(t: dict[str, Any], overrides: dict[str, Any] | None) -> dict[str, Any]:
    """Dotted keys: `scrim.type`, `background.darken`, `blocks.title.color`, `blocks.title.stroke.width`."""
    out = copy.deepcopy(t)
    for key, value in (overrides or {}).items():
        if not isinstance(key, str) or not key:
            raise StudioError("invalid_params", f"overrides 키가 올바르지 않습니다: {key!r}")
        parts = key.split(".")
        node: Any = out
        if parts[0] == "blocks":
            if len(parts) < 3:
                raise StudioError("invalid_params", f"블록 override는 blocks.<role>.<필드>입니다: {key}")
            node = block(out, parts[1])
            if node is None:
                raise StudioError("invalid_params", f"템플릿에 {parts[1]} 블록이 없습니다: {key}")
            parts = parts[2:]
        for p in parts[:-1]:
            if not isinstance(node, dict):
                raise StudioError("invalid_params", f"override 경로가 올바르지 않습니다: {key}")
            node = node.setdefault(p, {})
        if not isinstance(node, dict):
            raise StudioError("invalid_params", f"override 경로가 올바르지 않습니다: {key}")
        node[parts[-1]] = copy.deepcopy(value)
    return validate(out)


def expand(t: dict[str, Any], tool_overrides: dict | None, count: int) -> tuple[list[tuple[str, dict]], list[str]]:
    """[(letter, template)]: A = template + tool overrides; B.. = + variant overrides
    (priority: variant > tool argument > template)."""
    warnings: list[str] = []
    if not isinstance(count, int) or not 1 <= count <= MAX_VARIANTS:
        raise StudioError("invalid_params", f"variants는 1~{MAX_VARIANTS}이어야 합니다.")
    base = apply_overrides(t, tool_overrides)
    out = [("A", base)]
    variants = t.get("variants") or []
    for i, v in enumerate(variants[:count - 1]):
        out.append((LETTERS[i + 1], apply_overrides(base, v.get("overrides") or {})))
    if count > len(out):
        warnings.append(f"템플릿에 변형이 {len(variants)}개뿐이라 {len(out)}안만 만들었습니다.")
    return out, warnings
