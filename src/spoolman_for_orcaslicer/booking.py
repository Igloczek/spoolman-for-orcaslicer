"""The booking step of an export."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .gcode import (
    FILAMENT_COLOURS,
    FILAMENT_IDS,
    BookedInPartError,
    add_active_spool_to_file,
    book_estimate,
    clean_macro,
    option_in_gcode,
    read_gcode,
)
from .log import log
from .spoolman import Spoolman, SpoolmanError


@dataclass
class BookingResult:
    done: bool  # False: nothing was booked, and `text` says why
    text: str
    notice: str = ""  # worth a notification


def book_print(settings: dict, path: Path, ids: list[str], colours: list[str], ledger: Path) -> BookingResult:
    """Book an exported print as the settings say. Never raises: OrcaSlicer fails the export on any
    exception, and a print that can't be booked must still print."""
    estimate = settings["booking"] == "estimate"
    try:
        spoolman = Spoolman(settings["spoolman_url"], timeout=5)
        if estimate:
            return estimate_booked(spoolman, path, ids, colours, ledger)
        return active_spool_set(spoolman, path, ids, colours, clean_macro(settings["active_spool_macro"]))
    except BookedInPartError as exc:
        text = f"filament use not booked in full: {exc}"
        log(text)
        return BookingResult(False, text, f"Spoolman: {text}")
    except (SpoolmanError, OSError) as exc:
        reason = str(exc)
    except Exception as exc:
        reason = f"unexpected {type(exc).__name__}"
    text = f"{'filament use not booked' if estimate else 'active spool not set'}: {reason}"
    log(text)
    return BookingResult(False, text)


def active_spool_set(spoolman: Spoolman, path: Path, ids: list[str], colours: list[str], macro: str) -> BookingResult:
    added = add_active_spool_to_file(path, spoolman, macro, ids, colours)
    if not added:
        return BookingResult(False, "no Spoolman preset with an active spool in this print")
    summary = ", ".join(f"T{tool}: spool {spool}" for tool, spool in added)
    log(f"active spool set in {path.name}: {summary}")
    return BookingResult(True, f"Active spool set ({summary})")


def estimate_booked(spoolman: Spoolman, path: Path, ids: list[str], colours: list[str], ledger: Path) -> BookingResult:
    lines = read_gcode(path)
    ids = ids or option_in_gcode(lines, FILAMENT_IDS)
    colours = colours or option_in_gcode(lines, FILAMENT_COLOURS)
    booked = book_estimate(lines, spoolman, ids, colours, ledger)
    if not booked:
        return BookingResult(False, "nothing to book (no Spoolman spool, or booked already)")
    summary = ", ".join(f"{grams:.1f} g to spool {spool}" for _, spool, grams in booked)
    log(f"booked {path.name}: {summary}")
    return BookingResult(True, f"Booked {summary}", f"Spoolman: booked {summary}")
