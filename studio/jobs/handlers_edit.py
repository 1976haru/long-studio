"""Workers for cut detection and edit rendering."""

import os
import re
import time

from .. import ffmpeg, paths, projects
from ..edit import cuts, edl, graph, remap
from ..errors import StudioError
from ..render import burn, encode, fontcheck
from ..settings import read_json, write_json_atomic
from ..subtitles import ass, model, srt
from .registry import job_handler


def load_plan(project_id, settings=None):
    path = projects.project_dir(project_id, settings) / "edl.json"
    return read_json(path) if path.is_file() else {"schema": "edl.v1", "keep": []}


@job_handler("suggest_cuts")
def suggest_cuts(ctx):
    project = ctx.project
    src = burn.source_path(project)
    duration = model.source_duration(project)
    folder = projects.project_dir(project["id"], ctx.settings)
    lines = []
    if project["source"]["probe"].get("has_audio"):
        run = ctx.run_ffmpeg(["-i", str(src), "-vn", "-af",
                              f"silencedetect=noise=-35dB:d={ctx.params['min_silence']}", "-f", "null", "-"],
                             cwd=ctx.workdir, expected_duration=duration, progress_range=(0, .9))
        lines = run.stderr_lines
    transcript = folder / "transcript.json"
    words = []
    if transcript.is_file():
        words = [w for segment in read_json(transcript)["segments"] for w in segment.get("words", [])]
    candidates = cuts.suggestions(lines, duration, words, ctx.params["fillers"])
    report = folder / "cut_candidates.json"
    keep_file = folder / "suggested_keep.json"
    ctx.check_cancel()
    write_json_atomic(report, candidates)
    write_json_atomic(keep_file, {"schema": "edl.v1", "keep": cuts.proposed_keep(candidates, duration)})
    return {"count": len(candidates), "total_sec": round(sum(c["end"] - c["start"] for c in candidates), 3),
            "candidates": sorted(candidates, key=lambda c: -c["confidence"])[:20],
            "candidates_path": str(report), "keep_path": str(keep_file)}


@job_handler("render_edit")
def render_edit(ctx):
    started = time.monotonic()
    project = ctx.project
    pid, params = project["id"], ctx.params
    source = burn.source_path(project)
    info = project["source"]["probe"]
    duration = info["duration"]
    plan = edl.normalize(params["plan"], duration, ctx.settings)
    keep = edl.effective_keep(plan, duration)
    assets = edl.media_info(plan, ctx.ffprobe)
    intro = assets.get("intro", {}).get("duration", 0)
    time_map = remap.build_map(keep, intro)
    main_end = time_map.intervals[-1]["output_end"]
    total = main_end + assets.get("outro", {}).get("duration", 0)
    limit = min(total, params["preview_seconds"] or total)
    languages = project["subtitle_languages"]
    segments = time_map.remap(model.load_doc(pid)["segments"], limit)
    subtitle = None
    faces = []
    warnings = []
    if params["burn_subtitles"]:
        extra = [
            {"start": intro + card["at"], "end": min(main_end, limit, intro + card["at"] + card["duration"]),
             "kind": "key", "text": {languages[0]: card["text"]}}
            for card in plan["title_cards"] if intro + card["at"] < min(main_end, limit)
        ]
        text, faces = ass.build_ass(segments, params["style"], languages, info["width"], info["height"],
                                    extra_events=extra, settings=ctx.settings)
        if segments or extra:
            burn.write_ass(ctx.workdir, text)
            burn.prepare_fonts(faces, ctx.workdir)
            subtitle = burn.subtitle_filter(burn.ASS_NAME, burn.FONTS_DIR)
    inputs, script, video, audio = graph.make_graph(plan, keep, source, info, assets, total, subtitle)
    (ctx.workdir / "graph.txt").write_text(script, encoding="utf-8")
    major = re.search(r"\b(\d+)\.", ffmpeg.ffmpeg_version(ctx.ffmpeg) or "")
    script_flag = "-/filter_complex" if major and int(major.group(1)) >= 7 else "-filter_complex_script"
    out_dir = paths.resolve_output_dir(pid, ctx.settings)
    name = paths.safe_name(params.get("out_name") or source.stem)
    output = paths.unique_path(out_dir, f"{name}_edit.mp4")
    partial = ctx.register_temp(output.with_suffix(".part.mp4"))
    encoder, enc_warnings = encode.pick_encoder(
        params["encoder"], params["encoder"] != "x264" and ffmpeg.detect_nvenc(ctx.settings))
    warnings.extend(enc_warnings)
    color = encode.probe_color(ctx.ffprobe, source)
    warnings.extend(encode.color_warnings(color))
    run = ctx.run_ffmpeg([*inputs, "-filter_complex_threads", "1", script_flag, "graph.txt",
                          "-map", f"[{video}]", "-map", f"[{audio}]", "-t", f"{limit:.6f}",
                          *encode.video_encode_args(encoder, params["quality"], color),
                          *encode.audio_encode_args({"has_audio": True, "acodec": ""}),
                          "-movflags", "+faststart", str(partial)],
                         cwd=ctx.workdir, expected_duration=limit, progress_range=(.05, .95))
    if faces:
        problems = fontcheck.verify_fonts(run.stderr_lines, faces)
        burn.raise_on_font_problems(problems)
        warnings.extend(p["message"] for p in problems if p["severity"] == "warning")
    actual = ffmpeg.probe(partial, ctx.ffprobe)
    tolerance = min(1, .04 * len(keep))
    if actual["vcodec"] != "h264" or abs(actual["duration"] - limit) > tolerance + 1e-6:
        raise StudioError("ffmpeg_failed", f"편집본 길이 검증 실패: {actual['duration']} / {limit:.3f}초")
    ctx.check_cancel()
    sidecars = []
    for language in languages:
        path = output.with_suffix(f".{language}.srt")
        temp = ctx.register_temp(ctx.workdir / path.name)
        srt.write_srt(segments, [language], temp)
        sidecars.append(("srt", temp, path))
    map_path = paths.unique_path(out_dir, "edit_map.json")
    temp_map = ctx.workdir / "edit_map.json"
    write_json_atomic(temp_map, {"intervals": time_map.intervals, "output_duration": limit})
    sidecars.append(("edit", temp_map, map_path))
    sidecars.append(("edit", partial, output))
    for kind, temp, path in sidecars:
        os.replace(temp, path)
        ctx.add_output(kind, path)
    elapsed = time.monotonic() - started
    return {"output": str(output), "edit_map": str(map_path), "duration": actual["duration"],
            "encoder": encoder, "elapsed_sec": elapsed, "speed_x": limit / elapsed, "warnings": warnings}
