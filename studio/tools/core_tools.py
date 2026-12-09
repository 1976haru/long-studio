"""S01 core MCP tools (docs/CONTRACTS.md section 10)."""

from __future__ import annotations

import os
from typing import Any

from .. import __version__, fonts, projects
from .. import ffmpeg as ff
from ..errors import StudioError, tool_safe
from ..jobs import queue, worker
from ..jobs.handlers_core import validate_selftest_params
from ..paths import resolve_input
from ..settings import REPO_ROOT, load_settings, read_json

TEMPLATE_KINDS = {"thumbnail": "thumbnail_template.v1", "subtitle": "subtitle_style.v1"}


def _page(offset: Any, limit: Any, max_limit: int = 200) -> tuple[int, int]:
    try:
        o, n = int(offset), int(limit)
    except (TypeError, ValueError):
        raise StudioError("invalid_params", "offset과 limit은 정수여야 합니다.") from None
    if o < 0 or not 1 <= n <= max_limit:
        raise StudioError("invalid_params", f"offset은 0 이상, limit은 1~{max_limit}이어야 합니다.")
    return o, n


# ------------------------------------------------------------------ status
@tool_safe
def studio_status() -> dict:
    s = load_settings()
    warnings: list[str] = []
    pair = ff.discover_ffmpeg(s)
    ffinfo: dict[str, Any] = {"found": bool(pair)}
    if pair:
        ffinfo.update({"ffmpeg": pair[0].as_posix(), "ffprobe": pair[1].as_posix(),
                       "version": ff.ffmpeg_version(pair[0]), "nvenc": ff.detect_nvenc(s)})
    else:
        warnings.append("FFmpeg를 찾지 못했습니다. winget install Gyan.FFmpeg 후 다시 확인하세요.")
    # Active jobs but no worker (client restarted after a crash, idle race...): start one now.
    revive_warnings: list[str] = []
    queue.revive_for_active_jobs(s, revive_warnings)
    warnings.extend(revive_warnings)
    wk = worker.status(s)
    if wk.get("warning"):
        warnings.append(wk["warning"])
    try:
        font_summary: dict[str, Any] = fonts.summarize(fonts.get_index(s))
    except Exception as exc:  # noqa: BLE001 - reported, not fatal
        font_summary = {"error": f"{type(exc).__name__}: {exc}"}
    if font_summary.get("repo_faces") == 0:
        warnings.append("fonts 폴더에 폰트가 없습니다. Pretendard 등 TTF/OTF를 넣으세요.")

    from .. import tools as tools_pkg

    modules: dict[str, Any] = {}
    for name, mod in tools_pkg.MODULES.items():
        fn = getattr(mod, "status", None)
        if fn is None:
            continue
        try:
            modules[name] = fn()
        except Exception as exc:  # noqa: BLE001 - one module must not break status
            modules[name] = {"error": f"{type(exc).__name__}: {exc}"}
    out = {
        "ok": True,
        "version": __version__,
        "server_pid": os.getpid(),
        "repo_root": REPO_ROOT.as_posix(),
        "settings_path": s.path.as_posix(),
        "data_root": s.data_root.as_posix(),
        "exports_root": s.exports_root.as_posix(),
        "input_roots": [p.as_posix() for p in s.input_roots],
        "font_dirs": [p.as_posix() for p in s.font_dirs],
        "encoder": s.get("encoder", "auto"),
        "ffmpeg": ffinfo,
        "worker": wk,
        "detached_mode": wk.get("detached_mode"),
        "queue": queue.counts(s),
        "fonts": font_summary,
        "engines": {
            "long_repo_path": s.get("long_repo_path", ""),
            "shorts_repo_path": s.get("shorts_repo_path", ""),
            "long_configured": bool(s.get("long_repo_path")),
            "shorts_configured": bool(s.get("shorts_repo_path")),
        },
        "implemented": tools_pkg.implemented(),
        "tools": {k: len(v) for k, v in tools_pkg.REGISTERED.items()},
        "modules": modules,
    }
    if warnings:
        out["warnings"] = warnings
    return out


def status() -> dict:
    return {"stage": "S01", "tools": 13}


# ------------------------------------------------------------------ fonts & templates
@tool_safe
def list_fonts(query: str = "", offset: int = 0, limit: int = 50) -> dict:
    o, n = _page(offset, limit)
    res = fonts.list_families(query, o, n)
    return {"ok": True, **res}


