"""Private API for the workflow app. Exists only when SERVICE_API_TOKEN is set (to 32 characters or more).

The workflow app owns the purchase request; this app owns the package. The
workflow app creates one intake per request, sends the requestor to the wizard,
and later reads the package and copies its documents.

Nothing here logs the token, a request body or an owner's address.
"""
import errno
import hashlib
import hmac
import json
import logging
import math
import os
import re
import shutil
import stat
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, TypeVar

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, ValidationError, field_validator
from starlette.types import ASGIApp, Receive, Scope, Send

from app import defaults, identity
from app.api.routes.intake import load_intake, save_intake
from app.api.routes.packages import (
    NOT_THERE,
    _is_package_dir,
    current_record,
    documents_for_zip,
    package_lock,
    real_path,
)
from app.classification import suggest_requirement_kind
from app.config import Settings, get_settings
from app.estimates import store as estimate_store
from app.models import IntakeData
from app.models.package import PackageStatus
from app.models.text import TextBody, pasted
from app.preparation import store as preparation_store
from app.sourcing import store as sourcing_store

logger = logging.getLogger(__name__)
Body = TypeVar("Body", bound=BaseModel)

# The reference becomes a file name (intake-{ref}.json, pkg-{ref}/), so it is held
# to one plain path segment. Matched whole: "$" alone would let a trailing newline by.
REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
EMAIL = re.compile(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+")
# An owner's address is compared with what the sign-in proxy sends and is shown on
# pages: visible ASCII only (no look-alike letters, no invisible characters), no quote.
EMAIL_TEXT = re.compile(r"[!#-~]+")
# What a name may not hold once it has been cleaned (``pasted``): of these, only a carriage return is left by then.
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
MAX_BODY = 64 * 1024
MAX_PR_NUMBER = 100
# Where the intake keeps the requestor's PR number (not a field of the wizard: see put_intake).
PR_NUMBER = "pr_number"
# Visible ASCII without the backslash: no spaces, line breaks or other control characters.
URL_TEXT = re.compile(r"[\x21-\x5b\x5d-\x7e]{1,2000}")
# A prefix pins the site only when it names scheme and host and ends the host with "/".
URL_PREFIX = re.compile(r"https?://[^/\s\\@?#]+/[\x21-\x5b\x5d-\x7e]*")
READY = (PackageStatus.COMPLETED.value, PackageStatus.VALIDATED.value)
NOT_FOUND = "Not Found"
# How often a read takes the package again when it changed under it, before it says that nothing is ready.
READINGS = 3
# How long a read waits before it takes again a reading that met an error of the disk or the network share.
PAUSE_SECONDS = 0.05
# Added to what a generation found, when a ready package is reported as failed for want of a document it lists.
NOT_READ = "A document of this package could not be read on the server; generate the package again if this persists."
CANNOT_READ = "A document of this package could not be read just now. Ask again shortly."
CANNOT_LOOK = "What is stored under that reference could not be read just now. Ask again shortly."


# A shared secret shorter than this can be guessed; it is treated as not set at all.
MIN_TOKEN_LENGTH = 32


def _setting(settings: Settings) -> str:
    """The token setting without the space around it (a secret read from a file ends with a line break)."""
    return (settings.SERVICE_API_TOKEN or "").strip()


def configured_token(settings: Settings) -> str | None:
    """The token this API answers to, or None when it is switched off: unset, blank or too short."""
    token = _setting(settings)
    return token if len(token) >= MIN_TOKEN_LENGTH else None


def token_is_too_short(settings: Settings) -> bool:
    """Whether a token is set but is too short to be used. For the warning at startup."""
    return 0 < len(_setting(settings)) < MIN_TOKEN_LENGTH


def refusal(settings: Settings, sent: bytes | None) -> tuple[int, str] | None:
    """Why a request to this API is turned away, or None when it carries the right token.

    The one decision, used by the gate in front of the whole prefix and by the
    routes' own dependency: 404 when the API is switched off, 401 without the token.
    """
    expected = configured_token(settings)
    if expected is None:
        return 404, NOT_FOUND
    # Bytes, so any header text can be compared; compare_digest takes the same time wherever they differ.
    if not sent or not hmac.compare_digest(sent, expected.encode()):
        return 401, "Bad service token"
    return None


def require_service(x_service_token: str | None = Header(default=None),
                    settings: Settings = Depends(get_settings)) -> None:
    """404 when the service API is switched off; 401 without the right token."""
    refused = refusal(settings, x_service_token.encode() if x_service_token is not None else None)
    if refused:
        raise HTTPException(status_code=refused[0], detail=refused[1])


class ServiceGate:
    """Stands in front of everything under the service prefix, before the router is asked anything.

    The routes' own dependency runs only when a route matches, so a wrong
    method (405), a trailing slash (307), an address with nothing at it and a
    CORS preflight would otherwise answer without the switch or the token
    having been looked at. Here every request under the prefix is refused the
    same way first: 404 while the API is switched off, 401 without the token.
    """

    def __init__(self, app: ASGIApp, prefix: str) -> None:
        self.app = app
        self.prefix = prefix.rstrip("/")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and self._covers(scope["path"]):
            sent = [value for name, value in scope["headers"] if name == b"x-service-token"]
            # A token sent twice is not a token: which of the two would count is not for the sender to choose.
            refused = refusal(get_settings(), sent[0] if len(sent) == 1 else None)
            if refused:
                await JSONResponse({"detail": refused[1]}, status_code=refused[0])(scope, receive, send)
                return
        await self.app(scope, receive, send)

    def _covers(self, path: str) -> bool:
        return path == self.prefix or path.startswith(self.prefix + "/")


# Not in the published schema: the API is private, and is absent altogether when switched off.
router = APIRouter(prefix="/service", dependencies=[Depends(require_service)], include_in_schema=False)


def a_reference(value: str) -> str:
    """The reference as it is, when it can be one. Raises ValueError otherwise, as the two below do."""
    if not REF.fullmatch(value):
        raise ValueError("Letters, digits, dot, dash and underscore only, at most 64, starting with a letter or digit.")
    return value


def an_owner(value: str) -> str:
    """The owner's address, lower-cased and without the space around it."""
    value = value.strip().lower()
    if (len(value) > 254 or not EMAIL_TEXT.fullmatch(value) or not EMAIL.fullmatch(value)
            or ".." in value or value.endswith(".")):
        raise ValueError("Not an email address.")
    return value


def a_pr_number(value: str | None) -> str | None:
    """The PR number as it is kept: one line of at most MAX_PR_NUMBER characters, or None for one that is blank.

    It is written into forms as it stands. A control character nobody
    typed is taken as a space (``pasted``), and the spaces are run together.
    """
    if value is None:
        return None
    value = " ".join(pasted(value).split())
    if len(value) > MAX_PR_NUMBER:
        raise ValueError(f"At most {MAX_PR_NUMBER} characters.")
    return value or None


def a_return_link(value: str | None) -> str | None:
    """The return link, when it is written as one. Whether it is under RETURN_URL_PREFIX is asked by the route."""
    if value is not None and not URL_TEXT.fullmatch(value):
        raise ValueError("Not a usable link.")
    return value


class ServiceIntake(TextBody):
    external_ref: str = Field(..., description="The workflow request's reference; becomes the intake id")
    owner_email: str
    procurement_name: str = Field(..., max_length=2000)
    is_it_purchase: bool | None = None
    purchase_path: Literal["micropurchase", "over_micropurchase"] | None = None
    estimated_value: str | None = None
    return_url: str | None = None
    # The purchase request (PR) number the requestor already has from the purchasing
    # system, when they have one. The forms then give it as the requisition number.
    pr_number: str | None = None

    @field_validator("external_ref")
    @classmethod
    def _ref(cls, value: str) -> str:
        return a_reference(value)

    @field_validator("pr_number")
    @classmethod
    def _pr(cls, value: str | None) -> str | None:
        return a_pr_number(value)

    @field_validator("owner_email")
    @classmethod
    def _owner(cls, value: str) -> str:
        return an_owner(value)

    @field_validator("procurement_name")
    @classmethod
    def _name(cls, value: str) -> str:
        """The name as it is kept: as typed, and not trimmed.

        The workflow app posts a request's title here before it asks for a
        preparation, and a title may be pasted: a control character nobody
        typed is taken as one space, by the rule for the title and the
        reason of a preparation (``pasted``), so a name of nothing else is
        refused as empty. A tab and a line feed stay; a carriage return is
        refused, as it always was here.
        """
        value = pasted(value)
        if not value.strip():
            raise ValueError("A name is needed.")
        if CONTROL.search(value):
            raise ValueError("Control characters are not allowed.")
        return value

    @field_validator("estimated_value", mode="before")
    @classmethod
    def _estimate(cls, value: object) -> str | None:
        """Kept as typed. A number is taken as its text; blank is none."""
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise ValueError("Text or a number.")  # noqa: TRY004 - pydantic only turns ValueError into a 422
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("Not an amount.")
        text = str(value).strip()
        if len(text) > 50:
            raise ValueError("At most 50 characters.")
        return text or None

    @field_validator("return_url")
    @classmethod
    def _url(cls, value: str | None) -> str | None:
        return a_return_link(value)


async def _body(request: Request) -> ServiceIntake:
    return await read_body(request, ServiceIntake)


async def read_body(request: Request, model: type[Body]) -> Body:
    """The request body as ``model``, read here so that it is read only after the token has been accepted.

    No more than MAX_BODY bytes are taken in: a larger length is refused as
    declared, and the read stops at the limit whatever was declared. A refusal
    names the fields at fault without repeating what was sent.
    """
    too_large = HTTPException(status_code=413, detail="The body is too large.")
    declared = request.headers.get("content-length")
    if declared and declared.isascii() and declared.isdigit() and (len(declared) > 12 or int(declared) > MAX_BODY):
        raise too_large
    received = bytearray()
    async for chunk in request.stream():
        received += chunk
        if len(received) > MAX_BODY:
            raise too_large
    try:
        payload = json.loads(bytes(received))
    except (ValueError, RecursionError):
        raise HTTPException(status_code=422, detail="The body is not JSON.") from None
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        detail = exc.errors(include_url=False, include_context=False, include_input=False)
        raise HTTPException(status_code=422, detail=detail) from None


def check_return_url(url: str | None, settings: Settings) -> None:
    if url is None:
        return
    prefix = settings.RETURN_URL_PREFIX
    if not prefix or not URL_PREFIX.fullmatch(prefix) or not prefix.endswith("/") or not url.startswith(prefix):
        raise HTTPException(
            status_code=422,
            detail="The return link is not under RETURN_URL_PREFIX (which must be a site's address ending with '/').",
        )


@router.post("/intakes")
def create_or_update(body: ServiceIntake = Depends(_body), settings: Settings = Depends(get_settings)) -> dict:
    """Create the intake for a request, or bring an existing one's path and return link up to date.

    And its name, while that is still the one this API wrote and the
    title posted is a new one (see ``put_intake``).
    """
    return put_intake(body, settings)


def reference_is_an_intake(intake_id: str, owner: str, settings: Settings) -> bool:
    """Whether the reference is an intake already, one this API may bring up to date for ``owner``.

    False when the reference is free for ``owner`` to have an intake made
    under. Refused with a 409, and nothing changed, when it is neither. May
    end with a 503 when what is stored cannot be looked at just now.
    """
    taken = _name_is_taken(Path(settings.OUTPUT_DIR) / "sessions" / f"intake-{intake_id}.json")
    # A reference that is already an intake is brought up to date only when the
    # workflow app made it, for the same owner (see _own_intake). Anything else
    # - made in the wizard, someone else's, a record that cannot be read - is
    # left exactly as it is: the workflow app's request must not take over, or
    # write into, another person's work. Read without migrating, so that a
    # refusal changes nothing at all.
    if taken and _own_intake(intake_id, settings, owner=owner) is None:
        logger.info("service: intake %s refused, it belongs to someone else", intake_id)
        raise HTTPException(
            status_code=409,
            detail="That reference is already in use by an intake that belongs to someone else.",
        )
    # A reference with no intake may still have a package or quotes under it,
    # left by an earlier intake of the same id. The same rule as in the wizard
    # (identity.left_behind_by_another): unless every one of them is stamped for
    # this owner, the reference is not handed over and nothing on disk changes.
    if not taken and identity.left_behind_by_another(intake_id, owner, settings):
        raise _left_behind(intake_id)
    return taken


# Where an intake records what this API itself last wrote into it: see ``put_intake``.
SERVICE_WROTE = "service_wrote"
# In that record: the name as the workflow app last posted it for the intake (``POST /service/intakes``).
POSTED_NAME = "posted_name"


def _service_wrote(data: dict) -> dict[str, str]:
    """What the intake records that this API last wrote into it. Only what is text; nothing for no record."""
    record = data.get(SERVICE_WROTE)
    return {key: value for key, value in record.items() if isinstance(value, str)} if isinstance(record, dict) else {}


def put_intake(body: ServiceIntake, settings: Settings, *, purpose: str | None = None) -> dict:
    """What ``create_or_update`` does, for it and for a preparation (app.api.routes.preparations).

    ``purpose`` is what the purchase is for, as the requestor gave it for a
    preparation; ``create_or_update`` gives none.

    The name and the purpose of an intake that is there follow the request,
    unless a person changed them by hand in the wizard. To know which, the
    intake records what this API itself last wrote for each of the two
    (``SERVICE_WROTE``), in the same write as the value: when the intake is
    made, and whenever one is filled or replaced here. Each is judged on
    its own: one that the intake still holds exactly as recorded becomes
    the request's, and the record moves with it. One that differs in
    anything was changed since, and stays; so does one with no record (an
    intake from before there was one, or started over in the wizard),
    except that a purpose is given to an intake that has none.

    The wizard never reads or writes the record: a save there changes the
    value and leaves the record, which is how the change is known. It is
    not part of ``IntakeData``, so no answer to the wizard carries it, and
    nothing it sends is taken as it.

    The workflow app makes both calls for one request: it posts the intake
    with the title as typed, cut to what its own column holds, and then
    asks for a preparation with the whole title, which names the intake on
    one line. So that the first does not put back, as typed and cut, a
    name the second set for the same title, a posted name is taken only
    when it is not the one posted last (``POSTED_NAME``).
    """
    check_return_url(body.return_url, settings)
    output_dir = Path(settings.OUTPUT_DIR)
    sessions_dir = output_dir / "sessions"
    now = datetime.now(UTC).isoformat()
    intake_id = body.external_ref
    name, preparing = body.procurement_name, purpose is not None
    created = not reference_is_an_intake(intake_id, body.owner_email, settings)
    sessions_dir.mkdir(parents=True, exist_ok=True)

    if created:
        tm, off = defaults.contacts()["task_manager"], defaults.office()
        kind, reason = suggest_requirement_kind(name)
        intake = IntakeData(
            requisition_number=intake_id, procurement_name=name,
            requirement_kind=kind, requirement_kind_reason=reason,
            contact_name=tm["name"], contact_phone=tm["phone"], contact_email=tm["email"],
            office=off["name"], fisma_id=off["fisma_id"],
            is_it_purchase=body.is_it_purchase, estimated_value=body.estimated_value,
            owner_email=body.owner_email, source=identity.SERVICE_MADE, purpose=purpose,
        )
        data = {"id": intake_id, "status": "draft", "created_at": now, "updated_at": now, **intake.model_dump()}
        wrote = {"procurement_name": name, **({"purpose": purpose} if purpose else {})}
    else:
        data = load_intake(intake_id, sessions_dir)       # what the requestor has entered stays as it is
        # ...except a settled "this is IT": the workflow app's yes reaches the
        # intake. Its no, or no answer, never undoes what the intake holds.
        if body.is_it_purchase is True:
            data["is_it_purchase"] = True
        wrote = _service_wrote(data)
        if ("procurement_name" in wrote and data.get("procurement_name") == wrote["procurement_name"]
                and (preparing or wrote.get(POSTED_NAME) != name)):
            data["procurement_name"] = wrote["procurement_name"] = name
        held = data.get("purpose")
        if purpose and (not (isinstance(held, str) and held.strip())
                        or ("purpose" in wrote and held == wrote["purpose"])):
            data["purpose"] = wrote["purpose"] = purpose
    if not preparing:
        wrote[POSTED_NAME] = name
    data[SERVICE_WROTE] = wrote

    data["purchase_path"] = body.purchase_path
    data["return_url"] = body.return_url
    # The request's own, each time: one that was taken off the request is taken off here.
    # The forms give it as the requisition number (form_filler); files and ids keep the reference.
    data[PR_NUMBER] = body.pr_number
    data["updated_at"] = now
    if created:
        # Before the intake exists, so that a package left by an earlier intake
        # of this id is never reported as this one's. What is removed here has
        # just been shown to be this owner's own (see above).
        _clear_leftover_package(intake_id, body.owner_email, settings)
        # The same for a leftover preparation, estimate and sourcing results,
        # as when the wizard creates an intake: stopped between this and the
        # write below, a new owner's intake never sits beside any of them.
        preparation_store.delete(output_dir, intake_id)
        estimate_store.delete(output_dir, intake_id)
        sourcing_store.delete(output_dir, intake_id)
    save_intake(intake_id, data, sessions_dir)
    logger.info("service: intake %s %s", intake_id, "created" if created else "updated")
    return {"id": intake_id, "created": created, "wizard_path": f"/new/{intake_id}"}


def _own_intake(intake_id: str, settings: Settings, owner: str | None = None) -> dict | None:
    """The stored intake when this API may touch it, otherwise None. The one rule, used by every route.

    Only an intake the workflow app made (it carries the stamp written at
    create) is this API's. One made in the wizard, one written before the stamp
    existed, and a file that does not hold a record are not: they are neither
    read nor written here. With ``owner`` (a write), the stored owner must be
    that person as well.
    """
    record = identity.intake_record(intake_id, settings)
    if not identity.made_by_service(record):
        return None
    if owner is not None and identity.owner_of(record) != owner:
        return None
    return record


def _no_intake(intake_id: str) -> HTTPException:
    """The one answer for an intake that is missing or is not this API's (as load_intake words it)."""
    return HTTPException(status_code=404, detail=f"Intake session not found: {intake_id}")


def _left_behind(intake_id: str) -> HTTPException:
    logger.info("service: intake %s refused, what is left under it is not this owner's", intake_id)
    return HTTPException(
        status_code=409,
        detail="That reference still has a package or quotes under it that are not known to be this owner's.",
    )


def _name_is_taken(path: Path) -> bool:
    """Whether the name is taken, by a file, a folder or a link, wherever a link leads.

    Only the filesystem saying that there is nothing under the name makes it
    free. When the name cannot be looked at just now the request ends with a
    503: taken for free, an intake that is there would be written anew, and a
    package left under the reference would stay and be reported as the new
    intake's.
    """
    try:
        os.lstat(path)
    except NOT_THERE:
        return False
    except OSError as e:
        logger.warning("service: a stored name could not be looked at (%s)", type(e).__name__)
        raise HTTPException(status_code=503, detail=CANNOT_LOOK) from None
    return True


def _clear_leftover_package(intake_id: str, owner: str, settings: Settings) -> None:
    """Remove what an earlier intake of this id left at packages/pkg-{id}, when it is this owner's.

    The caller has asked ``identity.left_behind_by_another`` already, but that
    was before the lock: whose the leftover is, is read again here, with
    nothing able to change under it, and the request is refused as there when
    it is not this owner's (any more).
    """
    output_dir = Path(settings.OUTPUT_DIR)
    package_id = f"pkg-{intake_id}"
    leftover = output_dir / "packages" / package_id
    if not _name_is_taken(leftover):
        return
    with package_lock(output_dir, package_id):
        if not _name_is_taken(leftover):
            return
        if identity.owner_of(identity.package_record(package_id, settings)) != owner:
            raise _left_behind(intake_id)
        try:
            is_package, is_folder = _is_package_dir(output_dir, package_id), stat.S_ISDIR(os.lstat(leftover).st_mode)
        except OSError as e:
            logger.warning("service: a leftover package could not be looked at (%s)", type(e).__name__)
            raise HTTPException(status_code=503, detail=CANNOT_LOOK) from None
        if is_package:
            shutil.rmtree(leftover)
        elif not is_folder:
            leftover.unlink()               # a link or a stray file: the name goes, whatever it points at stays


def _package(intake_id: str, intake: dict, settings: Settings) -> tuple[dict | None, Path]:
    """The intake's package record (None when there is none that can be read) and its folder.

    A package that names another intake, or does not record the intake's owner
    as its own (it was made for an earlier intake of the same id, for someone
    else, or nothing says for whom), is not this intake's: its documents must
    not be attached to this request.
    """
    package_dir = Path(settings.OUTPUT_DIR) / "packages" / f"pkg-{intake_id}"
    # As it stands (packages.current_record): after an attempt to generate it
    # again that failed, or whose process died, a package that was ready is
    # still the package. While it is being generated again the record is the
    # earlier one's and says so; see _to_copy for what this API makes of that.
    pkg = current_record(package_dir)
    if pkg is None or pkg.get("intake_id") != intake_id:
        return None, package_dir
    if identity.owner_of(pkg) != identity.owner_of(intake):
        return None, package_dir
    return pkg, package_dir


def _is_ready(pkg: dict) -> bool:
    status = pkg.get("status")
    return isinstance(status, str) and status in READY


def _being_made_again(pkg: dict) -> bool:
    return _is_ready(pkg) and pkg.get("regenerating") is True


def _to_copy(pkg: dict) -> bool:
    """Whether the package's documents are there for the workflow app to copy.

    Not while a package that was ready is being generated again. The wizard
    goes on showing the earlier documents then; the workflow app does not get
    them: it copies what it is told is ready, and they are about to be
    replaced. Here the package is not ready until the generation has ended.
    When it ends badly, the earlier package is ready again and says that the
    last attempt failed.
    """
    return _is_ready(pkg) and not _being_made_again(pkg)


def _one_reading(intake_id: str, intake: dict, settings: Settings) -> tuple[dict | None, Path, list[dict]]:
    """The intake's package record, its folder and its documents to copy, all of one generation.

    The record is read, then the files are read and hashed, which takes a
    while: a generation that publishes meanwhile would leave the earlier
    record's amount and path beside the new files' hashes. So the record is
    taken again afterwards, and the reading counts only when nothing about
    the package has changed: every publish changes the record (its generation
    token), and says in the note beside it that it is moving files before the
    first one moves. A package that changed is read again; one that will not
    hold still is reported as being made again, with no documents.

    A package is handed on whole or not at all. When a document its record
    lists is not there, and the package has not changed meanwhile, it is
    reported as one whose generation failed (``_not_whole``): a list that is
    short of a document would be copied as the package.

    A document that is there and cannot be read just now (the disk or the
    network share answered with an error) says nothing about the package:
    the reading is taken again, and when that still cannot be done the
    caller is told so with a 503 and is told nothing about the package,
    which is as it was. Reported as failed, a good package would be stored
    as failed by the workflow app because of one read that went wrong.
    The same holds for the record itself, the note beside it and the files
    the note speaks of (``packages.current_record``): one that cannot be
    read just now is not a package that is not there. Before a reading is
    taken again for such an error there is a short pause: an error of that
    kind is rarely over within the same instant.
    """
    package_dir = Path(settings.OUTPUT_DIR) / "packages" / f"pkg-{intake_id}"
    pkg, known, unread = None, False, False
    for _ in range(READINGS):
        if unread:
            time.sleep(PAUSE_SECONDS)
        unread = False
        if not known:
            try:
                pkg, package_dir = _package(intake_id, intake, settings)
            except OSError:
                unread = True
                continue
            known = True
        if pkg is None or not _to_copy(pkg):
            return pkg, package_dir, []
        whole, documents = True, []
        try:
            listed, whole = _final_documents(pkg, package_dir, settings)
            for doc, path in listed:
                content = path.read_bytes()
                documents.append({"name": doc["name"], "filename": doc["filename"], "file_type": doc["file_type"],
                                  "file_size": len(content), "sha256": hashlib.sha256(content).hexdigest()})
        except OSError:                 # also one removed since it was listed: the next reading finds it missing
            unread = True
        before = pkg
        try:
            pkg, package_dir = _package(intake_id, intake, settings)
        except OSError:
            unread, known = True, False
            continue
        if pkg == before and not unread:
            return (pkg, package_dir, documents) if whole else (_not_whole(pkg), package_dir, [])
    if not known:
        raise _cannot_read(intake_id)
    if pkg is not None and _to_copy(pkg):
        if unread:
            raise _cannot_read(intake_id)
        pkg = {**pkg, "regenerating": True}
    return pkg, package_dir, []


def _cannot_read(intake_id: str) -> HTTPException:
    """The answer when a document of a ready package is there and cannot be read: an error, and no word on the package."""
    logger.warning("service: a document of the package of %s cannot be read", intake_id)
    return HTTPException(status_code=503, detail=CANNOT_READ)


def _not_whole(pkg: dict) -> dict:
    """A ready package that lacks a document it lists, as this API reports it: a generation that failed.

    Nothing to copy, and nothing under way that would change that: the
    answer is the one a failed generation gets, and so is what to do about
    it (generate the package again), which is said beside what the
    generation itself found. Only reported: the record is not written, and
    the wizard goes on showing it as it is.
    """
    logger.warning("service: package %s lists a document that is not there", pkg.get("intake_id"))
    return {**pkg, "status": PackageStatus.FAILED.value,
            "validation_issues": [*_texts(pkg.get("validation_issues")), NOT_READ]}


def _final_documents(pkg: dict, package_dir: Path, settings: Settings) -> tuple[list[tuple[dict, Path]], bool]:
    """The submission set (no editable Word siblings), each with its file, and whether that is all of it.

    The record is only a file on disk, so nothing in it is trusted as a path: a
    document counts only when its file is a real file directly inside this
    package's own folder, under the name the record gives it.

    An entry whose file name could be no document's in this folder is passed
    over: one that is no entry at all, a name that is not one plain name
    (it leads elsewhere), ``package.json`` and a name that starts with a dot
    (the app's own files). Every other entry says that the package has a
    document of that name. When no entry for the name can be handed on (its
    address leads out of the folder or to another name, a link under it
    leads out, there is no file, it does not say what it is called or what
    type it is), the set is not whole: without it the list would be short
    of a document and be copied as the package. One entry that can be
    handed on is enough for a name; the first such has it.

    A place that cannot be looked at for any other reason than its name
    raises the ``OSError``: whether the document is there is then not known
    (see ``_one_reading``). "Not there" is taken only from the filesystem
    saying so (``_is_a_file``). So it is on the way to the place: where an
    address really leads is asked of the filesystem link by link
    (``real_path``), and a link that could not be looked at is an error,
    not a path that leads elsewhere (with the output directory behind a
    link, every document of a good package would be "not there").
    """
    listed = pkg.get("documents")
    if not isinstance(listed, list):
        return [], True
    named = [d for d in listed if isinstance(d, dict) and isinstance(d.get("filename"), str) and d["filename"]
             and "\x00" not in d["filename"]]
    complete = [d for d in named if all(isinstance(d.get(k), str) and d[k] for k in ("name", "file_type", "download_url"))]
    base, folder = real_path(Path(settings.OUTPUT_DIR)), real_path(package_dir)
    out: list[tuple[dict, Path]] = []
    seen: set[str] = set()
    # Which entries are Word siblings is decided among the complete entries, as before.
    for doc in documents_for_zip(complete):
        name = doc["filename"]
        # A name is reported once: the first record that can be served has it.
        if name.startswith(".") or name == "package.json" or name in seen:
            continue
        try:
            path = real_path(base / doc["download_url"].removeprefix("/api/files/")) if base is not None else None
            there = (path is not None and folder is not None and path.parent == folder and path.name == name
                     and _is_a_file(path))
        except ValueError:                  # a NUL in the record
            continue
        except OSError as e:
            # An over-long name in the record is no file's name, and a link that
            # leads round in a circle leads to no file: now or at any later time.
            if e.errno not in (errno.ENAMETOOLONG, errno.ELOOP):
                raise
            continue
        if there and path is not None:
            seen.add(name)
            out.append((doc, path))
    set_aside = {d["filename"] for d in complete} - {d["filename"] for d in documents_for_zip(complete)}
    said_to_be_here = {d["filename"] for d in named if _could_be_a_document(d["filename"])} - set_aside
    return out, said_to_be_here <= seen


def _is_a_file(path: Path) -> bool:
    """Whether there is a file at the path, links followed. Raises the ``OSError`` when that cannot be told.

    Asked of the filesystem directly. ``Path.is_file()`` answers False to
    every error from Python 3.13 on: a document on a disk or a network share
    that answered with an error would be one that is missing, and its
    package a failed one.
    """
    try:
        found = os.stat(path)
    except NOT_THERE:
        return False
    return stat.S_ISREG(found.st_mode)


def _could_be_a_document(name: str) -> bool:
    """Whether a file name in a package's record could be that of a document in the package's folder."""
    return identity.plain_name(name) and not name.startswith(".") and name != "package.json"


def _texts(value: object) -> list[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _amount(value: object) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


@router.get("/intakes/{intake_id}")
def read(intake_id: str, settings: Settings = Depends(get_settings)) -> dict:
    """The intake's state and, when it has one, its package with the documents to copy."""
    if not REF.fullmatch(intake_id):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    data = _own_intake(intake_id, settings)
    if data is None:
        raise _no_intake(intake_id)
    out: dict = {"id": intake_id, "status": data.get("status", "draft"),
                 "purchase_path": data.get("purchase_path"), "package": None}
    pkg, package_dir, documents = _one_reading(intake_id, data, settings)
    if pkg is not None:
        ready = _to_copy(pkg)
        package_id, status, path_made_for = pkg.get("id"), pkg.get("status"), pkg.get("purchase_path")
        if _being_made_again(pkg):
            status = PackageStatus.GENERATING.value     # as a first generation under way: nothing to copy yet
        out["package"] = {
            # A package's id is its folder's name; a record that lost its id still has that.
            "id": package_id if isinstance(package_id, str) and package_id else package_dir.name,
            "status": status if isinstance(status, str) else None, "ready": ready,
            # The path these documents were generated for. The intake's own
            # purchase_path changes as soon as the workflow app asks for another
            # path; this one changes only when the package is generated again.
            "purchase_path": path_made_for if isinstance(path_made_for, str) else None,
            "total_amount": _amount(pkg.get("total_amount")),
            # True when the package was generated again and that failed: what is
            # reported here is the earlier package, kept as it was.
            "last_attempt_failed": pkg.get("last_attempt_failed") is True,
            # True while a package that was ready is being generated again: it
            # is not ready here and lists no documents until that has ended.
            # The amount, path, issues and warnings are the earlier package's.
            "regenerating": pkg.get("regenerating") is True,
            "issues": _texts(pkg.get("validation_issues")),
            "warnings": _texts(pkg.get("validation_warnings")),
            "documents": documents}
    return out


@router.get("/intakes/{intake_id}/documents/{filename}")
def document(intake_id: str, filename: str, settings: Settings = Depends(get_settings)) -> FileResponse:
    """One document of a ready package. ``filename`` is only compared with the names the package lists.

    A package that is being generated again is not ready here (see ``_to_copy``),
    and neither is one that lacks a document it lists (see ``_one_reading``).
    503 when the folder cannot be looked at just now, as there.
    """
    if not REF.fullmatch(intake_id):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    intake = _own_intake(intake_id, settings)
    if intake is None:
        raise _no_intake(intake_id)
    try:
        pkg, package_dir = _package(intake_id, intake, settings)
        if pkg is None or not _to_copy(pkg):
            raise HTTPException(status_code=404, detail="No package")
        listed, whole = _final_documents(pkg, package_dir, settings)
    except OSError:
        raise _cannot_read(intake_id) from None
    if not whole:
        raise HTTPException(status_code=404, detail="No package")
    for doc, path in listed:
        if doc["filename"] == filename:
            return FileResponse(path=path, filename=path.name)
    raise HTTPException(status_code=404, detail="No such document")
