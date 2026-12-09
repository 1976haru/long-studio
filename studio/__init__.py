"""Long Studio: local MCP server for thumbnails, subtitles, fonts, edits and renders."""

from pathlib import Path


def _read_version() -> str:
    try:
        return (Path(__file__).resolve().parents[1] / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "0.0.0"


__version__ = _read_version()
