"""Long Studio MCP server (stdio).

    python -m studio.mcp_server

stdout carries only MCP protocol messages. Logs go to `<data_root>/logs/server.log` and stderr.
Startup does no heavy work (no font scan, NVENC probe or worker start): those happen lazily.
"""

from __future__ import annotations

import sys
import time

INSTRUCTIONS = """\
Start with studio_status. Use known files within the allowed roots. If the source is outside them,
ask the user to add its folder to input_roots. Never guess a path.

Lesson: create_project, transcribe, correct, translate, romanize when needed, validate_subtitles,
then preview_frames. Show the preview and get the user's approval before render_video.
Read subtitles with get_segments in pages of 40. Send only changes via update_segments.
Change timestamps only when needed. Use natural English around 42 characters per line.
Explain Korean endings or particles that teach a grammar point in separate key segments.
Preserve differences in politeness (for example, "Please ..." for a polite request).

Edit: suggest_cuts, show candidates and get approval, set_edit_plan, then render_edit with
preview_seconds=60. Review the preview with the user before the full render.
Playlist: show plan_playlist results and get approval before build_playlist.
Thumbnail: suggest_frames, propose two or three phrases, generate variants, and show preview images.
CapCut: use export_capcut_kit for normal handoff.

Jobs return job_id. Poll with wait_job and give brief progress updates. On failure relay the
returned message and hint as written. Ask for a brief confirmation before irreversible actions
such as overwriting existing work or writing a CapCut draft. Reply to the user in Korean.
"""


def build_server():
    """Create the MCP server and register every tool module."""
    from mcp.server import MCPServer  # mcp 2.x name of FastMCP

    from . import __version__
    from .tools import register_all

    mcp = MCPServer("long_studio", instructions=INSTRUCTIONS, version=__version__)
    register_all(mcp)
    return mcp


def main() -> int:
    t0 = time.monotonic()
    from .logging_setup import get_logger, setup_logging

    setup_logging("server")
    log = get_logger("server")
    try:
        from .settings import load_settings

        load_settings()
        mcp = build_server()
    except Exception:  # noqa: BLE001 - logged, then exit non-zero (stderr only)
        log.exception("server failed to start")
        return 1
    from .tools import REGISTERED

    log.info("server ready in %.3fs with %d tools", time.monotonic() - t0,
             sum(len(v) for v in REGISTERED.values()))
    try:
        mcp.run("stdio")
    except KeyboardInterrupt:
        pass
    except Exception:  # noqa: BLE001
        log.exception("server crashed")
        return 1
    log.info("server stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
