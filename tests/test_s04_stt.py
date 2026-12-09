import pytest

from studio import projects
from studio.jobs import queue
from studio.jobs.registry import Cancelled
from studio.settings import write_json_atomic
from studio.stt import engine
from studio.stt.romanize import romanize_text
from studio.stt.segmenter import segment_words
from studio.subtitles.model import load_doc, modify_doc, validate_segments
from studio.tools import stt_tools


@pytest.mark.parametrize(("items", "language", "options", "expected"), [
    ([(0, 1, "Hello."), (1.1, 2, "Again")], "en", {}, ["Hello.", "Again"]),
    ([(0, 1, "Hello"), (1.7, 3, "Again")], "en", {}, ["Hello", "Again"]),
    ([(0, 2, "First"), (2.1, 4, "Second")], "en", {"max_duration": 3}, ["First", "Second"]),
    ([(0, 1, "First"), (1.1, 2, "Second")], "en", {"max_chars": 7}, ["First", "Second"]),
    ([(0, 1, "Unbreakable")], "en", {"max_chars": 5}, ["Unbreakable"]),
    ([(0, 0.25, "Hi")], "en", {}, ["Hi"]),
    ([(0, 1, "Start."), (4.6, 5, "End")], "en", {}, ["Start. End"]),
    ([(0, 1, "Start."), (4.6, 5, "End")], "en", {"max_chars": 6}, ["Start."]),
    ([(0, 1, "一。"), (1.1, 2, "二")], "ja", {}, ["一。", "二"]),
    ([(0, 1, "日本"), (1.1, 2, "語")], "ja", {}, ["日本語"]),
    ([(0, 1, "안녕"), (1.1, 2, "친구")], "ko", {}, ["안녕 친구"]),
    ([], "ko", {}, []),
])
def test_segment_rules(items, language, options, expected):
    words = [dict(start=a, end=b, word=t) for a, b, t in items]
    result = segment_words(words, language, duration=5, **options)
    assert [segment["text"][language] for segment in result] == expected
    assert not validate_segments(result, 5)


def test_short_gap_and_duration():
    words = [dict(start=0, end=1, word="Hi."), dict(start=1.2, end=2.4, word="Again")]
    first, _ = segment_words(words, "en", duration=3)
    assert first["end"] == 1.16
    assert segment_words([dict(start=0, end=0.1, word="Hi")], "en", duration=2)[0]["end"] == 0.8


PAIRS = ("같이:gachi 국물:gungmul 신라:silla 좋다:jota 학교:hakgyo 해돋이:haedoji 낳지:nachi "
         "백마:baengma 종로:jongno 왕십리:wangsimni 알약:allyak 안녕하세요:annyeonghaseyo "
         "감사합니다:gamsahamnida 읽다:ikda 먹어요:meogeoyo 한국어:hangugeo 좋아요:joayo "
         "괜찮아요:gwaenchanayo 맛있어요:masisseoyo 천천히:cheoncheonhi")


def test_romanization():
    pairs = [entry.split(":") for entry in PAIRS.split()]
    assert sum(romanize_text(word) == expected for word, expected in pairs) >= 16
    assert romanize_text("같이, Test 42!") == "gachi, Test 42!"


def test_no_stt(studio_env, monkeypatch):
    monkeypatch.delenv("LONG_STUDIO_STT_FAKE", raising=False)
    monkeypatch.setattr(engine, "available", lambda: False)
    monkeypatch.setattr(projects, "load_raw", lambda _: {})
    assert stt_tools.transcribe("project")["code"] == "stt_unavailable"


def test_cancel_is_checked_between_segments():
    updates = []

    class Context:
        def check_cancel(self):
            if updates:
                raise Cancelled()

        def progress(self, value, message):
            updates.append(value)

    item = {"start": 0, "end": 1, "text": "hi"}
    with pytest.raises(Cancelled):
        engine._collect(Context(), [item, item], 2)
    assert updates == [0.525]


@pytest.mark.ffmpeg
def test_fake_stt_preserves_edits(studio_env, make_test_video, monkeypatch):
    source = make_test_video(studio_env.inbox / "강의 (테스트).mp4")
    pid = projects.create(str(source), "강의")["id"]
    fake = studio_env.inbox / "words.json"
    write_json_atomic(fake, {"schema": "transcript.v1", "language": "ko", "model": "fixture",
                             "segments": [{"start": 0, "end": 1, "text": "  안녕하세요  ",
                                           "words": [{"start": 0, "end": 1, "word": " 안녕하세요 ", "prob": 0.9}]}]})
    monkeypatch.setenv("LONG_STUDIO_STT_FAKE", str(fake))

    def run():
        queued = stt_tools.transcribe(pid)
        assert queued["ok"], queued
        job = queue.wait(queued["job_id"], 30)
        assert job["status"] == "done", job
        return job["result"]

    assert run()["device"] == "fake"
    assert load_doc(pid)["segments"][0]["text"] == {"ko": "안녕하세요"}
    modify_doc(pid, lambda doc: doc["segments"][0]["text"].update(en="Manual"), mark_edited=True)
    before = load_doc(pid)
    result = run()
    assert result["warnings"] == ["subtitle_edited"]
    assert result["subtitle_path"].endswith("subtitle.draft.json")
    assert load_doc(pid) == before
    assert stt_tools.resegment(pid)["code"] == "subtitle_edited"
