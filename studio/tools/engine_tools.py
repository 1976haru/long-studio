"""S06 tools: long engine (playlist) and shorts engine (highlights, short, batch)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..engines import long_bridge, shorts_bridge
from ..errors import StudioError, tool_safe
from ..jobs import queue
from ..paths import resolve_input
from ..settings import load_settings

FIT_MODES = ("crop", "blur")
ASSIGN = ("rotate", "random")


def _num(v: Any, name: str) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        raise StudioError("invalid_params", f"{name}는 숫자여야 합니다.") from None


def _file(path: Any, name: str) -> str:
    if not isinstance(path, str) or not path.strip():
        raise StudioError("invalid_params", f"{name} 경로가 필요합니다.")
    p = resolve_input(path)
    if not p.is_file():
        raise StudioError("input_not_found", f"{name} 파일이 없습니다: {p.as_posix()}")
    return str(p)


def _dir(path: Any, name: str) -> str:
    p = resolve_input(path)
    if not p.is_dir():
        raise StudioError("input_not_found", f"{name} 폴더가 없습니다: {p.as_posix()}")
    return str(p)


def _started(job: dict, what: str) -> dict:
    return {"ok": True, "job_id": job["id"], "status": job["status"],
            "message": f"{what}을(를) 시작했습니다. wait_job으로 진행 상황을 확인하세요."}


# ------------------------------------------------------------------ long
@tool_safe
def plan_playlist(sets: list[str], mode: str, rounds: int = 0, hours: int = 0, minutes: int = 0) -> dict:
    p = long_bridge.plan(sets, mode, rounds, hours, minutes)
    out = long_bridge.public(p)
    warnings = out.pop("warnings")
    resp = {"ok": True, **out}
    if warnings:
        resp["warnings"] = warnings
    return resp


@tool_safe
def build_playlist(sets: list[str], mode: str, rounds: int = 0, hours: int = 0, minutes: int = 0,
                   out_name: str = "") -> dict:
    s = load_settings()
    sets, mode, rounds, hours, minutes = long_bridge._check_args(sets, mode, rounds, hours, minutes)
    long_bridge.load(s)  # engine configured + contract check before queueing
    paths = []
    for raw in sets:
        paths.append(_file(raw, "SET 영상"))
    job = queue.enqueue("playlist", {"sets": paths, "mode": mode, "rounds": rounds, "hours": hours,
                                     "minutes": minutes, "out_name": str(out_name or "")})
    return _started(job, "플레이리스트 연결(무재인코딩)")


# ------------------------------------------------------------------ shorts
@tool_safe
def shorts_highlights(audio: str, duration: float = 45) -> dict:
    shorts_bridge.repo_path()
    job = queue.enqueue("shorts_highlights", {"audio": _file(audio, "음원"), "duration": _num(duration, "duration")})
    return _started(job, "하이라이트 분석")


@tool_safe
def make_short(audio: str, background: str, duration: float = 45, start: Any = "auto", highlight_rank: int = 1,
               fit_mode: str = "blur", video_offset: float = 0, fade_sec: float = 0.5, subtitle: str = "",
               use_nvenc: bool | None = None, out_name: str = "") -> dict:
    shorts_bridge.repo_path()
    if fit_mode not in FIT_MODES:
        raise StudioError("invalid_params", "fit_mode는 crop 또는 blur입니다.")
    if start != "auto":
        start = _num(start, "start")
    params = {"audio": _file(audio, "음원"), "background": _file(background, "배경 영상"),
              "duration": _num(duration, "duration"), "start": start, "highlight_rank": int(highlight_rank),
              "fit_mode": fit_mode, "video_offset": _num(video_offset, "video_offset"),
              "fade_sec": _num(fade_sec, "fade_sec"), "subtitle": _file(subtitle, "자막") if subtitle else "",
              "use_nvenc": use_nvenc, "out_name": str(out_name or "")}
    job = queue.enqueue("short", params)
    return _started(job, "숏츠 만들기")


@tool_safe
def make_shorts_batch(audio_dir: str = "", audio_files: list[str] = [], background_dir: str = "",  # noqa: B006
                      background_files: list[str] = [], duration: float = 45, assign: str = "rotate",  # noqa: B006
                      fit_mode: str = "blur", use_nvenc: bool | None = None) -> dict:
    shorts_bridge.repo_path()
    if bool(audio_dir) == bool(audio_files):
        raise StudioError("invalid_params", "audio_dir와 audio_files 중 정확히 하나를 지정하세요.")
    if bool(background_dir) == bool(background_files):
        raise StudioError("invalid_params", "background_dir와 background_files 중 정확히 하나를 지정하세요.")
    if assign not in ASSIGN or fit_mode not in FIT_MODES:
        raise StudioError("invalid_params", "assign은 rotate|random, fit_mode는 crop|blur입니다.")
    params: dict[str, Any] = {"duration": _num(duration, "duration"), "assign": assign, "fit_mode": fit_mode,
                              "use_nvenc": use_nvenc}
    if audio_dir:
        params["audio_dir"] = _dir(audio_dir, "음원")
    else:
        params["audio_files"] = [_file(a, "음원") for a in audio_files]
    if background_dir:
        params["background_dir"] = _dir(background_dir, "배경")
    else:
        params["background_files"] = [_file(b, "배경 영상") for b in background_files]
    job = queue.enqueue("shorts_batch", params)
    return _started(job, "숏츠 일괄 제작")


# ------------------------------------------------------------------ status
def status() -> dict:
    s = load_settings()
    out: dict[str, Any] = {"stage": "S06", "tools": len(TOOLS)}
    try:
        mod, info = long_bridge.load(s)
        out["long"] = {"configured": True, "found": True, "contract_ok": True, **info}
    except StudioError as exc:
        out["long"] = {"configured": bool(s.get("long_repo_path")), "found": exc.code != "engine_not_configured",
                       "contract_ok": False, "error": exc.message}
    raw = str(s.get("shorts_repo_path", "") or "").strip()
    if raw and (Path(raw) / "shorts_cli.py").is_file():
        # no subprocess here (studio_status must stay fast): version is checked when a job starts
        out["shorts"] = {"configured": True, "found": True, "repo": Path(raw).as_posix(),
                         "contract_ok": None, "note": "계약(version)은 작업 시작 때 확인합니다."}
    else:
        out["shorts"] = {"configured": bool(raw), "found": False, "contract_ok": False}
    return out


TOOLS = [
    (plan_playlist, "Plan a lossless playlist with the long engine: probe the SET videos (max 50), check that they "
                    "can be joined by stream copy, and show expected duration (HH:MM:SS), size, free disk and the "
                    "default output name. mode: rounds (1-100) | time (hours/minutes, max 12 h; the last SET may be "
                    "cut). Example: plan_playlist(sets=[\"D:/SET/a.mp4\",\"D:/SET/b.mp4\"], mode=\"rounds\", rounds=10)"),
    (build_playlist, "Start a job that joins the SET videos with the long engine (no re-encoding, -c copy) into "
                     "exports. Returns job_id; call wait_job. Example: build_playlist(sets=[...], mode=\"time\", "
                     "hours=2)"),
    (shorts_highlights, "Start a job that finds the TOP 3 highlight sections of a song with the shorts engine. "
                        "Example: shorts_highlights(audio=\"D:/music/01.wav\", duration=45)"),
    (make_short, "Start a job that makes one 1080x1920 short (song highlight over a looping background video) "
                 "with the shorts engine; the output passes its SNS compatibility check. start: \"auto\" or "
                 "seconds; fit_mode: crop|blur; use_nvenc null = follow settings. Example: make_short("
                 "audio=\"D:/music/01.wav\", background=\"D:/bg/lake.mp4\", duration=45)"),
    (make_shorts_batch, "Start a job that makes one short per song (audio_dir or audio_files) with backgrounds "
                        "(background_dir or background_files) assigned rotate|random. Example: make_shorts_batch("
                        "audio_dir=\"D:/suno/1228\", background_dir=\"D:/bg\")"),
]


def register(mcp) -> None:
    for fn, desc in TOOLS:
        mcp.tool(description=desc)(fn)
