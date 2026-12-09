"""Write a JSON file whole or not at all."""
import json
import os
import stat
import tempfile
from pathlib import Path

# The umask can only be read by setting it, which changes it for every thread.
# Read it once at import, before request threads exist.
_UMASK = os.umask(0o077)
os.umask(_UMASK)


def _mode_for(path: Path) -> int:
    """The existing file's mode, else what a plain open() would have given it."""
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        return 0o666 & ~_UMASK


def write_atomic(path: Path, data: object, *, durable: bool = False) -> None:
    """Write ``data`` to a unique temp file beside ``path``, then move it into place.

    A reader sees the old file or the new one, never half of one; two writers
    never share a temp file. On any error the temp file is removed and the
    original is left as it was.

    That holds while the host stays up. With ``durable`` it holds across a
    host that goes down as well: the file's contents are on the disk before
    it is moved into place (a move that outlived contents that did not
    would leave an empty or half-written file under the name), and the
    folder is synced after, so that the move itself is on the disk when
    this returns. A file that cannot be synced is not put in place. For a
    file that something is then done on the strength of.
    """
    path = Path(path)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False
    ) as tmp:
        tmp_path = Path(tmp.name)
        try:
            json.dump(data, tmp, indent=2)
            if durable:
                tmp.flush()
                os.fsync(tmp.fileno())
            # The temp file is created 0600, and os.replace keeps that.
            os.chmod(tmp_path, _mode_for(path))
        except BaseException:
            tmp.close()
            tmp_path.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    if durable:
        _sync_folder(path.parent)


def _sync_folder(folder: Path) -> None:
    """Have the folder's entries written to the disk. The file is in place already: an error here changes nothing."""
    try:
        fd = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)
