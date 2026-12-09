"""FFmpeg discovery, probing, NVENC detection, progress parsing and a safe process runner.

Rules (AGENTS.md): argument lists only (no shell), stdout/stderr always PIPE/DEVNULL,
no console window on Windows, stderr drained on its own thread (no deadlock).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from .errors import Cancelled, StudioError
from .logging_setup import get_logger
from .settings import REPO_ROOT, Settings, load_settings, read_json, update_settings, write_json_atomic

log = get_logger("ffmpeg")

IS_WINDOWS = os.name == "nt"
CREATE_NO_WINDOW = 0x08000000
EXE = ".exe" if IS_WINDOWS else ""


def no_window_flags() -> int:
    return CREATE_NO_WINDOW if IS_WINDOWS else 0


# ------------------------------------------------------------------ discovery
# Ported (copied) from long/app/tooling.py: _pair / discover_ffmpeg.
# Source: https://github.com/1976haru/long  app/tooling.py  (not imported, see AGENTS.md)
def _pair(ffmpeg: Path) -> tuple[Path, Path] | None:
    ffmpeg = Path(ffmpeg)
    probe = ffmpeg.with_name("ffprobe" + EXE)
    return (ffmpeg, probe) if ffmpeg.is_file() and probe.is_file() else None


def _candidates(settings: Settings) -> list[Path]:
    candidates: list[Path] = []
    configured = str(settings.get("ffmpeg_path", "") or "").strip()
    if configured:
        p = Path(configured)
        candidates.append(p / ("ffmpeg" + EXE) if p.is_dir() else p)
    candidates.append(REPO_ROOT / "bin" / ("ffmpeg" + EXE))
    which = shutil.which("ffmpeg")
    if which:
        candidates.append(Path(which))
    if IS_WINDOWS:
        local = os.environ.get("LOCALAPPDATA")
        if local:
            root = Path(local) / "Microsoft" / "WinGet" / "Packages"
            if root.exists():
                candidates += sorted(root.glob("*FFmpeg*/**/bin/ffmpeg.exe"))
        candidates += [
            Path(r"C:\ProgramData\chocolatey\bin\ffmpeg.exe"),
            Path(r"C:\ffmpeg\bin\ffmpeg.exe"),
        ]
    return candidates


def discover_ffmpeg(settings: Settings | None = None, remember: bool = True) -> tuple[Path, Path] | None:
    """Find (ffmpeg, ffprobe). The found path is written back to settings.json."""
    s = settings or load_settings()
    for cand in _candidates(s):
        pair = _pair(cand)
        if pair:
            stored = str(s.get("ffmpeg_path", "") or "")
            if remember and stored != str(pair[0]):
                try:
                    update_settings({"ffmpeg_path": str(pair[0])})
                except OSError:
                    log.warning("could not store ffmpeg_path in settings", exc_info=True)
            return pair
    return None


def require_ffmpeg(settings: Settings | None = None) -> tuple[Path, Path]:
    pair = discover_ffmpeg(settings)
    if not pair:
        raise StudioError(
            "ffmpeg_not_found",
            "FFmpeg(ffmpeg.exe와 ffprobe.exe)를 찾지 못했습니다.",
            "`winget install Gyan.FFmpeg`로 설치하거나, 저장소의 bin 폴더에 ffmpeg.exe·ffprobe.exe를 넣거나, "
            "SETTINGS.bat에서 ffmpeg_path를 지정하세요.",
        )
    return pair


def run_quick(args: list[str], timeout: float = 15.0, cwd: Path | None = None) -> subprocess.CompletedProcess:
    """Run a short command (ffprobe, version checks). Never inherits stdio."""
    return subprocess.run(
        [str(a) for a in args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        cwd=str(cwd) if cwd else None,
        creationflags=no_window_flags(),
        check=False,
    )


def ffmpeg_version(ffmpeg: Path) -> str:
    try:
        cp = run_quick([str(ffmpeg), "-hide_banner", "-version"], timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    first = cp.stdout.decode("utf-8", "replace").splitlines()
    return first[0].strip() if first else ""


# ------------------------------------------------------------------ probe
def _fps(rate: str | None) -> float:
    if not rate or rate in ("0/0", "N/A"):
        return 0.0
    try:
        if "/" in rate:
            n, d = rate.split("/", 1)
            return round(float(n) / float(d), 3) if float(d) else 0.0
        return round(float(rate), 3)
    except ValueError:
        return 0.0


def parse_probe_json(data: dict, size: int | None = None) -> dict:
    """Convert `ffprobe -show_format -show_streams -of json` output into CONTRACTS section 3 `probe`."""
    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not (s.get("disposition") or {}).get("attached_pic")), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)

    def _f(v) -> float:
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.0

    duration = _f(fmt.get("duration"))
    if not duration:
        duration = max([_f(s.get("duration")) for s in streams] or [0.0])
    fps = 0.0
    if video:
        fps = _fps(video.get("avg_frame_rate")) or _fps(video.get("r_frame_rate"))
    if size is None:
        size = int(_f(fmt.get("size")))
    return {
        "duration": round(duration, 3),
        "width": int(video.get("width") or 0) if video else 0,
        "height": int(video.get("height") or 0) if video else 0,
        "fps": fps,
        "vcodec": (video or {}).get("codec_name", "") or "",
        "acodec": (audio or {}).get("codec_name", "") or "",
        "has_audio": audio is not None,
        "size": int(size or 0),
    }


def probe(path: str | os.PathLike[str], ffprobe: Path | None = None, timeout: float = 15.0) -> dict:
    p = Path(path)
    if ffprobe is None:
        ffprobe = require_ffmpeg()[1]
    try:
        cp = run_quick([str(ffprobe), "-v", "error", "-show_format", "-show_streams", "-of", "json", str(p)],
                       timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise StudioError("ffmpeg_failed", f"ffprobe가 {timeout:.0f}초 안에 끝나지 않았습니다: {p.name}") from exc
    if cp.returncode != 0:
        tail = cp.stderr.decode("utf-8", "replace").strip()[-800:]
        raise StudioError("ffmpeg_failed", f"미디어 파일을 읽지 못했습니다: {p.name}\n{tail}",
                          "손상된 파일이거나 영상/음성 파일이 아닐 수 있습니다.")
    try:
        data = json.loads(cp.stdout.decode("utf-8", "replace") or "{}")
    except json.JSONDecodeError as exc:
        raise StudioError("ffmpeg_failed", f"ffprobe 출력이 올바른 JSON이 아닙니다: {exc}") from exc
    try:
        size = p.stat().st_size
    except OSError:
        size = None
    return parse_probe_json(data, size)


# ------------------------------------------------------------------ NVENC
def _cache_file(settings: Settings) -> Path:
    return settings.cache_dir / "ffmpeg.json"


def detect_nvenc(settings: Settings | None = None, force: bool = False) -> bool:
    """True if `h264_nvenc` actually encodes a tiny clip. Cached per FFmpeg path + mtime."""
    s = settings or load_settings()
    pair = discover_ffmpeg(s)
    if not pair:
        return False
    ffmpeg = pair[0]
    try:
        mtime = ffmpeg.stat().st_mtime
    except OSError:
        mtime = 0.0
    cache = _cache_file(s)
    if not force and cache.exists():
        try:
            c = read_json(cache)
            if c.get("ffmpeg") == str(ffmpeg) and c.get("mtime") == mtime and "nvenc" in c:
                return bool(c["nvenc"])
        except (OSError, ValueError):
            pass
    try:
        cp = run_quick([str(ffmpeg), "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                        "-i", "color=c=black:s=256x256:d=0.2", "-c:v", "h264_nvenc", "-f", "null", "-"],
                       timeout=20)
        ok = cp.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    try:
        write_json_atomic(cache, {"ffmpeg": str(ffmpeg), "mtime": mtime, "nvenc": ok,
                                  "version": ffmpeg_version(ffmpeg), "checked_at": time.time()})
    except OSError:
        log.warning("could not write ffmpeg cache", exc_info=True)
    return ok


# ------------------------------------------------------------------ progress
def _hms_to_seconds(text: str) -> float | None:
    try:
        h, m, s = text.strip().split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)
    except ValueError:
        return None


def parse_progress(lines: Iterable[str]) -> dict:
    """Parse `-progress pipe:1` key=value lines.

    Returns `{"out_time": seconds | None, "end": bool}` using the latest values.
    `out_time_us` is preferred; `out_time_ms` is also microseconds in real FFmpeg builds
    (verified with FFmpeg 7.1, tests/fixtures/ffmpeg_progress_7.1.txt).
    """
    us: float | None = None
    ms: float | None = None
    hms: float | None = None
    end = False
    for line in lines:
        if "=" not in line:
            continue
        key, _, value = line.strip().partition("=")
        value = value.strip()
        if value in ("", "N/A"):
            continue
        if key == "out_time_us":
            try:
                us = float(value)
            except ValueError:
                pass
        elif key == "out_time_ms":
            try:
                ms = float(value)
            except ValueError:
                pass
        elif key == "out_time":
            hms = _hms_to_seconds(value)
        elif key == "progress":
            end = value == "end"
    if us is not None:
        t: float | None = us / 1_000_000
    elif ms is not None:
        t = ms / 1_000_000
    else:
        t = hms
    if t is not None and t < 0:
        t = 0.0
    return {"out_time": t, "end": end}


# ------------------------------------------------------------------ Windows job object
_job_handle = None
_job_lock = threading.Lock()


def _kill_on_close_job():
    """A per-process Job Object with KILL_ON_JOB_CLOSE: if the worker dies, FFmpeg dies too
    (otherwise an orphaned FFmpeg keeps `.part` files locked)."""
    global _job_handle
    if not IS_WINDOWS:
        return None
    with _job_lock:
        if _job_handle is not None:
            return _job_handle or None
        try:
            import ctypes
            from ctypes import wintypes

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateJobObjectW.restype = wintypes.HANDLE
            k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
            k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]

            class IO_COUNTERS(ctypes.Structure):
                _fields_ = [(n, ctypes.c_ulonglong) for n in (
                    "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                    "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

            class BASIC(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong),
                            ("PerJobUserTimeLimit", ctypes.c_longlong),
                            ("LimitFlags", wintypes.DWORD),
                            ("MinimumWorkingSetSize", ctypes.c_size_t),
                            ("MaximumWorkingSetSize", ctypes.c_size_t),
                            ("ActiveProcessLimit", wintypes.DWORD),
                            ("Affinity", ctypes.c_size_t),
                            ("PriorityClass", wintypes.DWORD),
                            ("SchedulingClass", wintypes.DWORD)]

            class EXTENDED(ctypes.Structure):
                _fields_ = [("BasicLimitInformation", BASIC),
                            ("IoInfo", IO_COUNTERS),
                            ("ProcessMemoryLimit", ctypes.c_size_t),
                            ("JobMemoryLimit", ctypes.c_size_t),
                            ("PeakProcessMemoryUsed", ctypes.c_size_t),
                            ("PeakJobMemoryUsed", ctypes.c_size_t)]

            job = k32.CreateJobObjectW(None, None)
            if not job:
                raise OSError(ctypes.get_last_error(), "CreateJobObjectW failed")
            info = EXTENDED()
            info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
                raise OSError(ctypes.get_last_error(), "SetInformationJobObject failed")
            _job_handle = job
        except Exception:  # noqa: BLE001 - optional safety net; logged
            log.warning("could not create kill-on-close job object", exc_info=True)
            _job_handle = 0
        return _job_handle or None


def assign_to_job(proc: subprocess.Popen) -> None:
    job = _kill_on_close_job()
    if not job:
        return
    try:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        if not k32.AssignProcessToJobObject(job, int(proc._handle)):  # type: ignore[attr-defined]
            log.warning("AssignProcessToJobObject failed: %s", ctypes.get_last_error())
    except Exception:  # noqa: BLE001
        log.warning("could not assign ffmpeg to job object", exc_info=True)


# ------------------------------------------------------------------ process runner
_assign_to_job = assign_to_job


def terminate_process(proc: subprocess.Popen, wait: float = 5.0) -> None:
    """terminate() -> wait -> kill(). Adapted from long/app/core.py `_terminate_process`."""
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=wait)
    except Exception:  # noqa: BLE001 - escalate to kill
        try:
            proc.kill()
            proc.wait(timeout=wait)
        except Exception:  # noqa: BLE001
            log.warning("could not kill pid %s", proc.pid, exc_info=True)


@dataclass
class FfmpegRun:
    returncode: int
    stderr_lines: list[str] = field(default_factory=list)
    elapsed: float = 0.0


def run_ffmpeg_process(
    ffmpeg: Path,
    args: list[str],
    *,
    cwd: Path,
    expected_duration: float | None = None,
    on_progress: Callable[[float], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    on_stderr_line: Callable[[str], None] | None = None,
    poll_interval: float = 0.5,
) -> FfmpegRun:
    """Run FFmpeg with `-progress pipe:1 -nostats`. Raises `Cancelled` or `StudioError(ffmpeg_failed)`."""
    cmd = [str(ffmpeg), "-hide_banner", "-progress", "pipe:1", "-nostats", *[str(a) for a in args]]
    start = time.monotonic()
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=no_window_flags(),
        )
    except OSError as exc:
        raise StudioError("ffmpeg_failed", f"FFmpeg를 실행하지 못했습니다: {exc}") from exc
    _assign_to_job(proc)

    stderr_lines: list[str] = []
    progress_block: list[str] = []
    latest = {"t": None}

    def read_stderr() -> None:
        assert proc.stderr is not None
        for raw in proc.stderr:
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            stderr_lines.append(line)
            if on_stderr_line:
                try:
                    on_stderr_line(line)
                except Exception:  # noqa: BLE001
                    log.warning("stderr callback failed", exc_info=True)

    def read_stdout() -> None:
        assert proc.stdout is not None
        for raw in proc.stdout:
            line = raw.decode("utf-8", "replace").strip()
            progress_block.append(line)
            if line.startswith("progress="):
                info = parse_progress(progress_block)
                progress_block.clear()
                if info["out_time"] is not None:
                    latest["t"] = info["out_time"]

    t_err = threading.Thread(target=read_stderr, daemon=True)
    t_out = threading.Thread(target=read_stdout, daemon=True)
    t_err.start()
    t_out.start()

    cancelled = False
    last_t = None
    while True:
        try:
            proc.wait(timeout=poll_interval)
            break
        except subprocess.TimeoutExpired:
            pass
        if should_cancel and should_cancel():
            cancelled = True
            try:  # polite stop first ("q" on stdin), then terminate/kill
                assert proc.stdin is not None
                proc.stdin.write(b"q")
                proc.stdin.flush()
                proc.wait(timeout=2)
            except Exception:  # noqa: BLE001
                terminate_process(proc)
            break
        t = latest["t"]
        if on_progress and expected_duration and t is not None and t != last_t:
            last_t = t
            on_progress(max(0.0, min(1.0, t / expected_duration)))
    if proc.poll() is None:
        terminate_process(proc)
    try:
        if proc.stdin:
            proc.stdin.close()
    except OSError:
        pass
    t_err.join(timeout=5)
    t_out.join(timeout=5)
    elapsed = time.monotonic() - start
    if cancelled:
        raise Cancelled()
    if proc.returncode != 0:
        tail = "\n".join(stderr_lines[-15:])
        raise StudioError("ffmpeg_failed", f"FFmpeg 실행이 실패했습니다(종료 코드 {proc.returncode}).\n{tail}",
                          "작업 로그(jobs/<job_id>.log)에서 전체 FFmpeg 출력을 확인하세요.")
    if on_progress and expected_duration:
        on_progress(1.0)
    return FfmpegRun(returncode=proc.returncode, stderr_lines=stderr_lines, elapsed=elapsed)


if __name__ == "__main__":  # manual check: python -m studio.ffmpeg
    pair = discover_ffmpeg()
    print(pair, file=sys.stderr)
