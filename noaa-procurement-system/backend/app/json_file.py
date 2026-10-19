"""Write a JSON file whole or not at all."""
import json
import os
import tempfile
from pathlib import Path


def write_atomic(path: Path, data: object) -> None:
    """Write ``data`` to a unique temp file beside ``path``, then move it into place.

    A reader sees the old file or the new one, never half of one; two writers
    never share a temp file. On any error the temp file is removed and the
    original is left as it was.
    """
    path = Path(path)
    with tempfile.NamedTemporaryFile(
        mode="w", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False
    ) as tmp:
        tmp_path = Path(tmp.name)
        try:
            json.dump(data, tmp, indent=2)
        except BaseException:
            tmp.close()
            tmp_path.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
