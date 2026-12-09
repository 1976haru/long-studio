"""Encoder arguments (S03 part G)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from .. import ffmpeg as ff

VIDEO_ARGS = {
    ("x264", "standard"): ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"],
    ("x264", "high"): ["-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p"],
    ("nvenc", "standard"): ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "19", "-b:v", "0",
                            "-pix_fmt", "yuv420p"],
    ("nvenc", "high"): ["-c:v", "h264_nvenc", "-preset", "p7", "-rc", "vbr", "-cq", "18", "-b:v", "0",
                        "-pix_fmt", "yuv420p"],
}
QUALITIES = ("standard", "high")
ENCODERS = ("auto", "x264", "nvenc")
_COLOR_FLAGS = (("color_primaries", "-color_primaries"), ("color_transfer", "-color_trc"),
                ("color_space", "-colorspace"), ("color_range", "-color_range"))
_SKIP = {"", "unknown", "reserved", "unspecified", None}
HDR_TRC = {"smpte2084", "arib-std-b67"}


def video_encode_args(encoder: str, quality: str, probe: dict) -> list[str]:
    """`encoder` is the concrete one (x264|nvenc). Colour tags of the source are kept."""
    try:
        args = list(VIDEO_ARGS[(encoder, quality)])
    except KeyError:
        raise ValueError(f"unknown encoder/quality: {encoder}/{quality}") from None
    for key, flag in _COLOR_FLAGS:
        val = probe.get(key)
        if val not in _SKIP:
            args += [flag, str(val)]
    return args


def audio_encode_args(probe: dict) -> list[str]:
    if not probe.get("has_audio"):
        return ["-an"]
    if (probe.get("acodec") or "").lower() == "aac":
        return ["-c:a", "copy"]
    return ["-c:a", "aac", "-b:a", "192k"]


def pick_encoder(requested: str, nvenc_available: bool) -> tuple[str, list[str]]:
    """(concrete encoder, warnings)."""
    if requested == "nvenc" and not nvenc_available:
        return "x264", ["NVENC를 사용할 수 없어 x264로 인코딩합니다."]
    if requested == "auto":
        return ("nvenc" if nvenc_available else "x264"), []
    return requested, []


def probe_color(ffprobe: Path, path: Path, timeout: float = 15.0) -> dict:
    """Colour fields of the first video stream (pix_fmt, color_*, bits)."""
    try:
        cp = ff.run_quick([str(ffprobe), "-v", "error", "-select_streams", "v:0", "-show_entries",
                           "stream=pix_fmt,color_space,color_transfer,color_primaries,color_range,"
                           "bits_per_raw_sample", "-of", "json", str(path)], timeout=timeout)
        streams = json.loads(cp.stdout.decode("utf-8", "replace") or "{}").get("streams") or []
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return {}
    return streams[0] if streams else {}


def color_warnings(color: dict) -> list[str]:
    pix = str(color.get("pix_fmt") or "")
    bits = str(color.get("bits_per_raw_sample") or "")
    if color.get("color_transfer") in HDR_TRC or any(x in pix for x in ("10", "12")) or bits in ("10", "12"):
        return ["원본이 10bit/HDR 영상입니다. 8bit SDR(yuv420p)로 인코딩하므로 색이 달라질 수 있습니다."]
    return []
