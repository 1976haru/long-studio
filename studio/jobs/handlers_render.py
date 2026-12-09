"""S03 job handlers: `render` (burn subtitles into the whole video) and `render_preview` (short clip)."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from .. import ffmpeg as ff
from .. import projects
from ..errors import StudioError
from ..logging_setup import get_logger
from ..paths import safe_name
from ..render import burn, encode, fontcheck
from .registry import JobContext, job_handler

log = get_logger("jobs")
PREVIEW_MAX_SEC = 30.0


def _encoder(ctx: JobContext, requested: str) -> tuple[str, list[str]]:
    nv = ff.detect_nvenc(ctx.settings) if requested in ("auto", "nvenc") else False
    return encode.pick_encoder(requested, nv)


def _check_output(ctx: JobContext, out: Path, expected: float, src_probe: dict) -> dict:
    info = ff.probe(out, ctx.ffprobe)
    tol = max(0.2, expected * 0.001)
    problems = []
    if abs(float(info.get("duration") or 0) - expected) > tol:
        problems.append(f"길이 차이 {abs(info['duration'] - expected):.3f}초(허용 {tol:.3f}초)")
    if info.get("vcodec") != "h264":
        problems.append(f"영상 코덱이 h264가 아님: {info.get('vcodec')}")
    if src_probe.get("has_audio") and not info.get("has_audio"):
        problems.append("원본에는 오디오가 있는데 출력에 없음")
    if problems:
        raise StudioError("ffmpeg_failed", "출력 검증 실패: " + "; ".join(problems))
    return info


def _run_burn(ctx: JobContext, *, start: float | None, duration: float | None, out: Path,
              progress_range: tuple[float, float]) -> dict[str, Any]:
    project = ctx.project or {}
    src = burn.source_path(project)
    p = ctx.params
    src_probe = (project.get("source") or {}).get("probe") or {}
    ctx.progress(0.01, "자막 검사·ASS 준비")
    prep = burn.prepare(project, p.get("style"), ctx.workdir, settings=ctx.settings, strict=True)
    ctx.check_cancel()
    color = encode.probe_color(ctx.ffprobe, src)
    enc, warnings = _encoder(ctx, p.get("encoder", "auto"))
    warnings = prep["warnings"] + warnings + encode.color_warnings(color)
    vargs = encode.video_encode_args(enc, p.get("quality", "standard"), color)
    aargs = encode.audio_encode_args(src_probe)
    part = ctx.register_temp(out.with_name(out.stem + ".part" + out.suffix))
    if start is None:
        expected = float(src_probe.get("duration") or 0)
        pre = ["-y", "-i", str(src)]
        vf = burn.subtitle_filter(burn.ASS_NAME, burn.FONTS_DIR)
        tail: list[str] = []
    else:
        total = float(src_probe.get("duration") or 0)
        expected = min(float(duration or 0), max(0.0, total - start)) if total else float(duration or 0)
        pre = ["-y", "-ss", f"{start:.3f}", "-i", str(src)]
        vf = burn.aligned_filter(start)
        tail = ["-t", f"{expected:.3f}"]
    args = [*pre, *tail, "-vf", vf, "-map", "0:v:0", "-map", "0:a:0?", *vargs, *aargs,
            "-movflags", "+faststart", "-fps_mode", "passthrough", str(part)]
    t0 = time.monotonic()
    try:
        run = ctx.run_ffmpeg(args, cwd=ctx.workdir, expected_duration=expected, progress_range=progress_range)
        problems = fontcheck.verify_fonts(run.stderr_lines, prep["faces"])
        burn.raise_on_font_problems(problems)
        warnings += [x["message"] for x in problems if x.get("severity") == "warning"]
        ctx.progress(progress_range[1], "출력 검증")
        info = _check_output(ctx, part, expected, src_probe)
    except BaseException:
        _remove(part)
        raise
    elapsed = time.monotonic() - t0
    os.replace(part, out)
    return {"prep": prep, "info": info, "elapsed": elapsed, "encoder": enc, "warnings": warnings,
            "font_check": fontcheck.summarize(problems, prep["faces"], run.stderr_lines), "expected": expected}


def _remove(p: Path) -> None:
    try:
        p.unlink()
    except FileNotFoundError:
        pass
    except OSError:
        log.warning("could not delete %s (worker cleanup will retry)", p, exc_info=True)


def _out_base(ctx: JobContext, style_name: str) -> str:
    project = ctx.project or {}
    name = ctx.params.get("out_name") or Path((project.get("source") or {}).get("path") or "video").stem
    return f"{safe_name(str(name), 80)}_{safe_name(style_name, 40)}"


@job_handler("render")
def handle_render(ctx: JobContext) -> dict:
    from ..subtitles import ass

    style_name = ass.load_style(ctx.params.get("style")).get("name") or "style"
    out_dir = projects.project_dir(ctx.job["project_id"], ctx.settings) / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    base = _out_base(ctx, style_name)
    out = out_dir / f"{base}.mp4"
    r = _run_burn(ctx, start=None, duration=None, out=out, progress_range=(0.03, 0.95))
    ctx.add_output("render", out)
    # side files: the exact ASS used + SRTs (YouTube CC per language, CapCut combined)
    ass_out = out_dir / f"{base}.ass"
    tmp = ass_out.with_name(ass_out.name + ".part")
    tmp.write_text(r["prep"]["ass_text"], encoding="utf-8", newline="\n")
    os.replace(tmp, ass_out)
    ctx.add_output("ass", ass_out)
    srts = write_srts(r["prep"]["doc"].get("segments") or [], r["prep"]["languages"], out_dir, base)
    for p in srts:
        ctx.add_output("srt", p)
    duration = float(r["info"].get("duration") or 0)
    ctx.progress(1.0, "완료")
    return {
        "output": out.as_posix(), "ass": ass_out.as_posix(), "srt": [p.as_posix() for p in srts],
        "duration": duration, "elapsed_sec": round(r["elapsed"], 2),
        "speed_x": round(duration / r["elapsed"], 2) if r["elapsed"] > 0 else None,
        "encoder": r["encoder"], "quality": ctx.params.get("quality", "standard"), "style": style_name,
        "font_check": r["font_check"], "warnings": r["warnings"][:30],
    }


def write_srts(segments: list[dict], languages: list[str], out_dir: Path, base: str) -> list[Path]:
    from ..subtitles import srt

    paths = []
    present = [lang for lang in languages
               if any(str((s.get("text") or {}).get(lang) or "").strip() for s in segments
                      if s.get("kind", "dialogue") == "dialogue")]
    for lang in present:
        paths.append(srt.write_srt(segments, [lang], out_dir / f"{base}.{lang}.srt"))
    if len(present) > 1:
        paths.append(srt.write_srt(segments, present, out_dir / f"{base}.{'_'.join(present)}.srt"))
    return paths


@job_handler("render_preview")
def handle_render_preview(ctx: JobContext) -> dict:
    from ..subtitles import ass

    p = ctx.params
    start = float(p.get("start", 0))
    duration = min(PREVIEW_MAX_SEC, float(p.get("duration", 15)))
    style_name = ass.load_style(p.get("style")).get("name") or "style"
    out_dir = projects.project_dir(ctx.job["project_id"], ctx.settings) / "out" / "preview"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{_out_base(ctx, style_name)}_{int(round(start * 1000)):09d}ms_clip.mp4"
    r = _run_burn(ctx, start=start, duration=duration, out=out, progress_range=(0.05, 0.95))
    ctx.add_output("preview", out)
    ctx.progress(1.0, "완료")
    return {"output": out.as_posix(), "start": start, "duration": float(r["info"].get("duration") or 0),
            "elapsed_sec": round(r["elapsed"], 2), "encoder": r["encoder"], "style": style_name,
            "alignment": "setpts_shift", "font_check": r["font_check"], "warnings": r["warnings"][:30]}
