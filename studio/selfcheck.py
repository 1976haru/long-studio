"""Installation self check (console tool, so `print` is fine here - not part of the MCP server).

    python -m studio.selfcheck                 run every check, exit 1 if any FAIL
    python -m studio.selfcheck --register-path write a .pth file so `-m studio...` works from any cwd
"""

from __future__ import annotations

import argparse
import importlib.metadata as md
import os
import re
import sys
import sysconfig
import time
from pathlib import Path

from .settings import REPO_ROOT

PTH_NAME = "long_studio.pth"
S01_TOOLS = ["studio_status", "list_fonts", "list_templates", "probe_media", "create_project", "get_project",
             "list_projects", "update_project", "job_status", "list_jobs", "cancel_job", "wait_job", "run_selftest"]

_results: list[tuple[bool, str, str]] = []


def _out(text: str) -> None:
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        print(text.encode("ascii", "replace").decode("ascii"), flush=True)


def check(ok: bool, name: str, detail: str = "") -> bool:
    _results.append((ok, name, detail))
    _out(f"[{'OK' if ok else 'FAIL'}] {name}: {detail}")
    return ok


def pth_path() -> Path:
    return Path(sysconfig.get_paths()["purelib"]) / PTH_NAME


def register_path() -> int:
    p = pth_path()
    p.write_text(str(REPO_ROOT) + "\n", encoding="utf-8")
    _out(f"[OK] 저장소 경로 등록: {p} -> {REPO_ROOT}")
    return 0


def _pinned(req_file: Path) -> dict[str, str]:
    pins: dict[str, str] = {}
    if not req_file.exists():
        return pins
    for line in req_file.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\s*([A-Za-z0-9_.\-]+)\s*==\s*([^\s;#]+)", line)
        if m:
            pins[m.group(1).lower()] = m.group(2)
    return pins


def run_checks() -> int:
    _out(f"Long Studio 자가 점검 - 저장소: {REPO_ROOT}")
    _out("-" * 60)

    # 1. Python
    v = sys.version_info
    check(v[:2] in ((3, 12), (3, 13)), "Python 버전", f"{sys.version.split()[0]} ({sys.executable})"
          + ("" if v[:2] in ((3, 12), (3, 13)) else " - 3.12 또는 3.13이 필요합니다"))

    # 2. packages
    pins = _pinned(REPO_ROOT / "requirements.txt")
    pins.update(_pinned(REPO_ROOT / "requirements-dev.txt"))
    for name, want in pins.items():
        try:
            have = md.version(name)
            check(have == want, f"패키지 {name}", f"{have}" + ("" if have == want else f" (필요: {want})"))
        except md.PackageNotFoundError:
            check(False, f"패키지 {name}", "설치되지 않음 - INSTALL.bat을 다시 실행하세요")

    # 3. repo path registration (.pth) so MCP clients without cwd can run -m studio.mcp_server
    p = pth_path()
    ok = p.exists() and Path(p.read_text(encoding="utf-8").strip()).resolve() == REPO_ROOT
    check(ok, "저장소 경로 등록(.pth)", str(p) if ok else f"{p} 없음 - python -m studio.selfcheck --register-path")

    # 4. settings
    from . import settings as st

    try:
        s = st.load_settings()
        problems = st.validate(s.raw)
        check(not problems, "설정 파일", f"{s.path}" + ("" if not problems else " - " + "; ".join(problems)))
    except Exception as exc:  # noqa: BLE001 - reported as FAIL
        check(False, "설정 파일", f"{type(exc).__name__}: {exc}")
        return _summary()

    # 5. folders writable
    for label, d in (("data_root", s.data_root), ("exports_root", s.exports_root), ("jobs", s.jobs_dir),
                     ("logs", s.logs_dir), ("cache", s.cache_dir), ("projects", s.projects_dir)):
        try:
            d.mkdir(parents=True, exist_ok=True)
            probe = d / f".write_test_{os.getpid()}"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            check(True, f"폴더 쓰기 {label}", str(d))
        except OSError as exc:
            check(False, f"폴더 쓰기 {label}", f"{d} - {exc}")
    for r in s.input_roots:
        check(r.exists(), "입력 허용 폴더", f"{r}" + ("" if r.exists() else " (폴더가 없습니다)"))

    # 6. FFmpeg
    from . import ffmpeg as ff

    pair = ff.discover_ffmpeg(s)
    if pair:
        check(True, "FFmpeg", f"{pair[0]} - {ff.ffmpeg_version(pair[0])}")
        cp = ff.run_quick([str(pair[1]), "-version"], timeout=10)
        first = cp.stdout.decode("utf-8", "replace").splitlines()[:1]
        check(cp.returncode == 0, "ffprobe", f"{pair[1]} - {first[0] if first else ''}")
        t = time.monotonic()
        nv = ff.detect_nvenc(s, force=True)
        check(True, "NVENC", ("사용 가능 (h264_nvenc)" if nv else "없음 → x264(CPU) 인코딩 사용")
              + f" [{time.monotonic() - t:.1f}s]")
    else:
        check(False, "FFmpeg", "찾지 못함 - winget install Gyan.FFmpeg 또는 bin 폴더에 ffmpeg.exe/ffprobe.exe")

    # 7. fonts
    from . import fonts

    t = time.monotonic()
    try:
        faces = fonts.scan(s)
        sm = fonts.summarize(faces)
        detail = (f"저장소 {sm['repo_faces']}개, 시스템 {sm['system_faces']}개, 패밀리 {sm['families']}개, "
                  f"한글 지원 패밀리 {sm['korean_families']}개 [{time.monotonic() - t:.1f}s]")
        check(sm["faces"] > 0 and sm["korean_families"] > 0, "폰트 색인", detail)
        if sm["repo_faces"] == 0:
            _out("     안내: fonts 폴더에 Pretendard 등 TTF/OTF를 넣으면 템플릿 기본 폰트가 적용됩니다.")
    except Exception as exc:  # noqa: BLE001 - reported as FAIL
        check(False, "폰트 색인", f"{type(exc).__name__}: {exc}")

    # 8. MCP server construction (no stdio run)
    t = time.monotonic()
    try:
        from .mcp_server import build_server
        from .tools import REGISTERED

        build_server()
        names = [n for v in REGISTERED.values() for n in v]
        missing = [n for n in S01_TOOLS if n not in names]
        check(not missing, "MCP 서버 구성", f"도구 {len(names)}개 [{time.monotonic() - t:.1f}s]"
              + (f" - 누락: {', '.join(missing)}" if missing else ""))
    except Exception as exc:  # noqa: BLE001 - reported as FAIL
        check(False, "MCP 서버 구성", f"{type(exc).__name__}: {exc}")

    return _summary()


def _summary() -> int:
    fails = [r for r in _results if not r[0]]
    _out("-" * 60)
    if fails:
        _out(f"결과: FAIL {len(fails)}개 / 전체 {len(_results)}개")
        return 1
    _out(f"결과: 전 항목 OK ({len(_results)}개)")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m studio.selfcheck")
    ap.add_argument("--register-path", action="store_true")
    args = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(errors="replace")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass
    if args.register_path:
        return register_path()
    return run_checks()


if __name__ == "__main__":
    sys.exit(main())
