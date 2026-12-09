"""S03 part F/G, I-7..10: preview sync, render, cancel, Korean/space/parenthesis paths."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from conftest import wait_until
from test_s03_helpers import make_video, real_project, run_ff, use_test_style

from studio.jobs import model as jobmodel
from studio.jobs import queue
from studio.render import encode
from studio.subtitles import model
from studio.tools import render_tools as rt
from studio.tools import subtitle_tools as st

pytestmark = pytest.mark.ffmpeg


def _region_diff(a: Path, b: Path, box=None) -> float:
    """Mean absolute difference (0..255) in the bottom 40 % of the frame."""
    from PIL import Image, ImageChops

    ia, ib = Image.open(a).convert("L"), Image.open(b).convert("L")
    w, h = ia.size
    box = box or (0, int(h * 0.6), w, h)
    diff = ImageChops.difference(ia.crop(box), ib.crop(box))
    data = diff.tobytes()
    return sum(data) / len(data)


@pytest.fixture
def sync_project(studio_env, monkeypatch):
    use_test_style(studio_env, monkeypatch)
    v = make_video(studio_env.inbox / "싱크 테스트 (60s).mp4", 60, size="640x360", color="gray", audio="aac")
    proj = real_project(studio_env, v, langs=["ko", "en"])
    r = st.add_segments(proj["id"], [
        {"start": 10.0, "end": 12.0, "text": {"ko": "첫 번째 자막입니다", "en": "First subtitle"}},
        {"start": 45.0, "end": 47.0, "text": {"ko": "두 번째 자막입니다", "en": "Second subtitle"}},
    ])
    assert r["ok"], r
    return proj


def test_sync_preview_frames(sync_project):
    pid = sync_project["id"]
    res = rt.preview_frames(pid, "s03_test", [30.0, 10.2, 9.7, 45.2, 44.7], return_images=False)
    assert res["ok"], res
    assert res["alignment"] == "setpts_shift" and res["font_check"]["ok"]
    png = {f["time"]: Path(f["png"]) for f in res["frames"]}
    base = png[30.0]
    on1, off1 = _region_diff(png[10.2], base), _region_diff(png[9.7], base)
    on2, off2 = _region_diff(png[45.2], base), _region_diff(png[44.7], base)
    assert on1 > 1.0 and on2 > 1.0, (on1, on2)  # measured about 2.5
    assert off1 < 0.2 and off2 < 0.2, (off1, off2)


def test_preview_frames_auto_times_and_images(sync_project):
    pid = sync_project["id"]
    res = rt.preview_frames(pid, "s03_test", [], 2, True)
    assert isinstance(res, list) and res[0]["ok"]
    assert [f["time"] for f in res[0]["frames"]] == [11.0, 46.0]
    imgs = res[1:]
    assert len(imgs) == 2
    for im in imgs:
        assert im.data[:2] == b"\xff\xd8" and len(im.data) <= 150 * 1024
    assert all(Path(f["png"]).parent.name == "preview" for f in res[0]["frames"])
    bad = rt.preview_frames(pid, "s03_test", [999], 1, False)
    assert bad["code"] == "invalid_params"


def test_sync_render_preview_clip(sync_project, studio_env, tmp_path):
    pid = sync_project["id"]
    r = rt.render_preview_clip(pid, "s03_test", 44, 4)
    assert r["ok"], r
    job = queue.wait(r["job_id"], 50)
    assert job["status"] == "done", job
    clip = Path(job["result"]["output"])
    assert job["result"]["alignment"] == "setpts_shift"
    assert abs(job["result"]["duration"] - 4.0) < 0.2
    # clip time t = source time 44 + t
    for name, t in (("base", 0.2), ("off", 0.7), ("on", 1.2)):
        run_ff(["-i", str(clip), "-ss", f"{t}", "-frames:v", "1", "-update", "1", f"{name}.png"], cwd=tmp_path)
    on = _region_diff(tmp_path / "on.png", tmp_path / "base.png")
    off = _region_diff(tmp_path / "off.png", tmp_path / "base.png")
    assert on > 1.0 and off < 0.3, (on, off)  # measured about 2.5 and 0.0


def _job_log(studio_env, job_id: str) -> str:
    return jobmodel.log_path(job_id, studio_env.settings()).read_text(encoding="utf-8", errors="replace")


@pytest.mark.parametrize("audio", ["aac", "mp3"])
def test_render_x264_and_audio_handling(studio_env, monkeypatch, audio):
    from studio import ffmpeg as ff
    from studio import projects

    use_test_style(studio_env, monkeypatch)
    v = make_video(studio_env.inbox / f"강의 원본 ({audio}).mp4", 20, size="1280x720", audio=audio)
    proj = real_project(studio_env, v, langs=["ko", "roman", "en"])
    pid = proj["id"]
    st.add_segments(pid, [
        {"start": 1, "end": 4, "text": {"ko": "천천히 말해 주세요", "roman": "cheoncheonhi malhae juseyo",
                                        "en": "Please speak slowly"}},
        {"start": 2, "end": 8, "kind": "key", "text": {"ko": "-아/어 주세요", "en": "please do"}},
        {"start": 9, "end": 12, "kind": "note", "text": {"ko": "존댓말"}},
        {"start": 13, "end": 16, "text": {"ko": "감사합니다", "en": "Thank you"}},
    ])
    r = rt.render_video(pid, "s03_test", "standard", "x264", "결과 (최종)")
    assert r["ok"], r
    job = queue.wait(r["job_id"], 50)
    assert job["status"] == "done", job
    res = job["result"]
    out = Path(res["output"])
    assert out.name == "결과_(최종)_s03_test.mp4" and out.exists()
    assert res["encoder"] == "x264" and res["speed_x"] > 0 and res["font_check"]["ok"]
    info = ff.probe(out)
    assert info["vcodec"] == "h264" and info["has_audio"] and info["acodec"] == "aac"
    assert abs(info["duration"] - proj["source"]["probe"]["duration"]) <= 0.2
    log = _job_log(studio_env, r["job_id"])
    if audio == "aac":
        assert "-c:a copy" in log
    else:
        assert "-c:a aac -b:a 192k" in log
    assert "subtitles=subs.ass:fontsdir=fonts" in log and "-c:v libx264 -preset veryfast -crf 18" in log
    names = sorted(Path(p).name for p in res["srt"])
    assert names == ["결과_(최종)_s03_test.en.srt", "결과_(최종)_s03_test.ko.srt",
                     "결과_(최종)_s03_test.ko_roman_en.srt", "결과_(최종)_s03_test.roman.srt"]
    assert Path(res["ass"]).read_text(encoding="utf-8").count("Dialogue:") == 4
    types = [o["type"] for o in projects.load_raw(pid)["outputs"]]
    assert types.count("render") == 1 and types.count("ass") == 1 and types.count("srt") == 4
    assert not list(out.parent.glob("*.part*"))


def test_render_refuses_invalid_document(studio_env, monkeypatch):
    use_test_style(studio_env, monkeypatch)
    v = make_video(studio_env.inbox / "bad.mp4", 3, size="320x240")
    proj = real_project(studio_env, v)
    doc = model.load_doc(proj["id"])
    doc["segments"] = [{"id": "s0001", "start": 0, "end": 2, "kind": "dialogue", "text": {"ko": "가"}},
                       {"id": "s0002", "start": 1, "end": 2.5, "kind": "dialogue", "text": {"ko": "나"}}]
    model.save_doc(proj["id"], doc, mark_edited=False)
    r = rt.render_video(proj["id"], "s03_test", encoder="x264")
    job = queue.wait(r["job_id"], 50)
    assert job["status"] == "failed" and job["error"]["code"] == "subtitle_invalid"
    assert rt.render_video(proj["id"], "s03_test", quality="ultra")["code"] == "invalid_params"
    assert rt.render_preview_clip(proj["id"], "s03_test", 0, 31)["code"] == "invalid_params"


def test_render_cancel_leaves_no_part(studio_env, monkeypatch):
    use_test_style(studio_env, monkeypatch)
    v = make_video(studio_env.inbox / "긴 영상 (취소).mp4", 240, size="1920x1080")
    proj = real_project(studio_env, v)
    st.add_segments(proj["id"], [{"start": i * 4, "end": i * 4 + 3, "text": {"ko": f"자막 {i}", "en": f"line {i}"}}
                                 for i in range(55)])
    r = rt.render_video(proj["id"], "s03_test", "high", "x264")
    assert wait_until(lambda: jobmodel.load_job(r["job_id"], studio_env.settings())["status"] == "running", 20)
    time.sleep(3)
    out_dir = Path(proj["source"]["path"]).parent  # sanity: the source folder is untouched
    queue.cancel(r["job_id"])
    job = queue.wait(r["job_id"], 30)
    assert job["status"] == "cancelled", job
    from studio import projects

    pdir = projects.project_dir(proj["id"])
    assert not list((pdir / "out").rglob("*.part*")) and not list((pdir / "out").glob("*.mp4"))
    assert sorted(p.name for p in out_dir.iterdir()) == ["긴 영상 (취소).mp4"]


def test_encode_args():
    assert encode.video_encode_args("x264", "high", {}) == \
        ["-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p"]
    assert encode.video_encode_args("nvenc", "standard", {"color_primaries": "bt709", "color_transfer": "bt709",
                                                          "color_space": "bt709", "color_range": "tv"})[-8:] == \
        ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv"]
    assert encode.video_encode_args("nvenc", "high", {"color_space": "unknown"}) == \
        ["-c:v", "h264_nvenc", "-preset", "p7", "-rc", "vbr", "-cq", "18", "-b:v", "0", "-pix_fmt", "yuv420p"]
    assert encode.audio_encode_args({"has_audio": False}) == ["-an"]
    assert encode.audio_encode_args({"has_audio": True, "acodec": "aac"}) == ["-c:a", "copy"]
    assert encode.audio_encode_args({"has_audio": True, "acodec": "opus"}) == ["-c:a", "aac", "-b:a", "192k"]
    assert encode.pick_encoder("auto", True) == ("nvenc", [])
    assert encode.pick_encoder("nvenc", False)[0] == "x264"
    assert encode.color_warnings({"pix_fmt": "yuv420p10le"}) and not encode.color_warnings({"pix_fmt": "yuv420p"})


def test_sync_negative_control_without_shift(sync_project, tmp_path):
    """Control: `-ss 45.2` before `-i` *without* the setpts shift shows no subtitle at source 45.2
    (the filter sees time 0), while our aligned filter shows it. This is why method (b) is used."""
    from studio import projects
    from studio.render import burn

    proj = projects.load_raw(sync_project["id"])
    burn.prepare(proj, "s03_test", tmp_path, strict=True)
    src = proj["source"]["path"]
    run_ff(["-ss", "45.2", "-i", src, "-vf", burn.subtitle_filter("subs.ass", "fonts"), "-frames:v", "1",
            "-update", "1", "naive.png"], cwd=tmp_path)
    run_ff(["-ss", "45.2", "-i", src, "-vf", burn.aligned_filter(45.2), "-frames:v", "1", "-update", "1",
            "aligned.png"], cwd=tmp_path)
    run_ff(["-ss", "30", "-i", src, "-frames:v", "1", "-update", "1", "base.png"], cwd=tmp_path)
    assert _region_diff(tmp_path / "naive.png", tmp_path / "base.png") < 0.2
    assert _region_diff(tmp_path / "aligned.png", tmp_path / "base.png") > 1.0
