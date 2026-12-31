"""JSON files."""

from __future__ import annotations

import json
import locale
import os
from pathlib import Path
from typing import Any

from .log import log


def legacy_encoding() -> str:
    """The system's encoding, which the plugin wrote its files in up to 0.2.1 (cp1252 on most Windows)."""
    # getencoding (Python 3.11) tells the system's encoding in UTF-8 mode too.
    encoding = getattr(locale, "getencoding", lambda: locale.getpreferredencoding(False))()
    # In the C locale, which the Linux AppImage sets, Python reads and writes UTF-8 instead.
    return "utf-8" if encoding in ("ANSI_X3.4-1968", "US-ASCII") else encoding


def read_file(path: Path) -> bytes | None:
    """None for a missing file. One that can't be read now (another program locks it) raises OSError:
    taken for missing, it would be replaced and what it holds lost."""
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def json_object(raw: bytes, encoding: str = "utf-8") -> dict | None:
    try:
        data = json.loads(raw.decode(encoding))
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def read_json(path: Path) -> dict | None:
    """The JSON object in a file; None when there is none."""
    raw = read_file(path)
    return None if raw is None else json_object(raw)


def read_own_json(path: Path) -> dict | None:
    """A file only the plugin writes: its settings, state or ledger. write_json writes ASCII, so other
    characters come from 0.2.1. Its encoding goes first: such bytes can be valid UTF-8 for other text."""
    raw = read_file(path)
    if raw is None:
        return None
    # Only then: looking up a codec can import a module, and OrcaSlicer asks the user whether it may.
    data = None if raw.isascii() else json_object(raw, legacy_encoding())
    return json_object(raw) if data is None else data


def readable_json(path: Path) -> dict:
    """read_own_json for the settings: the plugin loads without them too."""
    try:
        return read_own_json(path) or {}
    except OSError as exc:
        log(f"can't read {path.name}: {exc}")
        return {}


def is_blank(path: Path) -> bool:
    """Whether a file holds nothing anyone could have written: empty, or the NUL bytes a power loss leaves."""
    raw = read_file(path)
    return raw is not None and not raw.strip(b"\0 \t\r\n")


def put_in_place(tmp: Path, path: Path) -> None:
    """Replace a file with the new one written next to it. That one goes to the disk first: after a power
    loss the replaced file could be empty otherwise."""
    with tmp.open("rb+") as file:
        os.fsync(file.fileno())
    tmp.replace(path)


def write_json(path: Path, data: Any) -> None:
    """Everything beyond ASCII is escaped: read_own_json relies on it, and 0.2.1 reads the file too when
    a user goes back to it."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=4) + "\n", encoding="utf-8")
    put_in_place(tmp, path)
