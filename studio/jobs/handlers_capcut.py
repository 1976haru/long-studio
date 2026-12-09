"""CapCut draft worker."""

from pathlib import Path

from .. import paths
from ..capcut import detect, draft
from ..subtitles.model import load_doc
from .registry import job_handler


@job_handler("capcut_draft")
def capcut_draft(ctx):
    report = detect.check(ctx.settings)
    draft.require_ready(report)
    project = ctx.project
    source = paths.resolve_input(project["source"]["path"], ctx.settings)
    doc = load_doc(project["id"])
    ctx.check_cancel()
    target = draft.write_new(Path(report["drafts_root"]), draft.draft_name(ctx.params.get("name") or project["name"]),
                             source, doc["segments"], project["subtitle_languages"], project["source"]["probe"])
    ctx.add_output("draft", target)
    return {"draft_path": str(target), "app_version": report["app_version"]}
