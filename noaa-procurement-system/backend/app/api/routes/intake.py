"""Intake wizard API endpoints."""
import json
import logging
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ValidationError
from pydantic_core import PydanticSerializationError

from app import defaults, identity, json_file, package_rules
from app.classification import suggest_requirement_kind
from app.config import Settings, get_settings
from app.estimates import basis
from app.estimates import store as estimate_store
from app.estimates.quote_data import load_quote_extracted
from app.intake_migration import migrate_intake
from app.models import (
    ChecklistPreviewResponse,
    ChecklistProvidedRequest,
    IntakeCreate,
    IntakeData,
    IntakeListResponse,
    IntakeResponse,
    IntakeUpdate,
    SuccessResponse,
)
from app.models.intake import CLEARABLE_FIELDS
from app.preparation import store as preparation_store
from app.research import mode
from app.sourcing import service as sourcing_service
from app.sourcing import store as sourcing_store

router = APIRouter()
logger = logging.getLogger(__name__)

NUMBER_IN_USE = "That requisition number is already in use."


def get_sessions_dir(settings: Settings = Depends(get_settings)) -> Path:
    """Get sessions directory path."""
    sessions_dir = Path(settings.OUTPUT_DIR) / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    return sessions_dir


def load_intake(intake_id: str, sessions_dir: Path) -> dict:
    """Load intake data from file, migrating legacy records in place.

    "Not found" (404) only when the filesystem says that there is no such
    file. One that cannot be looked at or read just now raises
    ``identity.CannotReadError`` (503): the intake is not said to be
    missing, on any version of Python, and nothing has been written.
    """
    intake_file = sessions_dir / f"intake-{intake_id}.json"
    not_found = HTTPException(status_code=404, detail=f"Intake session not found: {intake_id}")
    if not identity.is_there(intake_file):
        raise not_found
    try:
        with open(intake_file, "r") as f:
            data = json.load(f)
    except (*identity.NOT_THERE, IsADirectoryError):    # gone since it was looked at; a folder is no intake
        raise not_found from None
    except OSError as e:
        raise identity.cannot_read(e) from None
    if migrate_intake(data):
        try:
            save_intake(intake_id, data, sessions_dir)
        except OSError as exc:
            logger.warning("could not persist migration of intake %s (%s)", intake_id, type(exc).__name__)
    return data


def _guard(intake_id: str, user: str | None, settings: Settings) -> None:
    """Someone else's intake answers exactly as one that is not there (see identity.guard_intake)."""
    identity.guard_intake(intake_id, user, settings, f"Intake session not found: {intake_id}")


def save_intake(intake_id: str, data: dict, sessions_dir: Path) -> None:
    """Save intake data to file, whole or not at all."""
    json_file.write_atomic(sessions_dir / f"intake-{intake_id}.json", data)


def _intake_response(data: dict, output_dir: Path) -> IntakeResponse:
    """Build the API response for a stored intake record.

    ``estimated_value`` follows what the package is priced from: the quote
    total while the intake is opted out of the independent estimate, otherwise
    the estimate when there is one. The stored value is then ignored.
    """
    fields = {k: v for k, v in data.items() if k not in ("id", "status", "created_at", "updated_at", sourcing_service.SUGGESTION_PENDING_FIELD)}
    if basis.effective_price_basis(data) == basis.VENDOR_QUOTE:
        total = basis.quote_total(load_quote_extracted(output_dir, data.get("quote_id")))
        fields["estimated_value"] = f"{total:.2f}" if total is not None else None
    else:
        has_estimate, value = estimate_store.derived_estimated_value(output_dir, data["id"])
        if has_estimate:
            fields["estimated_value"] = value
    return IntakeResponse(
        id=data["id"],
        requisition_number=data["requisition_number"],
        procurement_name=data["procurement_name"],
        status=data.get("status", "draft"),
        data=IntakeData(**fields),
        created_at=data["created_at"],
        updated_at=data["updated_at"],
    )


def _require_opt_out_allowed(data: dict, output_dir: Path) -> None:
    """Opting out of the independent estimate is a 409 unless it can be honoured.

    ``data`` is the intake as it will be saved, so a quote linked in the same
    update counts.
    """
    if mode.effective_research_mode() != "manual":
        raise HTTPException(
            status_code=409,
            detail="Prices are researched automatically here, so the independent "
                   "estimate cannot be skipped.",
        )
    if not basis.quote_has_prices(load_quote_extracted(output_dir, data.get("quote_id"))):
        raise HTTPException(
            status_code=409,
            detail="The independent estimate can only be skipped when the procurement "
                   "has an analysed vendor quote with prices.",
        )


