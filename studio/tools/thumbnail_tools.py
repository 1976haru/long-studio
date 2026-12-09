"""S02 thumbnail tools: make_thumbnail, suggest_frames (immediate)."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from .. import ffmpeg as ff
from .. import projects
from ..errors import StudioError, tool_safe
from ..paths import resolve_input, resolve_output_dir, safe_name, unique_path
from ..settings import load_settings

PREVIEW_MAX_W = 1280
PREVIEW_MAX_BYTES = 300 * 1024
_last: dict[str, Any] = {"files": [], "preview": None}


def _write_unique(directory: Path, name: str, data: bytes) -> Path:
    """Never overwrite: `name`, `stem_1`, ... ; written via .part + os.replace."""
    for _ in range(20):
        target = unique_path(directory, name)
        part = target.with_name(target.name + ".part")
        with open(part, "wb") as fh:
            fh.write(data)
        if not target.exists():
            os.replace(part, target)
            return target
        part.unlink(missing_ok=True)
    raise StudioError("internal_error", f"출력 파일 이름을 정하지 못했습니다: {name}")


def _image(data: bytes):
    from mcp.server.mcpserver import Image  # lazy: tests and the worker do not need the SDK

    return Image(data=data, format="jpeg")


@tool_safe
def make_thumbnail(template: str, title: str, subtitle: str = "", badge: str = "",
                   background: dict = {}, variants: int = 1, project_id: str = "",  # noqa: B006
                   out_name: str = "", overrides: dict = {}, return_preview: bool = True) -> Any:  # noqa: B006
    from ..thumbnail import render, templates

    t0 = time.monotonic()
    s = load_settings()
    if not isinstance(title, str) or not title.strip():
        raise StudioError("invalid_params", "title이 비어 있습니다.")
    if not isinstance(background, dict) or not isinstance(overrides, dict):
        raise StudioError("invalid_params", "background와 overrides는 객체여야 합니다.")
    try:
        variants = int(variants)
    except (TypeError, ValueError):
        raise StudioError("invalid_params", "variants는 정수여야 합니다.") from None
    project = projects.load_raw(project_id, s) if project_id else None
    tpl = templates.load_template(template)
    plans, warnings = templates.expand(tpl, overrides, variants)
    texts = {"title": title, "subtitle": subtitle or "", "badge": badge or ""}
    base_bg = render.source_image(background, plans[0][1], project, s)
    out_dir = resolve_output_dir(project_id or None, s)
    stem = safe_name(out_name or title.replace("*", ""), 60)
    images, files, layouts = [], [], {}
    for letter, t in plans:
        img, info, warns = render.render(t, texts, background, project, s, bg_image=base_bg)
        warnings += [f"{letter}: {w}" for w in warns]
        data, ext = render.encode(img)
        path = _write_unique(out_dir, f"{stem}_{letter}.{ext}", data)
        if project_id:
            projects.add_output(project_id, "thumbnail", path, settings=s)
        images.append(img)
        files.append({"variant": letter, "path": path.as_posix(), "format": ext, "bytes": len(data)})
        layouts[letter] = info
    sheet = render.preview_sheet(images)
    prev_bytes = render.jpeg_bytes(sheet, PREVIEW_MAX_W, PREVIEW_MAX_BYTES)
    prev_path = _write_unique(out_dir, f"{stem}_preview.jpg", prev_bytes)
    _last.update({"files": [f["path"] for f in files], "preview": prev_path.as_posix()})
    resp: dict[str, Any] = {"ok": True, "template": template, "files": files, "preview": prev_path.as_posix(),
                            "layout": layouts, "elapsed_sec": round(time.monotonic() - t0, 2)}
    if warnings:
        resp["warnings"] = list(dict.fromkeys(warnings))[:30]
    if not return_preview:
        return resp
    return [resp, _image(prev_bytes)]


@tool_safe
def suggest_frames(project_id: str = "", video_path: str = "", count: int = 12, skip_start: float = 3.0) -> Any:
    from ..thumbnail import frames, render

    s = load_settings()
    if project_id:
        proj = projects.load_raw(project_id, s)
        src = Path(proj["source"]["path"])
        duration = float((proj["source"].get("probe") or {}).get("duration") or 0)
        if not src.is_file():
            raise StudioError("input_not_found", f"원본 영상이 없습니다: {src.as_posix()}")
    elif video_path:
        src = resolve_input(video_path, s)
        if not src.is_file():
            raise StudioError("invalid_params", f"영상 파일 경로가 필요합니다: {src.as_posix()}")
        _, ffprobe = ff.require_ffmpeg(s)
        duration = float(ff.probe(src, ffprobe).get("duration") or 0)
    else:
        raise StudioError("invalid_params", "project_id 또는 video_path가 필요합니다.")
    try:
        count, skip_start = int(count), float(skip_start)
    except (TypeError, ValueError):
        raise StudioError("invalid_params", "count는 정수, skip_start는 초 단위 숫자여야 합니다.") from None
    if duration <= 0:
        raise StudioError("invalid_params", "영상 길이를 알 수 없습니다.")
    res = frames.suggest(src, duration, count, skip_start, s)
    items = res["items"]
    if not items:
        raise StudioError("ffmpeg_failed", "프레임을 하나도 추출하지 못했습니다.")
    sheet = frames.contact_sheet(items)
    data = render.jpeg_bytes(sheet, PREVIEW_MAX_W, PREVIEW_MAX_BYTES)
    out_dir = resolve_output_dir(project_id or None, s)
    sheet_path = _write_unique(out_dir, f"{safe_name(src.stem, 50)}_frames.jpg", data)
    best = sorted((it for it in items if it.get("rank")), key=lambda it: it["rank"])
    resp: dict[str, Any] = {
        "ok": True, "source": src.as_posix(), "duration": duration,
        "candidates": [{"time": it["time"], "mmss": frames.mmss(it["time"]), "rank": it.get("rank"),
                        "score": it["score"], "sharpness": it["sharpness"], "luminance": it["luminance"],
                        "excluded": it["excluded"]} for it in items],
        "best_times": [it["time"] for it in best[:3]], "contact_sheet": sheet_path.as_posix(),
        "elapsed_sec": res["elapsed_sec"],
        "hint": "고른 시점을 make_thumbnail의 background={\"type\":\"video_frame\",\"time\":초}로 넘기세요.",
    }
    if res["warnings"]:
        resp["warnings"] = res["warnings"]
    return [resp, _image(data)]


def status() -> dict:
    from ..thumbnail import templates

    return {"stage": "S02", "tools": len(TOOLS), "templates": len(list(templates.template_dir().glob("*.json"))),
            "last_files": _last["files"], "last_preview": _last["preview"]}


TOOLS = [
    (make_thumbnail, "Make a YouTube thumbnail (1280x720, <= 2 MB) from a template: 1-3 variants (A + the "
                     "template's variants), text auto-shrunk and balanced so it never overflows, exact template "
                     "fonts. Title markup: *accent* uses the accent colour, \\n forces a line break. background: "
                     "{\"type\":\"image\",\"path\"} | {\"type\":\"video_frame\",\"path\" or \"project_id\",\"time\"} | "
                     "{\"type\":\"color\",\"color\":\"#223344\" or \"linear:#111111,#333333\"}. Returns file paths "
                     "and a side-by-side preview image. No AI image generation. Example: make_thumbnail("
                     "template=\"lesson_basic\", title=\"*존댓말* 5분 정리\", badge=\"EP.3\", variants=3, "
                     "background={\"type\":\"video_frame\",\"project_id\":\"...\",\"time\":42.5})"),
    (suggest_frames, "Suggest video frames for a thumbnail background: `count` evenly spaced times after "
                     "skip_start, scored by sharpness and exposure (near black/white excluded), plus a 4-column "
                     "contact sheet image labelled mm:ss and rank. Pass a chosen time to make_thumbnail as "
                     "background.time. Example: suggest_frames(project_id=\"...\", count=12)"),
]


def register(mcp) -> None:
    for fn, desc in TOOLS:
        mcp.tool(description=desc)(fn)
