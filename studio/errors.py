"""Error type and the `@tool_safe` wrapper every MCP tool goes through.

- `StudioError` -> `{"ok": false, "code", "message", "hint"}`
- any other exception -> `internal_error` with the log file location in `hint`
- dict responses larger than 20KB (JSON) get their longest list trimmed and `"truncated": true`
- non-dict return values (e.g. SDK image content, lists) pass through unchanged
"""

from __future__ import annotations

import functools
import json
from typing import Any, Callable, TypeVar

from .logging_setup import current_log_file, get_logger

MAX_RESPONSE_BYTES = 20 * 1024

log = get_logger("errors")
F = TypeVar("F", bound=Callable[..., Any])


class StudioError(Exception):
    def __init__(self, code: str, message: str, hint: str = "", **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.extra = extra

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"ok": False, "code": self.code, "message": self.message}
        if self.hint:
            out["hint"] = self.hint
        out.update(self.extra)
        return out

    def __str__(self) -> str:
        return f"[{self.code}] {self.message}"


class Cancelled(StudioError):
    def __init__(self, message: str = "사용자가 작업을 취소했습니다.") -> None:
        super().__init__("cancelled", message)


def _size(obj: Any) -> int:
    return len(json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"))


def _longest_list(obj: Any) -> list | None:
    """Find the list (anywhere in the structure) with the largest JSON size."""
    best: list | None = None
    best_size = -1

    def walk(node: Any) -> None:
        nonlocal best, best_size
        if isinstance(node, list):
            if len(node) > 0:
                s = _size(node)
                if s > best_size:
                    best, best_size = node, s
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            for v in node.values():
                walk(v)

    walk(obj)
    return best


def limit_response(resp: dict[str, Any], max_bytes: int = MAX_RESPONSE_BYTES) -> dict[str, Any]:
    if _size(resp) <= max_bytes:
        return resp
    resp = json.loads(json.dumps(resp, ensure_ascii=False, default=str))  # private copy
    truncated = False
    while _size(resp) > max_bytes:
        lst = _longest_list(resp)
        if lst is None:
            break
        # drop roughly the overflowing share, at least one item
        over = _size(resp) - max_bytes
        per_item = max(1, _size(lst) // max(1, len(lst)))
        drop = max(1, min(len(lst), over // per_item + 1))
        del lst[len(lst) - drop:]
        truncated = True
    if _size(resp) > max_bytes:  # no lists left: cut long strings
        for key, val in list(resp.items()):
            if isinstance(val, str) and len(val) > 2000:
                resp[key] = val[:2000] + "…"
                truncated = True
    if truncated:
        resp["truncated"] = True
    return resp


def _internal_hint() -> str:
    path = current_log_file()
    where = str(path) if path else "data/logs/server.log"
    return f"자세한 내용은 로그 파일을 확인하세요: {where}"


def tool_safe(fn: F) -> F:
    """Decorator for MCP tools. Keeps signature/annotations/docstring (functools.wraps)."""

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            result = fn(*args, **kwargs)
        except StudioError as exc:
            log.warning("tool %s failed: %s (hint=%s)", fn.__name__, exc, exc.hint)
            result = exc.to_dict()
        except Exception as exc:  # noqa: BLE001 - converted to an error response + logged
            log.exception("tool %s crashed", fn.__name__)
            result = {
                "ok": False,
                "code": "internal_error",
                "message": f"예상하지 못한 오류가 발생했습니다: {type(exc).__name__}: {exc}",
                "hint": _internal_hint(),
            }
        if isinstance(result, dict):
            try:
                result = limit_response(result)
            except (TypeError, ValueError) as exc:
                log.exception("tool %s returned a non-serializable response", fn.__name__)
                result = {"ok": False, "code": "internal_error",
                          "message": f"응답을 JSON으로 만들 수 없습니다: {exc}", "hint": _internal_hint()}
        return result

    return wrapper  # type: ignore[return-value]
