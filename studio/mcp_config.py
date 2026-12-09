"""Print MCP client configuration for this PC (MCP_CONFIG.bat).

Writes the same text to `<repo>/mcp_config.txt`. It never edits the user's config.toml.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from .settings import REPO_ROOT


def venv_python() -> Path:
    cand = REPO_ROOT / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    return cand if cand.exists() else Path(sys.executable)


def _toml_str(value: str) -> str:
    # TOML basic strings use JSON-compatible escapes for backslash and quotes.
    return json.dumps(value, ensure_ascii=False)


def build_text() -> str:
    py = str(venv_python())
    root = str(REPO_ROOT)
    toml = "\n".join([
        "[mcp_servers.long_studio]",
        f"command = {_toml_str(py)}",
        'args = ["-m", "studio.mcp_server"]',
        f"cwd = {_toml_str(root)}",
        "startup_timeout_sec = 30",
        "tool_timeout_sec = 120",
    ])
    claude = f'claude mcp add long-studio --scope user -- "{py}" -m studio.mcp_server'
    return (
        "=== Codex (ChatGPT) ===\n"
        "Codex: %USERPROFILE%\\.codex\\config.toml 에 붙여넣고 Codex 재시작\n\n"
        f"{toml}\n\n"
        "=== Claude Code ===\n"
        "아래 명령을 명령 프롬프트에서 한 번 실행하세요.\n\n"
        f"{claude}\n\n"
        "연결 확인: \"long_studio 도구로 studio_status 보여줘\"\n"
    )


def main() -> int:
    text = build_text()
    out = REPO_ROOT / "mcp_config.txt"
    out.write_text(text, encoding="utf-8")
    try:
        sys.stdout.reconfigure(errors="replace")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass
    print(text)
    print(f"(저장됨: {out})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
