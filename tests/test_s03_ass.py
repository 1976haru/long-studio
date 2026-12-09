"""S03 part B/C, I-4,5: ASS generation and pixel-width checks."""

from __future__ import annotations

import pytest
from test_s03_helpers import TEST_STYLE, fake_project, install_test_fonts, make_video, run_ff, style_with

from studio.errors import StudioError
from studio.subtitles import ass, measure


@pytest.fixture
def fonts_env(studio_env):
    install_test_fonts(studio_env)
    return studio_env


def _events(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("Dialogue:")]


def _styles(text: str) -> dict[str, list[str]]:
    out = {}
    for line in text.splitlines():
        if line.startswith("Style: "):
            parts = line[len("Style: "):].split(",")
            out[parts[0]] = parts
    return out


def test_colour_conversion():
    assert ass.ass_color("#FFFFFF") == "&H00FFFFFF"
    assert ass.ass_color("#112233") == "&H00332211"
    assert ass.ass_color("#00000080") == "&H7F000000"  # 0x80 opacity -> alpha 0x7F
    assert ass.ass_color("#FFE27A", opacity=0.55) == "&H737AE2FF"
    assert ass.ass_color("#000000", opacity=0.0) == "&HFF000000"
    with pytest.raises(StudioError):
        ass.ass_color("red")


def test_time_format_and_end_after_start():
    assert ass.ass_time(0) == "0:00:00.00"
    assert ass.ass_time(3725.456) == "1:02:05.46"
    assert ass.event_times(1.004, 1.006) == ("0:00:01.00", "0:00:01.01")  # end > start after rounding


def test_escape():
    assert ass.escape_text("a{b}c\\d\ne") == "a｛b｝c＼d\\Ne"


def test_header_styles_scaling_and_event_order(fonts_env):
    segs = [
        {"id": "s0002", "start": 5, "end": 7, "kind": "dialogue", "text": {"en": "Only English {x}"}},
        {"id": "s0001", "start": 1, "end": 3.5, "kind": "dialogue",
         "text": {"ko": "천천히 말해 주세요", "roman": "cheoncheonhi malhae juseyo", "en": "Please speak slowly"}},
        {"id": "s0003", "start": 1, "end": 6, "kind": "key", "text": {"ko": "-아/어 주세요", "en": "please do"}},
        {"id": "s0004", "start": 2, "end": 4, "kind": "note", "text": {"ko": "메모"}},
    ]
    text, faces = ass.build_ass(segs, TEST_STYLE, ["ko", "roman", "en"], 1280, 720, box_style=3)
    for line in ("ScriptType: v4.00+", "PlayResX: 1280", "PlayResY: 720", "WrapStyle: 2",
                 "ScaledBorderAndShadow: yes", "YCbCr Matrix: TV.709"):
        assert line in text
    sty = _styles(text)
    assert set(sty) == {"L_ko", "L_roman", "L_en", "KEY", "KEYSUB", "NOTE"}
    # size/outline/margins scaled by 720/1080
    assert sty["L_ko"][2] == "42.67" and sty["L_ko"][16] == "2.67"
    assert sty["L_ko"][19:22] == ["64", "64", "37"]
    # legacy family + Bold flag; roman italic flag
    assert sty["L_ko"][1] == "StudioTest Sans" and sty["L_ko"][7] == "-1"
    assert sty["L_en"][7] == "0" and sty["L_roman"][8] == "-1"
    # key = top centre box (BorderStyle 3), padding as Outline, box colour in OutlineColour
    assert sty["KEY"][18] == "8" and sty["KEY"][15] == "3" and sty["KEY"][5] == "&H007AE2FF"
    assert sty["KEY"][16] == "13.33" and sty["L_ko"][18] == "2"
    # BorderStyle 4: one box per event in BackColour, padding as Outline, glyph outline transparent
    sty4 = _styles(ass.build_ass(segs, TEST_STYLE, ["ko", "roman", "en"], 1280, 720, box_style=4)[0])
    assert sty4["KEY"][15] == "4" and sty4["KEY"][6] == "&H007AE2FF" and sty4["KEY"][5] == "&HFF000000"
    assert sty4["KEYSUB"][15] == "4" and sty4["KEYSUB"][6] == sty4["KEY"][6] and sty4["KEY"][16] == "13.33"
    assert sty4["NOTE"][15] == "4" and sty4["L_ko"][15] == "1"  # dialogue lines are unchanged
    ev = _events(text)
    assert [e.split(",")[1] for e in ev] == ["0:00:01.00", "0:00:01.00", "0:00:02.00", "0:00:05.00"]
    first = ev[0].split(",", 9)[9]
    assert first == ("{\\rL_ko}천천히 말해 주세요\\N{\\rL_roman}cheoncheonhi malhae juseyo"
                     "\\N{\\rL_en}Please speak slowly")
    key = next(e for e in ev if "KEY" in e).split(",", 9)[9]
    assert key == "{\\rKEY}-아/어 주세요\\N{\\rKEYSUB}please do"
    assert ev[-1].endswith("{\\rL_en}Only English ｛x｝")
    assert {f.ps_name for f in faces} == {"StudioTestSans-Bold", "StudioTestSans-Regular"}


def test_extra_events_and_empty_languages(fonts_env):
    text, _ = ass.build_ass([{"id": "s0001", "start": 0, "end": 1, "kind": "dialogue", "text": {"ko": ""}}],
                            TEST_STYLE, ["ko", "en"], 1920, 1080,
                            extra_events=[{"start": 0, "end": 3, "kind": "key", "text": {"ko": "제목"}}])
    ev = _events(text)
    assert len(ev) == 1 and ev[0].endswith("{\\rKEY}제목")


