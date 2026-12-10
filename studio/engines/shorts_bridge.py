"""Bridge to the `shorts` engine (github.com/1976haru/shorts) through its CLI contract
(`shorts_cli.py`, docs/CLI.md: `shorts_job.v1` / `shorts_batch.v1`, JSON Lines on stdout,
stdin "cancel"). The shorts repository is never imported, copied or modified.
"""

from __future__ import annotations

import json
import queue as queue_mod
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, BinaryIO

from .. import ffmpeg as ff
from ..errors import Cancelled, StudioError
from ..logging_setup import get_logger
from ..settings import Settings, load_settings

log = get_logger("engines.shorts")

JOB_SCHEMA = "shorts_job.v1"
BATCH_SCHEMA = "shorts_batch.v1"
HINT = "SETTINGS.bat에서 shorts_repo_path를 C:/.../shorts 처럼 지정하세요."
CANCEL_WAIT = 10.0
VERSION_TIMEOUT = 30.0
CODE_MAP = {"invalid_job": "invalid_params", "input_not_found": "input_not_found"}
FINAL_EVENTS = ("result", "batch_result", "highlights", "version", "error")


def repo_path(settings: Settings | None = None) -> Path:
    s = settings or load_settings()
    raw = str(s.get("shorts_repo_path", "") or "").strip()
    if not raw:
        raise StudioError("engine_not_configured", "shorts 엔진 경로(shorts_repo_path)가 설정되지 않았습니다.", HINT)
    p = Path(raw)
    if not (p / "shorts_cli.py").is_file():
        raise StudioError("engine_not_configured", f"shorts 저장소를 찾지 못했습니다(shorts_cli.py 없음): {p.as_posix()}",
                          HINT)
    return p


def python_path(repo: Path, settings: Settings | None = None) -> Path:
    s = settings or load_settings()
    raw = str(s.get("shorts_python", "") or "").strip()
    if raw:
        p = Path(raw)
        if not p.is_file():
            raise StudioError("engine_not_configured", f"shorts_python 파일이 없습니다: {p.as_posix()}",
                              "SETTINGS.bat에서 shorts 저장소의 .venv\\Scripts\\python.exe를 지정하세요.")
        return p
    for cand in (repo / ".venv" / "Scripts" / "python.exe", repo / ".venv" / "bin" / "python"):
        if cand.is_file():
            return cand
    return Path(sys.executable)


def _flags() -> int:
    return ff.no_window_flags()


def _lines(raw: bytes) -> list[dict]:
    out = []
    for line in raw.decode("utf-8", "replace").splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if isinstance(ev, dict):
            out.append(ev)
    return out