@router.get("/intake", response_model=IntakeListResponse)
async def list_intakes(
    page: int = 1,
    per_page: int = 20,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings),
) -> IntakeListResponse:
    """List all intake sessions, newest first."""
    sessions_dir = Path(settings.OUTPUT_DIR) / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)

    records: list[IntakeResponse] = []
    for intake_file in sessions_dir.glob("intake-*.json"):
        try:
            with intake_file.open("r") as f:
                data = json.load(f)
            migrate_intake(data)
            if not identity.can_access(data, user, settings):
                continue
            record = _intake_response(data, Path(settings.OUTPUT_DIR))
            # One record that cannot be sent (text that is not valid Unicode,
            # stored before bodies were checked for it) must not fail the list.
            record.model_dump_json().encode()
            records.append(record)
        except (json.JSONDecodeError, KeyError, TypeError, ValidationError,
                UnicodeEncodeError, PydanticSerializationError) as e:
            # Type only: a validation error's text repeats what the intake holds.
            # The file's name is the intake's id; nothing else of it is logged.
            logger.warning("Skipping unreadable intake %s (%s)", intake_file.name, type(e).__name__)
            continue

    records.sort(key=lambda r: r.updated_at, reverse=True)
    start = (page - 1) * per_page
    end = start + per_page
    return IntakeListResponse(
        intakes=records[start:end],
        total=len(records),
        page=page,
        per_page=per_page,
    )


@router.post("/intake", response_model=IntakeResponse)
def create_intake(
    request: IntakeCreate,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings)
) -> IntakeResponse:
    """Create a new intake session.

    A plain function, run off the event loop: starting an intake over waits
    for the locks of its preparation, its estimate and its sourcing checks.
    """
    sessions_dir = Path(settings.OUTPUT_DIR) / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)

    # Use requisition number as ID (sanitized)
    intake_id = request.requisition_number.replace("/", "-").replace(" ", "-")
    # The id names the intake's file and its package's directory. An empty one
    # would also make its owner the owner of every package that names no intake.
    # An intake that is already stored under the id may be started over whatever
    # its number holds; a new one is held to more (identity.new_intake_id_ok).
    # Whether the name is taken is asked of the filesystem (identity.is_taken):
    # one that cannot be looked at just now ends the request, with nothing written.
    is_new = identity.plain_name(intake_id) and not identity.is_taken(sessions_dir / f"intake-{intake_id}.json")
    if not identity.plain_name(intake_id) or (is_new and not identity.new_intake_id_ok(intake_id)):
        raise HTTPException(status_code=422, detail="That requisition number cannot be used.")
    existing = identity.intake_record(intake_id, settings)
    # The workflow app's numbers are its own to start. One it has started is
    # there already and is worked on here as any other intake is, by whoever
    # may see it. Anyone else gets the same answer as for a number nobody has
    # yet: "in use" here would tell which of the workflow app's requests exist.
    if identity.reserved_for_service(intake_id, settings):
        not_theirs = (
            not identity.can_access(existing, user, settings) if existing is not None
            else user is not None and not identity.is_admin(user, settings)     # a file nobody can read
        )
        if is_new or not_theirs:
            raise HTTPException(status_code=422, detail=identity.RESERVED)
    # The one place that tells a person a number is someone else's: an accepted
    # exception to "not yours answers as not there". Without it they could not
    # be told why their own number cannot be used.
    if existing is not None and not identity.can_access(existing, user, settings):
        raise HTTPException(status_code=409, detail=NUMBER_IN_USE)
    # A file that is there but cannot be read has an owner nobody can name: it
    # is not free for the taking. An administrator may start it over.
    if (
        existing is None and user is not None and not identity.is_admin(user, settings)
        and identity.is_taken(sessions_dir / f"intake-{intake_id}.json")
    ):
        raise HTTPException(status_code=409, detail=NUMBER_IN_USE)
    # A number whose intake was deleted may still have a package and quotes
    # under it. They are not handed to the next person who asks for the number.
    if (
        existing is None and user is not None and not identity.is_admin(user, settings)
        and identity.left_behind_by_another(intake_id, user, settings)
    ):
        raise HTTPException(status_code=409, detail=NUMBER_IN_USE)
    now = datetime.now(UTC).isoformat()

    # Initialize intake data with per-team defaults from defaults.json
    tm = defaults.contacts()["task_manager"]
    off = defaults.office()
    # A kind the client sends is the person's choice. Otherwise suggest one from
    # the title and keep the reason so the forms can show it.
    if request.requirement_kind is not None:
        kind, reason = request.requirement_kind, None
    else:
        kind, reason = suggest_requirement_kind(request.procurement_name)
    intake_data = IntakeData(
        requisition_number=request.requisition_number,
        procurement_name=request.procurement_name,
        contract_type=request.contract_type,
        requirement_kind=kind,
        requirement_kind_reason=reason,
        contact_name=tm["name"],
        contact_phone=tm["phone"],
        contact_email=tm["email"],
        office=off["name"],
        fisma_id=off["fisma_id"],
    )

    # Create session record
    session_data = {
        "id": intake_id,
        "status": "draft",
        "created_at": now,
        "updated_at": now,
        **intake_data.model_dump(),
    }
    # Starting over keeps the intake with its owner: an administrator who
    # re-creates someone's intake does not take it from them.
    owner = identity.owner_of(existing) or user
    if owner:
        session_data["owner_email"] = owner
    # Starting over also leaves an intake the workflow app made with the workflow
    # app. What only the server sets is carried over from the stored record and
    # never taken from the request, so a browser can neither set nor clear it.
    carried = (
        {key: existing.get(key) for key in ("source", "purchase_path", "return_url")}
        if identity.made_by_service(existing) else {}
    )
    session_data.update(carried)

    # The ID is the requisition number, so this may replace an earlier intake.
    # What was prepared or worked out for the earlier one goes before the new
    # one is written: stopped between the two, a new intake never sits beside
    # an old preparation, nor is it priced from the old one's estimate.
    preparation_store.delete(Path(settings.OUTPUT_DIR), intake_id)
    estimate_store.delete(Path(settings.OUTPUT_DIR), intake_id)
    sourcing_store.delete(Path(settings.OUTPUT_DIR), intake_id)
    save_intake(intake_id, session_data, sessions_dir)

    return IntakeResponse(
        id=intake_id,
        requisition_number=request.requisition_number,
        procurement_name=request.procurement_name,
        status="draft",
        data=intake_data.model_copy(update={"owner_email": owner, **carried}),
        created_at=now,
        updated_at=now,
    )


