"""S01 parts B + C: FFmpeg helpers and the font index."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from studio import ffmpeg as ff
from studio import fonts
from studio.errors import StudioError

FIXTURES = Path(__file__).parent / "fixtures"


# ------------------------------------------------------------------ ffmpeg
def test_parse_progress_real_fixture():
    # Captured from FFmpeg 7.1: out_time_ms is actually microseconds there.
    lines = (FIXTURES / "ffmpeg_progress_7.1.txt").read_text(encoding="utf-8").splitlines()
    info = ff.parse_progress(lines)
    assert info["end"] is True
    assert info["out_time"] == pytest.approx(0.933333, abs=1e-6)


def test_parse_progress_prefers_us_and_handles_na():
    assert ff.parse_progress(["out_time_us=2500000", "out_time_ms=999", "progress=continue"]) == \
        {"out_time": 2.5, "end": False}
    assert ff.parse_progress(["out_time_ms=1500000", "progress=continue"])["out_time"] == 1.5
    assert ff.parse_progress(["out_time_us=N/A", "out_time=00:01:02.500000", "progress=end"]) == \
        {"out_time": 62.5, "end": True}
    assert ff.parse_progress(["out_time_us=-5000", "progress=continue"])["out_time"] == 0.0
    assert ff.parse_progress([])["out_time"] is None


def test_parse_probe_json_fixture():
    data = json.loads((FIXTURES / "ffprobe_testsrc_7.1.json").read_text(encoding="utf-8"))
    p = ff.parse_probe_json(data)
    assert p["width"] == 320 and p["height"] == 240
    assert p["fps"] == 30.0
    assert p["vcodec"] == "h264" and p["acodec"] == "aac" and p["has_audio"] is True
    assert p["duration"] == pytest.approx(1.0, abs=0.1)
    assert set(p) == {"duration", "width", "height", "fps", "vcodec", "acodec", "has_audio", "size"}


@pytest.mark.ffmpeg
def test_probe_korean_space_paren_path(studio_env, make_test_video):
    v = make_test_video(studio_env.inbox / "테스트 폴더" / "강의 (1).mp4", 2, "320x240")
    p = ff.probe(v)
    assert p["duration"] == pytest.approx(2.0, abs=0.1)
    assert (p["width"], p["height"]) == (320, 240)
    assert p["size"] == v.stat().st_size


@pytest.mark.ffmpeg
def test_probe_broken_file_is_ffmpeg_failed(studio_env):
    bad = studio_env.inbox / "broken.mp4"
    bad.write_bytes(b"not a video")
    with pytest.raises(StudioError) as ei:
        ff.probe(bad)
    assert ei.value.code == "ffmpeg_failed"


@pytest.mark.ffmpeg
def test_discover_writes_settings_and_nvenc_cached(studio_env):
    import json as _json

    raw = _json.loads(studio_env.settings_file.read_text(encoding="utf-8"))
    raw["ffmpeg_path"] = ""
    studio_env.settings_file.write_text(_json.dumps(raw), encoding="utf-8")
    pair = ff.discover_ffmpeg()
    assert pair and pair[0].is_file() and pair[1].is_file()
    assert _json.loads(studio_env.settings_file.read_text(encoding="utf-8"))["ffmpeg_path"] == str(pair[0])

    first = ff.detect_nvenc()
    cache = studio_env.settings().cache_dir / "ffmpeg.json"
    c = _json.loads(cache.read_text(encoding="utf-8"))
    assert c["ffmpeg"] == str(pair[0]) and c["nvenc"] is first
    t = time.monotonic()
    assert ff.detect_nvenc() is first
    assert time.monotonic() - t < 0.5  # served from cache


@pytest.mark.ffmpeg
def test_run_ffmpeg_process_progress_and_failure(tmp_path):
    seen: list[float] = []
    run = ff.run_ffmpeg_process(
        ff.require_ffmpeg()[0],
        ["-y", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=30", "-t", "2", "-c:v", "libx264",
         "-preset", "ultrafast", "out.mp4"],
        cwd=tmp_path, expected_duration=2.0, on_progress=seen.append)
    assert run.returncode == 0 and (tmp_path / "out.mp4").exists()
    assert seen and seen[-1] == 1.0 and all(0 <= v <= 1 for v in seen)
    with pytest.raises(StudioError) as ei:
        ff.run_ffmpeg_process(ff.require_ffmpeg()[0], ["-i", "missing input.mp4", "x.mp4"], cwd=tmp_path)
    assert ei.value.code == "ffmpeg_failed"


# ------------------------------------------------------------------ fonts
def _build_font(path: Path, family: str, style: str, weight: int, *, ko_alias: str | None = None,
                typographic: str | None = None, italic: bool = False, chars: str = "A가あ"):
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    order = [".notdef"] + [f"uni{ord(c):04X}" for c in chars]
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap({ord(c): f"uni{ord(c):04X}" for c in chars})
    glyphs = {}
    for g in order:
        pen = TTGlyphPen(None)
        pen.moveTo((0, 0))
        pen.lineTo((0, 500))
        pen.lineTo((500, 500))
        pen.closePath()
        glyphs[g] = pen.glyph()
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics({g: (600, 0) for g in order})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    names: dict = {"familyName": {"en": family, "ko": ko_alias} if ko_alias else family,
                   "styleName": style, "psName": f"{family.replace(' ', '')}-{style}",
                   "fullName": f"{family} {style}"}
    if typographic:
        names["typographicFamily"] = typographic
        names["typographicSubfamily"] = style
    fb.setupNameTable(names)
    fb.setupOS2(usWeightClass=weight, fsSelection=0x01 if italic else 0x40)
    fb.setupPost()
    path.parent.mkdir(parents=True, exist_ok=True)
    fb.save(str(path))
    return path


@pytest.fixture
def font_env(studio_env):
    d = studio_env.fonts
    _build_font(d / "TestSans-Regular.ttf", "Test Sans", "Regular", 400, ko_alias="테스트 산스")
    _build_font(d / "TestSans-Bold.ttf", "Test Sans", "Bold", 700, ko_alias="테스트 산스")
    _build_font(d / "sub" / "TestSans-Medium.ttf", "Test Sans Medium", "Medium", 500, typographic="Test Sans")
    _build_font(d / "Latin-Only.otf".replace(".otf", ".ttf"), "Latin Only", "Regular", 400, chars="AB")
    # collection with two faces
    from fontTools.ttLib import TTCollection, TTFont

    a = _build_font(studio_env.root / "tmp" / "c1.ttf", "Coll Serif", "Regular", 400, chars="A가")
    b = _build_font(studio_env.root / "tmp" / "c2.ttf", "Coll Serif", "Bold", 700, chars="A가")
    coll = TTCollection()
    coll.fonts = [TTFont(str(a)), TTFont(str(b))]
    coll.save(str(d / "CollSerif.ttc"))
    (d / "broken.ttf").write_bytes(b"this is not a font")
    return studio_env


def test_font_index_fields_and_ttc(font_env):
    faces = fonts.scan()
    by = {(f.family, f.weight): f for f in faces}
    reg = by[("Test Sans", 400)]
    assert "테스트 산스" in reg.aliases
    assert reg.subfamily == "Regular" and reg.ps_name == "TestSans-Regular" and reg.full_name == "Test Sans Regular"
    assert reg.legacy_family == "Test Sans"
    assert reg.coverage == ["ko", "ja", "latin"] and reg.source == "repo"
    med = by[("Test Sans", 500)]  # family from nameID 16, legacy name kept
    assert med.legacy_family == "Test Sans Medium"
    assert by[("Latin Only", 400)].coverage == ["latin"]
    coll = sorted((f for f in faces if f.family == "Coll Serif"), key=lambda f: f.index)
    assert [(f.index, f.weight) for f in coll] == [(0, 400), (1, 700)]
    assert all(f.path.endswith("CollSerif.ttc") for f in coll)
    assert not any("broken" in f.path for f in faces)  # broken font skipped


def test_font_cache_reused(font_env, monkeypatch):
    fonts.scan()
    cache = font_env.settings().cache_dir / "fonts.json"
    assert cache.exists()

    def no_parse(*a, **k):
        raise AssertionError("cache not used")

    monkeypatch.setattr(fonts, "parse_font_file", no_parse)
    t = time.monotonic()
    faces = fonts.scan()
    assert time.monotonic() - t < 0.5
    assert any(f.family == "Test Sans" for f in faces)


def test_resolve_alias_weight_and_warning(font_env):
    f = fonts.resolve("테스트 산스", "Bold")
    assert f.family == "Test Sans" and f.weight == 700 and not f.warning
    f = fonts.resolve("test sans", "Medium")
    assert f.weight == 500
    f = fonts.resolve("TEST SANS", "Black")
    assert f.weight == 700 and "Black" in f.warning
    f = fonts.resolve("Test Sans", "SemiBold")  # 600: Medium(500) and Bold(700) both 100 away, no warning
    assert f.weight in (500, 700) and not f.warning


def test_resolve_unknown_font_suggests_candidates(font_env):
    with pytest.raises(StudioError) as ei:
        fonts.resolve("Tset Sans")
    assert ei.value.code == "font_not_found"
    assert "Test Sans" in ei.value.extra["candidates"]
    assert len(ei.value.extra["candidates"]) <= 3
    with pytest.raises(StudioError) as ei:
        fonts.resolve("Test Sans", "Fat")
    assert ei.value.code == "invalid_params"


def test_repo_fonts_win_over_system():
    sys_face = fonts.FontFace(path="C:/Windows/Fonts/x.ttf", index=0, family="Dup", weight=400, source="system")
    repo_face = fonts.FontFace(path="D:/repo/fonts/x.ttf", index=0, family="Dup", weight=400, source="repo")
    assert fonts.resolve("Dup", faces=[sys_face, repo_face]).source == "repo"
    # even when the system has a closer weight, the repo family is used
    sys_bold = fonts.FontFace(path="C:/w/b.ttf", index=0, family="Dup", weight=700, source="system")
    assert fonts.resolve("Dup", "Bold", faces=[sys_bold, repo_face]).source == "repo"


def test_list_families_paging_and_query(font_env):
    res = fonts.list_families("테스트")
    assert res["total"] == 1 and res["fonts"][0]["family"] == "Test Sans"
    weights = [w["weight"] for w in res["fonts"][0]["weights"]]
    assert weights == [400, 500, 700]
    page = fonts.list_families("", offset=1, limit=1)
    assert page["total"] >= 3 and len(page["fonts"]) == 1


@pytest.mark.windows
def test_system_korean_alias_resolves():
    from studio.settings import Settings, _merge_defaults

    s = Settings(raw=_merge_defaults({"font_dirs": []}), path=Path("x"))
    faces = []
    for root, source in fonts.font_sources(s):
        if source == "system":
            for fp in fonts._iter_font_files(root):
                if fp.name.lower().startswith("malgun"):
                    faces += fonts.parse_font_file(fp, source)
    if not faces:
        pytest.skip("Malgun Gothic not installed")
    f = fonts.resolve("맑은 고딕", "Bold", faces=faces)
    assert f.family == "Malgun Gothic" and f.weight == 700 and "ko" in f.coverage
