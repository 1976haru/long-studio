"""Projects (`project.v1`, docs/CONTRACTS.md section 3).

`project.json` writes are serialized with `project.lock` (exclusive create, retried for 2s)
so the MCP server and the worker never lose each other's updates.
"""

from __future__ import annotations

import os
import re
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from . import ffmpeg
from .errors import StudioError
from .paths import is_under, resolve_input, safe_name
from .settings import Settings, load_settings, read_json, write_json_atomic

SCHEMA = "project.v1"
KINDS = ("lesson", "short", "playlist", "other")
SPOKEN = ("ko", "en", "ja", "auto")
OUTPUT_TYPES = ("render", "preview", "thumbnail", "ass", "srt", "kit", "edit", "draft")
UPDATABLE = ("name", "kind", "spoken_language", "subtitle_languages", "glossary")
_LANG_RE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$")
LOCK_TIMEOUT = 2.0
STALE_LOCK_SEC = 30.0


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def project_dir(project_id: str, settings: Settings | None = None) -> Path:
    s = settings or load_settings()
    pid = str(project_id or "").strip()
    if not pid or pid.startswith(".") or len(pid) > 120 or re.search(r'[<>:"/\\|?*\x00-\x1f\s]', pid):
        raise StudioError("project_not_found", f"프로젝트를 찾지 못했습니다: {project_id}",
                          "list_projects로 프로젝트 ID를 확인하세요.")
    d = (s.projects_dir / pid).resolve()
    if not is_under(d, s.projects_dir.resolve()) or d == s.projects_dir.resolve():
        raise StudioError("project_not_found", f"프로젝트를 찾지 못했습니다: {project_id}")
    return d


def _project_file(project_id: str, settings: Settings | None = None) -> Path:
    f = project_dir(project_id, settings) / "project.json"
    if not f.exists():
        raise StudioError("project_not_found", f"프로젝트를 찾지 못했습니다: {project_id}",
                          "list_projects로 프로젝트 ID를 확인하세요.")
    return f


@contextmanager
def project_lock(project_id: str, settings: Settings | None = None) -> Iterator[None]:
    lock = project_dir(project_id, settings) / "project.lock"
    deadline = time.monotonic() + LOCK_TIMEOUT
    fd = None
    while fd is None:
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"{os.getpid()}".encode())
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > STALE_LOCK_SEC:  # holder crashed
                    lock.unlink()
                    continue
            except OSError:
                pass
            if time.monotonic() > deadline:
                raise StudioError("internal_error", "프로젝트 파일이 다른 작업에서 사용 중입니다.",
                                  "잠시 후 다시 시도하세요. 계속되면 project.lock 파일을 지우세요.")
            time.sleep(0.05)
        except PermissionError:  # Windows: lock being deleted right now
            if time.monotonic() > deadline:
                raise StudioError("internal_error", "프로젝트 잠금을 얻지 못했습니다.")
            time.sleep(0.05)
    try:
        yield
    finally:
        os.close(fd)
        for _ in range(20):
            try:
                lock.unlink()
                break
            except FileNotFoundError:
                break
            except PermissionError:
                time.sleep(0.02)


def load_raw(project_id: str, settings: Settings | None = None) -> dict[str, Any]:
    return read_json(_project_file(project_id, settings))


# ------------------------------------------------------------------ validation
def _check_kind(kind: str) -> str:
    if kind not in KINDS:
        raise StudioError("invalid_params", f"kind는 {', '.join(KINDS)} 중 하나여야 합니다: {kind}")
    return kind


def _check_spoken(lang: str) -> str:
    if lang not in SPOKEN:
        raise StudioError("invalid_params", f"spoken_language는 {', '.join(SPOKEN)} 중 하나여야 합니다: {lang}")
    return lang


def _check_sub_langs(langs: Any) -> list[str]:
    if not isinstance(langs, list) or not langs:
        raise StudioError("invalid_params", 'subtitle_languages는 ["ko","en"] 같은 목록이어야 합니다.')
    out: list[str] = []
    for item in langs:
        if not isinstance(item, str) or not (item == "roman" or _LANG_RE.match(item)):
            raise StudioError("invalid_params", f"자막 언어 코드가 올바르지 않습니다: {item!r}",
                              '언어코드(ko, en, ja …) 또는 "roman"을 쓰세요.')
        if item in out:
            raise StudioError("invalid_params", f"자막 언어가 중복되었습니다: {item}")
        out.append(item)
    return out


def _check_glossary(glossary: Any) -> list:
    if not isinstance(glossary, list):
        raise StudioError("invalid_params", "glossary는 목록이어야 합니다.")
    for g in glossary:
        if not isinstance(g, (str, dict)):
            raise StudioError("invalid_params", "glossary 항목은 문자열이나 객체여야 합니다.")
    return glossary


def _check_name(name: Any) -> str:
    if not isinstance(name, str) or not name.strip():
        raise StudioError("invalid_params", "프로젝트 이름이 비어 있습니다.")
    return name.strip()


