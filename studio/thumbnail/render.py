"""Thumbnail rendering: background, scrim, shadow/stroke/text, badge, saving (S02 part C)."""

from __future__ import annotations

import functools
import io
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from .. import ffmpeg as ff
from .. import fonts
from ..errors import StudioError
from ..fonts import FontFace
from ..paths import resolve_input
from ..settings import Settings
from . import layout, markup
from .templates import block

MAX_BYTES = 2 * 1024 * 1024
JPEG_STEPS = (92, 88, 85, 80, 75, 70)
FRAME_TIMEOUT = 10.0
DEFAULT_DARK = "#111111"


# ------------------------------------------------------------------ colours
def rgba(value: str) -> tuple[int, int, int, int]:
    v = value.lstrip("#")
    a = int(v[6:8], 16) if len(v) == 8 else 255
    return int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16), a


# ------------------------------------------------------------------ background
def extract_frame(src: Path, t: float, settings: Settings | None = None, width: int | None = None,
                  timeout: float = FRAME_TIMEOUT):
    """One frame with FFmpeg (`-ss` before `-i`), relative output name in a temp cwd."""
    from PIL import Image

    ffmpeg_exe, _ = ff.require_ffmpeg(settings)
    tmp = Path(tempfile.mkdtemp(prefix="ls_frame_"))
    try:
        args = [str(ffmpeg_exe), "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{max(0.0, float(t)):.3f}",
                "-i", str(src), "-frames:v", "1"]
        if width:
            args += ["-vf", f"scale={int(width)}:-2"]
        args += ["-update", "1", "frame.png"]
        try:
            cp = ff.run_quick(args, timeout=timeout, cwd=tmp)
        except subprocess.TimeoutExpired:
            raise StudioError("ffmpeg_failed", f"{t:.2f}초 프레임 추출이 {timeout:.0f}초 안에 끝나지 않았습니다.") from None
        out = tmp / "frame.png"
        if cp.returncode != 0 or not out.exists():
            tail = cp.stderr.decode("utf-8", "replace").strip()[-600:]
            raise StudioError("ffmpeg_failed", f"{t:.2f}초 프레임을 추출하지 못했습니다: {src.name}\n{tail}",
                              "시간이 영상 길이 안인지 확인하세요.")
        with Image.open(out) as im:
            return im.convert("RGB")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _fit_image(img, size: tuple[int, int], fit: str, focus: list[float]):
    from PIL import Image

    W, H = size
    iw, ih = img.size
    if fit == "contain":
        scale = min(W / iw, H / ih)
        nw, nh = max(1, round(iw * scale)), max(1, round(ih * scale))
        canvas = Image.new("RGB", size, (0, 0, 0))
        canvas.paste(img.resize((nw, nh), Image.LANCZOS), ((W - nw) // 2, (H - nh) // 2))
        return canvas
    scale = max(W / iw, H / ih)
    nw, nh = max(W, round(iw * scale)), max(H, round(ih * scale))
    big = img.resize((nw, nh), Image.LANCZOS)
    fx, fy = focus
    left = min(max(0, round(fx * nw - W / 2)), nw - W)
    top = min(max(0, round(fy * nh - H / 2)), nh - H)
    return big.crop((left, top, left + W, top + H))


def _gradient(size: tuple[int, int], c0: str, c1: str):
    from PIL import Image

    W, H = size
    a, b = rgba(c0)[:3], rgba(c1)[:3]
    col = Image.new("RGB", (1, H))
    for y in range(H):
        t = y / max(1, H - 1)
        col.putpixel((0, y), tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3)))
    return col.resize((W, H))


