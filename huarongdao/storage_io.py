"""Small, cross-platform guard for reading regular storage files."""
from contextlib import contextmanager
import os
from pathlib import Path
import stat
from typing import BinaryIO, Iterator


@contextmanager
def open_regular_file(path: Path, *, follow_symlinks: bool = False) -> Iterator[BinaryIO]:
    """Reject special files before opening and verify the actual opened file.

    A user-selected portable backup may be a link to a regular file. Internal
    save paths must not follow a link. Nonblocking open on POSIX additionally
    avoids waiting on a pipe substituted between the path check and open.
    """
    before = path.stat() if follow_symlinks else path.lstat()
    if not stat.S_ISREG(before.st_mode):
        raise OSError('Expected a regular storage file')
    flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NONBLOCK', 0)
    if not follow_symlinks:
        flags |= getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, 'rb') as stream:
        actual = os.fstat(stream.fileno())
        after = path.stat() if follow_symlinks else path.lstat()
        # Windows descriptor and path stat implementations can report different
        # file identities. Compare the two path stats there, plus the actual type.
        identity = (before.st_dev, before.st_ino)
        if (not stat.S_ISREG(actual.st_mode) or not stat.S_ISREG(after.st_mode)
                or identity != (after.st_dev, after.st_ino)
                or (os.name != 'nt' and identity != (actual.st_dev, actual.st_ino))):
            raise OSError('Storage file changed while opening')
        yield stream


def regular_or_missing(path: Path) -> None:
    """Never replace a directory, link, pipe or device as a storage file."""
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return
    if not stat.S_ISREG(mode):
        raise OSError('Storage destination is not a regular file')
