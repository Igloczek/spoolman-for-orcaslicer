"""JSON files."""

from __future__ import annotations

import json
import locale
from pathlib import Path
from typing import Any


def legacy_encoding() -> str:
    """The system's encoding, which the plugin wrote its files in up to 0.2.1 (cp1252 on most Windows)."""
    # getencoding (Python 3.11) tells the system's encoding in UTF-8 mode too.
    encoding = getattr(locale, "getencoding", lambda: locale.getpreferredencoding(False))()
    # In the C locale, which the Linux AppImage sets, Python reads and writes UTF-8 instead.
    return "utf-8" if encoding in ("ANSI_X3.4-1968", "US-ASCII") else encoding


def read_json(path: Path, encoding: str = "utf-8") -> dict | None:
    """The JSON object in a file; None when there is none."""
    try:
        data = json.loads(path.read_text(encoding=encoding))
    except (OSError, ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def is_ascii(path: Path) -> bool:
    """True for a file that can't be read too. Checked before the system's encoding is used: looking up a codec can
    import a module, and OrcaSlicer asks the user whether the plugin may do that."""
    try:
        return path.read_bytes().isascii()
    except OSError:
        return True


def read_own_json(path: Path) -> dict | None:
    """A file only the plugin writes: its settings, state or ledger. write_json writes ASCII, so other
    characters come from 0.2.1. Its encoding goes first: such bytes can be valid UTF-8 for other text."""
    data = None if is_ascii(path) else read_json(path, legacy_encoding())
    return read_json(path) if data is None else data


def write_json(path: Path, data: Any) -> None:
    """Everything beyond ASCII is escaped: read_own_json relies on it, and 0.2.1 reads the file too when
    a user goes back to it."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=4) + "\n", encoding="utf-8")
    tmp.replace(path)