def make_background(spec: dict[str, Any], tpl_bg: dict[str, Any], size: tuple[int, int],
                    project: dict | None, settings: Settings | None):
    from PIL import Image, ImageFilter, ImageOps

    kind = (spec or {}).get("type") or ("video_frame" if project else "color")
    if kind == "image":
        p = resolve_input(spec.get("path", ""), settings)
        if not p.is_file():
            raise StudioError("input_not_found", f"배경 이미지가 없습니다: {p.as_posix()}")
        try:
            with Image.open(p) as im:
                img = ImageOps.exif_transpose(im).convert("RGB")
        except OSError as exc:
            raise StudioError("invalid_params", f"배경 이미지를 열지 못했습니다: {p.name}: {exc}") from exc
    elif kind == "video_frame":
        if spec.get("path"):
            src = resolve_input(spec["path"], settings)
        elif spec.get("project_id") or project:
            from .. import projects

            proj = project if project and not spec.get("project_id") else projects.load_raw(spec["project_id"], settings)
            src = Path(proj["source"]["path"])
            if "time" not in spec:
                spec = {**spec, "time": round(float(proj["source"]["probe"].get("duration") or 0) * 0.3, 2)}
        else:
            raise StudioError("invalid_params", "video_frame 배경에는 path 또는 project_id가 필요합니다.")
        if not src.is_file():
            raise StudioError("input_not_found", f"영상이 없습니다: {src.as_posix()}")
        try:
            t = float(spec.get("time", 0))
        except (TypeError, ValueError):
            raise StudioError("invalid_params", "background.time은 초 단위 숫자여야 합니다.") from None
        img = extract_frame(src, t, settings)
    elif kind == "color":
        color = str(spec.get("color") or "linear:#1E2A38,#0B0F14")
        if color.startswith("linear:"):
            c0, c1 = color[len("linear:"):].split(",", 1)
            img = _gradient(size, c0.strip(), c1.strip())
        else:
            try:
                img = Image.new("RGB", size, rgba(color)[:3])
            except ValueError:
                raise StudioError("invalid_params", f"배경 색 형식 오류: {color}") from None
    else:
        raise StudioError("invalid_params", f"background.type은 image|video_frame|color: {kind}")
    img = _fit_image(img, size, str(tpl_bg.get("fit", "cover")), list(tpl_bg.get("focus", [0.5, 0.5])))
    if tpl_bg.get("blur"):
        img = img.filter(ImageFilter.GaussianBlur(float(tpl_bg["blur"])))
    darken = float(tpl_bg.get("darken", 0) or 0)
    if darken > 0:
        img = Image.blend(img, Image.new("RGB", size, (0, 0, 0)), darken)
    return img


def apply_scrim(img, scrim: dict[str, Any]):
    from PIL import Image

    kind = (scrim or {}).get("type", "none")
    if kind == "none":
        return img
    W, H = img.size
    op = float(scrim.get("opacity", 0.5))
    color = rgba(scrim.get("color", "#000000"))[:3]
    if kind == "full":
        mask = Image.new("L", (W, H), round(255 * op))
    elif kind == "left":
        end = max(1, int(W * 0.6))
        ramp = Image.linear_gradient("L").rotate(90, expand=True).transpose(Image.FLIP_LEFT_RIGHT)  # 255 -> 0
        ramp = ramp.resize((end, H))
        mask = Image.new("L", (W, H), 0)
        mask.paste(ramp.point(lambda v: round(v * op)), (0, 0))
    elif kind in ("bottom", "top"):
        span = max(1, int(H * 0.5))
        ramp = Image.linear_gradient("L").resize((W, span))  # 0 (top) -> 255 (bottom)
        if kind == "top":
            ramp = ramp.transpose(Image.FLIP_TOP_BOTTOM)
        mask = Image.new("L", (W, H), 0)
        mask.paste(ramp.point(lambda v: round(v * op)), (0, H - span if kind == "bottom" else 0))
    else:
        return img
    return Image.composite(Image.new("RGB", (W, H), color), img, mask)


# ------------------------------------------------------------------ fonts
@functools.lru_cache(maxsize=256)
def _pil_font(path: str, index: int, size: int):
    from PIL import ImageFont

    return ImageFont.truetype(path, size=size, index=index, layout_engine=ImageFont.Layout.BASIC)


def loader(face: FontFace):
    return lambda size: _pil_font(face.path, face.index, int(size))


def resolve_face(b: dict, settings: Settings | None) -> FontFace:
    return fonts.resolve(b["font"], b.get("weight", "Regular"), False, settings=settings)


# ------------------------------------------------------------------ drawing
def _luminance(img, box) -> float:
    from PIL import ImageStat

    x, y, w, h = [int(round(v)) for v in box]
    region = img.crop((max(0, x), max(0, y), max(1, x + w), max(1, y + h))).convert("L")
    return ImageStat.Stat(region).mean[0] / 255.0


