"""S03 part A/I-1,2,10: subtitle document tools (no FFmpeg needed)."""

from __future__ import annotations

import json

import pytest
from test_s03_helpers import fake_project

from studio.subtitles import model
from studio.tools import subtitle_tools as st


def _seg(start, end, ko="", en="", kind="dialogue", sid=None):
    d = {"start": start, "end": end, "kind": kind, "text": {}}
    if ko:
        d["text"]["ko"] = ko
    if en:
        d["text"]["en"] = en
    if sid:
        d["id"] = sid
    return d


@pytest.fixture
def proj(studio_env):
    return fake_project(studio_env, duration=600.0)


def test_add_get_page_and_ids(proj):
    pid = proj["id"]
    r = st.add_segments(pid, [_seg(i * 2, i * 2 + 1.5, ko=f"문장 {i}", en=f"line {i}") for i in range(50)])
    assert r["ok"] and r["added"][0] == "s0001" and r["added"][-1] == "s0050"
    p1 = st.get_segments(pid, 0, 40)
    assert p1["total"] == 50 and len(p1["segments"]) == 40 and p1["next_offset"] == 40
    p2 = st.get_segments(pid, 40, 40)
    assert len(p2["segments"]) == 10 and p2["next_offset"] is None
    only_en = st.get_segments(pid, 0, 5, ["en"])
    assert all(set(s["text"]) == {"en"} for s in only_en["segments"])
    assert st.get_segments(pid, 0, 61)["code"] == "invalid_params"
    r = st.add_segments(pid, [_seg(200, 201, ko="새 구간")])
    assert r["added"] == ["s0051"]
    doc = model.load_doc(pid)
    assert doc["edited"] is True and doc["revision"] == 2


def test_update_merges_per_language_and_reports_not_found(proj):
    pid = proj["id"]
    st.add_segments(pid, [_seg(1, 3, ko="안녕하세요", en="Hello"), _seg(4, 6, ko="감사합니다")])
    r = st.update_segments(pid, [{"id": "s0001", "text": {"roman": "annyeonghaseyo"}},
                                 {"id": "s0002", "text": {"en": "Thank you"}, "end": 6.5},
                                 {"id": "s0999", "text": {"en": "x"}}])
    assert r["ok"] and r["updated"] == 2 and r["not_found"] == ["s0999"]
    segs = {s["id"]: s for s in model.load_doc(pid)["segments"]}
    assert segs["s0001"]["text"] == {"ko": "안녕하세요", "en": "Hello", "roman": "annyeonghaseyo"}
    assert segs["s0002"]["text"] == {"ko": "감사합니다", "en": "Thank you"} and segs["s0002"]["end"] == 6.5
    # empty string removes one language only
    st.update_segments(pid, [{"id": "s0001", "text": {"roman": ""}}])
    assert model.load_doc(pid)["segments"][0]["text"] == {"ko": "안녕하세요", "en": "Hello"}


def test_delete_segments(proj):
    pid = proj["id"]
    st.add_segments(pid, [_seg(1, 2), _seg(3, 4), _seg(5, 6)])
    r = st.delete_segments(pid, ["s0002", "s0007"])
    assert r["deleted"] == ["s0002"] and r["not_found"] == ["s0007"] and r["total"] == 2


def test_small_overlap_is_fixed_large_is_rejected(proj):
    pid = proj["id"]
    r = st.add_segments(pid, [_seg(10, 12.3, ko="가"), _seg(12.0, 14, ko="나")])
    assert r["ok"] and any("s0001" in w for w in r["warnings"])
    segs = model.load_doc(pid)["segments"]
    assert segs[0]["end"] == pytest.approx(11.96)  # next start - 0.04
    rev = model.load_doc(pid)["revision"]
    bad = st.add_segments(pid, [_seg(20, 25, ko="다"), _seg(24.0, 26, ko="라")])  # 1.0 s overlap
    assert bad["ok"] is False and bad["code"] == "subtitle_invalid"
    assert model.load_doc(pid)["revision"] == rev  # nothing saved
    # key/note may overlap dialogue and each other
    assert st.add_segments(pid, [_seg(10, 14, ko="카드", kind="key"), _seg(11, 13, ko="메모", kind="note")])["ok"]


def test_rules_time_range_length_kind(proj):
    pid = proj["id"]
    assert st.add_segments(pid, [_seg(5, 5.3, ko="짧음")])["code"] == "subtitle_invalid"
    assert st.add_segments(pid, [_seg(599, 601, ko="범위 밖")])["code"] == "subtitle_invalid"
    assert st.add_segments(pid, [_seg(599, 600.04, ko="허용 오차")])["ok"]
    assert st.add_segments(pid, [_seg(1, 2, kind="title")])["code"] == "invalid_params"
    issues = model.validate_segments([{"id": "s0001", "start": 1, "end": 2, "kind": "dialogue", "text": {}},
                                      {"id": "s0001", "start": 3, "end": 2, "kind": "dialogue", "text": {}}], 10)
    assert {i["type"] for i in issues} >= {"duplicate_id", "bad_time"}


