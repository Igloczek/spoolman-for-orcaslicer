"""Logging to OrcaSlicer's log."""

from __future__ import annotations

import sys

from .config import PLUGIN_NAME


def log(message: str) -> None:
    """Never raises: a log line must not stop a sync or an export."""
    # On Windows the stream may lack characters the message has ("→").
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        print(f"[{PLUGIN_NAME}] {message}".encode(encoding, "backslashreplace").decode(encoding), flush=True)
    except (OSError, ValueError):  # a closed or broken stream
        return
