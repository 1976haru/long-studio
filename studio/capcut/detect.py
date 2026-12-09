"""Read-only CapCut environment inspection."""

import csv
import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path

from ..ffmpeg import run_quick
from ..logging_setup import get_logger
from ..settings import load_settings, resolve_setting_path

log = get_logger("capcut.detect")
DRAFTS = Path("User Data/Projects/com.lveditor.draft")
CONTENT = ("draft_content.json", "draft_info.json")
VERSION = re.compile(r"^\d+(?:\.\d+)+$")


def _version_key(value):
    return tuple(map(int, value.split("."))) if VERSION.fullmatch(value) else ()


def _children(root):
    try:
        return list(root.iterdir())
    except FileNotFoundError:
        return []
    except OSError:
        log.warning("CapCut folder is unreadable: %s", root, exc_info=True)
        return []


def _locate(settings, local):
    configured = settings.get("capcut.drafts_root")
    if configured:
        path = resolve_setting_path(configured)
        if path.is_dir():
            return path
    standard = local / "CapCut" / DRAFTS
    if standard.is_dir():
        return standard
    roots = sorted((p for p in _children(local) if p.name.lower().startswith("capcut") and p.is_dir()))
    for root in roots:
        for directory, subdirs, _ in os.walk(root, followlinks=False):
            parent = Path(directory)
            if len(parent.relative_to(root).parts) >= 4:
                subdirs[:] = []
            if parent.name == DRAFTS.name:
                return parent
    chinese = local / "JianyingPro" / DRAFTS
    return chinese if chinese.is_dir() else None


def running():
    if os.name != "nt":
        return False
    try:
        cp = run_quick(["tasklist", "/FI", "IMAGENAME eq CapCut.exe", "/FO", "CSV", "/NH"], timeout=5)
        if cp.returncode:
            log.warning("tasklist failed: %s", cp.returncode)
            return None
        return any(row and row[0].casefold() == "capcut.exe"
                   for row in csv.reader(cp.stdout.decode("utf-8", "replace").splitlines()))
    except (OSError, subprocess.TimeoutExpired):
        log.warning("CapCut process query failed", exc_info=True)
        return None


def _json(path):
    try:
        with path.open("rb") as stream:
            data = stream.read(20 * 1024 * 1024 + 1)
        if len(data) > 20 * 1024 * 1024:
            return None, {}
        decoded = data.decode("utf-8-sig").lstrip()
        value = json.loads(decoded) if decoded.startswith("{") else None
        return isinstance(value, dict), value or {}
    except (UnicodeError, ValueError):
        return False, {}
    except OSError:
        log.warning("CapCut draft file is unreadable: %s", path, exc_info=True)
        return None, {}


def _drafts(root):
    folders = [(path.stat().st_mtime, path) for path in _children(root)
               if path.is_dir() and not path.is_symlink()]
    for modified, path in sorted(folders, reverse=True)[:10]:
        files = {f.name: f for f in _children(path) if f.is_file()}
        states, versions = [], {}
        for name in (*CONTENT, "draft_meta_info.json"):
            if name not in files:
                continue
            plain, content = _json(files[name])
            if name in CONTENT:
                states.append(plain)
            for key in ("app_version", "new_version"):
                version = content.get(key)
                if isinstance(version, (str, int)):
                    versions[f"{name}:{key}"] = version
            platform = content.get("platform")
            if isinstance(platform, dict) and isinstance(platform.get("app_version"), str):
                versions[f"{name}:platform.app_version"] = platform["app_version"]
        yield {"name": path.name, "modified_at": datetime.fromtimestamp(modified).astimezone().isoformat(),
               "files": sorted(files)[:40], "plaintext": False if False in states else True if True in states else None,
               "versions": versions}


def check(settings=None, *, inspect=True):
    settings = settings or load_settings(create_dirs=False, write_missing=False)
    value = os.environ.get("LOCALAPPDATA")
    local = Path(value) if value else None
    root = _locate(settings, local) if local else None
    edition = "jianying" if root and any(p.casefold() == "jianyingpro" for p in root.parts) else "capcut"
    app = "JianyingPro" if edition == "jianying" else "CapCut"
    versions = [p.name for p in _children(local / app / "Apps") if p.is_dir() and _version_key(p.name)] if local else []
    recent = list(_drafts(root)) if root and inspect else []
    draft_versions = [v for row in recent for key, v in row["versions"].items()
                      if key.endswith("app_version") and isinstance(v, str) and _version_key(v)]
    version = max(versions or draft_versions, key=_version_key, default="")
    active = running()
    if any(row["plaintext"] is False for row in recent) or (
            edition == "jianying" and _version_key(version) >= (6, 0)):
        state, why = "blocked", "평문으로 처리할 수 없는 초안 형식입니다."
    elif not settings.get("capcut.draft_write_enabled"):
        state, why = "disabled", "초안 쓰기 옵션이 꺼져 있습니다."
    elif not version or version != settings.get("capcut.verified_app_version") or (
            inspect and not any(row["plaintext"] is True for row in recent)):
        state, why = "unverified", "현재 버전의 평문 초안을 다시 확인해야 합니다."
    else:
        state, why = "enabled", "검증된 버전의 평문 초안에 새 폴더를 만들 수 있습니다."
    return {"kit": "ok", "draft_write": state, "reasons": [why], "edition": edition,
            "installed_versions": sorted(versions, key=_version_key), "app_version": version,
            "drafts_root": str(root) if root else None, "running": active, "recent": recent,
            "next_action": "키트를 내보내 CapCut에서 가져오세요." if state != "enabled"
            else "CapCut을 종료한 상태에서 새 초안을 만들 수 있습니다."}
