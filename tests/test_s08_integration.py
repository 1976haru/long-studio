"""S08 exercises the production MCP protocol over stdio with isolated fixtures."""

import json
import shutil
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
import pytest
from mcp import ClientSession, stdio_client

from conftest import REPO
from studio import ffmpeg
from studio.jobs import model, queue, worker
from studio.settings import write_json_atomic
from studio.subtitles.srt import parse_srt
from test_s01_jobs_worker import _kill_worker
from test_s01_mcp import _params
from test_s03_helpers import TEST_STYLE, install_test_fonts, run_ff
from test_s06_engines import _fake_long, _fake_shorts, _set_settings

STYLE = TEST_STYLE["name"]


@pytest.fixture
def client(studio_env, tmp_path):
    install_test_fonts(studio_env)
    styles = studio_env.root / "styles"
    shutil.copytree(REPO / "templates/subtitle", styles)
    write_json_atomic(styles / f"{STYLE}.json", TEST_STYLE)
    maxima = {}
    byte_max = {}

    @asynccontextmanager
    async def session():
        params = _params(studio_env, tmp_path)
        params.args = [str(REPO / "tests/e2e/s08_server.py"), str(styles)]
        with (tmp_path / f"mcp-{time.monotonic_ns()}.log").open("w", encoding="utf-8") as log:
            async with stdio_client(params, errlog=log) as (read, write):
                async with ClientSession(read, write) as conn:
                    await conn.initialize()

                    async def call(tool, expected=None, images=0, **args):
                        start = time.perf_counter()
                        with anyio.fail_after(52 if tool == "wait_job" else 30):
                            result = await conn.call_tool(tool, args)
                        elapsed = time.perf_counter() - start
                        maxima[tool] = max(maxima.get(tool, 0), elapsed)
                        assert not result.is_error, (tool, result)
                        payload = result.content[0].text
                        size = len(payload.encode("utf-8"))
                        byte_max[tool] = max(byte_max.get(tool, 0), size)
                        assert size <= 20_000, (tool, size)
                        assert sum(item.type == "image" for item in result.content) >= images
                        value = json.loads(payload)
                        if expected is None:
                            assert value["ok"], (tool, value)
                        else:
                            assert not value["ok"] and value["code"] in expected, (tool, value)
                        return value

                    yield conn, call

    yield session, maxima
    print("S08_SECONDS", json.dumps(maxima, sort_keys=True))
    print("S08_BYTES", json.dumps(byte_max, sort_keys=True))


async def _job(call, job_id, target="done"):
    for _ in range(6):
        reply = await call("wait_job", job_id=job_id, timeout_sec=25)
        if reply["finished"]:
            assert reply["job"]["status"] == target, reply
            return reply["job"]
    pytest.fail(f"Job did not finish: {job_id}")


async def _run_job(call, tool, **args):
    reply = await call(tool, **args)
    return (await _job(call, reply["job_id"]))["result"]


def _long_path(inbox):
    folder = inbox
    while len(str(folder)) < 160:
        folder /= "한글 폴더 (편집) 0123456789"
    folder.mkdir(parents=True)
    return folder / "한국어 강의 (lesson 01) 최종 원본.mp4"