def draw_text(img, lay: layout.Layout, b: dict, face: FontFace):
    """Shadow (blurred layer) -> stroke pass -> fill pass per span (accent colour)."""
    from PIL import Image, ImageDraw, ImageFilter

    font = _pil_font(face.path, face.index, lay.size)
    color = b.get("color", "#FFFFFF")
    accent = b.get("accent_color", color)
    stroke = b.get("stroke") or {}
    sw = int(round(float(stroke.get("width", 0))))
    scol = stroke.get("color", "#000000")
    if b.get("auto_color") and _luminance(img, b["box"]) > 0.55:
        color = b.get("dark_color", DEFAULT_DARK)
        accent = b.get("accent_color", color) if b.get("accent_color") else color
        scol, sw = "#FFFFFF", sw // 2
    base = img.convert("RGBA")
    sh = b.get("shadow")
    if sh:
        layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        ox, oy = sh.get("offset", [0, 0])
        for ln in lay.lines:
            d.text((ln.x + ox, ln.baseline + oy), ln.text, font=font, fill=rgba(sh.get("color", "#00000099")),
                   anchor="ls", stroke_width=sw, stroke_fill=rgba(sh.get("color", "#00000099")))
        if sh.get("blur"):
            layer = layer.filter(ImageFilter.GaussianBlur(float(sh["blur"]) / 2))
        base = Image.alpha_composite(base, layer)
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    if sw > 0:
        for ln in lay.lines:
            d.text((ln.x, ln.baseline), ln.text, font=font, fill=rgba(scol), anchor="ls", stroke_width=sw,
                   stroke_fill=rgba(scol))
    for ln in lay.lines:
        x = ln.x
        for text, is_accent in ln.spans:
            d.text((x, ln.baseline), text, font=font, fill=rgba(accent if is_accent else color), anchor="ls")
            x += font.getlength(text)
    base = Image.alpha_composite(base, layer)
    return base.convert("RGB")


def draw_badge(img, text: str, b: dict, face: FontFace, settings: Settings | None) -> tuple[Any, layout.Layout]:
    """Rounded `fill` box (radius 25 % of its height) sized to the text + padding."""
    from PIL import Image, ImageDraw

    px, py = [float(v) for v in b.get("padding", [0, 0])]
    x0, y0, bw, bh = [float(v) for v in b["box"]]
    inner = (x0 + px, y0 + py, bw - 2 * px, bh - 2 * py)
    lay = layout.fit(markup.parse(text), loader(face), inner, size_max=b["size_max"], size_min=b["size_min"],
                     max_lines=b.get("max_lines", 1), line_spacing=b.get("line_spacing", 1.0),
                     align="left", valign="middle", stroke=0, balance=False, role="badge")
    tw = max(ln.width for ln in lay.lines)
    align = b.get("align", "left")
    w = tw + 2 * px
    bx = x0 if align == "left" else (x0 + (bw - w) / 2 if align == "center" else x0 + bw - w)
    shift = bx + px - lay.lines[0].x
    for ln in lay.lines:
        ln.x += shift
        ln.bbox = (ln.bbox[0] + shift, ln.bbox[1], ln.bbox[2] + shift, ln.bbox[3])
    if b.get("fill"):
        layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(layer).rounded_rectangle((bx, y0, bx + w, y0 + bh), radius=bh * 0.25, fill=rgba(b["fill"]))
        img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
    return draw_text(img, lay, {**b, "shadow": None, "stroke": None}, face), lay


def safe_area_rects(t: dict, size: tuple[int, int]) -> list[tuple[float, float, float, float]]:
    W, H = size
    sa = t.get("safe_area") or {}
    rects = []
    fw, fh = (sa.get("avoid_bottom_right") or [0, 0])
    if fw > 0 and fh > 0:
        rects.append((W * (1 - fw), H * (1 - fh), W, H))
    if sa.get("avoid_bottom"):
        rects.append((0, H * (1 - float(sa["avoid_bottom"])), W, H))
    return rects


