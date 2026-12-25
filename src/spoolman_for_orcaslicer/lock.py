"""One OrcaSlicer window at a time: each runs its own copy of the plugin, and they share the sync state."""

from __future__ import annotations

import errno
import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

from .log import log

if os.name == "nt":
    import msvcrt
else:
    import fcntl

LOCK_POLL_SECONDS = 0.1
LONG_WAIT_SECONDS = 10


def try_lock(file: BinaryIO) -> bool:
    """The system frees the lock when the file is closed, also when OrcaSlicer crashes."""
    try:
        if os.name == "nt":
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        if exc.errno in (errno.EAGAIN, errno.EACCES):  # another window has it
            return False
        raise
    return True


@contextmanager
def one_window(path: Path, long_wait: Callable[[], None]) -> Iterator[None]:
    """Wait until no other window has this lock, and hold it. Where files can't be locked (some network
    drives), go on without: the plugin works, only two windows at the same moment aren't kept apart.
    `long_wait` is called once when the other window takes long: it may hang."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab") as file:
        tell_at: float | None = time.monotonic() + LONG_WAIT_SECONDS
        try:
            while not try_lock(file):
                if tell_at and time.monotonic() > tell_at:
                    tell_at = None
                    long_wait()
                time.sleep(LOCK_POLL_SECONDS)
        except OSError as exc:
            log(f"can't lock {path.name}, so two OrcaSlicer windows at once aren't kept apart: {exc}")
        yield
