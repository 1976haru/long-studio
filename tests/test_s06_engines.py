"""S06: long (playlist) and shorts bridges with fake engines; real engines only with
LONG_REPO_PATH / SHORTS_REPO_PATH (slow)."""

from __future__ import annotations

import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path

import pytest
from conftest import wait_until

from studio.engines import long_bridge, shorts_bridge
from studio.errors import StudioError
from studio.jobs import model as jobmodel
from studio.jobs import queue
from studio.jobs.registry import JobContext
from studio.tools import engine_tools as et

FIX = Path(__file__).resolve().parent / "fixtures" / "s06"


def _set_settings(env, **kw):
    cfg = json.loads(env.settings_file.read_text(encoding="utf-8"))
    cfg.update(kw)
    env.settings_file.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def _fake_long(root: Path, core_text: str | None = None) -> Path:
    repo = root / "long (가짜)"
    (repo / "app").mkdir(parents=True)
    (repo / "app" / "core.py").write_text(core_text or (FIX / "fake_long_core.py").read_text(encoding="utf-8"),
                                         encoding="utf-8")
    (repo / "VERSION").write_text("9.9.9-fake\n", encoding="utf-8")
    (repo / ".git" / "refs" / "heads").mkdir(parents=True)
    (repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (repo / ".git" / "refs" / "heads" / "main").write_text("0123456789abcdef0123456789abcdef01234567\n",
                                                           encoding="utf-8")
    return repo


def _fake_shorts(root: Path) -> Path:
    repo = root / "shorts (가짜)"
    repo.mkdir()
    shutil.copy(FIX / "fake_shorts_cli.py", repo / "shorts_cli.py")
    return repo


@pytest.fixture
def long_env(studio_env):
    repo = _fake_long(studio_env.root)
    _set_settings(studio_env, long_repo_path=str(repo))
    return studio_env


@pytest.fixture
def shorts_env(studio_env):
    repo = _fake_shorts(studio_env.root)
    _set_settings(studio_env, shorts_repo_path=str(repo), shorts_python=sys.executable)
    return studio_env


# ------------------------------------------------------------------ long: no FFmpeg needed
def test_long_not_configured(studio_env):
    r = et.plan_playlist(["a.mp4"], "rounds", 1)
    assert r["code"] == "engine_not_configured" and "long_repo_path" in r["hint"]
    assert et.status()["long"]["configured"] is False


def test_long_contract_mismatch(studio_env):
    text = (FIX / "fake_long_core.py").read_text(encoding="utf-8")
    text = text.replace("def build_round_plan(infos: Sequence[VideoInfo], rounds: int)",
                        "def build_round_plan(infos: Sequence[VideoInfo], count: int)")
    repo = _fake_long(studio_env.root, text)
    _set_settings(studio_env, long_repo_path=str(repo))
    with pytest.raises(StudioError) as ei:
        long_bridge.load()
    assert ei.value.code == "engine_failed" and "long 저장소 버전이 바뀌었습니다" in ei.value.message
    assert "build_round_plan(infos, count)" in ei.value.message
    assert et.build_playlist(["x.mp4"], "rounds", 2)["code"] == "engine_failed"


def test_long_contract_keyword_only_and_missing_class(studio_env):
    text = (FIX / "fake_long_core.py").read_text(encoding="utf-8")
    text = text.replace("def run_concat_copy(*, ffmpeg", "def run_concat_copy(ffmpeg").replace(
        "class BuildCancelled(RuntimeError):\n    pass", "BuildCancelled = 1")
    repo = _fake_long(studio_env.root, text)
    _set_settings(studio_env, long_repo_path=str(repo))
    with pytest.raises(StudioError) as ei:
        long_bridge.load()
    assert "run_concat_copy(키워드 전용 아님)" in ei.value.message and "BuildCancelled(클래스 없음)" in ei.value.message


def test_long_engine_info_and_packed_refs(long_env):
    _, info = long_bridge.load()
    assert info["version"] == "9.9.9-fake" and info["commit"].startswith("0123456789abcdef")
    repo = Path(info["repo"])
    (repo / ".git" / "refs" / "heads" / "main").unlink()
    (repo / ".git" / "packed-refs").write_text("# pack-refs\nfedcba9876543210fedcba9876543210fedcba98 refs/heads/main\n",
                                               encoding="utf-8")
    assert long_bridge.git_commit(repo).startswith("fedcba98")
    st = et.status()["long"]
    assert st["contract_ok"] is True and st["version"] == "9.9.9-fake"


def test_long_argument_checks(long_env):
    assert et.plan_playlist([], "rounds", 2)["code"] == "invalid_params"
    assert et.plan_playlist(["a"], "loop", 2)["code"] == "invalid_params"
    assert et.plan_playlist(["a"], "rounds", 0)["code"] == "invalid_params"
    assert et.plan_playlist(["a"] * 51, "rounds", 1)["code"] == "invalid_params"
    assert et.plan_playlist(["C:/elsewhere/a.mp4"], "rounds", 1)["code"] in ("path_not_allowed", "input_not_found")


# ------------------------------------------------------------------ long: with FFmpeg
@pytest.fixture
def two_sets(long_env, make_test_video):
    a = make_test_video(long_env.inbox / "SET 1 (가).mp4", 2.0, "320x240")
    b = make_test_video(long_env.inbox / "SET 2 (나).mp4", 3.0, "320x240")
    return [str(a), str(b)]


@pytest.mark.ffmpeg
def test_plan_rounds_and_time(long_env, two_sets):
    r = et.plan_playlist(two_sets, "rounds", 3)
    assert r["ok"] and r["compatible"] and r["segments"] == 6 and r["cycles"] == 3
    one = sum(x["duration"] for x in r["sets"])
    assert r["expected_duration"] == pytest.approx(one * 3, abs=0.01)
    assert r["output"].endswith("SET_1_(가)_3R_FINAL.mp4") or r["output"].endswith("SET 1 (가)_3R_FINAL.mp4")
    assert r["engine"]["version"] == "9.9.9-fake" and "_mod" not in r and r["disk"]["ok"]
    t = et.plan_playlist(two_sets, "time", hours=0, minutes=1)
    assert t["ok"] and t["expected_duration"] == 60 and t["expected_hms"] == "00:01:00"
    assert any("끊길 수 있습니다" in w for w in t["warnings"])
    bad = et.plan_playlist(two_sets, "time", hours=13)
    assert bad["code"] == "invalid_params"


@pytest.mark.ffmpeg
def test_plan_incompatible_sets(long_env, two_sets, make_test_video):
    c = make_test_video(long_env.inbox / "SET 3 다른크기.mp4", 2.0, "640x360")
    r = et.plan_playlist([*two_sets, str(c)], "rounds", 2)
    assert r["ok"] and r["compatible"] is False and any("무재인코딩 연결 불가" in w for w in r["warnings"])


@pytest.mark.ffmpeg
def test_build_playlist_matches_plan(long_env, two_sets):
    from studio import ffmpeg as ff

    plan = et.plan_playlist(two_sets, "rounds", 3)
    r = et.build_playlist(two_sets, "rounds", 3)
    assert r["ok"], r
    job = queue.wait(r["job_id"], 50)
    assert job["status"] == "done", job
    res = job["result"]
    assert abs(res["duration"] - plan["expected_duration"]) <= 0.5
    assert res["stream_copy_verified"] and res["engine"]["commit"].startswith("0123")
    out = Path(res["output"])
    info = ff.probe(out)
    assert info["vcodec"] == "h264" and info["acodec"] == "aac" and (info["width"], info["height"]) == (320, 240)
    assert not list(out.parent.glob("*.part*"))
    # second build: long refuses existing files, so the bridge must pick a new name
    r2 = et.build_playlist(two_sets, "rounds", 3)
    job2 = queue.wait(r2["job_id"], 50)
    assert job2["status"] == "done" and Path(job2["result"]["output"]).name.endswith("_FINAL_1.mp4")


@pytest.mark.ffmpeg
def test_build_playlist_error_and_disk(long_env, two_sets, monkeypatch):
    monkeypatch.setenv("FAKE_LONG_FAIL", "1")
    r = et.build_playlist(two_sets, "rounds", 2)
    job = queue.wait(r["job_id"], 50)
    assert job["status"] == "failed" and job["error"]["code"] == "engine_failed"
    assert "가짜 엔진 실패" in job["error"]["message"]
    monkeypatch.delenv("FAKE_LONG_FAIL")
    monkeypatch.setenv("FAKE_LONG_DISK_FULL", "1")
    plan = et.plan_playlist(two_sets, "rounds", 2)
    assert plan["disk"]["ok"] is False and any("디스크" in w for w in plan["warnings"])


@pytest.mark.ffmpeg
def test_build_playlist_cancel(long_env, two_sets, monkeypatch):
    monkeypatch.setenv("FAKE_LONG_SLOW", "1")
    r = et.build_playlist(two_sets, "rounds", 2)
    s = long_env.settings()
    assert wait_until(lambda: (jobmodel.load_job(r["job_id"], s).get("progress") or 0) > 0.05, 30)
    queue.cancel(r["job_id"])
    t0 = time.monotonic()
    job = queue.wait(r["job_id"], 20)
    assert job["status"] == "cancelled" and time.monotonic() - t0 < 5
    out_dir = Path(et.plan_playlist(two_sets, "rounds", 2)["output"]).parent
    assert not list(out_dir.glob("*.part*")) and not list(out_dir.glob("*_2R_FINAL*.mp4"))


# ------------------------------------------------------------------ shorts (fake CLI, no FFmpeg)
def _inputs(env):
    audio = env.inbox / "01 노래 (1).wav"
    bg = env.inbox / "배경 영상.mp4"
    audio.write_bytes(b"RIFF")
    bg.write_bytes(b"\0")
    return audio, bg


def test_shorts_not_configured(studio_env):
    audio, bg = _inputs(studio_env)
    r = et.make_short(str(audio), str(bg))
    assert r["code"] == "engine_not_configured" and "shorts_repo_path" in r["hint"]


def test_shorts_version_contract(shorts_env, monkeypatch):
    v = shorts_bridge.version()
    assert v["engine"] == "shorts" and v["job_schema"] == "shorts_job.v1"
    monkeypatch.setenv("FAKE_SHORTS_SCHEMA", "shorts_job.v2")
    with pytest.raises(StudioError) as ei:
        shorts_bridge.version()
    assert ei.value.code == "engine_failed" and "shorts_job.v2" in ei.value.message


def test_make_short_success_with_noise_lines(shorts_env):
    audio, bg = _inputs(shorts_env)
    r = et.make_short(str(audio), str(bg), duration=30, use_nvenc=False, out_name="첫 숏츠")
    assert r["ok"], r
    job = queue.wait(r["job_id"], 50)
    assert job["status"] == "done", job
    res = job["result"]
    out = Path(res["output"])
    assert out.name == "첫_숏츠.mp4" and out.exists()
    sent = json.loads(out.read_bytes()[len(b"fake mp4 "):].decode("utf-8"))
    assert sent["schema"] == "shorts_job.v1" and Path(sent["audio"]).is_absolute() and sent["use_nvenc"] is False
    assert sent["duration"] == 30 and sent["start"] == "auto" and "out_name" not in sent
    assert res["contract_warnings"] and "JSON이 아닌 줄" in res["contract_warnings"][0]
    assert res["engine"]["version"] == "0.0.0-fake"
    log = jobmodel.log_path(r["job_id"], shorts_env.settings()).read_text(encoding="utf-8")
    assert "stderr log line from fake engine" in log


def test_shorts_logs_both_streams_from_the_job_thread(shorts_env, monkeypatch):
    audio, bg = _inputs(shorts_env)
    settings = shorts_env.settings()
    job = jobmodel.new_job("short", {})
    ctx = JobContext(job, settings)
    owner = threading.get_ident()
    append_log = ctx.log

    def append_on_owner(line):
        if threading.get_ident() != owner:
            raise PermissionError("simulated concurrent append to the job log")
        append_log(line)

    monkeypatch.setattr(ctx, "log", append_on_owner)
    job_path = shorts_bridge.write_job(ctx.workdir, "short_job.json", {
        "schema": shorts_bridge.JOB_SCHEMA, "audio": str(audio), "background": str(bg),
        "output": str(shorts_env.exports / "short.mp4"),
    })
    result = shorts_bridge.run(ctx, ["render", "--job", str(job_path)])

    assert result["ok"] and result["contract_warnings"]
    lines = jobmodel.log_path(job["id"], settings).read_text(encoding="utf-8").splitlines()
    assert "[shorts stdout, not JSON] this line is not JSON" in lines
    assert [line for line in lines if line.startswith("[shorts stderr]")] == [
        "[shorts stderr] stderr log line from fake engine",
        "[shorts stderr] stderr final line from fake engine",
    ]


def test_make_short_error_mapping(shorts_env):
    audio, bg = _inputs(shorts_env)
    bad = shorts_env.inbox / "fail.wav"
    bad.write_bytes(b"x")
    job = queue.wait(et.make_short(str(bad), str(bg), use_nvenc=False)["job_id"], 50)
    assert job["status"] == "failed" and job["error"]["code"] == "invalid_params"
    assert "[shorts:invalid_job]" in job["error"]["message"]
    boom = shorts_env.inbox / "boom.wav"
    boom.write_bytes(b"x")
    job = queue.wait(et.make_short(str(boom), str(bg), use_nvenc=False)["job_id"], 50)
    assert job["error"]["code"] == "engine_failed" and "render_failed" in job["error"]["message"]
    assert et.make_short(str(audio), str(bg), fit_mode="stretch")["code"] == "invalid_params"
    assert et.make_short(str(shorts_env.inbox / "none.wav"), str(bg))["code"] == "input_not_found"


def test_make_short_cancel(shorts_env, monkeypatch):
    monkeypatch.setenv("FAKE_SHORTS_SLOW", "1")
    audio, bg = _inputs(shorts_env)
    r = et.make_short(str(audio), str(bg), use_nvenc=False)
    s = shorts_env.settings()
    assert wait_until(lambda: (jobmodel.load_job(r["job_id"], s).get("progress") or 0) > 0.05, 30)
    queue.cancel(r["job_id"])
    t0 = time.monotonic()
    job = queue.wait(r["job_id"], 20)
    assert job["status"] == "cancelled" and time.monotonic() - t0 < 10
    log = jobmodel.log_path(r["job_id"], s).read_text(encoding="utf-8")
    assert "sending 'cancel'" in log and "terminate" not in log  # the engine stopped on its own


def test_shorts_highlights_and_batch(shorts_env):
    audio, bg = _inputs(shorts_env)
    job = queue.wait(et.shorts_highlights(str(audio), 40)["job_id"], 50)
    assert job["status"] == "done" and [i["rank"] for i in job["result"]["items"]] == [1, 2, 3]
    assert job["result"]["items"][0]["duration"] == 40
    adir = shorts_env.inbox / "곡 폴더"
    adir.mkdir()
    for n in ("01 a.wav", "02 fail.wav", "03 c.wav"):
        (adir / n).write_bytes(b"x")
    r = et.make_shorts_batch(audio_dir=str(adir), background_files=[str(bg)], use_nvenc=False)
    assert r["ok"], r
    job = queue.wait(r["job_id"], 50)
    assert job["status"] == "done", job
    res = job["result"]
    assert res["done"] == 2 and res["failed"] == 1 and len(res["items"]) == 3
    assert any("실패" in w for w in res["warnings"])
    assert et.make_shorts_batch(audio_dir=str(adir), audio_files=[str(audio)],
                                background_dir=str(adir))["code"] == "invalid_params"


# ------------------------------------------------------------------ real engines (opt-in)
@pytest.mark.slow
@pytest.mark.ffmpeg
@pytest.mark.skipif(not os.environ.get("LONG_REPO_PATH"), reason="LONG_REPO_PATH not set")
def test_real_long_engine(studio_env, make_test_video):
    _set_settings(studio_env, long_repo_path=os.environ["LONG_REPO_PATH"])
    a = make_test_video(studio_env.inbox / "real SET 1.mp4", 2.0, "320x240")
    b = make_test_video(studio_env.inbox / "real SET 2.mp4", 3.0, "320x240")
    plan = et.plan_playlist([str(a), str(b)], "rounds", 3)
    assert plan["ok"] and plan["compatible"], plan
    job = queue.wait(et.build_playlist([str(a), str(b)], "rounds", 3)["job_id"], 50)
    assert job["status"] == "done", job
    assert abs(job["result"]["duration"] - plan["expected_duration"]) <= 0.5


@pytest.mark.slow
@pytest.mark.ffmpeg
@pytest.mark.skipif(not os.environ.get("SHORTS_REPO_PATH"), reason="SHORTS_REPO_PATH not set")
def test_real_shorts_engine(studio_env, make_test_video):
    import subprocess

    from conftest import FFMPEG_PAIR

    _set_settings(studio_env, shorts_repo_path=os.environ["SHORTS_REPO_PATH"],
                  shorts_python=os.environ.get("SHORTS_PYTHON", ""))
    v = shorts_bridge.version()
    assert v["engine"] == "shorts" and v["job_schema"] == "shorts_job.v1"
    audio = studio_env.inbox / "실제 곡 (1).wav"
    subprocess.run([str(FFMPEG_PAIR[0]), "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "sine=frequency=330:sample_rate=48000,volume=0.5,tremolo=f=2:d=0.6", "-t", "40", "-ac", "2",
                    audio.name], cwd=str(audio.parent), check=True, capture_output=True, timeout=60)
    bg = make_test_video(studio_env.inbox / "배경 (실제).mp4", 6.0, "640x360")
    hl = queue.wait(et.shorts_highlights(str(audio), 15)["job_id"], 50)
    assert hl["status"] == "done", hl
    assert 1 <= len(hl["result"]["items"]) <= 3
    r = et.make_short(str(audio), str(bg), duration=15, use_nvenc=False, out_name="실측 숏츠")
    job = queue.wait(r["job_id"], 50)
    if job["status"] in ("queued", "running"):
        job = queue.wait(r["job_id"], 50)
    assert job["status"] == "done", job
    res = job["result"]
    assert res["ok"] is True and Path(res["output"]).is_file() and abs(res["duration"] - 15) < 0.2
