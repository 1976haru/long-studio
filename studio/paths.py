"""Path policy (docs/CONTRACTS.md section 1).

Every input path is resolved (`resolve()` follows symlinks and removes `..`) and then
compared case-insensitively on Windows against the allowed roots.
"""

from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path

from .errors import StudioError
from .settings import REPO_ROOT, Settings, load_settings

_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def _key(p: Path) -> str:
    return os.path.normcase(str(p))


def is_under(child: Path, root: Path) -> bool:
    """True when `child` equals `root` or lies inside it (both already resolved)."""
    c, r = _key(child), _key(root).rstrip("\\/")
    if c == r:
        return True
    return c.startswith(r + os.sep) or (os.altsep is not None and c.startswith(r + os.altsep))


def allowed_roots(settings: Settings | None = None) -> list[Path]:
    s = settings or load_settings()
    roots = [*s.input_roots, s.data_root, s.exports_root]
    out: list[Path] = []
    for r in roots:
        try:
            rr = r.resolve()
        except OSError:
            continue
        if rr not in out:
            out.append(rr)
    return out


def _not_allowed(raw: str, s: Settings) -> StudioError:
    roots = ", ".join(p.as_posix() for p in s.input_roots)
    return StudioError(
        "path_not_allowed",
        f"허용된 폴더 밖의 경로입니다: {raw} (현재 허용 폴더: {roots}, data 폴더)",
        'SETTINGS.bat을 열어 input_roots에 "D:/강의" 처럼 폴더를 추가하세요. '
        "또는 파일을 inbox 폴더로 복사하세요.",
    )


def resolve_input(p: str | os.PathLike[str], settings: Settings | None = None) -> Path:
    """Validate an input path: must exist and lie under input_roots / data_root / exports_root."""
    s = settings or load_settings()
    raw = str(p).strip() if p is not None else ""
    if not raw:
        raise StudioError("invalid_params", "경로가 비어 있습니다.", "파일의 전체 경로를 알려 주세요.")
    raw = raw.strip('"').strip("'")
    candidate = Path(os.path.expandvars(os.path.expanduser(raw)))
    if not candidate.is_absolute():
        candidate = REPO_ROOT / candidate
    try:
        resolved = candidate.resolve()
    except OSError as exc:
        raise StudioError("invalid_params", f"경로를 해석할 수 없습니다: {raw} ({exc})") from exc
    if not any(is_under(resolved, root) for root in allowed_roots(s)):
        raise _not_allowed(raw, s)
    if not resolved.exists():
        raise StudioError("input_not_found", f"파일이 없습니다: {resolved.as_posix()}",
                          "경로와 파일 이름(확장자 포함)을 다시 확인하세요.")
    return resolved


def resolve_output_dir(project_id: str | None = None, settings: Settings | None = None) -> Path:
    s = settings or load_settings()
    if project_id:
        from .projects import project_dir  # local import: projects imports paths

        d = project_dir(project_id, s) / "out"
    else:
        d = s.exports_root / datetime.now().strftime("%Y%m%d")
    d.mkdir(parents=True, exist_ok=True)
    return d


def unique_path(directory: str | os.PathLike[str], name: str) -> Path:
    """`dir/name`, or `dir/stem_1.ext`, `dir/stem_2.ext` ... if taken (never overwrite)."""
    d = Path(directory)
    first = d / name
    if not first.exists():
        return first
    stem, suffix = Path(name).stem, Path(name).suffix
    i = 1
    while True:
        cand = d / f"{stem}_{i}{suffix}"
        if not cand.exists():
            return cand
        i += 1


def safe_name(text: str, max_len: int = 60) -> str:
    """File-name safe text: forbidden chars removed, whitespace -> `_`, <= 60 chars, Korean kept."""
    t = _FORBIDDEN.sub("", str(text or ""))
    t = re.sub(r"\s+", "_", t.strip())
    t = re.sub(r"_+", "_", t)
    t = t[:max_len].strip(" ._")
    if not t:
        t = "untitled"
    if t.upper().split(".")[0] in _RESERVED:
        t = f"{t}_"
    return t
