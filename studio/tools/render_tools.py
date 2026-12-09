"""S03 render tools: preview frames (immediate), render_video / render_preview_clip (jobs)."""

from __future__ import annotations

from typing import Any

from .. import projects
from ..errors import StudioError, tool_safe
from ..jobs import queue
from ..render import encode
from ..subtitles import ass

PREVIEW_MAX_SEC = 30.0


def _style_snapshot(style: Any) -> dict:
    """The job gets the style as it is now (later template edits do not change a queued job)."""
    return ass.load_style(style)


@tool_safe
def preview_frames(project_id: str, style: str, times: list[float] = [], count: int = 4,  # noqa: B006
                    return_images: bool = True) -> Any:
    from ..render import preview

    try:
        count = int(count)
    except (TypeError, ValueError):
        raise StudioError("invalid_params", "count는 정수여야 합니다.") from None
    if not 1 <= count <= preview.MAX_FRAMES:
        raise StudioError("invalid_params", f"count는 1~{preview.MAX_FRAMES}이어야 합니다.")
    if times is not None and not isinstance(times, list):
        raise StudioError("invalid_params", "times는 초 단위 숫자 목록이어야 합니다.")
    res = preview.preview_frames(project_id, style, list(times or []), count)
    info: dict[str, Any] = {"ok": True, "project_id": project_id, "style": style, "frames": res["frames"],
                            "font_check": res["font_check"], "elapsed_sec": res["elapsed_sec"],
                            "alignment": res["alignment"]}
    if res["warnings"]:
        info["warnings"] = res["warnings"][:30]
    if not return_images:
        return info
    from mcp.server.mcpserver import Image  # lazy: keeps the worker / tests independent of the SDK

    info["images"] = f"{len(res['jpegs'])} JPEG(s) attached, width 960px"
    return [info, *[Image(data=j, format="jpeg") for j in res["jpegs"]]]


def _enqueue(kind: str, project_id: str, params: dict, message: str) -> dict:
    projects.load_raw(project_id)
    job = queue.enqueue(kind, params, project_id=project_id)
    return {"ok": True, "job_id": job["id"], "status": job["status"], "message": message}


@tool_safe
def render_video(project_id: str, style: str, quality: str = "standard", encoder: str = "auto",
                 out_name: str = "") -> dict:
    if quality not in encode.QUALITIES:
        raise StudioError("invalid_params", f"quality는 {' 또는 '.join(encode.QUALITIES)}이어야 합니다.")
    if encoder not in encode.ENCODERS:
        raise StudioError("invalid_params", f"encoder는 {', '.join(encode.ENCODERS)} 중 하나여야 합니다.")
    return _enqueue("render", project_id, {"style": _style_snapshot(style), "quality": quality, "encoder": encoder,
                                           "out_name": str(out_name or "")},
                    "자막을 입힌 렌더를 시작했습니다. wait_job으로 진행 상황을 확인하세요.")


@tool_safe
def render_preview_clip(project_id: str, style: str, start: float, duration: float = 15) -> dict:
    try:
        start, duration = float(start), float(duration)
    except (TypeError, ValueError):
        raise StudioError("invalid_params", "start와 duration은 초 단위 숫자여야 합니다.") from None
    if start < 0 or not 0 < duration <= PREVIEW_MAX_SEC:
        raise StudioError("invalid_params", f"start는 0 이상, duration은 0~{PREVIEW_MAX_SEC:g}초여야 합니다.")
    dur_total = float(((projects.load_raw(project_id).get("source") or {}).get("probe") or {}).get("duration") or 0)
    if dur_total and start >= dur_total:
        raise StudioError("invalid_params", f"start({start})가 영상 길이({dur_total})를 넘습니다.")
    return _enqueue("render_preview", project_id, {"style": _style_snapshot(style), "start": start, "duration": duration,
                                                   "encoder": "auto", "quality": "standard"},
                    "미리보기 클립 렌더를 시작했습니다. wait_job으로 결과를 확인하세요.")


def status() -> dict:
    return {"stage": "S03", "tools": len(TOOLS)}


TOOLS = [
    (preview_frames, None,
     "Render still frames with the subtitles burned in (exact style fonts, verified from the libass log). "
     "times: seconds in the source; empty = `count` (max 8) evenly spread segments with the longest text. "
     "PNGs (original size) go to the project's out/preview; up to 4 JPEGs (960px) are returned as images. "
     "Example: preview_frames(project_id=\"...\", style=\"lesson_ko_en\", count=4)"),
    (render_video, None,
     "Start a job that burns the subtitles into the whole source video (MP4 H.264) and writes the matching "
     "ASS and SRT files. quality: standard|high; encoder: auto|x264|nvenc. Returns job_id; call wait_job. "
     "Example: render_video(project_id=\"...\", style=\"lesson_ko_en\")"),
    (render_preview_clip, None,
     "Start a job that renders a short clip (max 30 s) from `start` with burned subtitles to check timing "
     "and look. Returns job_id. Example: render_preview_clip(project_id=\"...\", style=\"lesson_ko_en\", "
     "start=44, duration=15)"),
]


def register(mcp) -> None:
    for fn, name, desc in TOOLS:
        mcp.tool(name=name, description=desc)(fn)