def test_times_rounded_to_ms(proj):
    pid = proj["id"]
    st.add_segments(pid, [_seg(1.23456, 2.98765, ko="가")])
    s = model.load_doc(pid)["segments"][0]
    assert (s["start"], s["end"]) == (1.235, 2.988)


def test_400_segments_pages_under_20kb(proj):
    pid = proj["id"]
    ko = "가나다라마바사아자차카타파하 한국어 문장입니다요"[:25]
    en = ("This is an English translation line of sixty characters, ok.")[:60]
    assert len(ko) == 25 and len(en) == 60
    segs = [{"id": f"s{i + 1:04d}", "start": i * 1.4, "end": i * 1.4 + 1.2, "kind": "dialogue",
             "text": {"ko": ko, "en": en}} for i in range(400)]
    model.save_doc(pid, {"segments": segs}, mark_edited=False)
    pages, off = 0, 0
    while off is not None:
        r = st.get_segments(pid, off, 40)
        size = len(json.dumps(r, ensure_ascii=False).encode("utf-8"))
        assert size <= 20 * 1024, size
        assert "truncated" not in r and len(r["segments"]) == 40
        pages += 1
        off = r["next_offset"]
    assert pages == 10


def test_long_multilingual_segments_keep_the_page_cursor_aligned(proj):
    pid = proj["id"]
    text = {"ko": "한국어로 천천히 말해 주세요. " * 5,
            "roman": "Hangugeoro cheoncheonhi malhae juseyo. " * 5,
            "en": "Please say the sentence slowly in Korean. " * 5}
    stored = st.add_segments(pid, [{"start": i, "end": i + 0.8, "text": text} for i in range(90)])
    ids = []
    offset = 0
    while offset is not None:
        page = st.get_segments(pid, offset, 40)
        assert 0 < len(page["segments"]) <= 40
        assert len(json.dumps(page, ensure_ascii=False, indent=2).encode("utf-8")) <= 20_000
        assert "truncated" not in page
        ids.extend(cue["id"] for cue in page["segments"])
        offset = page["next_offset"]
    assert ids == stored["added"]


def test_single_oversized_segment_can_be_read_by_language(proj):
    pid = proj["id"]
    cue = _seg(1, 3, ko="가" * 4_000, en="a" * 12_000)
    assert st.add_segments(pid, [cue])["ok"]
    all_languages = st.get_segments(pid)
    assert all_languages["code"] == "text_too_long"
    for language, text in cue["text"].items():
        page = st.get_segments(pid, langs=[language])
        assert page["segments"][0]["text"] == {language: text}
        assert page["next_offset"] is None


def test_import_replace_and_merge_by_time(studio_env, proj):
    pid = proj["id"]
    ko = studio_env.inbox / "강의 자막 (ko).srt"
    ko.write_bytes("﻿1\r\n00:00:01,000 --> 00:00:03,000\r\n안녕하세요\r\n\r\n"
                   "2\r\n00:00:04,000 --> 00:00:06,000\r\n감사합니다\r\n".encode("utf-8"))
    r = st.import_subtitles(pid, str(ko), "ko", "replace")
    assert r["ok"] and r["added"] == 2 and r["total"] == 2
    en = studio_env.inbox / "en.vtt"
    en.write_text("WEBVTT\n\n00:00:01.200 --> 00:00:02.900\nHello\n\n"
                  "00:00:04.500 --> 00:00:07.500\nThank you\n\n00:00:20.000 --> 00:00:21.000\nExtra\n",
                  encoding="utf-8")
    r = st.import_subtitles(pid, str(en), "en", "merge_by_time")
    assert r["ok"] and r["merged"] == 2 and r["added"] == 1, r
    segs = model.load_doc(pid)["segments"]
    assert segs[0]["text"] == {"ko": "안녕하세요", "en": "Hello"}
    assert segs[1]["text"] == {"ko": "감사합니다", "en": "Thank you"}
    assert segs[2]["text"] == {"en": "Extra"} and segs[2]["id"] == "s0003"
    r = st.import_subtitles(pid, str(ko), "ko", "replace")
    assert r["total"] == 2  # replace drops everything else


def test_import_errors(studio_env, proj, tmp_path):
    pid = proj["id"]
    outside = tmp_path / "outside.srt"
    outside.write_text("1\n00:00:01,000 --> 00:00:02,000\nx\n", encoding="utf-8")
    assert st.import_subtitles(pid, str(outside), "ko")["code"] == "path_not_allowed"
    empty = studio_env.inbox / "empty.srt"
    empty.write_text("nothing here", encoding="utf-8")
    assert st.import_subtitles(pid, str(empty), "ko")["code"] == "invalid_params"
    assert st.import_subtitles(pid, str(empty), "ko", "append")["code"] == "invalid_params"
    assert st.get_segments("no_such_project")["code"] == "project_not_found"