@pytest.mark.ffmpeg
def test_lesson_edit_thumbnail_kit_and_engines(studio_env, client, monkeypatch, make_test_video):
    path = _long_path(studio_env.inbox)
    assert len(str(path)) >= 185
    print("S08_SOURCE_PATH_CHARS", len(str(path)))
    run_ff(["-f", "lavfi", "-i", "testsrc2=s=320x240:r=25:d=90", "-f", "lavfi", "-i",
            "sine=f=440:d=90", "-af", "volume=enable='between(t,0.5,2)':volume=0",
            "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(path)], studio_env.inbox)
    fake = studio_env.inbox / "transcript.json"
    write_json_atomic(fake, {"schema": "transcript.v1", "language": "ko", "model": "fake",
                             "segments": [{"start": 2.4 + 1.75*i, "end": 3.4 + 1.75*i, "text": "안녕하세요."}
                                          for i in range(45)]})
    monkeypatch.setenv("LONG_STUDIO_STT_FAKE", str(fake))
    monkeypatch.setenv("LOCALAPPDATA", str(studio_env.root / "isolated-app-data"))
    long = _fake_long(studio_env.root)
    shorts = _fake_shorts(studio_env.root)
    _set_settings(studio_env, long_repo_path=str(long), shorts_repo_path=str(shorts), shorts_python=sys.executable)
    a = make_test_video(studio_env.inbox / "첫 SET.mp4")
    b = make_test_video(studio_env.inbox / "둘째 SET.mp4")

    def snapshot(*repos):
        return {str(p): p.read_bytes() for repo in repos for p in repo.rglob("*")
                if p.is_file() and "__pycache__" not in p.parts}

    original_engines = snapshot(long, shorts)
    connect, maxima = client

    async def scenario():
        async with connect() as (conn, call):
            inventory = {item.name for item in (await conn.list_tools()).tools}
            assert (await call("studio_status"))["ffmpeg"]
            assert (await call("probe_media", path=str(path)))["duration"] == pytest.approx(90, abs=.1)
            project = (await call("create_project", source_path=str(path), name="강의 (S08)"))["project"]
            pid = project["id"]
            assert (await _run_job(call, "transcribe", project_id=pid))["device"] == "fake"
            await call("resegment", project_id=pid)
            offset, count = 0, 0
            while offset is not None:
                page = await call("get_segments", project_id=pid, offset=offset, limit=40)
                updates = [{"id": cue["id"], "text": {"en": "Hello."}} for cue in page["segments"]]
                assert (await call("update_segments", project_id=pid, updates=updates))["updated"] == len(updates)
                count += len(updates)
                offset = page["next_offset"]
            assert count == 45
            assert (await call("romanize", project_id=pid))["updated"] == 45
            await call("update_project", project_id=pid, subtitle_languages=["ko", "roman", "en"])
            assert (await call("validate_subtitles", project_id=pid, style=STYLE))["passed"]
            await call("preview_frames", project_id=pid, style=STYLE, times=[3], images=1)
            result = await _run_job(call, "render_video", project_id=pid, style=STYLE, encoder="x264")
            assert result["font_check"]["ok"] and result["font_check"]["selected"]
            assert ffmpeg.probe(result["output"])["duration"] == pytest.approx(90, abs=.1)
            assert any(str(item["path"]).endswith(".en.srt") for item in result["outputs"])
            cuts = await _run_job(call, "suggest_cuts", project_id=pid, min_silence=1)
            assert cuts["count"] >= 1
            keep = [{"start": 0, "end": 1}, {"start": 2, "end": 90}]
            await call("set_edit_plan", project_id=pid, plan={"keep": keep})
            assert (await call("get_edit_plan", project_id=pid))["plan"]["keep"] == keep
            edited = await _run_job(call, "render_edit", project_id=pid, style=STYLE, encoder="x264")
            cues = parse_srt(Path(edited["output"]).with_suffix(".en.srt").read_text(encoding="utf-8"))
            assert cues[0] == {"start": 1.4, "end": 2.4, "text": "Hello."}
            frames = await call("suggest_frames", project_id=pid, count=4, images=1)
            thumbnail = await call("make_thumbnail", template="lesson_basic", title="한국어 강의",
                                   project_id=pid, background={"type": "video_frame",
                                   "time": frames["best_times"][0]}, variants=3, images=1,
                                   overrides={"blocks.title.font": "StudioTest Sans"})
            assert len(thumbnail["files"]) == 3 and all(Path(f["path"]).is_file() for f in thumbnail["files"])
            kit = await call("export_capcut_kit", project_id=pid)
            assert {"fonts_needed.txt", "source_video.txt", "HOW_TO_KO.txt"} <= set(kit["files"])
            assert len([f for f in kit["files"] if f.endswith(".srt")]) == 4
            assert any(f.startswith("thumbnail.") for f in kit["files"])
            args = {"sets": [str(a), str(b)], "mode": "rounds", "rounds": 2}
            plan = await call("plan_playlist", **args)
            playlist = await _run_job(call, "build_playlist", **args)
            assert playlist["stream_copy_verified"] and playlist["duration"] == pytest.approx(plan["expected_duration"], abs=.5)
            short_args = {"audio": str(a), "background": str(b), "use_nvenc": False}
            short = await _run_job(call, "make_short", **short_args)
            assert Path(short["output"]).read_bytes().startswith(b"fake mp4 ")
            await _run_job(call, "shorts_highlights", audio=str(a))
            await _run_job(call, "make_shorts_batch", audio_files=[str(a)], background_files=[str(b)], use_nvenc=False)
            await _remaining_tools(call, pid, path)
            assert inventory == set(maxima), (inventory - set(maxima), set(maxima) - inventory)

    anyio.run(scenario)
    assert snapshot(long, shorts) == original_engines


async def _remaining_tools(call, pid, video):
    await call("get_project", project_id=pid)
    await call("list_projects")
    await call("list_fonts", limit=5)
    await call("list_templates", kind="subtitle")
    await call("build_subtitles", project_id=pid, style=STYLE)
    await _run_job(call, "render_preview_clip", project_id=pid, style=STYLE, start=2, duration=2)
    extra = await call("add_segments", project_id=pid, segments=[{"start": 85, "end": 86, "text": {"ko": "안녕"}}])
    await call("delete_segments", project_id=pid, ids=extra["added"])
    await call("import_subtitles", project_id=pid, path=str(video.with_name("missing.srt")), lang="ko",
               expected={"input_not_found"})
    await call("check_capcut")
    await call("make_capcut_draft", project_id=pid, expected={"capcut_not_found", "capcut_running", "capcut_draft_disabled"})
    reply = await call("run_selftest")
    await _job(call, reply["job_id"])
    await call("list_jobs", limit=2)
    await call("job_status", job_id=reply["job_id"])
    assert (await call("cancel_job", job_id=reply["job_id"]))["status"] == "done"


@pytest.mark.ffmpeg
def test_fifo_cancel_second_and_serial_ffmpeg(studio_env, client):
    connect, _ = client

    async def scenario():
        # Give the five MCP calls a stable queued starting point.
        blocker = queue.enqueue("selftest", {"duration": 12, "realtime": True})["id"]
        async with connect() as (_, call):
            ids = [(await call("run_selftest"))["job_id"] for _ in range(5)]
            await call("cancel_job", job_id=ids[1])
            await _job(call, ids[1], "cancelled")
            await call("cancel_job", job_id=blocker)
            survivors = [ids[i] for i in (0, 2, 3, 4)]
            for job_id in survivors:
                await _job(call, job_id)
            log = (studio_env.data / "logs" / "worker.log").read_text(encoding="utf-8")
            lifecycle = []
            for line in log.splitlines():
                for job_id in ids:
                    if f"job {job_id} (" in line and line.endswith("started"):
                        lifecycle.append((job_id, "start"))
                    if f"job {job_id} finished: done" in line:
                        lifecycle.append((job_id, "finish"))
            assert lifecycle == [(job_id, event) for job_id in survivors for event in ("start", "finish")]
            for job_id in survivors:
                assert "$ ffmpeg " in model.log_path(job_id).read_text(encoding="utf-8")

    anyio.run(scenario)


@pytest.mark.ffmpeg
def test_render_interrupted_and_recovers(studio_env, client, make_test_video):
    media = make_test_video(studio_env.inbox / "다시 렌더 (1).mp4", seconds=16, size="1280x720")
    connect, _ = client

    async def scenario():
        async with connect() as (_, call):
            pid = (await call("create_project", source_path=str(media), name="복구"))["project"]["id"]
            started = await call("render_video", project_id=pid, style=STYLE, encoder="x264", quality="high")
            job_id = started["job_id"]
            with anyio.fail_after(15):
                while not list(studio_env.data.rglob("*.part.mp4")):
                    assert model.load_job(job_id)["status"] not in model.TERMINAL
                    await anyio.sleep(.03)
            old_pid = _kill_worker(studio_env)
            replacement = await call("run_selftest")
            broken = await _job(call, job_id, "interrupted")
            assert broken["error"]["code"] == "worker_unavailable"
            assert not model.workdir_path(job_id).exists()
            assert not list(studio_env.data.rglob("*.part.mp4"))
            await _job(call, replacement["job_id"])
            assert worker.read_info(studio_env.settings())["pid"] != old_pid

    anyio.run(scenario)


@pytest.mark.ffmpeg
def test_two_servers_share_worker_and_atomic_revision(studio_env, client, make_test_video):
    media = make_test_video(studio_env.inbox / "동시 작업.mp4")
    connect, _ = client

    async def scenario():
        async with connect() as (_, a), connect() as (_, b):
            pid = (await a("create_project", source_path=str(media), name="동시 수정"))["project"]["id"]
            initial = await a("add_segments", project_id=pid, segments=[{"start": 0, "end": 1, "text": {"ko": "안녕"}}])
            assert (await a("studio_status"))["server_pid"] != (await b("studio_status"))["server_pid"]
            ids, revisions = [], []

            async def edit(call, language, text):
                reply = await call("update_segments", project_id=pid,
                                   updates=[{"id": initial["added"][0], "text": {language: text}}])
                revisions.append(reply["revision"])
                ids.append((await call("run_selftest"))["job_id"])

            async with anyio.create_task_group() as group:
                group.start_soon(edit, a, "en", "Hello")
                group.start_soon(edit, b, "roman", "annyeong")
            left, right = await a("studio_status"), await b("studio_status")
            assert left["worker"]["pid"] == right["worker"]["pid"]
            for job_id in ids:
                assert (await _job(a, job_id))["schema"] == "job.v1"
            final = await b("get_segments", project_id=pid)
            assert sorted(revisions) == [initial["revision"] + 1, initial["revision"] + 2]
            assert final["revision"] == max(revisions)
            assert final["segments"][0]["text"] == {"ko": "안녕", "en": "Hello", "roman": "annyeong"}
            log = (studio_env.data / "logs" / "worker.log").read_text(encoding="utf-8")
            assert log.count("worker started pid=") == 1

    anyio.run(scenario)


@pytest.mark.ffmpeg
def test_500_segments_paged_write_and_read(studio_env, client):
    media = studio_env.inbox / "500구간.mp4"
    run_ff(["-f", "lavfi", "-i", "color=black:s=32x32:r=2:d=501", "-c:v", "libx264", str(media)], studio_env.inbox)
    connect, _ = client

    async def scenario():
        async with connect() as (_, call):
            pid = (await call("create_project", source_path=str(media), name="500 구간"))["project"]["id"]
            sample = {"ko": " ".join(["천천히 말해 주세요."] * 5),
                      "roman": " ".join(["Cheoncheonhi malhae juseyo."] * 5),
                      "en": " ".join(["Please speak slowly while you practice this expression today."] * 5)}
            for base in range(0, 500, 40):
                await call("add_segments", project_id=pid, segments=[
                    {"start": i, "end": i+.8, "text": sample} for i in range(base, min(base+40, 500))])
            expected = []
            offset = 0
            short_page_seen = False
            while offset is not None:
                page = await call("get_segments", project_id=pid, offset=offset, limit=40)
                assert page["total"] == 500
                assert "truncated" not in page
                next_offset = page["next_offset"]
                if next_offset is not None:
                    assert next_offset == offset + len(page["segments"]) > offset
                    short_page_seen |= len(page["segments"]) < 40
                updates = [{"id": cue["id"], "text": {"en": f"Updated {cue['id']}. " + sample["en"]}}
                           for cue in page["segments"]]
                assert (await call("update_segments", project_id=pid, updates=updates))["updated"] == len(updates)
                expected.extend(updates)
                offset = next_offset
            assert short_page_seen
            assert len(expected) == 500 and len({cue["id"] for cue in expected}) == 500
            reread = []
            offset = 0
            while offset is not None:
                page = await call("get_segments", project_id=pid, offset=offset, limit=40)
                reread.extend({**cue["text"], "id": cue["id"]} for cue in page["segments"])
                offset = page["next_offset"]
            assert reread == [{**sample, "en": update["text"]["en"], "id": update["id"]}
                              for update in expected]

    anyio.run(scenario)


@pytest.mark.ffmpeg
def test_expected_errors_over_stdio(studio_env, client, make_test_video):
    media = make_test_video(studio_env.inbox / "검사 (1).mp4", seconds=4)
    broken = studio_env.inbox / "깨진.srt"
    broken.write_bytes(b"not a subtitle")
    styles = studio_env.root / "styles"
    bad_style = {**TEST_STYLE, "name": "unknown_font", "lines": {
        **TEST_STYLE["lines"], "ko": {**TEST_STYLE["lines"]["ko"], "font": "Nonexistent Font S08"}}}
    write_json_atomic(styles / "unknown_font.json", bad_style)
    connect, _ = client

    async def scenario():
        async with connect() as (_, call):
            pid = (await call("create_project", source_path=str(media), name="오류 검사"))["project"]["id"]
            await call("probe_media", path=str(media.with_name("missing.mp4")), expected={"input_not_found"})
            outside = studio_env.root / "outside.mp4"
            outside.touch()
            await call("probe_media", path=str(outside), expected={"path_not_allowed"})
            await call("import_subtitles", project_id=pid, path=str(broken), lang="ko", expected={"invalid_params"})
            await call("add_segments", project_id=pid, segments=[{"start": 0, "end": 0, "text": {"ko": "안녕"}}],
                       expected={"subtitle_invalid"})
            await call("set_edit_plan", project_id=pid, plan={"keep": [{"start": 2, "end": 1}]},
                       expected={"invalid_params"})
            await call("add_segments", project_id=pid, segments=[{"start": 0, "end": 1, "text": {"ko": "안녕"}}])
            await call("validate_subtitles", project_id=pid, style="unknown_font", expected={"font_not_found"})

    anyio.run(scenario)
