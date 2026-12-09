"""Settings (`settings.v1`, docs/CONTRACTS.md section 1).

- The repository root is derived from this file, never from the current working directory.
- `LONG_STUDIO_SETTINGS` (env) points to an alternative settings file (test isolation).
  Worker processes inherit the environment, so they use the same file.
- Missing keys are filled with defaults, unknown keys are preserved.
- Relative path values are resolved against the repository root.
"""

from __future__ import annotations

import copy
import json
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SETTINGS_ENV = "LONG_STUDIO_SETTINGS"
SCHEMA = "settings.v1"
ENCODERS = ("auto", "nvenc", "x264")
STT_DEVICES = ("auto", "cuda", "cpu")

DEFAULTS: dict[str, Any] = {
    "schema": SCHEMA,
    "data_root": "",
    "exports_root": "",
    "input_roots": [],
    "ffmpeg_path": "",
    "font_dirs": [],
    "include_system_fonts": True,
    "encoder": "auto",
    "prevent_sleep": True,
    "long_repo_path": "",
    "shorts_repo_path": "",
    "shorts_python": "",
    "stt": {
        "model": "large-v3",
        "device": "auto",
        "compute_type": "auto",
        "cpu_fallback_model": "medium",
    },
    "capcut": {
        "drafts_root": "",
        "draft_write_enabled": False,
        "verified_app_version": "",
    },
}


# ---------------------------------------------------------------- JSON helpers
def read_json(path: Path, retries: int = 10) -> Any:
    """Read a UTF-8 JSON file. Retries briefly because Windows can deny access
    while another process is replacing the file."""
    last: Exception | None = None
    for _ in range(retries):
        try:
            with open(path, "r", encoding="utf-8-sig") as fh:
                return json.load(fh)
        except PermissionError as exc:
            last = exc
            time.sleep(0.05)
        except json.JSONDecodeError as exc:
            # A concurrent writer never leaves a partial file (os.replace), but a
            # user editing settings.json by hand can. Retry once in a while.
            last = exc
            time.sleep(0.05)
    assert last is not None
    raise last


