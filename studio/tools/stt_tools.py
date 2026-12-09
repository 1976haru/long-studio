"""MCP entry points for speech recognition and subtitle drafting."""

import math
import os

from .. import projects
from ..errors import StudioError, tool_safe
from ..jobs import queue
from ..settings import load_settings, read_json
from ..stt import engine
from ..stt.segmenter import segment_words, transcript_words
from ..subtitles import model as subtitles


@tool_safe
def transcribe(project_id: str, language: str = "", model: str = "", overwrite: bool = False) -> dict:
    if language and language != "auto" and not subtitles.LANG_RE.fullmatch(language):
        raise StudioError("invalid_params", "언어 코드를 확인하세요.")
    projects.load_raw(project_id)
    if not os.environ.get("LONG_STUDIO_STT_FAKE") and not engine.available():
        raise StudioError("stt_unavailable", "음성인식 패키지가 없습니다.", "INSTALL_STT.bat을 실행하세요.")
    job = queue.enqueue("transcribe", {"language": language, "model": model, "overwrite": overwrite},
                        project_id=project_id)
    return {"ok": True, "job_id": job["id"], "status": job["status"], "message": "음성인식 작업을 등록했습니다."}


@tool_safe
def resegment(project_id: str, max_chars: int = 0, max_duration: float = 0, force: bool = False) -> dict:
    if max_chars < 0 or not math.isfinite(max_duration) or (max_duration and max_duration < 0.5):
        raise StudioError("invalid_params", "분할 한도를 확인하세요. 0은 기본값입니다.")
    project = projects.load_raw(project_id)
    path = projects.project_dir(project_id) / "transcript.json"
    if not path.is_file():
        raise StudioError("input_not_found", "음성인식 결과가 없습니다.", "transcribe 도구를 먼저 실행하세요.")
    value = read_json(path)
    duration = subtitles.source_duration(project)
    segments = segment_words(transcript_words(value["segments"]), value["language"], duration=duration,
                             max_chars=max_chars, max_duration=max_duration)
    subtitles.check_or_raise(segments, duration)

    def replace(doc):
        if doc.get("edited") and not force:
            raise StudioError("subtitle_edited", "사람이 편집한 자막이 있습니다.", "다시 나누려면 force를 지정하세요.")
        doc["segments"] = segments
        doc["edited"] = False

    doc, _ = subtitles.modify_doc(project_id, replace, mark_edited=False)
    return {"ok": True, "segments": len(segments), "revision": doc["revision"]}


@tool_safe
def romanize(project_id: str, overwrite: bool = False) -> dict:
    from ..stt.romanize import romanize_text

    project = projects.load_raw(project_id)

    def fill(doc):
        count = 0
        for segment in doc["segments"]:
            text = segment["text"]
            if text.get("ko") and (overwrite or not text.get("roman", "").strip()):
                text["roman"] = romanize_text(text["ko"])
                count += 1
        return count

    _, count = subtitles.modify_doc(project_id, fill, mark_edited=True)
    result = {"ok": True, "updated": count}
    if "roman" not in project["subtitle_languages"]:
        result["hint"] = '화면에 표시하려면 update_project의 subtitle_languages에 "roman"을 추가하세요.'
    return result


def status():
    return engine.status(load_settings())


def register(mcp):
    for fn, description in (
        (transcribe, "Queue word-timed speech recognition and subtitle drafting. Existing human edits are preserved unless overwrite is set."),
        (resegment, "Rebuild subtitle segments from word timestamps. Set force to replace a manually edited document."),
        (romanize, "Fill Korean subtitle romanization while preserving punctuation and non-Korean text."),
    ):
        mcp.tool(description=description)(fn)
