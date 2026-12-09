"""Preview frames with burned subtitles (S03 part F).

Time alignment: method (b) — `-ss T -i src -vf "setpts=PTS+T/TB,subtitles=...,setpts=PTS-STARTPTS"`
(fast input seeking, subtitle timing in source time). Proven by tests/test_s03_render.py::test_sync_*.
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

from .. import ffmpeg as ff
from .. import projects
from ..errors import StudioError
from ..settings import Settings, load_settings
from . import burn, fontcheck

FRAME_TIMEOUT = 6.0
TOTAL_BUDGET = 25.0
MAX_FRAMES = 8
MAX_IMAGES = 4
JPEG_WIDTH = 960
JPEG_MAX_BYTES = 150 * 1024


def pick_times(segments: list[dict], duration: float, count: int) -> list[float]:
    """Middle times of the segments with the longest text, one per equal slice of the document."""
    count = max(1, min(MAX_FRAMES, int(count)))
    segs = sorted((s for s in segments if any(str(v).strip() for v in (s.get("text") or {}).values())),
                  key=lambda s: (s["start"], s["end"]))
    if not segs:
        d = max(0.0, float(duration or 0))
        return [round(d * (i + 1) / (count + 1), 3) for i in range(count)]
    n = min(count, len(segs))
    times = []
    for i in range(n):
        chunk = segs[i * len(segs) // n:(i + 1) * len(segs) // n]
        best = max(chunk, key=lambda s: sum(len(str(v)) for v in (s.get("text") or {}).values()))
        times.append(round((float(best["start"]) + float(best["end"])) / 2, 3))
    return sorted(times)


def frame_args(src: Path, t: float, out_name: str) -> list[str]:
    return ["-hide_banner", "-y", "-ss", f"{t:.3f}", "-i", str(src), "-vf", burn.aligned_filter(t),
            "-frames:v", "1", "-update", "1", out_name]


def to_jpeg(png: Path, width: int = JPEG_WIDTH, max_bytes: int = JPEG_MAX_BYTES) -> bytes:
    from PIL import Image

    with Image.open(png) as im:
        im = im.convert("RGB")
        if im.width > width:
            im = im.resize((width, max(1, round(im.height * width / im.width))), Image.LANCZOS)
        for q in (85, 78, 70, 62, 55, 48, 40, 32):
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=q, optimize=True)
            if buf.tell() <= max_bytes:
                return buf.getvalue()
        im = im.resize((im.width * 3 // 4, im.height * 3 // 4), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=40, optimize=True)
        return buf.getvalue()


def preview_frames(project_id: str, style: Any, times: list[float] | None = None, count: int = 4,
                   settings: Settings | None = None) -> dict:
    """Render PNG frames (original size) into `out/preview/`. Returns
    {"frames": [{"time", "png"}], "jpegs": [bytes], "warnings", "font_check"}."""
    s = settings or load_settings()
    project = projects.load_raw(project_id, s)
    src = burn.source_path(project)
    ffmpeg_exe, _ = ff.require_ffmpeg(s)
    duration = float(((project.get("source") or {}).get("probe") or {}).get("duration") or 0)
    pdir = projects.project_dir(project_id, s)
    work = pdir / "work" / f"preview-{uuid.uuid4().hex[:8]}"
    t0 = time.monotonic()
    try:
        prep = burn.prepare(project, style, work, settings=s, strict=False)
        segs = prep["doc"].get("segments") or []
        if times:
            try:
                tlist = [round(float(t), 3) for t in times][:MAX_FRAMES]
            except (TypeError, ValueError):
                raise StudioError("invalid_params", "times는 초 단위 숫자 목록이어야 합니다.") from None
            bad = [t for t in tlist if t < 0 or (duration and t >= duration)]
            if bad:
                raise StudioError("invalid_params", f"영상 길이({duration:.2f}초) 밖의 시간: {bad}")
        else:
            tlist = pick_times(segs, duration, count)
        out_dir = pdir / "out" / "preview"
        out_dir.mkdir(parents=True, exist_ok=True)
        warnings = list(prep["warnings"])
        frames: list[dict] = []
        all_lines: list[str] = []
        for t in tlist:
            left = TOTAL_BUDGET - (time.monotonic() - t0)
            if left < 1.0:
                warnings.append(f"시간 제한(25초)으로 {len(frames)}장만 만들었습니다.")
                break
            tmp_name = f"frame_{int(round(t * 1000)):09d}.png"
            try:
                cp = ff.run_quick([str(ffmpeg_exe), *frame_args(src, t, tmp_name)],
                                  timeout=min(FRAME_TIMEOUT, left), cwd=work)
            except subprocess.TimeoutExpired:
                raise StudioError("ffmpeg_failed", f"{t:.3f}초 프레임이 {FRAME_TIMEOUT:.0f}초 안에 끝나지 않았습니다.",
                                  "원본이 매우 큰 해상도이거나 디스크가 느릴 수 있습니다.") from None
            lines = cp.stderr.decode("utf-8", "replace").splitlines()
            all_lines += lines
            if cp.returncode != 0 or not (work / tmp_name).exists():
                tail = "\n".join(lines[-12:])
                raise StudioError("ffmpeg_failed", f"{t:.3f}초 미리보기 프레임을 만들지 못했습니다.\n{tail}")
            frames.append({"time": t, "tmp": work / tmp_name})
        problems = fontcheck.verify_fonts(all_lines, prep["faces"]) if frames else []
        burn.raise_on_font_problems(problems)  # nothing has been copied to out/ yet
        warnings += [p["message"] for p in problems if p.get("severity") == "warning"]
        style_name = prep["style_name"]
        result_frames = []
        for fr in frames:
            final = out_dir / f"{style_name}_{int(round(fr['time'] * 1000)):09d}ms.png"
            part = final.with_name(final.name + ".part")
            shutil.copyfile(fr["tmp"], part)
            os.replace(part, final)
            result_frames.append({"time": fr["time"], "png": final.as_posix()})
        jpegs = [to_jpeg(Path(f["png"])) for f in result_frames[:MAX_IMAGES]]
        return {"frames": result_frames, "jpegs": jpegs, "warnings": warnings,
                "font_check": fontcheck.summarize(problems, prep["faces"], all_lines),
                "elapsed_sec": round(time.monotonic() - t0, 2), "alignment": "setpts_shift"}
    finally:
        shutil.rmtree(work, ignore_errors=True)
