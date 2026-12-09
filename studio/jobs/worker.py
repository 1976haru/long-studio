"""Job worker: a single background process that runs queued jobs one at a time.

    python -m studio.jobs.worker               (normally started by queue.ensure_worker)
    python -m studio.jobs.worker --foreground  (START_WORKER.bat, console log)
    python -m studio.jobs.worker --stop [--now]

- single instance: non-blocking lock on `jobs/worker.lock` (msvcrt / fcntl); losers exit quietly
- `jobs/worker.json` heartbeat every second; alive = heartbeat younger than 10s and pid running
- on start, jobs left `running` become `interrupted` and their temp files are removed
- exits after 60 minutes without work (the next enqueue starts it again)
"""

from __future__ import annotations

import argparse
import ctypes
import os
import shutil
import sys
import threading
import time
import traceback
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import __version__
from ..errors import Cancelled, StudioError
from ..logging_setup import get_logger, setup_logging
from ..settings import Settings, load_settings, read_json, write_json_atomic
from . import model

log = get_logger("worker")

HEARTBEAT_SEC = 1.0
ALIVE_SEC = 10.0
IDLE_EXIT_SEC = float(os.environ.get("LONG_STUDIO_WORKER_IDLE_SEC", "3600"))
KEEP_FAILED_WORKDIRS = 5
ATTACHED_WARNING = "클라이언트를 닫으면 작업이 멈출 수 있음 — START_WORKER.bat 사용 권장"


# ------------------------------------------------------------------ files
def info_path(s: Settings) -> Path:
    return s.jobs_dir / "worker.json"


def lock_path(s: Settings) -> Path:
    return s.jobs_dir / "worker.lock"


def stop_path(s: Settings) -> Path:
    return s.jobs_dir / "worker.stop"


def read_info(s: Settings) -> dict[str, Any] | None:
    p = info_path(s)
    if not p.exists():
        return None
    try:
        data = read_json(p)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def pid_alive(pid: int) -> bool:
    if not pid or pid <= 0:
        return False
    if os.name == "nt":
        k32 = ctypes.windll.kernel32
        handle = k32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not k32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(handle)
    try:  # our own dead child would linger as a zombie: reap it first
        done, _ = os.waitpid(pid, os.WNOHANG)
        if done == pid:
            return False
    except ChildProcessError:
        pass
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as fh:
            if fh.read().rsplit(")", 1)[-1].split()[0] == "Z":
                return False
    except OSError:
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def in_job_object() -> bool:
    """True if this process belongs to any Windows Job Object.

    CREATE_BREAKAWAY_FROM_JOB does not always raise when it cannot fully detach: with nested
    jobs (e.g. the official MCP Python SDK client wraps the server's venv launcher in a
    kill-on-close job) the worker silently stays in the outer job and dies with the client.
    So the worker checks its own membership instead of trusting the spawn result.
    """
    if os.name != "nt":
        return False
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
    result = wintypes.BOOL(False)
    if not k32.IsProcessInJob(k32.GetCurrentProcess(), None, ctypes.byref(result)):
        return False
    return bool(result.value)


def heartbeat_age(info: dict[str, Any] | None) -> float | None:
    if not info or not info.get("heartbeat_at"):
        return None
    try:
        hb = datetime.fromisoformat(str(info["heartbeat_at"]))
    except ValueError:
        return None
    return (datetime.now().astimezone() - hb).total_seconds()


def worker_alive(s: Settings, info: dict[str, Any] | None = None) -> bool:
    info = info if info is not None else read_info(s)
    age = heartbeat_age(info)
    return bool(info) and age is not None and age <= ALIVE_SEC and pid_alive(int(info.get("pid") or 0))


def status(s: Settings | None = None) -> dict[str, Any]:
    """Worker summary for studio_status."""
    s = s or load_settings()
    info = read_info(s) or {}
    alive = worker_alive(s, info) if info else False
    out: dict[str, Any] = {
        "alive": alive,
        "pid": info.get("pid") if alive else None,
        "version": info.get("version"),
        "started_at": info.get("started_at"),
        "heartbeat_age_sec": round(heartbeat_age(info), 1) if info and heartbeat_age(info) is not None else None,
        "current_job": info.get("current_job") if alive else None,
        "detached_mode": info.get("detached_mode"),
    }
    if info.get("detached_mode") == "attached":
        out["warning"] = ATTACHED_WARNING
    return out


