"""CapCut read-only diagnostics, export kit, and draft queue entry points."""

from .. import projects
from ..capcut import detect, draft, kit
from ..errors import tool_safe
from ..jobs import queue


@tool_safe
def check_capcut() -> dict:
    return {"ok": True, **detect.check()}


@tool_safe
def export_capcut_kit(project_id: str) -> dict:
    return kit.export(project_id)


@tool_safe
def make_capcut_draft(project_id: str, name: str = "") -> dict:
    projects.load_raw(project_id)
    draft.require_ready(detect.check())
    job = queue.enqueue("capcut_draft", {"name": name}, project_id=project_id)
    return {"ok": True, "job_id": job["id"], "status": job["status"], "message": "CapCut 초안 작업을 등록했습니다."}


def status():
    report = detect.check(inspect=False)
    return {key: report[key] for key in ("kit", "draft_write", "edition", "app_version", "running")}


def register(mcp):
    for fn, description in (
        (check_capcut, "Inspect CapCut installation, process, and recent draft formats without modifying them."),
        (export_capcut_kit, "Export source-time SRT files, a thumbnail if available, and font and import instructions."),
        (make_capcut_draft, "Queue a new native draft when writing is enabled for the verified CapCut version."),
    ):
        mcp.tool(description=description)(fn)
