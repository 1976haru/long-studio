"""S01 parts G/H: repository layout, batch files, pinned requirements, MCP config text."""

from __future__ import annotations

import re
import shutil
import subprocess

import pytest
from conftest import REPO

REQUIRED = [
    "README.md", "VERSION", ".gitignore", ".gitattributes", "pytest.ini",
    "requirements.txt", "requirements-dev.txt", "requirements-stt.txt", "requirements-capcut.txt",
    "settings.example.json",
    "INSTALL.bat", "INSTALL_STT.bat", "MCP_CONFIG.bat", "START_WORKER.bat", "STOP_WORKER.bat",
    "SETTINGS.bat", "OPEN_DATA.bat", "CHECK_BEFORE_PUSH.bat",
    ".github/workflows/tests.yml", "docs/evidence/S01.md", "fonts/README.md", "inbox/.keep",
    "templates/thumbnail/lesson_basic.json", "templates/thumbnail/playlist_cafe.json",
    "templates/thumbnail/short_cover.json", "templates/subtitle/lesson_ko_en.json",
    "templates/subtitle/lesson_ko_roman_en.json", "templates/subtitle/short_vertical_ko_en.json",
    *[f"studio/{m}.py" for m in ("__init__", "settings", "paths", "errors", "ffmpeg", "fonts", "projects",
                                 "mcp_server", "mcp_config", "selfcheck", "logging_setup")],
    *[f"studio/jobs/{m}.py" for m in ("__init__", "registry", "model", "queue", "worker", "handlers_core",
                                      "handlers_render", "handlers_stt", "handlers_edit", "handlers_engines",
                                      "handlers_capcut")],
    *[f"studio/tools/{m}.py" for m in ("__init__", "core_tools", "thumbnail_tools", "subtitle_tools",
                                       "render_tools", "stt_tools", "edit_tools", "engine_tools", "capcut_tools")],
    *[f"studio/{p}/__init__.py" for p in ("thumbnail", "subtitles", "render", "stt", "edit", "engines", "capcut")],
]


def test_required_files_exist():
    missing = [p for p in REQUIRED if not (REPO / p).exists()]
    assert not missing, missing


def test_version_matches_package():
    import studio

    version = (REPO / "VERSION").read_text(encoding="utf-8").strip()
    assert re.fullmatch(r"\d+\.\d+\.\d+", version), version
    assert studio.__version__ == version


def test_empty_tool_modules_register_nothing():
    from studio import tools

    class Fake:
        def tool(self, *a, **k):
            raise AssertionError("later-stage module registered a tool in S01")

    # Modules a later stage has not filled yet (still the S01 stub) must register nothing.
    # (S03 note: filled modules such as subtitle/render are excluded by this stub check.)
    import inspect

    stubs = [mod for name, mod in tools.MODULES.items()
             if name != "core" and "Intentionally empty in S01" in inspect.getsource(mod)]
    for mod in stubs:
        mod.register(Fake())


@pytest.mark.parametrize("bat", sorted(p.name for p in REPO.glob("*.bat")))
def test_batch_files_ascii_and_quoted(bat):
    data = (REPO / bat).read_bytes()
    assert all(b < 128 for b in data), f"{bat} has non-ASCII bytes"
    text = data.decode("ascii")
    assert 'cd /d "%~dp0"' in text
    # every reference to the venv interpreter is quoted (the repo path may contain spaces)
    for line in text.splitlines():
        if "python.exe" in line and "for /f" not in line and not line.lstrip().startswith("rem"):
            assert re.search(r'"[^"]*python\.exe"', line), f"{bat}: unquoted python path: {line}"


def test_gitattributes_line_endings():
    text = (REPO / ".gitattributes").read_text(encoding="utf-8")
    assert "* text=auto eol=lf" in text and "*.bat text eol=crlf" in text
    if shutil.which("git") and (REPO / ".git").exists():
        out = subprocess.run(["git", "check-attr", "eol", "--", "INSTALL.bat", "studio/settings.py"],
                             cwd=str(REPO), capture_output=True, text=True, check=True).stdout
        assert "INSTALL.bat: eol: crlf" in out and "studio/settings.py: eol: lf" in out


def test_requirements_pinned():
    for name in ("requirements.txt", "requirements-dev.txt"):
        lines = [x.strip() for x in (REPO / name).read_text(encoding="utf-8").splitlines()
                 if x.strip() and not x.startswith("#")]
        assert lines and all(re.match(r"^[A-Za-z0-9_.\-]+==[0-9][^\s]*$", x) for x in lines), lines
    req = (REPO / "requirements.txt").read_text(encoding="utf-8")
    for pkg in ("mcp==", "pillow==", "fonttools=="):
        assert pkg in req


def test_gitignore_entries():
    text = (REPO / ".gitignore").read_text(encoding="utf-8").split()
    for entry in (".venv/", "data/", "settings.json", "__pycache__/", "*.part*", "mcp_config.txt", "fonts/*.ttf"):
        assert entry in text


def test_mcp_config_text(tmp_path, monkeypatch):
    from studio import mcp_config

    text = mcp_config.build_text()
    py = str(mcp_config.venv_python())
    assert "[mcp_servers.long_studio]" in text
    assert 'args = ["-m", "studio.mcp_server"]' in text
    assert "startup_timeout_sec = 30" in text and "tool_timeout_sec = 120" in text
    assert f'claude mcp add long-studio --scope user -- "{py}" -m studio.mcp_server' in text
    assert "config.toml" in text
    # the TOML block parses and round-trips the real paths (spaces, backslashes)
    import tomllib

    block = text[text.index("[mcp_servers.long_studio]"):text.index("=== Claude Code")]
    data = tomllib.loads(block)["mcp_servers"]["long_studio"]
    assert data["command"] == py and data["cwd"] == str(REPO)
