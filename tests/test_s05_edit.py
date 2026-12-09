from pathlib import Path

import pytest

from studio import ffmpeg, projects
from studio.jobs import queue
from studio.edit import edl, remap
from studio.errors import StudioError
from studio.subtitles.srt import parse_srt
from studio.tools import edit_tools
from test_s01_mcp import _call, _run_session
from test_s03_helpers import TEST_STYLE, install_test_fonts, run_ff


@pytest.mark.parametrize(("a", "b", "expected"), [
    (0, 1, (2, 3)), (1, 2, (3, 4)), (3, 5, (4, 5)), (5, 6, (5, 6)),
    (6, 7, (6, 7)), (2, 3, None), (7, 8, None), (1, 5, (3, 5)),
    (4, 4.25, None), (3.9, 4.4, (4, 4.4)), (6.7, 7.4, (6.7, 7)),
])
def test_remap(a, b, expected):
    timeline = remap.build_map([{"start": 0, "end": 2}, {"start": 4, "end": 7}], 2)
    result = timeline.remap([{"start": a, "end": b, "kind": "key"}])
    assert [(r["start"], r["end"], r["kind"]) for r in result] == (
        [(*expected, "key")] if expected else [])


@pytest.mark.parametrize("plan", [
    {"keep": [{"start": 2, "end": 5}, {"start": 4, "end": 6}]},
    {"keep": [{"start": 4, "end": 5}, {"start": 1, "end": 2}]},
    {"keep": [{"start": 0, "end": 11}]},
    {"intro": {"path": "missing_file.Edit_Test.mp4"}},
])
def test_invalid_edl(studio_env, plan):
    with pytest.raises(StudioError):
        edl.normalize(plan, 10, studio_env.settings())


