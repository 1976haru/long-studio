"""S06 job handlers: `playlist` (long engine), `shorts_highlights` / `short` / `shorts_batch` (shorts engine)."""

from __future__ import annotations

from pathlib import Path

from ..engines import long_bridge, shorts_bridge
from ..errors import StudioError
from ..paths import resolve_output_dir, safe_name, unique_path
from .registry import JobContext, job_handler


@job_handler("playlist")
def handle_playlist(ctx: JobContext) -> dict:
    out_dir = Path(ctx.params["output_dir"]) if ctx.params.get("output_dir") else None
    res = long_bridge.build(ctx, output_dir=out_dir)
    ctx.add_output("render", Path(res["output"]))
    ctx.progress(1.0, "완료")
    return res


@job_handler("shorts_highlights")
def handle_shorts_highlights(ctx: JobContext) -> dict:
    p = ctx.params
    res = shorts_bridge.run(ctx, ["analyze", "--audio", str(p["audio"]), "--duration", f"{float(p.get('duration', 45)):g}"])
    ctx.progress(1.0, "완료")
    return res


@job_handler("short")
def handle_short(ctx: JobContext) -> dict:
    p = dict(ctx.params)
    out_dir = Path(p.pop("output_dir")) if p.get("output_dir") else resolve_output_dir(None, ctx.settings)
    stem = safe_name(p.pop("out_name", "") or Path(p["audio"]).stem + "_short", 80).removesuffix(".mp4")
    output = unique_path(out_dir, f"{stem}.mp4")
    ctx.register_temp(output.with_name(output.name + ".part.mp4"))
    job = {"schema": shorts_bridge.JOB_SCHEMA, **p, "output": str(output),
           "use_nvenc": shorts_bridge.use_nvenc_default(p.get("use_nvenc"), ctx.settings)}
    job_path = shorts_bridge.write_job(ctx.workdir, "short_job.json", job)
    res = shorts_bridge.run(ctx, ["render", "--job", str(job_path)])
    out = Path(str(res.get("output") or ""))
    if not out.is_file():
        raise StudioError("engine_failed", f"shorts 결과 파일이 없습니다: {out}")
    ctx.add_output("render", out)
    ctx.progress(1.0, "완료")
    return res


@job_handler("shorts_batch")
def handle_shorts_batch(ctx: JobContext) -> dict:
    p = dict(ctx.params)
    out_dir = Path(p.pop("output_dir")) if p.get("output_dir") else resolve_output_dir(None, ctx.settings) / "shorts"
    out_dir.mkdir(parents=True, exist_ok=True)
    job = {"schema": shorts_bridge.BATCH_SCHEMA, **{k: v for k, v in p.items() if v not in (None, "", [])},
           "output_dir": str(out_dir), "use_nvenc": shorts_bridge.use_nvenc_default(p.get("use_nvenc"), ctx.settings)}
    job_path = shorts_bridge.write_job(ctx.workdir, "shorts_batch.json", job)
    res = shorts_bridge.run(ctx, ["batch", "--job", str(job_path)])
    for it in res.get("items") or []:
        if it.get("ok") and not it.get("skipped") and it.get("output"):
            ctx.add_output("render", Path(it["output"]))
    if res.get("failed"):
        res.setdefault("warnings", []).append(f"{res['failed']}개 곡이 실패했습니다(CSV: {res.get('csv')}).")
    ctx.progress(1.0, "완료")
    return res
