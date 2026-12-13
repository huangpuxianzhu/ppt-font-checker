"""Cross-platform, blocking exclusive locks for persistent task lock files."""
from __future__ import annotations

import errno
import os
import time
from contextlib import contextmanager
from pathlib import Path

if os.name == "nt":
    import msvcrt
else:
    import fcntl


def _lock_windows(stream):
    # Always lock byte zero, including in existing empty lock files.
    # msvcrt permits locking beyond EOF, so no initialization write is needed.
    stream.seek(0)
    while True:
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            return
        except OSError as error:
            if error.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise
            time.sleep(0.1)


@contextmanager
def exclusive_file_lock(path: Path):
    # Keep the same file in place so waiting processes share the same lock.
    with path.open("a+b") as stream:
        if os.name == "nt":
            _lock_windows(stream)
        else:
            fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)