@router.get("/intake/{intake_id}", response_model=IntakeResponse)
async def get_intake(
    intake_id: str,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings)
) -> IntakeResponse:
    """Get intake session data."""
    _guard(intake_id, user, settings)
    sessions_dir = Path(settings.OUTPUT_DIR) / "sessions"
    data = load_intake(intake_id, sessions_dir)

    return _intake_response(data, Path(settings.OUTPUT_DIR))


@router.put("/intake/{intake_id}", response_model=IntakeResponse)
async def update_intake(
    intake_id: str,
    request: IntakeUpdate,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings)
) -> IntakeResponse:
    """Update intake session data."""
    _guard(intake_id, user, settings)
    output_dir = Path(settings.OUTPUT_DIR)
    sessions_dir = output_dir / "sessions"
    data = load_intake(intake_id, sessions_dir)
    previous_quote_id = data.get("quote_id")

    # Update with provided fields
    update_data = request.model_dump(exclude_unset=True)
    # Linking a quote shows its vendor and prices on this intake, so it must be
    # one this person may see. The link already stored is not asked about again.
    new_quote_id = update_data.get("quote_id")
    if new_quote_id and new_quote_id != previous_quote_id:
        identity.guard_quote(new_quote_id, user, settings, f"Quote not found: {new_quote_id}")
    # Ticks are managed only by PATCH /intake/{id}/checklist/{key}.
    update_data.pop("checklist_provided", None)
    code_reasons = {f"{field}_reason" for field in CLEARABLE_FIELDS}
    for key, value in update_data.items():
        if key in code_reasons:
            continue  # set below, only alongside its code
        if value is not None or key in CLEARABLE_FIELDS:
            data[key] = value

    # The reason belongs to the kind: an update that sets the kind also sets the
    # reason to what it carries, and None (or absent) means the person chose.
    if update_data.get("requirement_kind") is not None:
        data["requirement_kind_reason"] = update_data.get("requirement_kind_reason")

    # Same rule for the sourcing codes: an update that carries a code carries
    # its reason too, and none means the person set it. A reason without its
    # code is ignored, and a cleared code has no reason.
    for field in CLEARABLE_FIELDS:
        if field in update_data:
            data[f"{field}_reason"] = (
                update_data.get(f"{field}_reason") if data.get(field) else None
            )

    # The opt-out is a decision about one quote. Choosing another one ends it
    # unless the same update opts out again.
    quote_changed = data.get("quote_id") != previous_quote_id
    if quote_changed and request.price_basis is None:
        data["price_basis"] = basis.INDEPENDENT_ESTIMATE

    if request.price_basis == basis.VENDOR_QUOTE:
        _require_opt_out_allowed(data, output_dir)

    data["updated_at"] = datetime.now(UTC).isoformat()

    save_intake(intake_id, data, sessions_dir)

    return _intake_response(data, output_dir)


