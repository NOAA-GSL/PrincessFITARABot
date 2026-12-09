"""Sign-in awareness for a shared deployment. With IDENTITY_HEADER unset nothing here restricts anything."""
import json
import re
from pathlib import Path

from fastapi import Depends, HTTPException, Request

from app.config import Settings, get_settings

NOT_FOUND = "Not found"


def current_user(request: Request, settings: Settings = Depends(get_settings)) -> str | None:
    """The signed-in email, or None when identity is off."""
    if not settings.IDENTITY_HEADER:
        return None
    email = (request.headers.get(settings.IDENTITY_HEADER) or "").strip().lower()
    if not email:
        raise HTTPException(status_code=401, detail="Not signed in")
    return email


def is_admin(user: str | None, settings: Settings) -> bool:
    return user is not None and user in {a.strip().lower() for a in settings.ADMIN_EMAILS}


def can_access(record: dict | None, user: str | None, settings: Settings) -> bool:
    """Identity off: everyone. Otherwise the owner and admins; a record with no owner is admins-only."""
    if user is None or is_admin(user, settings):
        return True
    return bool(record) and record.get("owner_email") == user


# Quote ids are made here (a short piece of a UUID); nothing else is one.
_QUOTE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def plain_name(value: object) -> bool:
    """Whether an id can safely become one file or directory name.

    Ids arrive in URLs, request bodies and stored records. One that is empty,
    is ``.`` or ``..``, or holds a path separator or a NUL would name something
    other than the record it claims to be. Requisition numbers are free text
    and become intake and package ids, so anything else is allowed.
    """
    return (isinstance(value, str) and value not in ("", ".", "..")
            and not any(c in value for c in "/\\\x00"))


def quote_id_ok(value: object) -> bool:
    return isinstance(value, str) and _QUOTE_ID.fullmatch(value) is not None


def _read(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def intake_record(intake_id: str, settings: Settings) -> dict | None:
    if not plain_name(intake_id):
        return None
    return _read(Path(settings.OUTPUT_DIR) / "sessions" / f"intake-{intake_id}.json")


def package_record(package_id: str, settings: Settings) -> dict | None:
    if not plain_name(package_id):
        return None
    return _read(Path(settings.OUTPUT_DIR) / "packages" / package_id / "package.json")


def quote_record(quote_id: str, settings: Settings) -> dict | None:
    if not quote_id_ok(quote_id):
        return None
    return _read(Path(settings.OUTPUT_DIR) / "quote-analysis" / f"{quote_id}.json")


def guard_intake(intake_id: str, user: str | None = Depends(current_user),
                 settings: Settings = Depends(get_settings)) -> None:
    """404 when the intake exists and is not this person's. A missing intake is left to the route."""
    if user is None:
        return
    record = intake_record(intake_id, settings)
    if record is not None and not can_access(record, user, settings):
        raise HTTPException(status_code=404, detail=NOT_FOUND)


def package_allowed(package_id: str, user: str | None, settings: Settings) -> bool:
    if not plain_name(package_id):
        return False
    if user is None or is_admin(user, settings):
        return True
    pkg = package_record(package_id, settings)
    if pkg is None:
        return True                                   # the route reports its own 404
    return can_access(intake_record(str(pkg.get("intake_id") or ""), settings), user, settings)


def guard_package(package_id: str, user: str | None = Depends(current_user),
                  settings: Settings = Depends(get_settings)) -> None:
    if not package_allowed(package_id, user, settings):
        raise HTTPException(status_code=404, detail=NOT_FOUND)


def guard_quote(quote_id: str, user: str | None = Depends(current_user),
                settings: Settings = Depends(get_settings)) -> None:
    if user is None:
        return
    record = quote_record(quote_id, settings)
    if record is not None and not can_access(record, user, settings):
        raise HTTPException(status_code=404, detail=NOT_FOUND)


def require_admin(user: str | None = Depends(current_user), settings: Settings = Depends(get_settings)) -> None:
    if user is not None and not is_admin(user, settings):
        raise HTTPException(status_code=403, detail="Only an administrator can change this")
