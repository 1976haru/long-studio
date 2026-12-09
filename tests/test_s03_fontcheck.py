"""S03 part E/I-6: libass font selection check (parser on real logs + real FFmpeg runs)."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_s03_helpers import FIXTURES, TEST_STYLE, install_test_fonts, run_ff, style_with

from studio.fonts import FontFace
from studio.render import burn, fontcheck
from studio.subtitles import ass


def _log(name: str) -> list[str]:
    return (FIXTURES / name).read_text(encoding="utf-8").splitlines()


def _face(ps, family, legacy, sub, weight, path, index=0):
    return FontFace(path=path, index=index, family=family, legacy_family=legacy, subfamily=sub,
                    full_name=f"{family} {sub}", ps_name=ps, weight=weight)


PRETENDARD = {w: _face(f"Pretendard-{n}", "Pretendard", "Pretendard" if n in ("Regular", "Bold") else f"Pretendard {n}",
                       n, w, f"C:/fonts/Pretendard-{n}.otf")
              for w, n in [(400, "Regular"), (500, "Medium"), (600, "SemiBold"), (700, "Bold"),
                           (800, "ExtraBold"), (900, "Black")]}
GUNGSUH = _face("Gungsuh", "Gungsuh", "Gungsuh", "Regular", 400, "C:/Windows/Fonts/batang.ttc", 2)
MALGUN = _face("MalgunGothic", "Malgun Gothic", "Malgun Gothic", "Regular", 400, "C:/Windows/Fonts/malgun.ttf")
MALGUN_BD = _face("MalgunGothicBold", "Malgun Gothic", "Malgun Gothic", "Bold", 700, "C:/Windows/Fonts/malgunbd.ttf")
ALL = [*PRETENDARD.values(), GUNGSUH, MALGUN, MALGUN_BD]


def test_request_names_are_legacy_family_plus_bold():
    assert ass.ass_font_request(PRETENDARD[700]) == ("Pretendard", True)
    assert ass.ass_font_request(PRETENDARD[400]) == ("Pretendard", False)
    assert ass.ass_font_request(PRETENDARD[800]) == ("Pretendard ExtraBold", False)
    assert ass.ass_font_request(MALGUN_BD) == ("Malgun Gothic", True)


def test_parse_real_log_legacy_method_passes():
    """fixtures/s03/libass_log_legacy.txt: the chosen method, every request got its own file."""
    lines = _log("libass_log_legacy.txt")
    sel = [e for e in fontcheck.parse_log(lines) if e["type"] == "select"]
    assert len(sel) == 9 and not any(e["fallback"] for e in sel)
    assert sel[3] == {"type": "select", "name": "Pretendard", "weight": 700, "italic": 0,
                      "target": "Pretendard-Bold", "index": 0, "ps": "Pretendard-Bold", "fallback": False}
    assert sel[6]["ps"] == "Gungsuh" and sel[6]["index"] == 2  # TTC member
    assert fontcheck.verify_fonts(lines, ALL) == []


def test_parse_real_log_full_name_method_falls_back():
    """fixtures/s03/libass_log_full_name.txt: 'Pretendard Regular'/'Pretendard Bold' fell back to Arial."""
    lines = _log("libass_log_full_name.txt")
    events = fontcheck.parse_log(lines)
    first = events[0]
    assert (first["name"], first["ps"], first["fallback"]) == ("Pretendard Regular", "ArialMT", False)
    assert events[1]["type"] == "glyph" and events[1]["codepoint"] == "U+AC00"
    assert events[2]["fallback"] is True and events[2]["ps"] == "MalgunGothic"
    reg = _face("Pretendard-Regular", "Pretendard", "Pretendard Regular", "Regular", 400, "x/Pretendard-Regular.otf")
    probs = fontcheck.verify_fonts(lines, [reg])
    types = [p["type"] for p in probs]
    assert "glyph_missing" in types
    fb = [p for p in probs if p["type"] == "font_fallback" and p["font"] == "Pretendard Regular"]
    assert fb and "ArialMT" in fb[0]["selected"]


def test_parse_real_log_glyph_missing():
    lines = _log("libass_log_glyph_missing.txt")
    arial = _face("ArialMT", "Arial", "Arial", "Regular", 400, "C:/Windows/Fonts/arial.ttf")
    probs = fontcheck.verify_fonts(lines, [arial])
    assert [p["type"] for p in probs] == ["glyph_missing"]
    assert probs[0]["codepoint"] == "U+C548" and probs[0]["char"] == "안"


def test_no_fontselect_lines_is_only_a_warning():
    probs = fontcheck.verify_fonts(["[Parsed_subtitles_0 @ 0] libass API version: 0x1703000"], ALL)
    assert [p["type"] for p in probs] == ["font_check_unavailable"] and probs[0]["severity"] == "warning"
    burn.raise_on_font_problems(probs)  # does not raise


def test_fontconfig_style_path_target():
    line = "[Parsed_subtitles_0 @ 0x1] fontselect: (Pretendard, 700, 0) -> /usr/share/fonts/Pretendard-Bold.otf, 0, Pretendard-Bold"
    assert fontcheck.verify_fonts([line], [PRETENDARD[700]]) == []
    bad = line.replace("Pretendard-Bold.otf", "DejaVuSans.ttf").replace(", Pretendard-Bold", ", DejaVuSans")
    assert fontcheck.verify_fonts([bad], [PRETENDARD[700]])[0]["type"] == "font_fallback"


# ------------------------------------------------------------------ real FFmpeg
def _render(tmp_path: Path, text: str, faces) -> list[str]:
    (tmp_path / "subs.ass").write_text(text, encoding="utf-8")
    burn.prepare_fonts(faces, tmp_path)
    cp = run_ff(["-loglevel", "info", "-f", "lavfi", "-i", "color=c=black:s=640x360:d=1", "-vf",
                 burn.subtitle_filter("subs.ass", "fonts"), "-frames:v", "1", "-update", "1", "o.png"], cwd=tmp_path)
    return cp.stderr.decode("utf-8", "replace").splitlines()


SEG = [{"id": "s0001", "start": 0, "end": 5, "kind": "dialogue", "text": {"ko": "안녕하세요", "en": "Hello"}}]


@pytest.mark.ffmpeg
def test_ffmpeg_normal_render_has_no_problems(studio_env, tmp_path):
    install_test_fonts(studio_env)
    text, faces = ass.build_ass(SEG, TEST_STYLE, ["ko", "en"], 640, 360)
    lines = _render(tmp_path, text, faces)
    assert fontcheck.verify_fonts(lines, faces) == []
    assert {e["ps"] for e in fontcheck.parse_log(lines) if e["type"] == "select"} == \
           {"StudioTestSans-Bold", "StudioTestSans-Regular"}


@pytest.mark.ffmpeg
def test_ffmpeg_font_not_in_fontsdir_is_font_fallback(studio_env, tmp_path):
    install_test_fonts(studio_env)
    text, faces = ass.build_ass(SEG, TEST_STYLE, ["ko", "en"], 640, 360)
    text = text.replace("Style: L_en,StudioTest Sans,", "Style: L_en,Missing Font Name XYZ,")
    probs = fontcheck.verify_fonts(_render(tmp_path, text, faces), faces)
    fb = [p for p in probs if p["type"] == "font_fallback"]
    assert fb and fb[0]["font"] == "Missing Font Name XYZ"
    with pytest.raises(Exception) as ei:
        burn.raise_on_font_problems(probs)
    assert ei.value.code == "font_fallback"


@pytest.mark.ffmpeg
def test_ffmpeg_latin_only_font_with_korean_is_glyph_missing(studio_env, tmp_path):
    install_test_fonts(studio_env)
    style = style_with(lines={"ko": {"font": "LatinOnly Test", "size": 60}, "en": TEST_STYLE["lines"]["en"]})
    text, faces = ass.build_ass(SEG, style, ["ko", "en"], 640, 360)
    probs = fontcheck.verify_fonts(_render(tmp_path, text, faces), faces)
    assert [p["type"] for p in probs if p["severity"] == "error"][:1] == ["glyph_missing"]
    with pytest.raises(Exception) as ei:
        burn.raise_on_font_problems(probs)
    assert ei.value.code == "glyph_missing"


def test_filter_uses_relative_paths_only():
    assert burn.subtitle_filter("subs.ass", "fonts") == "subtitles=subs.ass:fontsdir=fonts"
    for bad in ("C:/x/subs.ass", "/tmp/subs.ass", "a\\b.ass"):
        with pytest.raises(Exception):
            burn.subtitle_filter(bad, "fonts")
    assert burn.aligned_filter(44) == \
        "setpts=PTS+44.000/TB,subtitles=subs.ass:fontsdir=fonts,setpts=PTS-STARTPTS"
