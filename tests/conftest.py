"""Shared fixtures for Long Studio tests.

- `studio_env`: isolated settings (temp data_root / exports_root / input_roots with Korean,
  spaces and parentheses in the path) via LONG_STUDIO_SETTINGS. Workers started by a test
  inherit the variable, so they use the same isolated folders; they are stopped on teardown.
- markers: `ffmpeg` (skipped without FFmpeg), `windows` (skipped elsewhere),
  `slow` (skipped unless LONG_STUDIO_SLOW=1).
- `make_test_video(path, seconds, size)`: lavfi testsrc2 + sine -> H.264/AAC MP4.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from studio.settings import SETTINGS_ENV, Settings, _merge_defaults  # noqa: E402


def _discover_ffmpeg() -> tuple[Path, Path] | None:
    from studio import ffmpeg

    s = Settings(raw=_merge_defaults({}), path=REPO / "settings.json")
    return ffmpeg.discover_ffmpeg(s, remember=False)


# LONG_STUDIO_TEST_NO_FFMPEG=1 simulates a PC without FFmpeg (used by the Windows CI job).
FFMPEG_PAIR = None if os.environ.get("LONG_STUDIO_TEST_NO_FFMPEG") == "1" else _discover_ffmpeg()
HAS_FFMPEG = FFMPEG_PAIR is not None
IS_WINDOWS = os.name == "nt"


def pytest_collection_modifyitems(config, items):
    skip_ff = pytest.mark.skip(reason="FFmpeg/ffprobe not found")
    skip_win = pytest.mark.skip(reason="Windows only")
    skip_slow = pytest.mark.skip(reason="slow test: set LONG_STUDIO_SLOW=1")
    for item in items:
        if "ffmpeg" in item.keywords and not HAS_FFMPEG:
            item.add_marker(skip_ff)
        if "windows" in item.keywords and not IS_WINDOWS:
            item.add_marker(skip_win)
        if "slow" in item.keywords and os.environ.get("LONG_STUDIO_SLOW") != "1":
            item.add_marker(skip_slow)


@dataclass
class StudioEnv:
    root: Path
    data: Path
    exports: Path
    inbox: Path
    fonts: Path
    settings_file: Path

    def settings(self):
        from studio.settings import load_settings

        return load_settings()


def _stop_worker(env: StudioEnv) -> None:
    from studio.jobs import worker

    s = env.settings()
    info = worker.read_info(s)
    if not info:
        return
    pid = int(info.get("pid") or 0)
    if not worker.pid_alive(pid):
        return
    worker.request_stop(s, now=True)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and worker.pid_alive(pid):
        time.sleep(0.2)
    if worker.pid_alive(pid):
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
        time.sleep(0.5)


@pytest.fixture
def studio_env(tmp_path, monkeypatch):
    root = tmp_path / "ls env (테스트)"
    data = root / "data"
    exports = root / "내보내기 exports"
    inbox = root / "입력 폴더 (1)"
    fonts = root / "fonts"
    for d in (data, exports, inbox, fonts):
        d.mkdir(parents=True)
    cfg = _merge_defaults({
        "data_root": str(data),
        "exports_root": str(exports),
        "input_roots": [str(inbox)],
        "font_dirs": [str(fonts)],
        "include_system_fonts": False,
        "ffmpeg_path": str(FFMPEG_PAIR[0]) if FFMPEG_PAIR else "",
        "prevent_sleep": False,
    })
    sf = root / "settings.json"
    sf.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    monkeypatch.setenv(SETTINGS_ENV, str(sf))
    monkeypatch.setenv("LONG_STUDIO_WORKER_IDLE_SEC", "120")
    env = StudioEnv(root, data, exports, inbox, fonts, sf)
    yield env
    _stop_worker(env)


def _make_video(path: Path, seconds: float = 2.0, size: str = "320x240") -> Path:
    assert FFMPEG_PAIR, "ffmpeg required"
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [str(FFMPEG_PAIR[0]), "-hide_banner", "-loglevel", "error", "-y",
           "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=30",
           "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
           "-t", f"{seconds}", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-shortest", path.name]
    cp = subprocess.run(cmd, cwd=str(path.parent), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE, timeout=60,
                        creationflags=0x08000000 if IS_WINDOWS else 0)
    assert cp.returncode == 0, cp.stderr.decode("utf-8", "replace")
    return path


@pytest.fixture
def make_test_video():
    return _make_video


def wait_until(pred, timeout: float, interval: float = 0.2):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = pred()
        if last:
            return last
        time.sleep(interval)
    return pred()