# ------------------------------------------------------------------ operations
def create(source_path: str, name: str, kind: str = "lesson", spoken_language: str = "ko",
           subtitle_languages: list[str] | None = None, settings: Settings | None = None) -> dict[str, Any]:
    s = settings or load_settings()
    name = _check_name(name)
    _check_kind(kind)
    _check_spoken(spoken_language)
    langs = _check_sub_langs(subtitle_languages if subtitle_languages is not None else ["ko", "en"])
    src = resolve_input(source_path, s)
    if not src.is_file():
        raise StudioError("invalid_params", f"폴더가 아니라 영상 파일 경로가 필요합니다: {src.as_posix()}")
    _, ffprobe_path = ffmpeg.require_ffmpeg(s)
    info = ffmpeg.probe(src, ffprobe_path)

    base = f"{datetime.now():%Y%m%d}_{safe_name(name, 60)}"
    s.projects_dir.mkdir(parents=True, exist_ok=True)
    pid, n = base, 1
    while True:
        try:
            (s.projects_dir / pid).mkdir()
            break
        except FileExistsError:
            n += 1
            pid = f"{base}_{n}"
    d = s.projects_dir / pid
    (d / "work").mkdir()
    (d / "out").mkdir()
    project = {
        "schema": SCHEMA,
        "id": pid,
        "name": name,
        "kind": kind,
        "created_at": now_iso(),
        "source": {"path": src.as_posix(), "probe": info},
        "spoken_language": spoken_language,
        "subtitle_languages": langs,
        "glossary": [],
        "outputs": [],
    }
    write_json_atomic(d / "project.json", project)
    return project


def _segment_count(path: Path) -> int | None:
    if not path.exists():
        return None
    try:
        data = read_json(path)
        segs = data.get("segments") if isinstance(data, dict) else None
        return len(segs) if isinstance(segs, list) else 0
    except (OSError, ValueError):
        return None


def get(project_id: str, settings: Settings | None = None) -> dict[str, Any]:
    s = settings or load_settings()
    proj = load_raw(project_id, s)
    d = project_dir(project_id, s)
    proj["files"] = {
        "transcript": (d / "transcript.json").exists(),
        "subtitle": (d / "subtitle.json").exists(),
        "edl": (d / "edl.json").exists(),
    }
    proj["subtitle_segments"] = _segment_count(d / "subtitle.json") or 0
    proj["dir"] = d.as_posix()
    return proj


def list_projects(offset: int = 0, limit: int = 20, settings: Settings | None = None) -> dict[str, Any]:
    s = settings or load_settings()
    items = []
    if s.projects_dir.exists():
        for d in s.projects_dir.iterdir():
            f = d / "project.json"
            if not f.is_file():
                continue
            try:
                p = read_json(f)
            except (OSError, ValueError):
                continue
            items.append({
                "id": p.get("id", d.name),
                "name": p.get("name", ""),
                "kind": p.get("kind", ""),
                "created_at": p.get("created_at", ""),
                "source_path": (p.get("source") or {}).get("path", ""),
                "duration": ((p.get("source") or {}).get("probe") or {}).get("duration"),
                "outputs": len(p.get("outputs") or []),
            })
    items.sort(key=lambda x: (x["created_at"], x["id"]), reverse=True)
    return {"total": len(items), "offset": offset, "limit": limit, "projects": items[offset:offset + limit]}


def update(project_id: str, settings: Settings | None = None, **fields: Any) -> dict[str, Any]:
    s = settings or load_settings()
    changes = {k: v for k, v in fields.items() if v is not None}
    unknown = [k for k in changes if k not in UPDATABLE]
    if unknown:
        raise StudioError("invalid_params", f"바꿀 수 없는 필드입니다: {', '.join(unknown)}",
                          f"바꿀 수 있는 필드: {', '.join(UPDATABLE)}")
    if not changes:
        raise StudioError("invalid_params", "바꿀 내용이 없습니다.")
    if "name" in changes:
        changes["name"] = _check_name(changes["name"])
    if "kind" in changes:
        _check_kind(changes["kind"])
    if "spoken_language" in changes:
        _check_spoken(changes["spoken_language"])
    if "subtitle_languages" in changes:
        changes["subtitle_languages"] = _check_sub_langs(changes["subtitle_languages"])
    if "glossary" in changes:
        _check_glossary(changes["glossary"])
    f = _project_file(project_id, s)
    with project_lock(project_id, s):
        proj = read_json(f)
        proj.update(changes)
        write_json_atomic(f, proj)
    return proj


def add_output(project_id: str, type: str, path: str | os.PathLike[str], job_id: str | None = None,
               settings: Settings | None = None) -> dict[str, Any]:
    s = settings or load_settings()
    if type not in OUTPUT_TYPES:
        raise StudioError("invalid_params", f"출력 종류가 올바르지 않습니다: {type}")
    f = _project_file(project_id, s)
    entry: dict[str, Any] = {"type": type, "path": Path(path).as_posix(), "created_at": now_iso()}
    if job_id:
        entry["job_id"] = job_id
    with project_lock(project_id, s):
        proj = read_json(f)
        proj.setdefault("outputs", []).append(entry)
        write_json_atomic(f, proj)
    return entry