def version(settings: Settings | None = None) -> dict[str, Any]:
    """`shorts_cli.py version` -> {"engine","version","job_schema", "repo", "python"}; checks the contract."""
    s = settings or load_settings()
    repo = repo_path(s)
    py = python_path(repo, s)
    try:
        cp = subprocess.run([str(py), str(repo / "shorts_cli.py"), "version"], cwd=str(repo),
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            timeout=VERSION_TIMEOUT, creationflags=_flags(), check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise StudioError("engine_failed", f"shorts 엔진 version 실행 실패: {exc}") from exc
    events = [e for e in _lines(cp.stdout) if e.get("event") == "version"]
    if not events:
        tail = cp.stderr.decode("utf-8", "replace").strip()[-600:]
        raise StudioError("engine_failed", f"shorts 엔진이 version 응답을 주지 않았습니다(exit {cp.returncode}).\n{tail}")
    ev = events[-1]
    if ev.get("engine") != "shorts" or ev.get("job_schema") != JOB_SCHEMA:
        raise StudioError("engine_failed", f"shorts 엔진 계약이 다릅니다: engine={ev.get('engine')!r}, "
                                           f"job_schema={ev.get('job_schema')!r} (기대: shorts / {JOB_SCHEMA})")
    return {"engine": "shorts", "version": ev.get("version", ""), "job_schema": ev.get("job_schema"),
            "repo": repo.as_posix(), "python": py.as_posix()}


def map_error(ev: dict) -> StudioError:
    code = str(ev.get("code") or "engine_failed")
    msg = str(ev.get("message") or "shorts 엔진 오류")
    if code == "cancelled":
        return Cancelled()
    return StudioError(CODE_MAP.get(code, "engine_failed"), f"[shorts:{code}] {msg}", shorts_code=code)


def run(ctx, args: list[str], *, progress_key: str = "value") -> dict[str, Any]:
    """Run one CLI command for a job. Returns the final event (result/batch_result/highlights) and
    the list of contract warnings. Cancellation: "cancel\\n" on stdin, wait 10 s, then terminate."""
    s = ctx.settings
    info = version(s)
    repo, py = Path(info["repo"]), Path(info["python"])
    cmd = [str(py), str(repo / "shorts_cli.py"), *args]
    ctx.log(f"$ {' '.join(cmd)}  (cwd={repo})  shorts {info['version']}")
    try:
        proc = subprocess.Popen(cmd, cwd=str(repo), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, creationflags=_flags())
    except OSError as exc:
        raise StudioError("engine_failed", f"shorts 엔진을 실행하지 못했습니다: {exc}") from exc
    ff.assign_to_job(proc)  # FFmpeg children of the engine die with the worker
    events: queue_mod.Queue[tuple[str, bytes | None]] = queue_mod.Queue()
    stderr_tail: list[str] = []

    def read_pipe(pipe: BinaryIO, stream: str) -> None:
        try:
            with pipe:
                for raw in pipe:
                    events.put((stream, raw))
        finally:
            if stream == "stdout":
                events.put((stream, None))

    def log_stderr(raw: bytes) -> None:
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        stderr_tail.append(line)
        del stderr_tail[:-30]
        try:
            ctx.log(f"[shorts stderr] {line}")
        except OSError as exc:
            log.warning("could not append shorts stderr to the job log: %s", exc)

    # Drain both pipes concurrently, but append to the job log only from this thread.
    assert proc.stdout is not None and proc.stderr is not None
    t_out = threading.Thread(target=read_pipe, args=(proc.stdout, "stdout"), daemon=True)
    t_err = threading.Thread(target=read_pipe, args=(proc.stderr, "stderr"), daemon=True)
    t_out.start()
    t_err.start()
    final: dict | None = None
    warnings: list[str] = []
    items: list[dict] = []
    cancelled = False
    eof = False
    cancel_deadline = None
    while not eof:
        try:
            stream, raw = events.get(timeout=0.5)
        except queue_mod.Empty:
            stream, raw = "stdout", b""
        if stream == "stderr":
            assert raw is not None
            log_stderr(raw)
        elif raw is None:
            eof = True
        elif raw:
            text = raw.decode("utf-8", "replace").strip()
            try:
                ev = json.loads(text)
                if not isinstance(ev, dict):
                    raise ValueError("not an object")
            except ValueError:
                if text:
                    ctx.log(f"[shorts stdout, not JSON] {text[:300]}")
                    if len(warnings) < 10:
                        warnings.append(f"계약 위반: stdout에 JSON이 아닌 줄: {text[:80]}")
                continue
            kind = ev.get("event")
            if kind == "progress":
                val = ev.get("overall", ev.get(progress_key))
                try:
                    ctx.progress(0.03 + 0.95 * float(val))
                except (TypeError, ValueError):
                    pass
            elif kind in ("start", "batch_start", "item_start", "item_result"):
                ctx.log(f"[shorts] {json.dumps(ev, ensure_ascii=False)[:500]}")
                if kind == "item_result":
                    items.append(ev)
            elif kind in FINAL_EVENTS:
                final = ev
            else:
                ctx.log(f"[shorts] unknown event ignored: {text[:200]}")
        if not cancelled and ctx.cancel_requested() and proc.poll() is None:
            cancelled = True
            cancel_deadline = time.monotonic() + CANCEL_WAIT
            ctx.log("cancel requested -> sending 'cancel' to shorts")
            try:
                assert proc.stdin is not None
                proc.stdin.write(b"cancel\n")
                proc.stdin.flush()
            except OSError:
                pass
        if cancel_deadline and time.monotonic() > cancel_deadline and proc.poll() is None:
            ctx.log("shorts did not stop within 10 s -> terminate")
            ff.terminate_process(proc)
            break
    try:
        proc.wait(timeout=CANCEL_WAIT)
    except subprocess.TimeoutExpired:
        ff.terminate_process(proc)
    try:
        if proc.stdin:
            proc.stdin.close()
    except OSError:
        pass
    t_err.join(timeout=5)
    # stderr can still have queued lines when stdout reaches EOF. Take a snapshot so an
    # inherited stderr pipe cannot keep the job running by adding more messages indefinitely.
    for _ in range(events.qsize()):
        stream, raw = events.get_nowait()
        if stream == "stderr" and raw is not None:
            log_stderr(raw)
    if cancelled or (final and final.get("code") == "cancelled") or (final and final.get("cancelled")):
        raise Cancelled()
    if final is None:
        tail = "\n".join(stderr_tail[-10:])
        raise StudioError("engine_failed", f"shorts 엔진이 결과 없이 끝났습니다(exit {proc.returncode}).\n{tail}")
    if final.get("event") == "error":
        raise map_error(final)
    final = dict(final)
    final["engine"] = {k: info[k] for k in ("version", "job_schema", "repo")}
    final["exit_code"] = proc.returncode
    if items:
        final["items"] = items[:200]
    if warnings:
        final["contract_warnings"] = warnings
    return final


def use_nvenc_default(value: Any, settings: Settings) -> bool:
    if value is not None:
        return bool(value)
    enc = settings.get("encoder", "auto")
    if enc == "nvenc":
        return True
    if enc == "x264":
        return False
    return bool(ff.detect_nvenc(settings))


def write_job(workdir: Path, name: str, data: dict) -> Path:
    p = Path(workdir) / name
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    return p


__all__ = ["version", "run", "write_job", "use_nvenc_default", "repo_path", "python_path", "map_error"]
