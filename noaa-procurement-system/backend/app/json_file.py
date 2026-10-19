"""Write a JSON file whole or not at all."""
import json
import os
import stat
import tempfile
import threading
from pathlib import Path

_umask_lock = threading.Lock()


def _umask() -> int:
    """The process umask. It can only be read by setting it, so for that
    instant it is set to the strictest value, never a looser one."""
    with _umask_lock:
        mask = os.umask(0o077)
        os.umask(mask)
    return mask


def _mode_for(path: Path) -> int:
    """The existing file's mode, else what a plain open() would have given it."""
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        return 0o666 & ~_umask()


def write_atomic(path: Path, data: object) -> None:
    """Write ``data`` to a unique temp file beside ``path``, then move it into place.

    A reader sees the old file or the new one, never half of one; two writers
    never share a temp file. On any error the temp file is removed and the
    original is left as it was.
    """
    path = Path(path)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False
    ) as tmp:
        tmp_path = Path(tmp.name)
        try:
            json.dump(data, tmp, indent=2)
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