@pytest.mark.ffmpeg
def test_mcp_edit_flow(studio_env, tmp_path, make_test_video):
    install_test_fonts(studio_env)
    source = make_test_video(studio_env.inbox / "편집 원본 (테스트).mp4", seconds=6)

    async def body(session):
        project = (await _call(session, "create_project", {"source_path": str(source), "name": "컷 편집"}))["project"]
        project_id = project["id"]

        async def run(name, **params):
            queued = await _call(session, name, {"project_id": project_id, **params})
            assert queued["ok"], queued
            reply = await _call(session, "wait_job", {"job_id": queued["job_id"], "timeout_sec": 45})
            assert reply["job"]["status"] == "done", reply
            return reply["job"]["result"]

        candidates = await run("suggest_cuts")
        assert Path(candidates["candidates_path"]).exists()
        response = await _call(session, "set_edit_plan", {"project_id": project_id, "plan": {
            "keep": [{"start": .5, "end": 1.5}, {"start": 3, "end": 5}]}})
        assert response["ok"], response
        before = await _call(session, "add_segments", {"project_id": project_id, "segments": [
            {"start": 3.5, "end": 4.5, "text": {"ko": "안녕하세요", "en": "Hello"}}]})
        assert before["ok"], before
        preview = await run("render_edit", burn_subtitles=False, encoder="x264", preview_seconds=60)
        full = await run("render_edit", burn_subtitles=False, encoder="x264")
        assert preview["duration"] == pytest.approx(3, abs=.08)
        assert full["duration"] == pytest.approx(3, abs=.08)
        for language, text in (("ko", "안녕하세요"), ("en", "Hello")):
            path = Path(full["output"]).with_suffix(f".{language}.srt")
            assert parse_srt(path.read_text(encoding="utf-8")) == [{"start": 1.5, "end": 2.5, "text": text}]
        after = await _call(session, "get_segments", {"project_id": project_id})
        assert after["segments"][0]["start"] == 3.5
        job = queue.enqueue("render_edit", {"plan": response["plan"], "style": TEST_STYLE,
                            "burn_subtitles": True, "quality": "standard", "encoder": "x264",
                            "preview_seconds": 0, "out_name": "burned"}, project_id=project_id)
        burned = await _call(session, "wait_job", {"job_id": job["id"], "timeout_sec": 45})
        assert burned["job"]["status"] == "done", burned
        burned_path = burned["job"]["result"]["output"]

        def frame(path, timestamp):
            exe, _ = ffmpeg.require_ffmpeg()
            cp = ffmpeg.run_quick([str(exe), "-ss", str(timestamp), "-i", path,
                                   "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "-"])
            cp.check_returncode()
            return cp.stdout

        def differences(t):
            return sum(abs(a-b) for a, b in zip(frame(full["output"], t), frame(burned_path, t)))

        assert differences(2) > differences(1) + 3000
        return {"ok": True}

    assert _run_session(studio_env, tmp_path, body)["result"]["ok"]


@pytest.mark.ffmpeg
def test_intro_logo_and_ducking(studio_env):
    import re
    from PIL import Image

    inbox = studio_env.inbox
    source, intro, logo, music = (inbox / filename for filename in
                                  ("source.mp4", "intro.mp4", "logo.png", "music.wav"))
    run_ff(["-f", "lavfi", "-i", "color=c=black:s=320x240:r=25:d=20", "-f", "lavfi", "-i",
            "sine=f=1000:d=20", "-af", "volume=enable='gte(t,10)':volume=0",
            "-c:v", "libx264", "-c:a", "aac", str(source)], cwd=inbox)
    run_ff(["-f", "lavfi", "-i", "color=c=black:s=160x90:r=25:d=1",
            "-c:v", "libx264", str(intro)], cwd=inbox)
    run_ff(["-f", "lavfi", "-i", "sine=f=200:d=21", str(music)], cwd=inbox)
    Image.new("RGBA", (32, 24), (255, 0, 0, 255)).save(logo)
    project_id = projects.create(str(source), "Assets")["id"]
    update = edit_tools.set_edit_plan(project_id, {"intro": {"path": str(intro)},
                    "logo": {"path": str(logo)}, "bgm": {"path": str(music), "fade_in": 0, "fade_out": 0}})
    assert update["ok"], update
    queued = edit_tools.render_edit(project_id, burn_subtitles=False, encoder="x264")
    job = queue.wait(queued["job_id"], 40)
    assert job["status"] == "done", job
    output = job["result"]["output"]
    assert ffmpeg.probe(output)["duration"] == pytest.approx(21, abs=.04)
    executable, _ = ffmpeg.require_ffmpeg()
    def level(start):
        cp = ffmpeg.run_quick([str(executable), "-ss", str(start), "-i", output, "-t", "5",
                               "-vn", "-af", "bandpass=f=200:width_type=h:w=10,volumedetect", "-f", "null", "-"])
        cp.check_returncode()
        return float(re.search(rb"mean_volume: (-?[\d.]+) dB", cp.stderr)[1])

    quiet, speaking = level(13), level(3)
    assert quiet - speaking >= 6, (quiet, speaking)


@pytest.mark.ffmpeg
def test_300_ranges_use_graph_file(studio_env):
    source = studio_env.inbox / "300.mp4"
    run_ff(["-f", "lavfi", "-i", "color=c=black:s=32x32:r=10:d=90",
            "-c:v", "libx264", str(source)], cwd=studio_env.inbox)
    project_id = projects.create(str(source), "300 keep")["id"]
    plan = {"keep": [{"start": i * .3, "end": round(i * .3 + .2, 2)} for i in range(300)]}
    result = edit_tools.set_edit_plan(project_id, plan)
    assert result["ok"], result
    queued = edit_tools.render_edit(project_id, burn_subtitles=False, encoder="x264")
    job = queue.wait(queued["job_id"], 45)
    assert job["status"] == "done", job
    assert job["result"]["duration"] == pytest.approx(60, abs=.1)


@pytest.mark.ffmpeg
def test_five_cuts_frame_accuracy(studio_env):
    source = studio_env.inbox / "time.mp4"
    run_ff(["-f", "lavfi", "-i", "color=s=64x48:r=25:d=60",
            "-vf", "geq=lum='16+mod(round(T*100),220)':cb=128:cr=128",
            "-c:v", "libx264", "-crf", "0", str(source)], cwd=studio_env.inbox)
    project_id = projects.create(str(source), "Frame timing")["id"]
    starts = [0, 10, 20, 30, 50]
    result = edit_tools.set_edit_plan(project_id, {"keep": [{"start": t, "end": t+2} for t in starts]})
    assert result["ok"], result
    queued = edit_tools.render_edit(project_id, burn_subtitles=False, encoder="x264")
    job = queue.wait(queued["job_id"], 30)
    assert job["status"] == "done", job
    assert job["result"]["duration"] == pytest.approx(10, abs=.1)
    executable, _ = ffmpeg.require_ffmpeg()
    for i, source_start in enumerate(starts):
        frame = ffmpeg.run_quick([str(executable), "-ss", str(i*2 + .6), "-i", job["result"]["output"],
                                  "-frames:v", "1", "-pix_fmt", "yuv420p", "-f", "rawvideo", "-"])
        frame.check_returncode()
        expected = 16 + round((source_start + .6) * 100) % 220
        assert abs(frame.stdout[0] - expected) <= 4
