"""S03 part D/I-3: SRT/VTT parsing and writing."""

from __future__ import annotations

from studio.subtitles import srt

SEGS = [
    {"id": "s0001", "start": 1.0, "end": 2.5, "kind": "dialogue", "text": {"ko": "안녕하세요", "en": "Hello"}},
    {"id": "s0002", "start": 3.25, "end": 5.004, "kind": "dialogue",
     "text": {"ko": "두 줄\n자막", "en": "Two\nlines"}},
    {"id": "s0003", "start": 3.0, "end": 9.0, "kind": "key", "text": {"ko": "카드"}},
    {"id": "s0004", "start": 3661.5, "end": 3662.0, "kind": "dialogue", "text": {"en": "only english"}},
]


def test_parse_srt_bom_crlf_missing_blank_and_dot_ms():
    text = ("﻿1\r\n00:00:01,000 --> 00:00:02,500\r\n안녕\r\n<i>hi</i>\r\n"
            "2\r\n00:00:03.000 --> 00:00:04,000\r\n둘\r\n\r\n"
            "3\n0:00:05,5 --> 0:00:06,000\n{\\an8}셋\n")
    cues = srt.parse_srt(text)
    assert cues == [{"start": 1.0, "end": 2.5, "text": "안녕\nhi"},
                    {"start": 3.0, "end": 4.0, "text": "둘"},
                    {"start": 5.5, "end": 6.0, "text": "셋"}]


def test_parse_vtt_header_notes_settings_tags():
    text = ("WEBVTT - title\nKind: captions\nLanguage: en\n\nNOTE a comment\nspanning lines\n\n"
            "STYLE\n::cue { color: red }\n\nintro-1\n00:01.000 --> 00:02.000 align:start position:10%\n"
            "<c.yellow>Hello</c> <00:01.500>world &amp; you\n\n00:00:03.000 --> 00:00:04.000\n<v Bob>second\n")
    assert srt.parse_vtt(text) == [{"start": 1.0, "end": 2.0, "text": "Hello world & you"},
                                   {"start": 3.0, "end": 4.0, "text": "second"}]


def test_write_format_bytes(tmp_path):
    p = srt.write_srt(SEGS, ["ko", "en"], tmp_path / "x.ko_en.srt")
    data = p.read_bytes()
    assert not data.startswith(b"\xef\xbb\xbf")
    assert b"\r\n" in data and b"\n" not in data.replace(b"\r\n", b"")
    text = data.decode("utf-8")
    assert text.startswith("1\r\n00:00:01,000 --> 00:00:02,500\r\n안녕하세요\r\nHello\r\n")
    assert "01:01:01,500 --> 01:01:02,000" in text
    assert "카드" not in text  # dialogue only
    assert not list(tmp_path.glob("*.part"))


def test_round_trip_per_language(tmp_path):
    for lang in ("ko", "en"):
        p = srt.write_srt(SEGS, [lang], tmp_path / f"x.{lang}.srt")
        cues = srt.parse_srt(p.read_text(encoding="utf-8"))
        want = [s for s in SEGS if s["kind"] == "dialogue" and s["text"].get(lang)]
        assert [(c["start"], c["end"], c["text"]) for c in cues] == \
               [(s["start"], s["end"], s["text"][lang]) for s in want]


def test_round_trip_combined(tmp_path):
    p = srt.write_srt(SEGS, ["ko", "en"], tmp_path / "x.srt")
    cues = srt.parse_srt(p.read_text(encoding="utf-8"))
    assert cues[1]["text"] == "두 줄\n자막\nTwo\nlines"
    assert len(cues) == 3
