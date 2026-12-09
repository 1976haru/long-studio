"""Extract audio and save transcription without losing user edits."""

import time

from .. import paths, projects
from ..errors import StudioError
from ..settings import write_json_atomic
from ..stt import engine
from ..stt.segmenter import segment_words, transcript_words
from ..subtitles import model
from .registry import job_handler


@job_handler("transcribe")
def transcribe(ctx):
    started = time.monotonic()
    project = ctx.project
    project_id = project["id"]
    source = paths.resolve_input(project["source"]["path"], ctx.settings)
    duration = model.source_duration(project)
    if not duration or not project["source"]["probe"].get("has_audio"):
        raise StudioError("invalid_params", "음성인식할 오디오가 없습니다.")
    ctx.run_ffmpeg(["-i", str(source), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "audio.wav"],
                   cwd=ctx.workdir, expected_duration=duration, progress_range=(0, 0.1))
    language = ctx.params.get("language") or project["spoken_language"]
    segments, language, name, device, warnings = engine.recognize(
        ctx, language, ctx.params.get("model"), duration)
    subtitles = segment_words(transcript_words(segments), language, duration=duration)
    model.check_or_raise(subtitles, duration)
    folder = projects.project_dir(project_id, ctx.settings)
    transcript_path = folder / "transcript.json"
    subtitle_path = folder / "subtitle.json"
    overwrite = ctx.params.get("overwrite", False)
    ctx.check_cancel()

    def replace(doc):
        if doc.get("edited") and not overwrite:
            raise StudioError("subtitle_edited", "사람이 편집한 자막이 있습니다.")
        doc["segments"] = subtitles
        doc["edited"] = False

    write_json_atomic(transcript_path, {"schema": "transcript.v1", "language": language, "model": name,
                                       "created_at": projects.now_iso(), "segments": segments})
    try:
        model.modify_doc(project_id, replace, mark_edited=False)
    except StudioError as exc:
        if exc.code != "subtitle_edited":
            raise
        subtitle_path = folder / "subtitle.draft.json"
        write_json_atomic(subtitle_path, {**model.empty_doc(), "revision": 1, "segments": subtitles})
        warnings.append("subtitle_edited")
    elapsed = time.monotonic() - started
    return {"segments": len(segments), "subtitle_segments": len(subtitles), "language": language, "model": name,
            "device": device, "elapsed_sec": round(elapsed, 3), "speed_x": round(duration / elapsed, 2),
            "transcript_path": str(transcript_path), "subtitle_path": str(subtitle_path), "warnings": warnings}
