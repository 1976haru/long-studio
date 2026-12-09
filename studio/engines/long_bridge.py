"""Bridge to the `long` engine (github.com/1976haru/long): lossless SET concatenation.

The engine's `app/core.py` (standard library only) is loaded with
`importlib.util.spec_from_file_location("long_core", ...)` on every use and its contract is
checked with `inspect.signature`. The long repository is only read, never modified.
"""

from __future__ import annotations

import importlib.util
import inspect
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import ffmpeg as ff
from ..errors import Cancelled, StudioError
from ..logging_setup import get_logger
from ..paths import resolve_input, resolve_output_dir, unique_path
from ..settings import Settings, load_settings

log = get_logger("engines.long")

MODULE_NAME = "long_core"
MAX_SETS = 50
MODES = ("rounds", "time")
FUNCS: dict[str, tuple[str, ...]] = {
    "probe_video": ("path", "ffprobe"),
    "strict_copy_compatibility": ("infos",),
    "build_round_plan": ("infos", "rounds"),
    "build_time_plan": ("infos", "target"),
    "target_seconds": ("hours", "minutes"),
    "enough_disk_space": ("output_dir", "expected_size"),
    "default_output_name_rounds": ("input_path", "rounds"),
    "default_output_name_time": ("input_path", "hours", "minutes"),
    "run_concat_copy": ("ffmpeg", "ffprobe", "infos", "plan", "output", "cancel_event", "progress_cb"),
}
KEYWORD_ONLY = {"run_concat_copy"}
CLASSES = ("VideoInfo", "BuildPlan", "BuildResult", "BuildError", "BuildCancelled")
HINT = "SETTINGS.bat에서 long_repo_path를 C:/.../long 처럼 지정하세요."


def hms(seconds: float) -> str:
    s = max(0, int(round(float(seconds))))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def repo_path(settings: Settings | None = None) -> Path:
    s = settings or load_settings()
    raw = str(s.get("long_repo_path", "") or "").strip()
    if not raw:
        raise StudioError("engine_not_configured", "long 엔진 경로(long_repo_path)가 설정되지 않았습니다.", HINT)
    p = Path(raw)
    if not (p / "app" / "core.py").is_file():
        raise StudioError("engine_not_configured", f"long 저장소를 찾지 못했습니다(app/core.py 없음): {p.as_posix()}", HINT)
    return p


def git_commit(repo: Path) -> str:
    """Commit from `.git/HEAD` -> ref file (or packed-refs). No git command."""
    git = repo / ".git"
    try:
        if git.is_file():  # worktree / submodule: "gitdir: <path>"
            target = git.read_text(encoding="utf-8").strip()
            if target.startswith("gitdir:"):
                git = (repo / target.split(":", 1)[1].strip()).resolve()
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref:"):
            return head
        ref = head.split(":", 1)[1].strip()
        ref_file = git / ref
        if ref_file.is_file():
            return ref_file.read_text(encoding="utf-8").strip()
        packed = git / "packed-refs"
        if packed.is_file():
            for line in packed.read_text(encoding="utf-8").splitlines():
                parts = line.strip().split(" ")
                if len(parts) == 2 and parts[1] == ref:
                    return parts[0]
    except OSError:
        log.warning("could not read git HEAD of %s", repo, exc_info=True)
    return ""


def engine_info(repo: Path) -> dict[str, str]:
    version = ""
    vf = repo / "VERSION"
    if vf.is_file():
        try:
            version = vf.read_text(encoding="utf-8").strip()
        except OSError:
            log.warning("could not read %s", vf, exc_info=True)
    return {"engine": "long", "repo": repo.as_posix(), "version": version, "commit": git_commit(repo)}


def check_contract(mod: Any) -> list[str]:
    """Names of functions/classes whose presence or parameter names differ from the contract."""
    bad: list[str] = []
    for name, params in FUNCS.items():
        fn = getattr(mod, name, None)
        if not callable(fn):
            bad.append(f"{name}(없음)")
            continue
        try:
            sig = inspect.signature(fn)
        except (TypeError, ValueError):
            bad.append(f"{name}(서명 확인 불가)")
            continue
        names = tuple(sig.parameters)
        if names != params:
            bad.append(f"{name}({', '.join(names)})")
            continue
        if name in KEYWORD_ONLY and any(p.kind is not inspect.Parameter.KEYWORD_ONLY for p in sig.parameters.values()):
            bad.append(f"{name}(키워드 전용 아님)")
    for name in CLASSES:
        if not inspect.isclass(getattr(mod, name, None)):
            bad.append(f"{name}(클래스 없음)")
    return bad


