"""Fake `long` engine core for tests (same public names and parameter names as long/app/core.py).
Behaviour switches (environment): FAKE_LONG_SLOW=1 -> run_concat_copy waits (for cancel tests),
FAKE_LONG_FAIL=1 -> BuildError, FAKE_LONG_DISK_FULL=1 -> enough_disk_space reports too little."""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Callable, Sequence


@dataclass(frozen=True)
class VideoInfo:
    path: Path
    duration: float
    size: int
    width: int
    height: int
    fps: float
    video_codec: str
    audio_codec: str


@dataclass(frozen=True)
class BuildPlan:
    sequence: tuple
    expected_duration: float
    expected_size: int
    cycles: int
    trim_to: float | None
    mode: str


@dataclass(frozen=True)
class BuildResult:
    output: Path
    duration: float
    size: int
    elapsed: float


class BuildCancelled(RuntimeError):
    pass


class BuildError(RuntimeError):
    pass


def target_seconds(hours: int, minutes: int) -> int:
    total = hours * 3600 + minutes * 60
    if total <= 0 or total > 12 * 3600 or minutes > 59:
        raise ValueError("시간 입력값이 올바르지 않습니다.")
    return total


def probe_video(path: Path, ffprobe: Path) -> VideoInfo:
    cp = subprocess.run([str(ffprobe), "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
                        capture_output=True, check=False)
    if cp.returncode != 0:
        raise BuildError(f"영상 정보를 읽을 수 없습니다: {Path(path).name}")
    data = json.loads(cp.stdout.decode("utf-8"))
    v = next(s for s in data["streams"] if s["codec_type"] == "video")
    a = next((s for s in data["streams"] if s["codec_type"] == "audio"), {})
    n, d = v.get("r_frame_rate", "30/1").split("/")
    return VideoInfo(Path(path), float(data["format"]["duration"]), Path(path).stat().st_size, int(v["width"]),
                     int(v["height"]), float(n) / float(d), v["codec_name"], a.get("codec_name", ""))


def strict_copy_compatibility(infos: Sequence[VideoInfo]) -> tuple[bool, str]:
    base = infos[0]
    for o in infos[1:]:
        if (o.width, o.height, o.video_codec, o.audio_codec) != (base.width, base.height, base.video_codec,
                                                                 base.audio_codec):
            return False, f"규격이 서로 다릅니다: {base.path.name} / {o.path.name}"
    return True, "모든 SET이 무손실 연결 규격과 호환됩니다."


def build_round_plan(infos: Sequence[VideoInfo], rounds: int) -> BuildPlan:
    if rounds < 1 or rounds > 100:
        raise ValueError("회차는 1~100회까지 선택할 수 있습니다.")
    seq = tuple(x.path for _ in range(rounds) for x in infos)
    return BuildPlan(seq, sum(x.duration for x in infos) * rounds, sum(x.size for x in infos) * rounds, rounds,
                     None, "rounds")


def build_time_plan(infos: Sequence[VideoInfo], target: float) -> BuildPlan:
    one = sum(x.duration for x in infos)
    cycles = max(1, math.ceil(target / one))
    seq = tuple(x.path for _ in range(cycles) for x in infos)
    return BuildPlan(seq, float(target), int(sum(x.size for x in infos) / one * target), cycles, float(target), "time")


def default_output_name_rounds(input_path: Path, rounds: int) -> str:
    return f"{Path(input_path).stem}_{rounds}R_FINAL.mp4"


def default_output_name_time(input_path: Path, hours: int, minutes: int) -> str:
    return f"{Path(input_path).stem}_{hours}H{minutes:02d}M_FINAL.mp4" if minutes else f"{Path(input_path).stem}_{hours}H_FINAL.mp4"


def enough_disk_space(output_dir: Path, expected_size: int) -> tuple[bool, int, int]:
    free = shutil.disk_usage(output_dir).free
    if os.environ.get("FAKE_LONG_DISK_FULL") == "1":
        free = 10
    return free >= expected_size, free, expected_size


def run_concat_copy(*, ffmpeg: Path, ffprobe: Path, infos: Sequence[VideoInfo], plan: BuildPlan, output: Path,
                    cancel_event: Event, progress_cb: Callable[[float, str], None] | None = None) -> BuildResult:
    output = Path(output)
    if output.exists():
        raise BuildError(f"출력 파일이 이미 존재합니다: {output.name}")
    if os.environ.get("FAKE_LONG_FAIL") == "1":
        raise BuildError("가짜 엔진 실패: FFmpeg 무손실 연결에 실패했습니다.")
    part = output.with_name(output.name + ".part.mp4")
    lst = output.with_name(output.name + ".concat.txt")
    t0 = time.monotonic()
    try:
        part.write_bytes(b"")
        if os.environ.get("FAKE_LONG_SLOW") == "1":
            for i in range(600):
                if cancel_event.is_set():
                    raise BuildCancelled("사용자가 작업을 중지했습니다.")
                if progress_cb:
                    progress_cb(min(0.9, i / 600), "느린 가짜 연결")
                time.sleep(0.1)
        lst.write_text("".join(f"file '{Path(p).resolve().as_posix()}'\n" for p in plan.sequence), encoding="utf-8")
        cmd = [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
               "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy"]
        if plan.trim_to is not None:
            cmd += ["-t", f"{plan.trim_to:.3f}"]
        cmd += ["-f", "mp4", str(part)]
        cp = subprocess.run(cmd, capture_output=True, check=False)
        if cp.returncode != 0:
            raise BuildError("FFmpeg 무손실 연결에 실패했습니다.\n" + cp.stderr.decode("utf-8", "replace")[-500:])
        if progress_cb:
            progress_cb(0.5, "연결 중")
            progress_cb(0.997, "검증 중")
        info = probe_video(part, ffprobe)
        os.replace(part, output)
        if progress_cb:
            progress_cb(1.0, "완료")
        return BuildResult(output, info.duration, output.stat().st_size, time.monotonic() - t0)
    finally:
        for p in (part, lst):
            if p.exists():
                p.unlink()