def _validate_template(kind: str, data: Any, stem: str) -> str:
    if not isinstance(data, dict):
        return "JSON 객체가 아닙니다"
    if data.get("schema") != TEMPLATE_KINDS[kind]:
        return f"schema가 {TEMPLATE_KINDS[kind]}가 아닙니다"
    if data.get("name") != stem:
        return f"name({data.get('name')!r})이 파일 이름({stem})과 다릅니다"
    if not isinstance(data.get("description"), str):
        return "description이 없습니다"
    if kind == "thumbnail":
        canvas = data.get("canvas")
        if not (isinstance(canvas, list) and len(canvas) == 2 and all(isinstance(v, int) and v > 0 for v in canvas)):
            return "canvas는 [너비, 높이] 정수 2개여야 합니다"
        blocks = data.get("blocks")
        if not isinstance(blocks, list) or not blocks:
            return "blocks가 비어 있습니다"
        for b in blocks:
            if not isinstance(b, dict) or not isinstance(b.get("role"), str):
                return "blocks 항목에 role이 없습니다"
            box = b.get("box")
            if not (isinstance(box, list) and len(box) == 4 and all(isinstance(v, (int, float)) for v in box)):
                return f"blocks.{b.get('role')}.box는 [x, y, w, h]여야 합니다"
    else:
        if not isinstance(data.get("ref_height"), int) or data["ref_height"] <= 0:
            return "ref_height는 양의 정수여야 합니다"
        lines = data.get("lines")
        if not isinstance(lines, dict) or not lines:
            return "lines가 비어 있습니다"
        for lang, st in lines.items():
            if not isinstance(st, dict) or not isinstance(st.get("font"), str) or not isinstance(st.get("size"), (int, float)):
                return f"lines.{lang}에 font/size가 없습니다"
        for sec in ("dialogue", "key", "note"):
            if not isinstance(data.get(sec), dict):
                return f"{sec} 항목이 없습니다"
    return ""


def read_templates(kind: str) -> list[dict[str, Any]]:
    folder = REPO_ROOT / "templates" / kind
    items: list[dict[str, Any]] = []
    for f in sorted(folder.glob("*.json")):
        try:
            data = read_json(f)
        except (OSError, ValueError) as exc:
            items.append({"name": f.stem, "file": f.relative_to(REPO_ROOT).as_posix(), "error": f"JSON 오류: {exc}"})
            continue
        err = _validate_template(kind, data, f.stem)
        item: dict[str, Any] = {"name": data.get("name", f.stem) if isinstance(data, dict) else f.stem,
                                "description": data.get("description", "") if isinstance(data, dict) else "",
                                "file": f.relative_to(REPO_ROOT).as_posix()}
        if kind == "thumbnail" and isinstance(data, dict):
            item["canvas"] = data.get("canvas")
        if err:
            item["error"] = err
        items.append(item)
    return items


@tool_safe
def list_templates(kind: str) -> dict:
    if kind not in TEMPLATE_KINDS:
        raise StudioError("invalid_params", f"kind는 thumbnail 또는 subtitle이어야 합니다: {kind}")
    items = read_templates(kind)
    return {"ok": True, "kind": kind, "templates": items}


# ------------------------------------------------------------------ media & projects
@tool_safe
def probe_media(path: str) -> dict:
    s = load_settings()
    p = resolve_input(path, s)
    if not p.is_file():
        raise StudioError("invalid_params", f"파일 경로가 필요합니다(폴더임): {p.as_posix()}")
    _, ffprobe = ff.require_ffmpeg(s)
    return {"ok": True, "path": p.as_posix(), **ff.probe(p, ffprobe)}


@tool_safe
def create_project(source_path: str, name: str, kind: str = "lesson", spoken_language: str = "ko",
                   subtitle_languages: list[str] = ["ko", "en"]) -> dict:  # noqa: B006 - copied below
    proj = projects.create(source_path, name, kind, spoken_language, list(subtitle_languages))
    return {"ok": True, "project": proj}


@tool_safe
def get_project(project_id: str) -> dict:
    return {"ok": True, "project": projects.get(project_id)}


@tool_safe
def list_projects(offset: int = 0, limit: int = 20) -> dict:
    o, n = _page(offset, limit, 100)
    return {"ok": True, **projects.list_projects(o, n)}


@tool_safe
def update_project(project_id: str, name: str | None = None, kind: str | None = None,
                   spoken_language: str | None = None, subtitle_languages: list[str] | None = None,
                   glossary: list[Any] | None = None) -> dict:
    proj = projects.update(project_id, name=name, kind=kind, spoken_language=spoken_language,
                           subtitle_languages=subtitle_languages, glossary=glossary)
    return {"ok": True, "project": proj}