def load(settings: Settings | None = None) -> tuple[Any, dict[str, str]]:
    """Fresh import of `<long>/app/core.py` + contract check."""
    repo = repo_path(settings)
    core = repo / "app" / "core.py"
    spec = importlib.util.spec_from_file_location(MODULE_NAME, core)
    if spec is None or spec.loader is None:
        raise StudioError("engine_failed", f"long 엔진을 불러오지 못했습니다: {core.as_posix()}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[MODULE_NAME] = mod  # dataclasses look the module up while the class is created
    try:
        spec.loader.exec_module(mod)
    except Exception as exc:  # noqa: BLE001 - any import error of the engine is reported
        sys.modules.pop(MODULE_NAME, None)
        log.exception("long core import failed")
        raise StudioError("engine_failed", f"long 엔진을 불러오지 못했습니다: {type(exc).__name__}: {exc}") from exc
    bad = check_contract(mod)
    if bad:
        raise StudioError("engine_failed", f"long 저장소 버전이 바뀌었습니다(달라진 함수: {', '.join(bad)})",
                          "long 저장소를 이 프로그램이 지원하는 버전으로 맞추거나 Long Studio를 업데이트하세요.",
                          changed=bad)
    return mod, engine_info(repo)


# ------------------------------------------------------------------ planning
def _check_args(sets: Any, mode: str, rounds: Any, hours: Any, minutes: Any) -> tuple[list[str], str, int, int, int]:
    if isinstance(sets, str):
        sets = [sets]
    if not isinstance(sets, list) or not sets or not all(isinstance(x, str) and x.strip() for x in sets):
        raise StudioError("invalid_params", "sets는 SET 영상 경로 목록이어야 합니다.")
    if len(sets) > MAX_SETS:
        raise StudioError("invalid_params", f"SET은 최대 {MAX_SETS}개까지입니다.")
    if mode not in MODES:
        raise StudioError("invalid_params", "mode는 rounds(회차) 또는 time(시간)이어야 합니다.")
    try:
        rounds, hours, minutes = int(rounds or 0), int(hours or 0), int(minutes or 0)
    except (TypeError, ValueError):
        raise StudioError("invalid_params", "rounds·hours·minutes는 정수여야 합니다.") from None
    if mode == "rounds" and not 1 <= rounds <= 100:
        raise StudioError("invalid_params", "rounds 모드의 회차는 1~100입니다.")
    return sets, mode, rounds, hours, minutes


def plan(sets: Any, mode: str, rounds: Any = 0, hours: Any = 0, minutes: Any = 0, out_name: str = "",
         settings: Settings | None = None, output_dir: Path | None = None) -> dict[str, Any]:
    """Probe each SET, check stream-copy compatibility, build the plan. Returns a dict with the
    engine objects under "_infos"/"_plan"/"_mod" (removed before answering a tool call)."""
    s = settings or load_settings()
    sets, mode, rounds, hours, minutes = _check_args(sets, mode, rounds, hours, minutes)
    mod, info = load(s)
    paths = []
    for raw in sets:
        p = resolve_input(raw, s)
        if not p.is_file():
            raise StudioError("input_not_found", f"SET 영상 파일이 없습니다: {p.as_posix()}")
        paths.append(p)
    _, ffprobe = ff.require_ffmpeg(s)
    infos = []
    for p in paths:
        try:
            infos.append(mod.probe_video(p, ffprobe))
        except mod.BuildError as exc:
            raise StudioError("engine_failed", f"SET 영상을 읽지 못했습니다({p.name}): {exc}") from exc
        except Exception as exc:  # noqa: BLE001 - engine error reported with its message
            raise StudioError("engine_failed", f"SET 영상을 읽지 못했습니다({p.name}): {type(exc).__name__}: {exc}") from exc
    compatible, compat_msg = mod.strict_copy_compatibility(infos)
    warnings: list[str] = []
    try:
        if mode == "rounds":
            bplan = mod.build_round_plan(infos, rounds)
            default_name = mod.default_output_name_rounds(paths[0], rounds)
        else:
            target = mod.target_seconds(hours, minutes)
            bplan = mod.build_time_plan(infos, target)
            default_name = mod.default_output_name_time(paths[0], hours, minutes)
            warnings.append("시간 기준: 목표 시간에서 자르므로 마지막 SET이 중간에서 끊길 수 있습니다.")
    except ValueError as exc:
        raise StudioError("invalid_params", str(exc)) from exc
    if not compatible:
        warnings.append(f"무재인코딩 연결 불가: {compat_msg}")
    out_dir = Path(output_dir) if output_dir else resolve_output_dir(None, s)
    name = default_name
    if out_name:
        from ..paths import safe_name

        name = safe_name(str(out_name).removesuffix(".mp4"), 80) + ".mp4"
    output = unique_path(out_dir, name)
    disk_ok, free, required = mod.enough_disk_space(out_dir, int(bplan.expected_size))
    if not disk_ok:
        warnings.append(f"디스크 여유가 부족합니다: 여유 {free / 1e9:.1f}GB, 필요 {required / 1e9:.1f}GB")
    return {
        "engine": info,
        "mode": mode, "rounds": rounds if mode == "rounds" else None,
        "hours": hours if mode == "time" else None, "minutes": minutes if mode == "time" else None,
        "sets": [{"path": i.path.as_posix() if hasattr(i.path, "as_posix") else str(i.path),
                  "duration": round(float(i.duration), 3), "hms": hms(i.duration), "size": int(i.size),
                  "width": i.width, "height": i.height, "fps": i.fps, "video_codec": i.video_codec,
                  "audio_codec": i.audio_codec} for i in infos],
        "compatible": bool(compatible), "compatibility": compat_msg,
        "cycles": int(bplan.cycles), "segments": len(bplan.sequence),
        "expected_duration": round(float(bplan.expected_duration), 3), "expected_hms": hms(bplan.expected_duration),
        "expected_size": int(bplan.expected_size), "expected_size_gb": round(bplan.expected_size / 1e9, 2),
        "disk": {"ok": bool(disk_ok), "free": int(free), "required": int(required)},
        "output": output.as_posix(), "default_name": default_name, "warnings": warnings,
        "_mod": mod, "_infos": infos, "_plan": bplan,
    }


def public(p: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in p.items() if not k.startswith("_")}


# ------------------------------------------------------------------ build (job)
def build(ctx, *, output_dir: Path | None = None) -> dict[str, Any]:
    """`playlist` job: plan again, then `run_concat_copy` (stream copy only)."""
    p = ctx.params
    ctx.progress(0.01, "SET 확인·계획")
    pl = plan(p.get("sets"), p.get("mode", "rounds"), p.get("rounds", 0), p.get("hours", 0), p.get("minutes", 0),
              p.get("out_name", ""), settings=ctx.settings, output_dir=output_dir)
    mod = pl["_mod"]
    if not pl["compatible"]:
        raise StudioError("engine_failed", pl["compatibility"] + "\n화질 보존을 위해 자동 재인코딩하지 않습니다.")
    if not pl["disk"]["ok"]:
        raise StudioError("disk_space", f"디스크 여유가 부족합니다: 여유 {pl['disk']['free'] / 1e9:.1f}GB, "
                                        f"필요 {pl['disk']['required'] / 1e9:.1f}GB")
    output = Path(pl["output"])
    if output.exists():  # long refuses existing outputs: pick a fresh name
        output = unique_path(output.parent, output.name)
    ctx.register_temp(output.with_name(output.name + ".part.mp4"))
    ctx.check_cancel()
    cancel_event = threading.Event()
    stop_watch = threading.Event()

    def watch() -> None:  # cancellation is checked here, never inside progress_cb
        while not stop_watch.wait(0.5):
            if ctx.cancel_requested():
                cancel_event.set()
                return

    def progress_cb(value: float, text: str) -> None:
        try:
            ctx.progress(0.02 + 0.97 * float(value), str(text or "")[:200])
        except Exception:  # noqa: BLE001 - must never raise into long's loop
            log.warning("progress update failed", exc_info=True)

    watcher = threading.Thread(target=watch, name="long-cancel-watch", daemon=True)
    watcher.start()
    ffmpeg_exe, ffprobe = ff.require_ffmpeg(ctx.settings)
    ctx.log(f"long {pl['engine'].get('version')} {pl['engine'].get('commit')[:12]}: {pl['segments']} segments -> "
            f"{output}")
    try:
        res = mod.run_concat_copy(ffmpeg=ffmpeg_exe, ffprobe=ffprobe, infos=pl["_infos"], plan=pl["_plan"],
                                  output=output, cancel_event=cancel_event, progress_cb=progress_cb)
    except mod.BuildCancelled as exc:
        raise Cancelled() from exc
    except mod.BuildError as exc:
        raise StudioError("engine_failed", str(exc)) from exc
    finally:
        stop_watch.set()
        watcher.join(timeout=2)
    duration = float(res.duration)
    out = public(pl)
    out.update({
        "output": Path(res.output).as_posix(), "duration": round(duration, 3), "hms": hms(duration),
        "size": int(res.size), "elapsed_sec": round(float(res.elapsed), 2),
        "duration_diff": round(duration - pl["expected_duration"], 3),
        "stream_copy_verified": True,
        "verification": "long run_concat_copy: 코덱·해상도·FPS·오디오 규격과 재생시간 검증 통과(-c copy)",
        "finished_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    })
    return out