def write_json_atomic(path: Path, data: Any, retries: int = 40) -> None:
    """Write JSON (UTF-8, no BOM) to a temp file and `os.replace` it into place."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{time.monotonic_ns()}.tmp")
    text = json.dumps(data, ensure_ascii=False, indent=2)
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        fh.write("\n")
    last: Exception | None = None
    for _ in range(retries):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as exc:  # target briefly opened by a reader (Windows)
            last = exc
            time.sleep(0.05)
    try:
        tmp.unlink()
    except OSError:
        pass
    assert last is not None
    raise last


# ---------------------------------------------------------------- settings
def settings_path() -> Path:
    env = os.environ.get(SETTINGS_ENV, "").strip()
    if env:
        return Path(env).expanduser().resolve()
    return REPO_ROOT / "settings.json"


def example_path() -> Path:
    return REPO_ROOT / "settings.example.json"


def _merge_defaults(raw: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(raw) if isinstance(raw, dict) else {}
    for key, default in DEFAULTS.items():
        if key not in out:
            out[key] = copy.deepcopy(default)
        elif isinstance(default, dict):
            if not isinstance(out[key], dict):
                out[key] = copy.deepcopy(default)
            else:
                for sub, sub_default in default.items():
                    out[key].setdefault(sub, copy.deepcopy(sub_default))
    return out


def resolve_setting_path(value: str | os.PathLike[str], base: Path = REPO_ROOT) -> Path:
    """Expand `~` and env vars, resolve relative values against the repo root."""
    text = os.path.expandvars(os.path.expanduser(str(value)))
    p = Path(text)
    if not p.is_absolute():
        p = base / p
    return p.resolve()


@dataclass
class Settings:
    raw: dict[str, Any]
    path: Path
    data_root: Path = field(init=False)
    exports_root: Path = field(init=False)
    input_roots: list[Path] = field(init=False)
    font_dirs: list[Path] = field(init=False)

    def __post_init__(self) -> None:
        r = self.raw
        self.data_root = resolve_setting_path(r.get("data_root") or (REPO_ROOT / "data"))
        self.exports_root = resolve_setting_path(r.get("exports_root") or (self.data_root / "exports"))
        roots = [x for x in (r.get("input_roots") or []) if isinstance(x, str) and x.strip()]
        self.input_roots = [resolve_setting_path(x) for x in roots] or [REPO_ROOT / "inbox"]
        dirs = [x for x in (r.get("font_dirs") or []) if isinstance(x, str) and x.strip()]
        self.font_dirs = [resolve_setting_path(x) for x in dirs] or [REPO_ROOT / "fonts"]

    # derived folders -------------------------------------------------------
    @property
    def jobs_dir(self) -> Path:
        return self.data_root / "jobs"

    @property
    def projects_dir(self) -> Path:
        return self.data_root / "projects"

    @property
    def logs_dir(self) -> Path:
        return self.data_root / "logs"

    @property
    def cache_dir(self) -> Path:
        return self.data_root / "cache"

    @property
    def inbox_dir(self) -> Path:
        return REPO_ROOT / "inbox"

    def get(self, key: str, default: Any = None) -> Any:
        """Dotted lookup, e.g. `get("stt.model")`."""
        cur: Any = self.raw
        for part in key.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    def ensure_dirs(self) -> None:
        for d in (self.data_root, self.exports_root, self.jobs_dir, self.projects_dir,
                  self.logs_dir, self.cache_dir, self.inbox_dir):
            d.mkdir(parents=True, exist_ok=True)


def _load_raw(path: Path) -> tuple[dict[str, Any], bool]:
    """Return (raw dict, existed)."""
    if path.exists():
        data = read_json(path)
        if not isinstance(data, dict):
            raise ValueError(f"settings file is not a JSON object: {path}")
        return data, True
    ex = example_path()
    if ex.exists():
        try:
            data = read_json(ex)
            if isinstance(data, dict):
                return data, False
        except (OSError, ValueError):
            pass
    return {}, False


def load_settings(create_dirs: bool = True, write_missing: bool = True) -> Settings:
    """Load settings. Creates the settings file on first run and the data folders."""
    path = settings_path()
    raw, existed = _load_raw(path)
    merged = _merge_defaults(raw)
    if write_missing and not existed:
        try:
            write_json_atomic(path, merged)
        except OSError as exc:  # read-only checkout: keep running on defaults
            print(f"[long-studio] cannot write {path}: {exc}", file=sys.stderr)
    s = Settings(raw=merged, path=path)
    if create_dirs:
        s.ensure_dirs()
    return s


def update_settings(changes: dict[str, Any]) -> Settings:
    """Read-modify-write a few top-level keys, keeping everything else."""
    path = settings_path()
    raw, _ = _load_raw(path)
    merged = _merge_defaults(raw)
    merged.update(changes)
    write_json_atomic(path, merged)
    return Settings(raw=merged, path=path)


def validate(raw: dict[str, Any]) -> list[str]:
    """Return a list of human readable (Korean) problems. Empty = valid."""
    problems: list[str] = []
    if raw.get("schema") != SCHEMA:
        problems.append(f"schema 값이 {SCHEMA!r}가 아닙니다: {raw.get('schema')!r}")
    for key in ("data_root", "exports_root", "ffmpeg_path", "long_repo_path", "shorts_repo_path", "shorts_python"):
        if not isinstance(raw.get(key, ""), str):
            problems.append(f"{key}는 문자열이어야 합니다")
    for key in ("input_roots", "font_dirs"):
        val = raw.get(key, [])
        if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
            problems.append(f"{key}는 문자열 목록이어야 합니다")
    for key in ("include_system_fonts", "prevent_sleep"):
        if not isinstance(raw.get(key, True), bool):
            problems.append(f"{key}는 true/false여야 합니다")
    if raw.get("encoder", "auto") not in ENCODERS:
        problems.append(f"encoder는 {'/'.join(ENCODERS)} 중 하나여야 합니다")
    stt = raw.get("stt", {})
    if not isinstance(stt, dict):
        problems.append("stt는 객체여야 합니다")
    elif stt.get("device", "auto") not in STT_DEVICES:
        problems.append(f"stt.device는 {'/'.join(STT_DEVICES)} 중 하나여야 합니다")
    capcut = raw.get("capcut", {})
    if not isinstance(capcut, dict):
        problems.append("capcut은 객체여야 합니다")
    elif not isinstance(capcut.get("draft_write_enabled", False), bool):
        problems.append("capcut.draft_write_enabled는 true/false여야 합니다")
    return problems


if __name__ == "__main__":  # used by batch files: python -m studio.settings data_root
    _s = load_settings()
    _key = sys.argv[1] if len(sys.argv) > 1 else "data_root"
    _val = getattr(_s, _key, None)
    print(_val if _val is not None else _s.get(_key, ""))
