"""Job records (`job.v1`, docs/CONTRACTS.md section 4) with atomic save/load."""

from __future__ import annotations

import re
import secrets
from datetime import datetime
from pathlib import Path
from typing import Any

from ..errors import StudioError
from ..settings import Settings, load_settings, read_json, write_json_atomic

SCHEMA = "job.v1"
STATUSES = ("queued", "running", "done", "failed", "cancelled", "interrupted")
TERMINAL = ("done", "failed", "cancelled", "interrupted")
_ID_RE = re.compile(r"^\d{8}-\d{6}-[a-z0-9_]+-[0-9a-f]{4}$")
_KIND_RE = re.compile(r"^[a-z0-9_]+$")


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def new_job_id(kind: str) -> str:
    if not _KIND_RE.match(kind or ""):
        raise StudioError("invalid_params", f"작업 종류 이름이 올바르지 않습니다: {kind}")
    return f"{datetime.now():%Y%m%d-%H%M%S}-{kind}-{secrets.token_hex(2)}"


def valid_job_id(job_id: str) -> bool:
    return bool(_ID_RE.match(str(job_id or "")))


def jobs_dir(settings: Settings | None = None) -> Path:
    return (settings or load_settings()).jobs_dir


def job_path(job_id: str, settings: Settings | None = None) -> Path:
    if not valid_job_id(job_id):
        raise StudioError("job_not_found", f"작업을 찾지 못했습니다: {job_id}", "list_jobs로 작업 ID를 확인하세요.")
    return jobs_dir(settings) / f"{job_id}.json"


def cancel_path(job_id: str, settings: Settings | None = None) -> Path:
    return job_path(job_id, settings).with_suffix(".cancel")


def log_path(job_id: str, settings: Settings | None = None) -> Path:
    return job_path(job_id, settings).with_suffix(".log")


def workdir_path(job_id: str, settings: Settings | None = None) -> Path:
    return jobs_dir(settings) / "work" / job_id


def new_job(kind: str, params: dict[str, Any], project_id: str | None = None) -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "id": new_job_id(kind),
        "kind": kind,
        "project_id": project_id or None,
        "params": params or {},
        "status": "queued",
        "progress": 0.0,
        "message": "",
        "created_at": now_iso(),
        "started_at": None,
        "finished_at": None,
        "result": None,
        "error": None,
    }


def save_job(job: dict[str, Any], settings: Settings | None = None) -> None:
    write_json_atomic(job_path(job["id"], settings), job)


def load_job(job_id: str, settings: Settings | None = None) -> dict[str, Any]:
    p = job_path(job_id, settings)
    if not p.exists():
        raise StudioError("job_not_found", f"작업을 찾지 못했습니다: {job_id}", "list_jobs로 작업 ID를 확인하세요.")
    return read_json(p)


def iter_job_files(settings: Settings | None = None) -> list[Path]:
    d = jobs_dir(settings)
    if not d.exists():
        return []
    return sorted((p for p in d.glob("*.json") if valid_job_id(p.stem)), key=lambda p: p.name)
