"""JSON files."""

from __future__ import annotations

import json
import locale
from pathlib import Path
from typing import Any


def legacy_encoding() -> str:
    """The system's encoding, which the plugin wrote its files in up to 0.2.1 (cp1252 on most Windows)."""
    # getencoding (Python 3.11) tells the system's encoding in UTF-8 mode too.
    return getattr(locale, "getencoding", lambda: locale.getpreferredencoding(False))()


def is_utf8(path: Path) -> bool:
    try:
        path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return False
    return True


def read_json(path: Path) -> dict | None:
    """The JSON object in a file; None when there is none. OrcaSlicer's files, and ours, are UTF-8."""
    try:
        encoding = "utf-8" if is_utf8(path) else legacy_encoding()
        data = json.loads(path.read_text(encoding=encoding))
    except (OSError, ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def write_json(path: Path, data: Any) -> None:
    """Everything beyond ASCII is escaped, so 0.2.1 reads the file too when a user goes back to it."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=4) + "\n", encoding="utf-8")
    tmp.replace(path)
