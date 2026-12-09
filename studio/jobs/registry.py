"""Job handler registry and `JobContext` (docs/CONTRACTS.md section 4)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable

from .. import ffmpeg as ff
from ..errors import Cancelled
from ..ffmpeg import FfmpegRun
from ..logging_setup import get_logger
from ..settings import Settings
from . import model

log = get_logger("jobs")

HANDLERS: dict[str, Callable[["JobContext"], dict]] = {}

__all__ = ["HANDLERS", "JobContext", "FfmpegRun", "job_handler"]


def job_handler(kind: str):
    """Register a handler: `@job_handler("render") def handle(ctx) -> dict`."""

    def deco(fn: Callable[["JobContext"], dict]) -> Callable[["JobContext"], dict]:
        if kind in HANDLERS and HANDLERS[kind] is not fn:
            raise RuntimeError(f"job handler for {kind!r} registered twice")
        HANDLERS[kind] = fn
        return fn

    return deco


class JobContext:
    """Everything a handler may use. Only the worker creates it."""

    def __init__(self, job: dict[str, Any], settings: Settings, project: dict | None = None) -> None:
        self.job = job
        self.job_id: str = job["id"]
        self.params: dict = job.get("params") or {}
        self.project: dict | None = project
        self.settings = settings
        self.workdir: Path = model.workdir_path(self.job_id, settings)
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.outputs: list[dict[str, str]] = []
        self._ff: tuple[Path, Path] | None = None
        self._last_progress = float(job.get("progress") or 0.0)
        self._last_cancel_check = 0.0
        self._cancel_file = model.cancel_path(self.job_id, settings)
        self._log_file = model.log_path(self.job_id, settings)

    # ------------------------------------------------------------ tools
    @property
    def ffmpeg(self) -> Path:
        if self._ff is None:
            self._ff = ff.require_ffmpeg(self.settings)
        return self._ff[0]

    @property
    def ffprobe(self) -> Path:
        if self._ff is None:
            self._ff = ff.require_ffmpeg(self.settings)
        return self._ff[1]

    # ------------------------------------------------------------ state
    def _save(self) -> None:
        model.save_job(self.job, self.settings)

    def progress(self, value: float, message: str = "") -> None:
        """0.0..1.0, monotonic; written only when it moves by >= 0.01 (or the message changes)."""
        v = max(0.0, min(1.0, float(value)))
        if v < self._last_progress:
            v = self._last_progress
        msg_changed = bool(message) and message != self.job.get("message")
        if v - self._last_progress >= 0.01 or msg_changed or (v >= 1.0 > self._last_progress):
            self._last_progress = v
            self.job["progress"] = round(v, 4)
            if message:
                self.job["message"] = message
            self._save()

    def cancel_requested(self) -> bool:
        return self._cancel_file.exists()

    def check_cancel(self) -> None:
        if self.cancel_requested():
            raise Cancelled()

    def log(self, text: str) -> None:
        with open(self._log_file, "a", encoding="utf-8", errors="replace") as fh:
            fh.write(text.rstrip("\n") + "\n")

    def register_temp(self, path: Path) -> Path:
        """Remember a temp file outside workdir (e.g. `<out>.part.mp4`) for cleanup on
        failure, cancellation or a crash (worker restart -> interrupted)."""
        with open(self.workdir / ".temp_files", "a", encoding="utf-8") as fh:
            fh.write(str(Path(path)) + "\n")
        return Path(path)

    def add_output(self, type: str, path: Path) -> None:
        entry = {"type": type, "path": Path(path).as_posix()}
        self.outputs.append(entry)
        if self.job.get("project_id"):
            from .. import projects

            projects.add_output(self.job["project_id"], type, path, job_id=self.job_id, settings=self.settings)

    # ------------------------------------------------------------ ffmpeg
    def run_ffmpeg(self, args: list[str], *, cwd: Path, expected_duration: float | None,
                   progress_range: tuple[float, float] = (0.0, 1.0)) -> FfmpegRun:
        lo, hi = progress_range
        self.log(f"$ ffmpeg {' '.join(str(a) for a in args)}  (cwd={cwd})")

        def on_progress(frac: float) -> None:
            self.progress(lo + (hi - lo) * frac)

        def should_cancel() -> bool:
            return self.cancel_requested()

        log_fh = open(self._log_file, "a", encoding="utf-8", errors="replace")
        try:
            run = ff.run_ffmpeg_process(
                self.ffmpeg, args, cwd=Path(cwd), expected_duration=expected_duration,
                on_progress=on_progress, should_cancel=should_cancel,
                on_stderr_line=lambda line: (log_fh.write(line + "\n"), log_fh.flush()),
            )
        finally:
            log_fh.close()
        self.log(f"ffmpeg finished in {run.elapsed:.2f}s")
        return run


def sleep_with_cancel(ctx: JobContext, seconds: float) -> None:
    """Helper for handlers that wait: sleeps in 0.5s steps, honouring cancellation."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        ctx.check_cancel()
        time.sleep(min(0.5, max(0.0, end - time.monotonic())))