# ------------------------------------------------------------------ lock
class SingleInstanceLock:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.fh = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "a+b")
        try:
            if os.name == "nt":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False
        self.fh = fh
        return True

    def release(self) -> None:
        if not self.fh:
            return
        try:
            if os.name == "nt":
                import msvcrt

                self.fh.seek(0)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            log.warning("could not unlock worker.lock", exc_info=True)
        finally:
            self.fh.close()
            self.fh = None


# ------------------------------------------------------------------ sleep prevention
@contextmanager
def prevent_sleep(enabled: bool = True):
    """Keep Windows awake while a job runs. Ported from long/app/tooling.py
    `prevent_windows_sleep` (SetThreadExecutionState is per thread; jobs run on the main thread)."""
    if os.name != "nt" or not enabled:
        yield
        return
    ES_CONTINUOUS = 0x80000000
    ES_SYSTEM_REQUIRED = 0x00000001
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        yield
    finally:
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)


# ------------------------------------------------------------------ cleanup helpers
def _unlink(p: Path, tries: int = 20) -> None:
    for _ in range(tries):
        try:
            p.unlink()
            return
        except FileNotFoundError:
            return
        except PermissionError:
            time.sleep(0.1)
        except OSError:
            log.warning("could not delete %s", p, exc_info=True)
            return
    log.warning("could not delete %s (still in use)", p)


def cleanup_job_files(s: Settings, job_id: str, remove_workdir: bool = True) -> None:
    wd = model.workdir_path(job_id, s)
    tf = wd / ".temp_files"
    if tf.exists():
        try:
            for line in tf.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    _unlink(Path(line.strip()))
        except OSError:
            log.warning("could not read temp list for %s", job_id, exc_info=True)
    if remove_workdir and wd.exists():
        for _ in range(20):
            try:
                shutil.rmtree(wd)
                break
            except FileNotFoundError:
                break
            except OSError:
                time.sleep(0.1)
        else:
            log.warning("could not remove workdir %s", wd)


def prune_failed_workdirs(s: Settings, keep: int = KEEP_FAILED_WORKDIRS) -> None:
    root = s.jobs_dir / "work"
    if not root.exists():
        return
    dirs = sorted((d for d in root.iterdir() if d.is_dir()), key=lambda d: d.stat().st_mtime, reverse=True)
    for d in dirs[keep:]:
        shutil.rmtree(d, ignore_errors=True)