def test_wrapping_inserts_breaks_and_overflow_detected(fonts_env):
    long_ko = "오늘은 한국어에서 아주 자주 쓰이는 표현들을 하나씩 천천히 살펴보면서 실제 대화에서 어떻게 쓰는지 연습해 보겠습니다 그리고 마지막에는 퀴즈도 풀어 봅니다"
    segs = [{"id": "s0001", "start": 0, "end": 10, "kind": "dialogue", "text": {"ko": long_ko}},
            {"id": "s0002", "start": 11, "end": 14, "kind": "dialogue", "text": {"ko": "짧은 문장"}}]
    issues = ass.check_layout(segs, TEST_STYLE, ["ko", "en"], 1920, 1080)
    over = [i for i in issues if i["type"] == "line_overflow"]
    assert [i["id"] for i in over] == ["s0001"] and over[0]["lines"] > 2
    text, _ = ass.build_ass(segs, TEST_STYLE, ["ko", "en"], 1920, 1080)
    assert _events(text)[0].count("\\N") == over[0]["lines"] - 1
    # every wrapped line fits the allowed width
    ss = ass.StyleSet(TEST_STYLE, 1920, 1080)
    st = ss.line("ko")
    for line in measure.wrap_text(st.face, st.size, long_ko, st.allowed_width(1920)):
        assert measure.text_width(st.face, st.size, line) <= st.allowed_width(1920)


def test_glyph_missing_and_reading_speed(fonts_env):
    style = style_with(lines={**TEST_STYLE["lines"], "en": {"font": "LatinOnly Test", "size": 42}})
    segs = [{"id": "s0001", "start": 0, "end": 1, "kind": "dialogue",
             "text": {"ko": "가나다라마바사아자차카타파하가나다라", "en": "café 한글"}}]
    issues = ass.check_layout(segs, style, ["ko", "en"], 1920, 1080)
    g = [i for i in issues if i["type"] == "glyph_missing"]
    assert len(g) == 1 and g[0]["lang"] == "en" and set(g[0]["chars"]) == set("é한글")
    assert g[0]["severity"] == "error"
    rs = [i for i in issues if i["type"] == "reading_speed"]
    assert [i["lang"] for i in rs] == ["ko"]  # 18 chars/s > 14


def test_font_not_found(fonts_env):
    style = style_with(lines={"ko": {"font": "No Such Font", "size": 60}})
    with pytest.raises(StudioError) as ei:
        ass.build_ass([{"id": "s0001", "start": 0, "end": 1, "text": {"ko": "가"}}], style, ["ko"], 1920, 1080)
    assert ei.value.code == "font_not_found"


def test_size_matches_libass_metric(fonts_env):
    """ASS Fontsize = usWinAscent+usWinDescent height: the em size Pillow uses is smaller."""
    ss = ass.StyleSet(TEST_STYLE, 1920, 1080)
    face = ss.line("ko").face
    assert measure.em_size(face, 100) == pytest.approx(100 * 1000 / 1193, rel=0.05)


def test_validate_subtitles_tool(fonts_env, monkeypatch):
    from test_s03_helpers import use_test_style

    from studio.tools import subtitle_tools as st

    use_test_style(fonts_env, monkeypatch)
    proj = fake_project(fonts_env, duration=30)
    st.add_segments(proj["id"], [
        {"start": 0, "end": 1, "text": {"ko": "가나다라마바사아자차카타파하가나다라"}},
        {"start": 2, "end": 6, "text": {"ko": "아주 " * 60}},
    ])
    r = st.validate_subtitles(proj["id"], "s03_test")
    assert r["ok"] and r["passed"] is True  # warnings only
    assert r["counts"] == {"reading_speed": 2, "line_overflow": 1}
    assert {i["id"] for i in r["issues"]} == {"s0001", "s0002"}
    assert st.validate_subtitles(proj["id"], "nope")["code"] == "invalid_params"


@pytest.mark.ffmpeg
@pytest.mark.parametrize("box_style", [3, 4])
def test_box_colour_field(studio_env, tmp_path, box_style):
    """Render unequal lines and verify the event-wide rectangle on supported libass."""
    from PIL import Image

    install_test_fonts(studio_env)
    style = style_with(key={**TEST_STYLE["key"], "color": "#FFFFFF", "box": {"enabled": True, "color": "#FF0000",
                                                                              "opacity": 1.0, "padding": 20}})
    text, faces = ass.build_ass([{"id": "s0001", "start": 0, "end": 5, "kind": "key", "text": {"ko": "가나다"}}],
                                style, ["ko"], 640, 360)
    from studio.render import burn

    (tmp_path / "subs.ass").write_text(text, encoding="utf-8")
    burn.prepare_fonts(faces, tmp_path)
    run_ff(["-f", "lavfi", "-i", "color=c=black:s=640x360:d=1", "-vf", burn.subtitle_filter("subs.ass", "fonts"),
            "-frames:v", "1", "-update", "1", "box.png"], cwd=tmp_path)
    im = Image.open(tmp_path / "box.png").convert("RGB")
    raw = im.crop((0, 0, 640, 120)).tobytes()
    reds = sum(1 for i in range(0, len(raw), 3) if raw[i] > 200 and raw[i + 1] < 40 and raw[i + 2] < 40)
    assert reds > 500, reds  # the box (about 1300 px here); text is white, nothing else is red
    if box_style == 4:
        mask = im.getchannel("R").point(lambda value: 255 if value > 200 else 0)
        left, top, right, bottom = mask.getbbox()
        assert bottom - top > 25
        for y in range(top + 2, bottom - 2):
            assert mask.getpixel((left + 2, y)) == 255
            assert mask.getpixel((right - 3, y)) == 255