def _overlaps(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def render(t: dict, texts: dict[str, str], background: dict, project: dict | None,
           settings: Settings | None, bg_image=None) -> tuple[Any, dict[str, Any], list[str]]:
    """Returns (RGB image, {role: layout summary}, warnings)."""
    size = tuple(t["canvas"])
    img = bg_image.copy() if bg_image is not None else make_background(background, t.get("background", {}), size,
                                                                     project, settings)
    if bg_image is not None:
        img = _post_background(img, t.get("background", {}))
    img = apply_scrim(img, t.get("scrim") or {})
    warnings: list[str] = []
    info: dict[str, Any] = {}
    for b in t["blocks"]:
        text = str(texts.get(b["role"]) or "")
        if not text.strip():
            continue
        face = resolve_face(b, settings)
        if face.warning:
            warnings.append(face.warning)
        miss = layout.missing_glyphs(face.path, face.index, markup.plain(markup.parse(text)))
        if miss:
            raise StudioError("glyph_missing", f"{b['role']}: 폰트 {face.family}에 없는 글자가 있습니다: {''.join(miss)}",
                              "해당 글자(이모지 등)를 빼거나 지원하는 폰트로 바꾸세요.", chars=miss, role=b["role"])
        if b["role"] == "badge" or b.get("fill"):
            img, lay = draw_badge(img, text, b, face, settings)
        else:
            sw = int(round(float((b.get("stroke") or {}).get("width", 0))))
            lay = layout.fit(markup.parse(text), loader(face), tuple(float(v) for v in b["box"]),
                             size_max=b["size_max"], size_min=b["size_min"], max_lines=b.get("max_lines", 2),
                             line_spacing=b.get("line_spacing", 1.1), align=b.get("align", "left"),
                             valign=b.get("valign", "top"), stroke=sw, role=b["role"])
            img = draw_text(img, lay, b, face)
        for rect in safe_area_rects(t, size):
            if any(_overlaps(ln.bbox, rect) for ln in lay.lines):
                warnings.append(f"{b['role']} 글자가 유튜브 재생시간 표시 위치(오른쪽 아래 등 안전 영역)와 겹칩니다.")
                break
        info[b["role"]] = {**lay.summary(), "font": face.ps_name or face.family}
    return img, info, warnings


def _post_background(img, tpl_bg: dict):
    """Blur/darken for a pre-fitted background shared between variants."""
    from PIL import Image, ImageFilter

    if tpl_bg.get("blur"):
        img = img.filter(ImageFilter.GaussianBlur(float(tpl_bg["blur"])))
    darken = float(tpl_bg.get("darken", 0) or 0)
    if darken > 0:
        img = Image.blend(img, Image.new("RGB", img.size, (0, 0, 0)), darken)
    return img


def source_image(background: dict, t: dict, project: dict | None, settings: Settings | None):
    """The fitted background without blur/darken (variants may change those)."""
    bg = dict(t.get("background", {}))
    bg["blur"], bg["darken"] = 0, 0
    return make_background(background, bg, tuple(t["canvas"]), project, settings)


# ------------------------------------------------------------------ saving
def encode(img) -> tuple[bytes, str]:
    """PNG; if > 2 MB, JPEG 92 -> 88 -> 85 -> 80 (then lower) until <= 2 MB."""
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=False, compress_level=6)
    if buf.tell() <= MAX_BYTES:
        return buf.getvalue(), "png"
    for q in JPEG_STEPS:
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=q, subsampling=0 if q >= 88 else 2)
        if buf.tell() <= MAX_BYTES:
            return buf.getvalue(), "jpg"
    return buf.getvalue(), "jpg"


def preview_sheet(images: list, small_w: int = 168, big_w: int = 640, gap: int = 16):
    """Each variant at 640 px side by side, and under each a 168 px (YouTube feed size) copy."""
    from PIL import Image

    bigs = [im.resize((big_w, round(im.height * big_w / im.width)), Image.LANCZOS) for im in images]
    smalls = [im.resize((small_w, round(im.height * small_w / im.width)), Image.LANCZOS) for im in images]
    W = len(bigs) * big_w + (len(bigs) + 1) * gap
    H = gap + max(b.height for b in bigs) + gap + max(s.height for s in smalls) + gap
    sheet = Image.new("RGB", (W, H), (32, 32, 32))
    for i, (bg, sm) in enumerate(zip(bigs, smalls)):
        x = gap + i * (big_w + gap)
        sheet.paste(bg, (x, gap))
        sheet.paste(sm, (x, gap * 2 + max(b.height for b in bigs)))
    return sheet


def jpeg_bytes(img, max_w: int, max_bytes: int) -> bytes:
    from PIL import Image

    if img.width > max_w:
        img = img.resize((max_w, round(img.height * max_w / img.width)), Image.LANCZOS)
    for q in (88, 80, 72, 64, 56, 48, 40):
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=q, optimize=True)
        if buf.tell() <= max_bytes:
            return buf.getvalue()
    img = img.resize((img.width * 3 // 4, img.height * 3 // 4), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=50, optimize=True)
    return buf.getvalue()


def roles(t: dict) -> list[str]:
    return [b["role"] for b in t["blocks"]]


__all__ = ["render", "encode", "preview_sheet", "jpeg_bytes", "extract_frame", "block", "source_image"]