# ------------------------------------------------------------------ jobs
def _with_warnings(resp: dict, warnings: list[str]) -> dict:
    if warnings:
        resp["warnings"] = warnings
    return resp


@tool_safe
def job_status(job_id: str) -> dict:
    warnings: list[str] = []
    job = queue.get(job_id, warnings=warnings)
    return _with_warnings({"ok": True, "job": job}, warnings)


@tool_safe
def list_jobs(status: str = "", limit: int = 20) -> dict:
    _, n = _page(0, limit, 100)
    warnings: list[str] = []
    res = queue.list_jobs(status, n, warnings=warnings)
    return _with_warnings({"ok": True, **res}, warnings)


@tool_safe
def cancel_job(job_id: str) -> dict:
    job = queue.cancel(job_id)
    st = job.get("status")
    if st in ("cancelled",):
        msg = "작업을 취소했습니다."
    elif st in ("done", "failed", "interrupted"):
        msg = f"이미 끝난 작업입니다({st})."
    else:
        msg = "취소를 요청했습니다. wait_job으로 cancelled가 되는지 확인하세요."
    return {"ok": True, "job_id": job_id, "status": st, "message": msg}


@tool_safe
def wait_job(job_id: str, timeout_sec: float = 45) -> dict:
    warnings: list[str] = []
    job = queue.wait(job_id, timeout_sec, warnings=warnings)
    return _with_warnings({"ok": True, "finished": job.get("status") in ("done", "failed", "cancelled", "interrupted"),
                           "job": job}, warnings)


@tool_safe
def run_selftest() -> dict:
    params = validate_selftest_params({"duration": 2, "encoder": "auto"})
    job = queue.enqueue("selftest", params)
    return {"ok": True, "job_id": job["id"], "status": job["status"],
            "message": "2초 테스트 영상 렌더를 시작했습니다. wait_job으로 결과를 확인하세요."}


TOOLS = [
    (studio_status, "Show Long Studio status: version, folders, allowed input roots, FFmpeg/NVENC, "
                    "worker (detached_mode), queue counts, fonts, engines and implemented modules. "
                    "Call this first. Example: studio_status()"),
    (list_fonts, "List font families usable by templates (family, aliases such as Korean names, weights, "
                 "source repo/system, coverage ko/ja/latin). Paged. Example: list_fonts(query=\"Pretendard\")"),
    (list_templates, "List thumbnail or subtitle style templates (name, description, schema errors). "
                     "Example: list_templates(kind=\"subtitle\")"),
    (probe_media, "Read duration, resolution, fps and codecs of a media file inside an allowed folder. "
                  "Example: probe_media(path=\"D:/lessons/03.mp4\")"),
    (create_project, "Create a project for one source video (probes it). kind: lesson|short|playlist|other; "
                     "spoken_language: ko|en|ja|auto; subtitle_languages top-to-bottom, may include \"roman\". "
                     "Example: create_project(source_path=\"D:/lessons/03.mp4\", name=\"Korean lesson 3\")"),
    (get_project, "Get a project with file flags (transcript/subtitle/edl) and subtitle segment count. "
                  "Example: get_project(project_id=\"20261209_Korean_lesson_3\")"),
    (list_projects, "List projects, newest first, paged. Example: list_projects(offset=0, limit=20)"),
    (update_project, "Update project fields: name, kind, spoken_language, subtitle_languages, glossary. "
                     "Example: update_project(project_id=\"...\", subtitle_languages=[\"ko\",\"roman\",\"en\"])"),
    (job_status, "Get one job (status queued|running|done|failed|cancelled|interrupted, progress, result, error). "
                 "Example: job_status(job_id=\"20261209-213000-render-a1b2\")"),
    (list_jobs, "List recent jobs, newest first, optionally filtered by status. Example: list_jobs(status=\"running\")"),
    (cancel_job, "Request cancellation of a queued or running job. Example: cancel_job(job_id=\"...\")"),
    (wait_job, "Wait until a job finishes or timeout_sec (max 50) passes, then return its state. "
               "Call repeatedly for long jobs. Example: wait_job(job_id=\"...\", timeout_sec=45)"),
    (run_selftest, "Start a job that renders and verifies a 2-second H.264/AAC test video (checks FFmpeg, "
                   "encoder and worker). Returns job_id; then call wait_job. Example: run_selftest()"),
]


def register(mcp) -> None:
    for fn, desc in TOOLS:
        mcp.tool(description=desc)(fn)


__all__ = [fn.__name__ for fn, _ in TOOLS] + ["register", "status", "read_templates"]
