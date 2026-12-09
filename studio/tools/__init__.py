"""MCP tool modules. Each module has `register(mcp)` and optionally `status() -> dict`.

Later stages fill only their own module; `studio_status` collects every module's
`status()` under `modules.<name>` and lists modules that registered >= 1 tool in `implemented`.
"""

from __future__ import annotations

from types import ModuleType
from typing import Any

from . import (
    capcut_tools,
    core_tools,
    edit_tools,
    engine_tools,
    render_tools,
    stt_tools,
    subtitle_tools,
    thumbnail_tools,
)

MODULES: dict[str, ModuleType] = {
    "core": core_tools,
    "thumbnail": thumbnail_tools,
    "subtitle": subtitle_tools,
    "render": render_tools,
    "stt": stt_tools,
    "edit": edit_tools,
    "engine": engine_tools,
    "capcut": capcut_tools,
}

# module name -> tool names registered by that module
REGISTERED: dict[str, list[str]] = {}


class _Recorder:
    """Thin proxy around the MCP server that records which tools a module registers."""

    def __init__(self, mcp: Any, names: list[str]) -> None:
        self._mcp = mcp
        self._names = names

    def tool(self, name: str | None = None, *args: Any, **kwargs: Any):
        inner = self._mcp.tool(name, *args, **kwargs)

        def deco(fn):
            self._names.append(name or fn.__name__)
            return inner(fn)

        return deco

    def add_tool(self, fn, name: str | None = None, *args: Any, **kwargs: Any):
        self._names.append(name or fn.__name__)
        return self._mcp.add_tool(fn, name, *args, **kwargs)

    def __getattr__(self, item: str) -> Any:
        return getattr(self._mcp, item)


def register_all(mcp: Any) -> dict[str, list[str]]:
    REGISTERED.clear()
    for name, mod in MODULES.items():
        names: list[str] = []
        mod.register(_Recorder(mcp, names))
        REGISTERED[name] = names
    return REGISTERED


def implemented() -> list[str]:
    return [name for name, tools in REGISTERED.items() if tools]
