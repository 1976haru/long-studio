"""S02: thumbnail templates, typesetting, rendering, frame suggestions.

Korean text uses the OFL test fonts in tests/fixtures/s03/fonts ("StudioTest Sans", Hangul subset),
so these tests run everywhere (CI too). Templates are the real ones with the font swapped.
"""

from __future__ import annotations

import copy
import json
import random
import shutil
import time
from pathlib import Path

import pytest
from conftest import REPO

from studio.errors import StudioError
from studio.thumbnail import layout, markup, templates

FONTS = REPO / "tests" / "fixtures" / "s03" / "fonts"
FAMILY = "StudioTest Sans"


def _face(weight="Bold"):
    from studio.fonts import parse_font_file

    name = "StudioTestSans-Bold.otf" if weight == "Bold" else "StudioTestSans-Regular.otf"
    return parse_font_file(FONTS / name, "repo")[0]


def _loader(weight="Bold"):
    from studio.thumbnail.render import loader

    return loader(_face(weight))


@pytest.fixture
def tpl_env(studio_env, monkeypatch):
    """Real templates with the test font, in a temp template folder."""
    for f in FONTS.glob("*.otf"):
        shutil.copy(f, studio_env.fonts / f.name)
    d = studio_env.root / "templates_thumbnail"
    d.mkdir()
    for src in (REPO / "templates" / "thumbnail").glob("*.json"):
        t = json.loads(src.read_text(encoding="utf-8"))
        for b in t["blocks"]:
            b["font"] = FAMILY
            b["weight"] = "Bold" if b.get("weight") in ("Black", "ExtraBold", "Bold", "SemiBold") else "Regular"
        (d / src.name).write_text(json.dumps(t, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(templates, "template_dir", lambda: d)
    return studio_env


TITLE_BOX = (64, 110, 720, 380)


def _fit(title, box=TITLE_BOX, **kw):
    args = dict(size_max=118, size_min=56, max_lines=3, line_spacing=1.1, stroke=6, valign="middle")
    args.update(kw)
    return layout.fit(markup.parse(title), _loader(), box, **args)


def _inside(lay, box):
    x, y, w, h = box
    return all(ln.bbox[0] >= x - 0.5 and ln.bbox[1] >= y - 0.5 and ln.bbox[2] <= x + w + 0.5
               and ln.bbox[3] <= y + h + 0.5 for ln in lay.lines)


# ------------------------------------------------------------------ templates
def test_real_templates_validate_and_overrides():
    for p in (REPO / "templates" / "thumbnail").glob("*.json"):
        templates.validate(json.loads(p.read_text(encoding="utf-8")))
    t = templates.load_template("lesson_basic")
    plans, warns = templates.expand(t, {"blocks.title.color": "#00FF00", "scrim.opacity": 0.2}, 3)
    assert [p[0] for p in plans] == ["A", "B", "C"] and not warns
    a, b, c = (p[1] for p in plans)
    assert templates.block(a, "title")["color"] == "#00FF00" and a["scrim"]["opacity"] == 0.2
    assert templates.block(b, "title")["color"] == "#FFE27A"  # variant beats tool argument
    assert b["scrim"]["type"] == "bottom" and b["scrim"]["opacity"] == 0.2
    assert templates.block(c, "title")["stroke"]["width"] == 10
    t2 = copy.deepcopy(t)
    t2["variants"] = t2["variants"][:1]
    plans, warns = templates.expand(t2, {}, 3)
    assert len(plans) == 2 and warns


def test_template_errors_name_the_field():
    t = templates.load_template("lesson_basic")
    bad = copy.deepcopy(t)
    bad["blocks"][0]["size_min"] = 500
    with pytest.raises(StudioError) as ei:
        templates.validate(bad)
    assert ei.value.code == "invalid_params" and "blocks[0].size_min" in ei.value.message
    with pytest.raises(StudioError) as ei:
        templates.apply_overrides(t, {"blocks.nope.color": "#FFFFFF"})
    assert "nope" in ei.value.message


# ------------------------------------------------------------------ markup
def test_markup():
    chars = markup.parse("*존댓말* 5분\\n정리 \\*별\\*")
    assert markup.spans([c for c in chars if c[0] != "\n"])[0] == ("존댓말", True)
    assert ("\n", False) in chars and markup.plain(chars).endswith("정리 *별*")
    assert markup.plain(markup.parse("a*b")) == "a*b"  # unmatched star is literal


# ------------------------------------------------------------------ layout
@pytest.mark.parametrize("title", ["이 멜로디 기억나?", "그날, 로마에서", "한국어존댓말완전정복특강"])
def test_layout_stays_in_box(title):
    lay = _fit(title)
    assert _inside(lay, TITLE_BOX)
    assert markup.plain([c for ln in lay.lines for c in ln.chars]).replace(" ", "") == title.replace(" ", "")


def test_auto_shrink_and_too_long_budget():
    t40 = "한국어 존댓말 완전 정복: 이것만 알면 어디서든 자연스럽게 말해요"
    assert len(t40) >= 35
    lay = _fit(t40)
    assert lay.size < 118 and _inside(lay, TITLE_BOX)
    t200 = ("오늘은 한국어 존댓말을 처음부터 끝까지 아주 자세하게 정리해 보는 시간입니다 " * 6)[:200]
    with pytest.raises(StudioError) as ei:
        _fit(t200)
    e = ei.value
    assert e.code == "text_too_long"
    n = e.extra["max_chars"]
    assert f"약 {n}자" in e.hint and 10 < n < 200
    _fit(t200[:n])  # N characters fit
    with pytest.raises(StudioError):
        _fit(t200[:n + 3])  # N+3 do not


def test_balance_last_line_not_tiny():
    for title in ["한국어 존댓말 완전 정복하기 위한 다섯 가지 방법", "오늘의 표현 천천히 말해 주세요 끝"]:
        lay = _fit(title, max_lines=2)
        if len(lay.lines) == 2:
            assert lay.lines[1].width >= 0.35 * lay.lines[0].width, [ln.text for ln in lay.lines]


def test_japanese_kinsoku_with_unit_measure():
    text = "今日はとてもいい天気ですね。「散歩」に行きましょう、そうしましょう。"
    chars = markup.parse(text)
    for width in range(3, 12):
        lines = layout.wrap(chars, lambda s: float(len(s)), width)
        assert "".join(markup.plain(ln) for ln in lines) == text
        for ln in lines:
            assert ln[0][0] not in "。」、", (width, [markup.plain(x) for x in lines])
            assert ln[-1][0] not in "「", (width, [markup.plain(x) for x in lines])


def test_korean_line_does_not_start_with_punctuation():
    chars = markup.parse("가나다라마바사아자차카타!")
    for width in range(2, 13):
        for ln in layout.wrap(chars, lambda s: float(len(s)), width, japanese=False):
            assert ln[0][0] not in ".,!?)"


def test_accent_span_in_layout():
    lay = _fit("*존댓말* 5분 정리")
    spans = [sp for ln in lay.lines for sp in ln.spans]
    assert ("존댓말", True) in spans and all(not a for t, a in spans if "정리" in t)


def test_glyph_missing_precheck():
    f = _face()
    assert layout.missing_glyphs(f.path, f.index, "한국어 🎵 ✨") == ["🎵", "✨"]


# ------------------------------------------------------------------ tool
def _call(**kw):
    from studio.tools.thumbnail_tools import make_thumbnail

    kw.setdefault("background", {"type": "color", "color": "linear:#203040,#101820"})
    kw.setdefault("return_preview", False)
    return make_thumbnail(**kw)


def test_make_thumbnail_three_variants_and_preview(tpl_env):
    t0 = time.monotonic()
    res = _call(template="lesson_basic", title="*존댓말* 5분 정리", subtitle="Korean honorifics in 5 minutes",
                badge="EP.3", variants=3, out_name="존댓말 (테스트)", return_preview=True)
    elapsed = time.monotonic() - t0
    info, img = res
    assert info["ok"], info
    assert [f["variant"] for f in info["files"]] == ["A", "B", "C"]
    from PIL import Image

    for f in info["files"]:
        p = Path(f["path"])
        assert p.exists() and p.stat().st_size <= 2 * 1024 * 1024 and p.name.startswith("존댓말_(테스트)_")
        with Image.open(p) as im:
            assert im.size == (1280, 720)
    assert Path(info["preview"]).exists() and img.data[:2] == b"\xff\xd8" and len(img.data) <= 300 * 1024
    assert info["layout"]["A"]["title"]["lines"] and info["layout"]["A"]["title"]["font"] == "StudioTestSans-Bold"
    assert len(json.dumps(info, ensure_ascii=False).encode("utf-8")) < 20 * 1024
    assert elapsed < 6.0, elapsed


def test_single_thumbnail_speed_and_repeat_name(tpl_env):
    t0 = time.monotonic()
    a = _call(template="lesson_basic", title="그날, 로마에서")
    assert time.monotonic() - t0 < 1.5 and a["ok"]
    b = _call(template="lesson_basic", title="그날, 로마에서")
    pa, pb = Path(a["files"][0]["path"]), Path(b["files"][0]["path"])
    assert pa.name == "그날,_로마에서_A.png" and pb.name == "그날,_로마에서_A_1.png"
    assert "내보내기 exports" in pa.as_posix()


def test_tool_errors(tpl_env):
    r = _call(template="lesson_basic", title="노래 🎵 추천")
    assert r["code"] == "glyph_missing" and "🎵" in r["message"]
    r = _call(template="lesson_basic", title="가나다라 " * 60)
    assert r["code"] == "text_too_long" and "자 이내" in r["hint"]
    assert _call(template="nope", title="x")["code"] == "invalid_params"
    assert _call(template="lesson_basic", title="x", variants=4)["code"] == "invalid_params"


def test_large_noise_background_becomes_jpeg_under_2mb(tpl_env):
    from PIL import Image

    rnd = random.Random(1)
    noise = Image.frombytes("RGB", (1280, 720), bytes(rnd.getrandbits(8) for _ in range(1280 * 720 * 3)))
    p = tpl_env.inbox / "잡음 배경 (1).png"
    noise.save(p)
    r = _call(template="lesson_basic", title="잡음 테스트", background={"type": "image", "path": str(p)})
    f = r["files"][0]
    assert r["ok"] and f["format"] == "jpg" and f["bytes"] <= 2 * 1024 * 1024


def test_safe_area_warning(tpl_env):
    over = {"blocks.title.box": [600, 450, 670, 260], "blocks.title.valign": "bottom",
            "blocks.title.align": "right"}
    r = _call(template="lesson_basic", title="오른쪽 아래 글자", overrides=over)
    assert r["ok"] and any("안전 영역" in w for w in r.get("warnings", []))
    r2 = _call(template="lesson_basic", title="왼쪽 글자")
    assert not any("안전 영역" in w for w in r2.get("warnings", []))


def test_auto_color_on_bright_background(tpl_env):
    r = _call(template="lesson_basic", title="밝은 배경", background={"type": "color", "color": "#F5F5F5"},
              overrides={"blocks.title.auto_color": True, "scrim.type": "none"})
    from PIL import Image

    with Image.open(r["files"][0]["path"]) as im:
        dark = sum(1 for p in im.crop((64, 110, 784, 490)).convert("L").tobytes() if p < 40)
    assert dark > 2000  # text switched to the dark colour


# ------------------------------------------------------------------ ffmpeg
@pytest.mark.ffmpeg
def test_video_frame_background_and_suggest_frames(tpl_env, make_test_video):
    from studio import projects
    from studio.tools.thumbnail_tools import suggest_frames

    v = make_test_video(tpl_env.inbox / "썸네일 영상 (60s).mp4", 60, "640x360")
    proj = projects.create(str(v), "썸네일 테스트")
    r = _call(template="lesson_basic", title="프레임 배경", project_id=proj["id"],
              background={"type": "video_frame", "project_id": proj["id"], "time": 12.5})
    assert r["ok"], r
    assert Path(r["files"][0]["path"]).parent.name == "out"
    t0 = time.monotonic()
    res = suggest_frames(project_id=proj["id"], count=12)
    assert time.monotonic() - t0 < 25
    info, img = res
    assert info["ok"] and len(info["candidates"]) == 12 and img.data[:2] == b"\xff\xd8"
    times = [c["time"] for c in info["candidates"]]
    assert times == sorted(times) and times[0] == 3.0 and times[-1] <= 59.0
    assert sorted(c["rank"] for c in info["candidates"] if c["rank"]) == list(range(1, 13))
    r2 = _call(template="lesson_basic", title="경로 배경", background={"type": "video_frame", "path": str(v), "time": 5})
    assert r2["ok"]
    types = [o["type"] for o in projects.load_raw(proj["id"])["outputs"]]
    assert types.count("thumbnail") == 1
