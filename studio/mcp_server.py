"""Long Studio MCP server (stdio).

    python -m studio.mcp_server

stdout carries only MCP protocol messages. Logs go to `<data_root>/logs/server.log` and stderr.
Startup does no heavy work (no font scan, NVENC probe or worker start): those happen lazily.
"""

from __future__ import annotations

import sys
import time

INSTRUCTIONS = """\
Long Studio edits videos on the user's Windows PC. Long tasks return job_id: poll with wait_job.
Paths must be inside allowed folders (see studio_status.input_roots). Work per project:
create_project -> (S04 transcribe) -> get_segments/update_segments in pages of 40 -> build/preview -> render.
Never invent file paths; ask the user or use probe_media. Reply to the user in Korean.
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
