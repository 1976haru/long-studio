"""S01 part E: job queue + worker (real detached worker processes)."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time

import pytest
from conftest import REPO, wait_until

from studio import ffmpeg as ff
from studio.errors import StudioError
from studio.jobs import model, queue, worker
from studio.jobs.handlers_core import validate_selftest_params


def _status(job_id):
    return queue.get(job_id)["status"]


def _part_files(env):
    return [p for p in env.root.rglob("*") if ".part" in p.name]


def test_job_id_format_and_model():
    j = model.new_job("selftest", {"duration": 2})
    assert model.valid_job_id(j["id"]) and j["id"].split("-")[2] == "selftest"
    assert j["status"] == "queued" and j["schema"] == "job.v1"
    for key in ("progress", "message", "created_at", "started_at", "finished_at", "result", "error", "project_id"):
        assert key in j
    with pytest.raises(StudioError):
        model.job_path("../../etc")


def test_selftest_params_validation():
    assert validate_selftest_params({}) == {"duration": 2.0, "encoder": "auto", "realtime": False}
    for bad in ({"duration": 0}, {"duration": 121}, {"duration": "x"}, {"encoder": "gpu"}):
        with pytest.raises(StudioError):
            validate_selftest_params(bad)


def test_unknown_kind_and_job(studio_env):
    with pytest.raises(StudioError) as ei:
        queue.enqueue("does_not_exist", {})
    assert ei.value.code == "invalid_params"
    with pytest.raises(StudioError) as ei:
        queue.get("20260101-000000-render-abcd")
    assert ei.value.code == "job_not_found"


@pytest.mark.ffmpeg
def test_selftest_done(studio_env):
    t0 = time.monotonic()
    job = queue.enqueue("selftest", {"duration": 2})
    assert job["status"] == "queued"
    res = wait_until(lambda: queue.get(job["id"])["status"] in model.TERMINAL and queue.get(job["id"]), 30)
    elapsed = time.monotonic() - t0
    assert res and res["status"] == "done", queue.get(job["id"])
    assert elapsed < 30
    out = res["result"]["outputs"][0]["path"]
    info = ff.probe(out)
    assert info["vcodec"] == "h264" and info["acodec"] == "aac"
    assert abs(info["duration"] - 2.0) <= 0.1
    assert res["progress"] == 1.0
    assert not _part_files(studio_env)
    assert not model.workdir_path(job["id"]).exists()
    assert model.log_path(job["id"]).exists()
    st = worker.status()
    assert st["alive"] and st["detached_mode"] in ("detached", "attached")


@pytest.mark.ffmpeg
def test_cancel_running_selftest(studio_env):
    job = queue.enqueue("selftest", {"duration": 60, "realtime": True})
    assert wait_until(lambda: _status(job["id"]) == "running", 15)
    time.sleep(2)
    t = time.monotonic()
    queue.cancel(job["id"])
    assert wait_until(lambda: _status(job["id"]) == "cancelled", 5), queue.get(job["id"])
    assert time.monotonic() - t < 5
    assert not _part_files(studio_env)
    assert not model.workdir_path(job["id"]).exists()
    assert not model.cancel_path(job["id"]).exists()


@pytest.mark.ffmpeg
def test_cancel_queued_job_while_worker_busy(studio_env):
    a = queue.enqueue("selftest", {"duration": 60, "realtime": True})
    assert wait_until(lambda: _status(a["id"]) == "running", 15)
    b = queue.enqueue("selftest", {"duration": 2})
    queue.cancel(b["id"])
    assert wait_until(lambda: _status(b["id"]) == "cancelled", 5)
    assert _status(a["id"]) == "running"
    queue.cancel(a["id"])
    assert wait_until(lambda: _status(a["id"]) == "cancelled", 5)


def test_cancel_queued_job_without_worker(studio_env):
    job = model.new_job("selftest", {"duration": 2})
    model.save_job(job)
    r = queue.cancel(job["id"])
    assert r["status"] == "cancelled"
    assert queue.cancel(job["id"])["status"] == "cancelled"  # idempotent


@pytest.mark.ffmpeg
def test_worker_killed_then_job_interrupted(studio_env):
    job = queue.enqueue("selftest", {"duration": 60, "realtime": True})
    assert wait_until(lambda: _status(job["id"]) == "running", 15)
    time.sleep(1.5)
    wd = model.workdir_path(job["id"])
    assert wd.exists()
    pid = worker.read_info(studio_env.settings())["pid"]
    os.kill(pid, signal.SIGTERM)  # TerminateProcess on Windows: no cleanup code runs
    assert wait_until(lambda: not worker.pid_alive(pid), 10)
    assert _status(job["id"]) == "running"  # left behind by the dead worker
    queue.ensure_worker()  # next enqueue would do this
    assert wait_until(lambda: _status(job["id"]) == "interrupted", 10), queue.get(job["id"])
    assert not wd.exists()
    assert wait_until(lambda: not _part_files(studio_env), 5), _part_files(studio_env)
    j = queue.get(job["id"])
    assert j["finished_at"] and j["error"]["code"] == "worker_unavailable"


def test_two_workers_only_one_survives(studio_env):
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO)
    flags = 0x08000000 if os.name == "nt" else 0
    procs = [subprocess.Popen([sys.executable, "-m", "studio.jobs.worker", "--detached-mode", "manual"],
                              cwd=str(REPO), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, creationflags=flags) for _ in range(2)]
    try:
        assert wait_until(lambda: sum(p.poll() is not None for p in procs) == 1, 10)
        time.sleep(1.5)
        alive = [p for p in procs if p.poll() is None]
        assert len(alive) == 1
        assert [p.returncode for p in procs if p.poll() is not None] == [0]
        # (a venv python.exe on Windows is a launcher, so worker.json holds the child's pid)
        assert worker.worker_alive(studio_env.settings())
        # --stop ends the idle worker
        cp = subprocess.run([sys.executable, "-m", "studio.jobs.worker", "--stop"], cwd=str(REPO), env=env,
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=30, creationflags=flags)
        assert cp.returncode == 0
        assert wait_until(lambda: alive[0].poll() is not None, 10)
        assert not worker.worker_alive(studio_env.settings())
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()


def test_wait_job_timeout_is_capped(studio_env):
    job = model.new_job("selftest", {"duration": 2})
    model.save_job(job)
    t = time.monotonic()
    assert queue.wait(job["id"], 0)["status"] == "queued"
    assert time.monotonic() - t < 1
    with pytest.raises(StudioError):
        queue.wait(job["id"], "soon")
    assert queue.WAIT_MAX_SEC == 50


def test_list_jobs_filters(studio_env):
    ids = []
    for _ in range(3):
        j = model.new_job("selftest", {})
        model.save_job(j)
        ids.append(j["id"])
        time.sleep(0.01)
    j = queue.get(ids[0])
    j["status"] = "done"
    model.save_job(j)
    assert queue.list_jobs("done")["total"] == 1
    assert queue.list_jobs("queued", limit=1)["total"] == 2
    assert len(queue.list_jobs("", limit=2)["jobs"]) == 2
    with pytest.raises(StudioError):
        queue.list_jobs("weird")
    assert queue.counts()["queued"] == 2
