"""Core job handlers (S01): `selftest`."""

from __future__ import annotations

import os
from datetime import datetime

from .. import ffmpeg as ff
from ..errors import StudioError
from ..paths import resolve_output_dir, unique_path
from .registry import JobContext, job_handler

ENCODERS = ("auto", "nvenc", "x264")


def pick_encoder(requested: str, ctx: JobContext) -> str:
    enc = requested or "auto"
    if enc == "auto":
        enc = str(ctx.settings.get("encoder", "auto") or "auto")
    if enc == "auto":
        enc = "nvenc" if ff.detect_nvenc(ctx.settings) else "x264"
    return enc


def validate_selftest_params(params: dict) -> dict:
    try:
        duration = float(params.get("duration", 2))
    except (TypeError, ValueError):
        raise StudioError("invalid_params", "duration은 숫자(초)여야 합니다.") from None
    if not 1 <= duration <= 120:
        raise StudioError("invalid_params", f"duration은 1~120초여야 합니다: {duration}")
    encoder = params.get("encoder", "auto") or "auto"
    if encoder not in ENCODERS:
        raise StudioError("invalid_params", f"encoder는 {', '.join(ENCODERS)} 중 하나여야 합니다: {encoder}")
    # realtime=True reads the synthetic input at 1x speed (-re). Used by tests that need a
    # job that lasts a predictable amount of time (cancel / detach checks).
    return {"duration": duration, "encoder": encoder, "realtime": bool(params.get("realtime", False))}


@job_handler("selftest")
def handle_selftest(ctx: JobContext) -> dict:
    p = validate_selftest_params(ctx.params)
    duration = p["duration"]
    encoder = pick_encoder(p["encoder"], ctx)
    ctx.progress(0.01, f"테스트 영상 렌더 중 ({encoder})")

    out_dir = resolve_output_dir(None, ctx.settings)
    final = unique_path(out_dir, f"selftest_{datetime.now():%H%M%S}.mp4")
    part = final.with_name(final.stem + ".part.mp4")
    ctx.register_temp(part)

    if encoder == "nvenc":
        vcodec = ["-c:v", "h264_nvenc", "-preset", "p4", "-b:v", "4M"]
    else:
        vcodec = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23"]
    re_flag = ["-re"] if p["realtime"] else []
    args = [
        "-y",
        *re_flag, "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30",
        *re_flag, "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
        "-t", f"{duration:.3f}",
        *vcodec, "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart",
        part.name,  # relative to cwd (AGENTS.md rule 7)
    ]
    run = ctx.run_ffmpeg(args, cwd=out_dir, expected_duration=duration, progress_range=(0.02, 0.9))
    ctx.check_cancel()

    ctx.progress(0.92, "출력 검증 중")
    info = ff.probe(part, ctx.ffprobe)
    problems = []
    if abs(info["duration"] - duration) > 0.1:
        problems.append(f"길이 {info['duration']}초 (기대 {duration}초 ±0.1)")
    if info["vcodec"] != "h264":
        problems.append(f"영상 코덱 {info['vcodec']} (기대 h264)")
    if info["acodec"] != "aac":
        problems.append(f"음성 코덱 {info['acodec']} (기대 aac)")
    if problems:
        raise StudioError("ffmpeg_failed", "테스트 영상 검증 실패: " + ", ".join(problems))
    os.replace(part, final)
    ctx.add_output("render", final)
    ctx.progress(1.0, "완료")
    return {
        "encoder": encoder,
        "duration": info["duration"],
        "probe": info,
        "elapsed_sec": round(run.elapsed, 3),
        "path": final.as_posix(),
    }