# ------------------------------------------------------------------ worker
class Worker:
    def __init__(self, settings: Settings, detached_mode: str = "manual") -> None:
        self.s = settings
        self.detached_mode = detached_mode
        self.lock = SingleInstanceLock(lock_path(settings))
        self.started_at = model.now_iso()
        self.current_job: str | None = None
        self._stop_event = threading.Event()
        self._jobs_lock = threading.Lock()
        self._info_lock = threading.Lock()
        self._info_paused = False
        self._finished_ids: set[str] = set()

    # heartbeat ---------------------------------------------------------
    def _write_info(self) -> None:
        with self._info_lock:
            if self._info_paused:  # idle exit in progress: worker.json stays deleted
                return
            write_json_atomic(info_path(self.s), {
                "pid": os.getpid(),
                "started_at": self.started_at,
                "heartbeat_at": model.now_iso(),
                "version": __version__,
                "current_job": self.current_job,
                "detached_mode": self.detached_mode,
            })

    def _begin_idle_exit(self) -> dict[str, Any] | None:
        """Idle exit without losing a job enqueued at the same moment.

        worker.json is deleted *first*, so an `enqueue` from now on sees no live worker and
        starts a new one (which waits for our lock). Then the queue is checked once more: a
        job that arrived just before the delete is taken by us and the worker keeps running.
        """
        with self._info_lock:
            self._info_paused = True
            _unlink(info_path(self.s))
        with self._jobs_lock:
            job = self._next_job()
        if job is None:
            return None
        log.info("job %s arrived during idle exit; continuing", job["id"])
        with self._info_lock:
            self._info_paused = False
        self._write_info()
        return job

    def _heartbeat_loop(self) -> None:
        while not self._stop_event.wait(HEARTBEAT_SEC):
            try:
                self._write_info()
                self._sweep_queued_cancels()
            except Exception:  # noqa: BLE001 - keep beating; logged
                log.warning("heartbeat failed", exc_info=True)

    # queue -------------------------------------------------------------
    def _load_queued(self) -> list[dict[str, Any]]:
        out = []
        for p in model.iter_job_files(self.s):
            if p.stem in self._finished_ids:
                continue
            try:
                job = read_json(p)
            except (OSError, ValueError):
                continue
            if job.get("status") == "queued":
                out.append(job)
            elif job.get("status") in model.TERMINAL:
                self._finished_ids.add(p.stem)
        return out

    def _sweep_queued_cancels(self) -> None:
        with self._jobs_lock:
            for job in self._load_queued():
                if job["id"] != self.current_job and model.cancel_path(job["id"], self.s).exists():
                    self._finish(job, "cancelled", message="시작 전에 취소되었습니다.")

    def _next_job(self) -> dict[str, Any] | None:
        queued = self._load_queued()
        if not queued:
            return None
        return min(queued, key=lambda j: (j.get("created_at") or "", j["id"]))

    def _finish(self, job: dict[str, Any], status: str, *, message: str = "",
                result: Any = None, error: Any = None) -> None:
        job["status"] = status
        job["finished_at"] = model.now_iso()
        if message:
            job["message"] = message
        if result is not None:
            job["result"] = result
        if error is not None:
            job["error"] = error
        if status == "done":
            job["progress"] = 1.0
        model.save_job(job, self.s)
        self._finished_ids.add(job["id"])
        _unlink(model.cancel_path(job["id"], self.s))

    def recover_interrupted(self) -> list[str]:
        ids = []
        for p in model.iter_job_files(self.s):
            try:
                job = read_json(p)
            except (OSError, ValueError):
                continue
            if job.get("status") == "running":
                cleanup_job_files(self.s, job["id"])
                self._finish(job, "interrupted", message="워커가 중단되어 작업이 멈췄습니다. 같은 작업을 다시 시작하세요.",
                             error={"code": "worker_unavailable", "message": "워커 프로세스가 작업 도중 종료되었습니다."})
                ids.append(job["id"])
                log.warning("job %s marked interrupted", job["id"])
        return ids

    def run_job(self, job: dict[str, Any]) -> None:
        from . import HANDLERS  # imports every handlers_* module

        from .registry import JobContext

        job_id = job["id"]
        with self._jobs_lock:
            if model.cancel_path(job_id, self.s).exists():
                self._finish(job, "cancelled", message="시작 전에 취소되었습니다.")
                return
            self.current_job = job_id
            job["status"] = "running"
            job["started_at"] = model.now_iso()
            job["message"] = "실행 중"
            model.save_job(job, self.s)
        self._write_info()
        log.info("job %s (%s) started", job_id, job.get("kind"))
        ctx = None
        outcome = "failed"
        try:
            handler = HANDLERS.get(job.get("kind", ""))
            if handler is None:
                raise StudioError("invalid_params", f"처리할 수 없는 작업 종류입니다: {job.get('kind')}")
            project = None
            if job.get("project_id"):
                from .. import projects

                project = projects.load_raw(job["project_id"], self.s)
            ctx = JobContext(job, self.s, project)
            with prevent_sleep(bool(self.s.get("prevent_sleep", True))):
                result = handler(ctx) or {}
            if not isinstance(result, dict):
                result = {"value": result}
            result.setdefault("outputs", ctx.outputs)
            outcome = "done"
            self._finish(job, "done", message="완료", result=result)
        except Cancelled:
            outcome = "cancelled"
            if ctx:
                ctx.log("cancelled by user")
            self._finish(job, "cancelled", message="사용자가 취소했습니다.")
        except StudioError as exc:
            if ctx:
                ctx.log(f"failed: {exc}")
            self._finish(job, "failed", message=exc.message[:300], error=exc.to_dict())
        except Exception as exc:  # noqa: BLE001 - recorded as failed + traceback in job log
            tb = traceback.format_exc()
            log.error("job %s crashed:\n%s", job_id, tb)
            try:
                with open(model.log_path(job_id, self.s), "a", encoding="utf-8", errors="replace") as fh:
                    fh.write(tb)
            except OSError:
                pass
            err = {"ok": False, "code": "internal_error", "message": f"{type(exc).__name__}: {exc}",
                   "hint": f"작업 로그를 확인하세요: {model.log_path(job_id, self.s)}"}
            self._finish(job, "failed", message=err["message"][:300], error=err)
        finally:
            if outcome == "failed":
                cleanup_job_files(self.s, job_id, remove_workdir=False)  # keep workdir for debugging
                prune_failed_workdirs(self.s)
            else:
                cleanup_job_files(self.s, job_id, remove_workdir=True)
            self.current_job = None
            self._write_info()
            log.info("job %s finished: %s", job_id, outcome)

    def _stop_requested(self) -> dict[str, Any] | None:
        p = stop_path(self.s)
        if not p.exists():
            return None
        try:
            data = read_json(p)
            return data if isinstance(data, dict) else {"now": False}
        except (OSError, ValueError):
            return {"now": False}

    def run(self) -> int:
        # Retries: queue.cancel() may hold the lock for a few milliseconds, and a worker that is
        # finishing its idle exit releases it within a second or two (see _begin_idle_exit).
        for attempt in range(20):
            if self.lock.acquire():
                break
            if attempt == 19:
                log.info("another worker holds the lock; exiting")
                return 0
            time.sleep(0.2)
        hb: threading.Thread | None = None
        try:
            _unlink(stop_path(self.s))
            self._write_info()
            hb = threading.Thread(target=self._heartbeat_loop, name="heartbeat", daemon=True)
            hb.start()
            log.info("worker started pid=%s mode=%s version=%s", os.getpid(), self.detached_mode, __version__)
            self.recover_interrupted()
            idle_since = time.monotonic()
            while True:
                if self._stop_requested():
                    log.info("stop requested")
                    break
                with self._jobs_lock:
                    job = self._next_job()
                if job is None:
                    if time.monotonic() - idle_since <= IDLE_EXIT_SEC:
                        time.sleep(0.5)
                        continue
                    job = self._begin_idle_exit()
                    if job is None:
                        log.info("idle for %.0fs; exiting", IDLE_EXIT_SEC)
                        break
                self.run_job(job)
                idle_since = time.monotonic()
            return 0
        finally:
            with self._info_lock:
                self._info_paused = True
            self._stop_event.set()
            if hb:
                hb.join(timeout=3)
            _unlink(info_path(self.s))
            _unlink(stop_path(self.s))
            self.lock.release()
            log.info("worker stopped pid=%s", os.getpid())


