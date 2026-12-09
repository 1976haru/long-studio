"""MCP entry points for edit plans and edits."""

from .. import projects
from ..edit import edl
from ..errors import StudioError, tool_safe
from ..jobs import queue
from ..jobs.handlers_edit import load_plan
from ..render import encode
from ..settings import write_json_atomic
from ..subtitles import ass, model


@tool_safe
def get_edit_plan(project_id: str) -> dict:
    projects.load_raw(project_id)
    return {"ok": True, "plan": load_plan(project_id)}


@tool_safe
def set_edit_plan(project_id: str, plan: dict) -> dict:
    duration = model.source_duration(projects.load_raw(project_id))
    if not duration:
        raise StudioError("invalid_params", "원본 길이를 확인할 수 없습니다.")
    plan = edl.normalize(plan, duration)
    assets = edl.media_info(plan)
    kept = sum(r["end"] - r["start"] for r in edl.effective_keep(plan, duration))
    expected = kept + sum(assets[k]["duration"] for k in ("intro", "outro") if k in assets)
    with projects.project_lock(project_id):
        write_json_atomic(projects.project_dir(project_id) / "edl.json", plan)
    return {"ok": True, "plan": plan, "expected_duration": round(expected, 3),
            "removed_duration": round(duration - kept, 3)}


def _enqueue(kind, project_id, params):
    job = queue.enqueue(kind, params, project_id=project_id)
    return {"ok": True, "job_id": job["id"], "status": job["status"], "message": "편집 작업을 등록했습니다."}


@tool_safe
def suggest_cuts(project_id: str, min_silence: float = .8, fillers: list[str] = []) -> dict:
    projects.load_raw(project_id)
    edl.number(min_silence, .1, 600, "min_silence")
    return _enqueue("suggest_cuts", project_id, {"min_silence": min_silence,
                                               "fillers": fillers or ["음", "어", "아", "그", "저기"]})


@tool_safe
def render_edit(project_id: str, style: str = "", burn_subtitles: bool = True,
                quality: str = "standard", encoder: str = "auto", preview_seconds: float = 0,
                out_name: str = "") -> dict:
    project = projects.load_raw(project_id)
    duration = model.source_duration(project)
    if not duration or not project["source"]["probe"].get("vcodec"):
        raise StudioError("invalid_params", "편집할 원본 영상이 필요합니다.")
    if quality not in encode.QUALITIES or encoder not in encode.ENCODERS:
        raise StudioError("invalid_params", "quality 또는 encoder를 확인하세요.")
    edl.number(preview_seconds, 0, 86400, "preview_seconds")
    selected = style or ("short_vertical_ko_en" if project["kind"] == "short" else
                         "lesson_ko_roman_en" if "roman" in project["subtitle_languages"] else "lesson_ko_en")
    return _enqueue("render_edit", project_id, {"plan": load_plan(project_id),
                    "style": ass.load_style(selected) if burn_subtitles else None,
                    "burn_subtitles": burn_subtitles, "quality": quality, "encoder": encoder,
                    "preview_seconds": preview_seconds, "out_name": out_name})


def register(mcp):
    for fn, description in (
        (get_edit_plan, "Read the current source-time edit plan."),
        (set_edit_plan, "Validate and store an edl.v1 edit plan with the projected output duration."),
        (suggest_cuts, "Queue detection of silent stretches and isolated filler words without applying edits."),
        (render_edit, "Queue an edit with optional burned subtitles and output-time language SRT files."),
    ):
        mcp.tool(description=description)(fn)
