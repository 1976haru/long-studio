"""Job queue package. Importing it registers every job handler module.

Each stage fills only its own `handlers_<area>.py` (docs/CONTRACTS.md section 10).
"""

from . import (  # noqa: F401 - imported for their @job_handler side effects
    handlers_capcut,
    handlers_core,
    handlers_edit,
    handlers_engines,
    handlers_render,
    handlers_stt,
)
from .registry import HANDLERS, JobContext, job_handler

__all__ = ["HANDLERS", "JobContext", "job_handler"]
