"""S01 part F/I: MCP integration over real stdio, stdout purity, detached worker."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import anyio
import pytest
from conftest import REPO, wait_until

from studio.settings import SETTINGS_ENV

S01_TOOLS = ["studio_status", "list_fonts", "list_templates", "probe_media", "create_project", "get_project",
             "list_projects", "update_project", "job_status", "list_jobs", "cancel_job", "wait_job", "run_selftest"]


def _params(env, cwd: Path, direct: bool = False):
    """direct=True starts the base interpreter instead of the venv launcher (Windows), so the
    server process is exactly the process the test puts into its own Job Object."""
    from mcp import StdioServerParameters

    e = dict(os.environ)
    e["PYTHONPATH"] = str(REPO)  # CI has no .pth; the installed setup uses one (selfcheck --register-path)
    e[SETTINGS_ENV] = str(env.settings_file)
    command = sys.executable
    if direct and sys.prefix != sys.base_prefix:
        command = sys._base_executable
        e["__PYVENV_LAUNCHER__"] = sys.executable
    return StdioServerParameters(command=command, args=["-m", "studio.mcp_server"], env=e, cwd=str(cwd))


def _payload(result) -> dict:
    assert not result.is_error, result
    return json.loads(result.content[0].text)


async def _call(session, name, args=None) -> dict:
    return _payload(await session.call_tool(name, args or {}))


def _run_session(env, tmp_path, body, direct: bool = False):
    """Start the server (cwd = an unrelated temp folder), initialize, run `body(session, init_sec)`."""
    from mcp import ClientSession, stdio_client

    out: dict = {}
    errlog = open(tmp_path / "server_stderr.txt", "w", encoding="utf-8")

    async def main():
        t0 = time.monotonic()
        async with stdio_client(_params(env, tmp_path, direct), errlog=errlog) as (r, w):
            async with ClientSession(r, w) as session:
                init = await session.initialize()
                out["init_sec"] = time.monotonic() - t0
                out["init"] = init
                out["result"] = await body(session)

    try:
        anyio.run(main)
    finally:
        errlog.close()
    return out


def test_mcp_initialize_list_and_status(studio_env, tmp_path):
    async def body(session):
        tools = await session.list_tools()
        names = [t.name for t in tools.tools]
        status = await _call(session, "studio_status")
        templates = await _call(session, "list_templates", {"kind": "subtitle"})
        outside = await _call(session, "probe_media", {"path": str(tmp_path / "nope.mp4")})
        bad = await _call(session, "list_fonts", {"limit": 0})
        return names, tools, status, templates, outside, bad

    out = _run_session(studio_env, tmp_path, body)
    names, tools, status, templates, outside, bad = out["result"]
    assert out["init_sec"] < 5.0, out["init_sec"]
    assert out["init"].server_info.name == "long_studio"
    expected_version = (REPO / "VERSION").read_text(encoding="utf-8").strip()
    assert out["init"].server_info.version == expected_version
    assert "wait_job" in (out["init"].instructions or "")
    missing = [n for n in S01_TOOLS if n not in names]
    assert not missing, missing
    for t in tools.tools:
        if t.name in S01_TOOLS:
            assert t.description and "Example" in t.description
    create = next(t for t in tools.tools if t.name == "create_project")
    assert create.input_schema["properties"]["subtitle_languages"]["default"] == ["ko", "en"]
    assert status["ok"] is True and status["version"] == expected_version
    assert "core" in status["implemented"]
    assert status["data_root"] == studio_env.data.resolve().as_posix()
    assert status["modules"]["core"]["stage"] == "S01"
    assert {t["name"] for t in templates["templates"]} >= {"lesson_ko_en", "short_vertical_ko_en"}
    assert outside["ok"] is False and outside["code"] == "path_not_allowed"
    assert bad["ok"] is False and bad["code"] == "invalid_params"
    log = (studio_env.data / "logs" / "server.log").read_text(encoding="utf-8")
    assert "server ready in" in log
    (tmp_path / "init_sec.txt").write_text(f"{out['init_sec']:.3f}", encoding="utf-8")
    print(f"\nMCP initialize: {out['init_sec']:.3f}s", file=sys.stderr)


@pytest.mark.ffmpeg
def test_mcp_selftest_and_korean_path_project(studio_env, tmp_path, make_test_video):
    video = make_test_video(studio_env.inbox / "테스트 폴더" / "강의 (1).mp4", 2)

    async def body(session):
        probe = await _call(session, "probe_media", {"path": str(video)})
        proj = await _call(session, "create_project", {"source_path": str(video), "name": "강의 (1) 테스트"})
        got = await _call(session, "get_project", {"project_id": proj["project"]["id"]})
        upd = await _call(session, "update_project", {"project_id": proj["project"]["id"],
                                                      "subtitle_languages": ["ko", "roman", "en"]})
        t0 = time.monotonic()
        start = await _call(session, "run_selftest")
        job = None
        while time.monotonic() - t0 < 30:
            w = await _call(session, "wait_job", {"job_id": start["job_id"], "timeout_sec": 10})
            job = w["job"]
            if w["finished"]:
                break
        elapsed = time.monotonic() - t0
        jobs = await _call(session, "list_jobs", {"status": "done"})
        st = await _call(session, "job_status", {"job_id": start["job_id"]})
        cancel_done = await _call(session, "cancel_job", {"job_id": start["job_id"]})
        projects = await _call(session, "list_projects")
        return probe, proj, got, upd, start, job, elapsed, jobs, st, cancel_done, projects

    probe, proj, got, upd, start, job, elapsed, jobs, st, cancel_done, projects = _run_session(
        studio_env, tmp_path, body)["result"]
    assert probe["ok"] and probe["duration"] == pytest.approx(2.0, abs=0.1)
    assert proj["ok"] and proj["project"]["source"]["path"].endswith("테스트 폴더/강의 (1).mp4")
    assert got["ok"] and got["project"]["files"]["subtitle"] is False
    assert upd["project"]["subtitle_languages"] == ["ko", "roman", "en"]
    assert start["ok"] and start["status"] == "queued" and start["job_id"]
    assert job["status"] == "done", job
    assert elapsed < 30
    from studio import ffmpeg as ff

    out = job["result"]["outputs"][0]["path"]
    info = ff.probe(out)
    assert info["vcodec"] == "h264" and info["acodec"] == "aac" and abs(info["duration"] - 2) <= 0.1
    assert any(j["id"] == start["job_id"] for j in jobs["jobs"])
    assert st["job"]["status"] == "done"
    assert cancel_done["status"] == "done"
    assert projects["total"] == 1
    (tmp_path / "selftest_sec.txt").write_text(f"{elapsed:.3f}", encoding="utf-8")
    print(f"\nrun_selftest -> done: {elapsed:.2f}s ({job['result']['encoder']})", file=sys.stderr)


def test_stdout_purity_of_all_s01_tools(studio_env, capfd, tmp_path):
    from studio.tools import core_tools as ct

    target = studio_env.inbox / "x.mp4"
    target.write_bytes(b"not a video")
    calls = [
        (ct.studio_status, {}),
        (ct.list_fonts, {"query": ""}),
        (ct.list_templates, {"kind": "thumbnail"}),
        (ct.probe_media, {"path": str(target)}),
        (ct.create_project, {"source_path": str(target), "name": "x"}),
        (ct.get_project, {"project_id": "nope"}),
        (ct.list_projects, {}),
        (ct.update_project, {"project_id": "nope", "name": "y"}),
        (ct.job_status, {"job_id": "20260101-000000-selftest-abcd"}),
        (ct.list_jobs, {}),
        (ct.cancel_job, {"job_id": "20260101-000000-selftest-abcd"}),
        (ct.wait_job, {"job_id": "20260101-000000-selftest-abcd", "timeout_sec": 0}),
        (ct.run_selftest, {}),
    ]
    assert sorted(fn.__name__ for fn, _ in calls) == sorted(S01_TOOLS)
    for fn, kwargs in calls:
        res = fn(**kwargs)
        assert isinstance(res, dict) and "ok" in res, (fn.__name__, res)
    captured = capfd.readouterr()
    assert captured.out == ""


# ------------------------------------------------------------------ detached worker (Windows)
def _job_object(breakaway_ok: bool):
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]

    class BASIC(ctypes.Structure):
        _fields_ = [("a", ctypes.c_longlong), ("b", ctypes.c_longlong), ("LimitFlags", wintypes.DWORD),
                    ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("e", wintypes.DWORD),
                    ("f", ctypes.c_size_t), ("g", wintypes.DWORD), ("h", wintypes.DWORD)]

    class EXT(ctypes.Structure):
        _fields_ = [("basic", BASIC), ("io", ctypes.c_ulonglong * 6), ("i", ctypes.c_size_t),
                    ("j", ctypes.c_size_t), ("k", ctypes.c_size_t), ("l", ctypes.c_size_t)]

    job = k32.CreateJobObjectW(None, None)
    info = EXT()
    info.basic.LimitFlags = 0x2000 | (0x800 if breakaway_ok else 0)  # KILL_ON_JOB_CLOSE | BREAKAWAY_OK
    assert k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))

    def assign(pid: int) -> None:
        h = k32.OpenProcess(0x0100 | 0x0001, False, pid)  # SET_QUOTA | TERMINATE
        assert h, ctypes.get_last_error()
        assert k32.AssignProcessToJobObject(job, h), ctypes.get_last_error()
        k32.CloseHandle(h)

    def close() -> None:
        k32.CloseHandle(job)

    return assign, close


def _detach_scenario(env, tmp_path, monkeypatch, client_job: str, seconds: float):
    """A long selftest runs in a worker started by the MCP server, then the client side
    force-kills the server. client_job:
      - "breakaway_ok": the client wraps the server in a kill-on-close job that allows breakaway
      - "no_breakaway": the same job without breakaway permission
      - "sdk": the official MCP Python SDK stdio client as is (it uses its own kill-on-close job)
    """
    from studio.jobs import queue, worker

    state: dict = {}
    assign = close = None
    if client_job != "sdk":
        from mcp.os.win32 import utilities as sdk_win32

        monkeypatch.setattr(sdk_win32, "_create_job_object", lambda: None)  # we manage the job ourselves
        assign, close = _job_object(client_job == "breakaway_ok")

    async def body(session):
        st = await _call(session, "studio_status")
        state["server_pid"] = st["server_pid"]
        if assign:
            assign(st["server_pid"])
        first = await _call(session, "run_selftest")  # the server spawns the worker
        state["first"] = first["job_id"]
        st = await _call(session, "studio_status")
        state["detached_mode"] = st["detached_mode"]
        state["warnings"] = st.get("warnings", [])
        state["worker_pid"] = st["worker"]["pid"]
        long_job = queue.enqueue("selftest", {"duration": seconds, "realtime": True})
        state["long"] = long_job["id"]
        assert wait_until(lambda: queue.get(long_job["id"])["status"] == "running", 20)
        await anyio.sleep(3)
        state["killed_at"] = time.monotonic()
        if close:
            close()  # kill-on-close: the server dies (and anything that did not break away)
            await anyio.sleep(1)

    try:
        _run_session(env, tmp_path, body, direct=client_job != "sdk")
    except BaseException:  # noqa: BLE001 - the server was killed under the session on purpose
        pass
    from studio.jobs.worker import pid_alive

    assert wait_until(lambda: not pid_alive(state["server_pid"]), 10)
    return state, queue, worker


@pytest.mark.windows
@pytest.mark.ffmpeg
def test_worker_survives_server_kill(studio_env, tmp_path, monkeypatch):
    seconds = float(os.environ.get("LONG_STUDIO_DETACH_SECONDS", "10"))
    state, queue, worker = _detach_scenario(studio_env, tmp_path, monkeypatch, "breakaway_ok", seconds)
    assert state["detached_mode"] == "detached", state
    job = wait_until(lambda: queue.get(state["long"])["status"] in ("done", "failed", "cancelled", "interrupted")
                     and queue.get(state["long"]), seconds + 30)
    assert job and job["status"] == "done", queue.get(state["long"])
    after = time.monotonic() - state["killed_at"]
    report = {"client_job": "breakaway_ok", "detached_mode": state["detached_mode"], "seconds": seconds,
              "status": job["status"], "finished_after_kill_sec": round(after, 1),
              "encoder": job["result"]["encoder"]}
    (tmp_path / "detach_report.json").write_text(json.dumps(report), encoding="utf-8")
    print(f"\ndetach report: {report}", file=sys.stderr)


@pytest.mark.windows
@pytest.mark.ffmpeg
def test_breakaway_refused_falls_back_to_attached(studio_env, tmp_path, monkeypatch):
    state, queue, worker = _detach_scenario(studio_env, tmp_path, monkeypatch, "no_breakaway", 30)
    assert state["detached_mode"] == "attached", state
    assert any("START_WORKER.bat" in w for w in state["warnings"])
    # the attached worker died with the client's job: the job is recovered as interrupted
    assert wait_until(lambda: not worker.worker_alive(studio_env.settings()), 15)
    from studio.jobs import model

    assert model.load_job(state["long"])["status"] == "running"
    # a reopened client only reads: wait_job revives the worker, which marks the job interrupted
    assert queue.wait(state["long"], 15)["status"] == "interrupted"


@pytest.mark.windows
@pytest.mark.ffmpeg
def test_official_sdk_client_reports_truthful_mode(studio_env, tmp_path, monkeypatch):
    """The official SDK client wraps its server in a kill-on-close job without breakaway.
    Breakaway does not raise there (nested job), so the worker must detect it itself."""
    state, queue, worker = _detach_scenario(studio_env, tmp_path, monkeypatch, "sdk", 30)
    alive_after = wait_until(lambda: not worker.pid_alive(state["worker_pid"]), 10)
    if state["detached_mode"] == "attached":
        assert any("START_WORKER.bat" in w for w in state["warnings"])
        assert alive_after  # it really died with the client
    else:
        assert not alive_after, "reported detached but the worker died with the client"
    report = {"client_job": "sdk", "detached_mode": state["detached_mode"],
              "worker_died_with_client": bool(alive_after)}
    print(f"\nsdk client report: {report}", file=sys.stderr)