@router.get(
    "/intake/{intake_id}/checklist", response_model=ChecklistPreviewResponse,
)
async def get_intake_checklist(
    intake_id: str,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings)
) -> ChecklistPreviewResponse:
    """Which Requirements Package Checklist items apply right now, before generating."""
    _guard(intake_id, user, settings)
    sessions_dir = Path(settings.OUTPUT_DIR) / "sessions"
    data = load_intake(intake_id, sessions_dir)

    return ChecklistPreviewResponse(entries=package_rules.build_checklist(data))


@router.patch(
    "/intake/{intake_id}/checklist/{key}", response_model=IntakeResponse,
)
async def set_checklist_provided(
    intake_id: str,
    key: str,
    request: ChecklistProvidedRequest,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings)
) -> IntakeResponse:
    """Mark an outside checklist item provided (or not). Ticking a generated item is refused."""
    _guard(intake_id, user, settings)
    output_dir = Path(settings.OUTPUT_DIR)
    sessions_dir = output_dir / "sessions"
    data = load_intake(intake_id, sessions_dir)

    if key not in package_rules.KEYS:
        raise HTTPException(status_code=422, detail=f"Unknown checklist item: {key}")
    # Clearing is always allowed: a tick goes stale when the kind or the
    # purchase path changes and its item becomes generated or is dropped.
    refusal = package_rules.tick_refusal(data, key) if request.provided else None
    if refusal:
        raise HTTPException(status_code=422, detail=refusal)

    marks = data.setdefault("checklist_provided", {})
    now = datetime.now(UTC).isoformat()
    if request.provided:
        marks[key] = {"note": request.note, "provided_at": now}
    elif key in marks:
        del marks[key]
    else:
        # Nothing to clear: leave the file and its updated_at alone.
        return _intake_response(data, output_dir)
    data["updated_at"] = now

    save_intake(intake_id, data, sessions_dir)

    return _intake_response(data, output_dir)


@router.delete("/intake/{intake_id}", response_model=SuccessResponse)
def delete_intake(
    intake_id: str,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings)
) -> SuccessResponse:
    """Delete an intake session.

    A plain function: it waits for the preparation's lock, which must not be
    done on the event loop.
    """
    _guard(intake_id, user, settings)
    sessions_dir = Path(settings.OUTPUT_DIR) / "sessions"
    intake_file = sessions_dir / f"intake-{intake_id}.json"

    # Asked before anything is removed. A file that cannot be looked at just
    # now is not one that is gone: the request ends (503) with everything in place.
    if not identity.is_there(intake_file):
        raise HTTPException(status_code=404, detail=f"Intake session not found: {intake_id}")

    # The preparation goes first: a run of it that is still current writes the
    # intake and the estimate only while it holds the preparation's lock and
    # finds itself current, so once the preparation has gone it can put no
    # estimate back for an intake that has been removed.
    preparation_store.delete(Path(settings.OUTPUT_DIR), intake_id)
    intake_file.unlink()
    estimate_store.delete(Path(settings.OUTPUT_DIR), intake_id)
    sourcing_store.delete(Path(settings.OUTPUT_DIR), intake_id)

    return SuccessResponse(message=f"Intake session {intake_id} deleted")
