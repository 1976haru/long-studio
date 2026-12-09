"""Logging: rotating UTF-8 files under `<data_root>/logs/` + stderr.

There is deliberately NO stdout handler: stdout belongs to the MCP protocol.
"""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOGGER_NAME = "studio"
_FORMAT = "%(asctime)s %(levelname)s %(process)d %(name)s: %(message)s"
_configured: dict[str, Path] = {}


def log_file(kind: str = "server") -> Path:
    from .settings import load_settings

    return load_settings().logs_dir / f"{kind}.log"


def current_log_file() -> Path | None:
    """Log file of the process (server or worker), if configured."""
    for path in _configured.values():
        return path
    return None


def setup_logging(kind: str = "server", console_level: int = logging.WARNING) -> Path:
    """Configure the `studio` logger once per process. Returns the log file path."""
    if kind in _configured:
        return _configured[kind]
    from .settings import load_settings

    settings = load_settings()
    path = settings.logs_dir / f"{kind}.log"
    path.parent.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for h in list(logger.handlers):
        logger.removeHandler(h)

    fh = RotatingFileHandler(path, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
    fh.setFormatter(logging.Formatter(_FORMAT))
    fh.setLevel(logging.INFO)
    logger.addHandler(fh)

    # pythonw.exe has no console: sys.stderr may be None.
    if sys.stderr is not None:
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(logging.Formatter(_FORMAT))
        sh.setLevel(console_level)
        logger.addHandler(sh)

    _configured[kind] = path
    return path


def get_logger(name: str = "") -> logging.Logger:
    return logging.getLogger(f"{LOGGER_NAME}.{name}" if name else LOGGER_NAME)
