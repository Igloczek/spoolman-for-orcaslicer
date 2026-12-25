"""One OrcaSlicer window at a time: each runs its own copy of the plugin, and they share the sync state."""

from __future__ import annotations

import errno
import math
import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import BinaryIO

from .log import log

if os.name == "nt":
    import msvcrt
else:
    import fcntl

LOCK_POLL_SECONDS = 0.1
LONG_WAIT_SECONDS = 10
UNLOCKED = "can't lock the sync state, so two OrcaSlicer windows at once aren't kept apart"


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


def open_lock(path: Path) -> BinaryIO | None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        return path.open("ab")
    except OSError as exc:
        log(f"{UNLOCKED}: {exc}")
        return None


@contextmanager
def one_window(path: Path, long_wait: Callable[[], None], wait: float = math.inf) -> Iterator[None]:
    """Wait until no other window has this lock, and hold it. Where that can't be done (some network drives,
    a lock file of another account), go on without: the plugin works, only two windows at the same moment
    aren't kept apart. `long_wait` is called once when the other window takes long: it may hang. After
    `wait` seconds go on without the lock too."""
    file = open_lock(path)
    with file or nullcontext():
        started, told = time.monotonic(), False
        try:
            while file and not try_lock(file) and time.monotonic() - started < wait:
                if not told and time.monotonic() - started > LONG_WAIT_SECONDS:
                    told = True
                    long_wait()
                time.sleep(LOCK_POLL_SECONDS)
        except OSError as exc:
            log(f"{UNLOCKED}: {exc}")
        yield
