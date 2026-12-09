"""Job queue API used by MCP tools: enqueue / get / list / cancel / wait + ensure_worker."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from ..errors import StudioError
from ..logging_setup import get_logger
from ..settings import REPO_ROOT, Settings, load_settings, read_json
from . import model, worker

log = get_logger("queue")

WAIT_MAX_SEC = 50.0
WORKER_START_TIMEOUT = 5.0
REVIVE_COOLDOWN_SEC = 5.0
WAIT_REVIVE_INTERVAL_SEC = 10.0
ACTIVE = ("queued", "running")

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
CREATE_NO_WINDOW = 0x08000000


def _windowless(exe: Path) -> Path:
    pyw = exe.with_name("pythonw.exe")
    return pyw if pyw.exists() else exe


def _worker_python() -> tuple[Path, dict[str, str]]:
    """Interpreter for the worker + extra environment.

    On Windows a venv's `Scripts\\python(w).exe` is only a launcher: it starts the real
    interpreter as a child inside the launcher's own kill-on-close Job Object. Then
    CREATE_BREAKAWAY_FROM_JOB would detach just the launcher, not the worker. So we start the
    base interpreter directly and tell it which venv to use via `__PYVENV_LAUNCHER__`
    (the same variable the venv launcher sets).
    """
    exe = Path(sys.executable)
    if os.name != "nt":
        return exe, {}
    base = Path(getattr(sys, "_base_executable", "") or exe)
    if sys.prefix != sys.base_prefix and base.exists() and os.path.normcase(str(base)) != os.path.normcase(str(exe)):
        return _windowless(base), {"__PYVENV_LAUNCHER__": str(_windowless(exe))}
    return _windowless(exe), {}


def _spawn(mode: str, flags: int) -> subprocess.Popen:
    python, extra_env = _worker_python()
    cmd = [str(python), "-m", "studio.jobs.worker", "--detached-mode", mode]
    kwargs: dict[str, Any] = dict(
        cwd=str(REPO_ROOT),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )
    if os.name == "nt":
        kwargs["creationflags"] = flags
    else:
        kwargs["start_new_session"] = True
    env = os.environ.copy()
    env.update(extra_env)
    # `-m studio...` must resolve even if the venv has no .pth entry for the repo.
    env["PYTHONPATH"] = str(REPO_ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    kwargs["env"] = env
    return subprocess.Popen(cmd, **kwargs)


def start_worker_process() -> str:
    """Start a detached worker. Returns the detached mode actually used."""
    if os.name != "nt":
        _spawn("detached", 0)
        return "detached"
    base = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    try:
        _spawn("detached", base | CREATE_BREAKAWAY_FROM_JOB)
        return "detached"
    except OSError as exc:
        # The MCP client put us in a Job Object that forbids breakaway.
        log.warning("CREATE_BREAKAWAY_FROM_JOB refused (%s); starting attached worker", exc)
        _spawn("attached", base)
        return "attached"


def ensure_worker(settings: Settings | None = None) -> dict[str, Any]:
    s = settings or load_settings()
    if worker.worker_alive(s):
        return worker.status(s)
    try:
        mode = start_worker_process()
    except OSError as exc:
        log.exception("worker start failed")
        raise StudioError("worker_unavailable", f"작업 워커를 시작하지 못했습니다: {exc}",
                          "START_WORKER.bat을 실행해 워커를 직접 켜 두세요. 작업은 대기열에 남아 있습니다.") from exc
    deadline = time.monotonic() + WORKER_START_TIMEOUT
    while time.monotonic() < deadline:
        if worker.worker_alive(s):
            st = worker.status(s)
            log.info("worker started (mode=%s pid=%s)", mode, st.get("pid"))
            return st
        time.sleep(0.1)
    raise StudioError("worker_unavailable", f"작업 워커가 {WORKER_START_TIMEOUT:.0f}초 안에 응답하지 않았습니다.",
                      "START_WORKER.bat을 실행해 워커를 직접 켜 두세요. 작업은 대기열에 남아 있습니다.")


def enqueue(kind: str, params: dict[str, Any] | None = None, project_id: str | None = None,
            settings: Settings | None = None) -> dict[str, Any]:
    from . import HANDLERS

    s = settings or load_settings()
    if kind not in HANDLERS:
        raise StudioError("invalid_params", f"알 수 없는 작업 종류입니다: {kind}")
    if project_id:
        from .. import projects

        projects.load_raw(project_id, s)  # raises project_not_found
    job = model.new_job(kind, params or {}, project_id)
    model.save_job(job, s)
    ensure_worker(s)
    return job


# ------------------------------------------------------------------ reviving the worker on reads
# A client that was closed and reopened only *reads* job state. If the worker died meanwhile
# (killed, attached to the old client, idle race), nobody would ever pick up queued jobs or
# mark running ones interrupted. So read paths restart the worker when active jobs exist.
_revive_lock = threading.Lock()
_revive_state: dict[str, dict[str, Any]] = {}  # jobs_dir -> {"at": monotonic, "error": str}


def _revive_if_needed(s: Settings, warnings: list[str] | None = None) -> None:
    """Start the worker if it is not alive. Never raises; a failure goes to `warnings`.
    At most one attempt per data folder every REVIVE_COOLDOWN_SEC in this process."""
    if worker.worker_alive(s):
        return
    key = os.path.normcase(str(s.jobs_dir))
    with _revive_lock:
        st = _revive_state.get(key)
        now = time.monotonic()
        if st and now - st["at"] < REVIVE_COOLDOWN_SEC:
            if st.get("error") and warnings is not None:
                warnings.append(st["error"])
            return
        st = {"at": now, "error": ""}
        _revive_state[key] = st
        try:
            ensure_worker(s)
            log.info("worker revived from a read path")
        except StudioError as exc:
            st["error"] = f"worker_unavailable: {exc.message} {exc.hint}".strip()
            log.warning("worker revive failed: %s", exc)
        except Exception as exc:  # noqa: BLE001 - a read must not fail because of the revive
            st["error"] = f"worker_unavailable: 작업 워커를 시작하지 못했습니다({type(exc).__name__}: {exc}). " \
                          "START_WORKER.bat을 실행하세요."
            log.exception("worker revive crashed")
    if st["error"] and warnings is not None:
        warnings.append(st["error"])


def revive_for_active_jobs(settings: Settings | None = None, warnings: list[str] | None = None) -> bool:
    """Revive the worker if any job is queued or running. Returns True if there were active jobs."""
    s = settings or load_settings()
    c = counts(s)
    if not any(c[k] for k in ACTIVE):
        return False
    _revive_if_needed(s, warnings)
    return True


def get(job_id: str, settings: Settings | None = None, warnings: list[str] | None = None) -> dict[str, Any]:
    s = settings or load_settings()
    job = model.load_job(job_id, s)
    if job.get("status") in ACTIVE and not worker.worker_alive(s):
        _revive_if_needed(s, warnings)
        job = model.load_job(job_id, s)
    return job


def list_jobs(status: str = "", limit: int = 20, offset: int = 0,
              settings: Settings | None = None, warnings: list[str] | None = None) -> dict[str, Any]:
    s = settings or load_settings()
    if status and status not in model.STATUSES:
        raise StudioError("invalid_params", f"status는 {', '.join(model.STATUSES)} 중 하나여야 합니다: {status}")
    items = []
    active = False
    for p in reversed(model.iter_job_files(s)):  # newest first (IDs start with a timestamp)
        try:
            job = read_json(p)
        except (OSError, ValueError):
            continue
        active = active or job.get("status") in ACTIVE
        if status and job.get("status") != status:
            continue
        items.append({k: job.get(k) for k in ("id", "kind", "project_id", "status", "progress", "message",
                                              "created_at", "started_at", "finished_at")})
    if active:
        _revive_if_needed(s, warnings)
    return {"total": len(items), "offset": offset, "limit": limit, "jobs": items[offset:offset + limit]}


def counts(settings: Settings | None = None) -> dict[str, int]:
    out = {k: 0 for k in model.STATUSES}
    for p in model.iter_job_files(settings):
        try:
            st = read_json(p).get("status")
        except (OSError, ValueError):
            continue
        if st in out:
            out[st] += 1
    return out


def cancel(job_id: str, settings: Settings | None = None) -> dict[str, Any]:
    s = settings or load_settings()
    job = model.load_job(job_id, s)
    if job.get("status") in model.TERMINAL:
        return job
    model.cancel_path(job_id, s).write_text(model.now_iso(), encoding="utf-8")
    if job.get("status") == "queued":
        # No worker running? Then nobody else can write the job: take the lock and finish it here.
        lock = worker.SingleInstanceLock(worker.lock_path(s))
        if lock.acquire():
            try:
                job = model.load_job(job_id, s)
                if job.get("status") == "queued":
                    job["status"] = "cancelled"
                    job["finished_at"] = model.now_iso()
                    job["message"] = "시작 전에 취소되었습니다."
                    model.save_job(job, s)
                    try:
                        model.cancel_path(job_id, s).unlink()
                    except OSError:
                        pass
            finally:
                lock.release()
    return job


def wait(job_id: str, timeout: float = 45.0, settings: Settings | None = None,
         warnings: list[str] | None = None) -> dict[str, Any]:
    s = settings or load_settings()
    try:
        timeout = float(timeout)
    except (TypeError, ValueError):
        raise StudioError("invalid_params", "timeout_sec는 숫자여야 합니다.") from None
    timeout = max(0.0, min(WAIT_MAX_SEC, timeout))
    deadline = time.monotonic() + timeout
    next_check = time.monotonic()  # check the worker at the start, then every 10 seconds
    seen: list[str] = []
    while True:
        job = model.load_job(job_id, s)
        if job.get("status") in model.TERMINAL:
            break
        now = time.monotonic()
        if now >= next_check:
            next_check = now + WAIT_REVIVE_INTERVAL_SEC
            if not worker.worker_alive(s):
                _revive_if_needed(s, seen)
                continue  # re-read: the new worker may already have updated the job
        if time.monotonic() >= deadline:
            break
        time.sleep(0.5)
    if warnings is not None:
        warnings.extend(w for w in dict.fromkeys(seen) if w not in warnings)
    return job