# ------------------------------------------------------------------ CLI
def request_stop(s: Settings, now: bool = False) -> dict[str, Any] | None:
    info = read_info(s)
    if not worker_alive(s, info):
        return None
    write_json_atomic(stop_path(s), {"now": now, "requested_at": model.now_iso()})
    if now and info and info.get("current_job"):
        try:
            model.cancel_path(info["current_job"], s).write_text("stop --now", encoding="utf-8")
        except OSError:
            log.warning("could not request cancel of %s", info.get("current_job"), exc_info=True)
    return info


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m studio.jobs.worker", description="Long Studio job worker")
    ap.add_argument("--foreground", action="store_true", help="show log lines in this console")
    ap.add_argument("--stop", action="store_true", help="stop after the current job")
    ap.add_argument("--now", action="store_true", help="with --stop: cancel the current job first")
    ap.add_argument("--detached-mode", default="", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    # Console messages are Korean; a redirected stdout on a non-Korean locale (cp1252) must not crash.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass

    import logging

    setup_logging("worker", console_level=logging.INFO if args.foreground else logging.WARNING)
    s = load_settings()

    if args.stop:
        info = request_stop(s, now=args.now)
        if info is None:
            print("워커가 실행 중이 아닙니다.")
            return 0
        if args.now:
            print(f"워커(pid {info.get('pid')})의 현재 작업을 취소하고 종료합니다...")
        else:
            print(f"워커(pid {info.get('pid')})가 현재 작업을 마친 뒤 종료합니다.")
        deadline = time.monotonic() + (20 if args.now else 3)
        while time.monotonic() < deadline:
            if not worker_alive(s):
                print("워커가 종료되었습니다.")
                return 0
            time.sleep(0.5)
        if args.now:
            print("워커가 아직 종료되지 않았습니다. 잠시 후 다시 확인하세요.")
        return 0

    mode = "foreground" if args.foreground else (args.detached_mode or "manual")
    if mode == "detached" and in_job_object():
        log.warning("worker was started with breakaway but is still inside a Job Object: "
                    "it may stop when the MCP client exits (detached_mode=attached)")
        mode = "attached"
    if args.foreground:
        print(f"Long Studio worker (data: {s.data_root}). Ctrl+C로 종료합니다.", file=sys.stderr)
    try:
        return Worker(s, detached_mode=mode).run()
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
