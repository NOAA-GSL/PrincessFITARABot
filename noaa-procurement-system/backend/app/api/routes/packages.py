"""Package generation API endpoints."""
import fcntl
import itertools
import json
import logging
import os
import shutil
import uuid
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import ValidationError

from app import identity, json_file, package_rules
from app.config import Settings, get_settings
from app.estimates import basis
from app.estimates import store as estimate_store
from app.estimates.merge import EstimateNotReadyError, build_generation_data
from app.estimates.quote_data import load_quote_extracted
from app.intake_migration import migrate_intake
from app.models import (
    PackageGenerateRequest,
    PackageListResponse,
    PackageResponse,
    PackageStatus,
    SuccessResponse,
)
from app.models.checklist import ChecklistEntry
from app.preparation import store as preparation_store
from app.sourcing import rules as sourcing_rules
from app.sourcing import service as sourcing_service
from app.sourcing import store as sourcing_store

logger = logging.getLogger(__name__)


def _sourcing_warnings(base_dir: Path, intake_data: dict) -> list[str]:
    """Sourcing warnings as things stand at generation. Never fails generation.

    Reconciled with the estimate now, in memory: a line added since the
    Sourcing section was last shown still counts, and nothing is written.
    """
    try:
        intake_id = str(intake_data.get("id", ""))
        sourcing = sourcing_service.current_state(base_dir, intake_id, intake_data)
        return sourcing_rules.warnings(intake_data, sourcing)
    except Exception as e:
        # Type only: nothing request-derived may reach the log.
        logger.error("Sourcing warnings unavailable for %s: %s", intake_data.get("id"), type(e).__name__)
        return []

router = APIRouter()

# Kept beside the packages, never served as one (see identity.package_name).
# .building holds a generation until every document has been made. .replaced
# holds packages that were in the way of another person's generation: only an
# administrator can reach them.
BUILDING = ".building"
REPLACED = ".replaced"
# A package that can be used as it is: its record is worth keeping while it is generated again.
READY = (PackageStatus.COMPLETED.value, PackageStatus.VALIDATED.value)
# What a record holds about how it came to be, not about the package: never carried into the next record.
ATTEMPT_KEYS = ("generation", "earlier", "last_attempt_failed", "last_attempt_at", "last_attempt_error")
# Nothing takes this long to build: a folder under .building this old was left by a process that died.
STALE_BUILD_SECONDS = 60 * 60


@contextmanager
def package_lock(base: Path, package_id: str) -> Iterator[None]:
    """Hold the package's lock: one change to its folder and record at a time.

    Starting a generation, publishing one and removing the package each read
    the record and then act on it. Without the lock a generation could find
    that it is still the latest, and publish after another had started. A
    ``flock`` on a file kept under .building, as the stores do: the backend
    runs with more than one replica. Never taken twice by one caller.
    """
    folder = base / "packages" / BUILDING
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / f"{package_id}.lock", "w") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def sweep_building(base: Path) -> int:
    """Remove what generations that never finished left under packages/.building. Returns how many folders went.

    Called at startup. A generation's folder is removed by the generation
    itself, whatever its outcome; one that is still there long after was left
    by a process that died. A recent one may belong to a generation running
    in another replica and is left alone. Lock files stay, as in the stores.
    """
    building = base / "packages" / BUILDING
    removed = 0
    try:
        entries = list(building.iterdir())
    except OSError:
        return 0
    cutoff = datetime.now(UTC).timestamp() - STALE_BUILD_SECONDS
    for entry in entries:
        try:
            if entry.is_symlink() or not entry.is_dir() or entry.stat().st_mtime > cutoff:
                continue
            shutil.rmtree(entry)
            removed += 1
        except OSError as e:
            logger.warning("Could not remove a folder left under %s (%s)", BUILDING, type(e).__name__)
    return removed


def _is_package_dir(base: Path, package_id: str) -> bool:
    """Whether the id names a real directory sitting directly under packages/.

    Asked before anything is removed: the id must be one plain name, and the
    directory must not be "..", one of the dot-folders kept beside the packages,
    or a link that leads somewhere else.
    """
    package_dir = base / "packages" / package_id
    return (
        identity.package_name(package_id)
        and package_dir.is_dir()
        and not package_dir.is_symlink()
        and package_dir.resolve().parent == (base / "packages").resolve()
    )


@router.post("/packages/generate", response_model=PackageResponse)
def generate_package(
    request: PackageGenerateRequest,
    background_tasks: BackgroundTasks,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings)
) -> PackageResponse:
    """Generate a procurement package from intake data, for someone who may see the intake.

    Only FastAPI calls this. Code that starts a generation calls ``start_package``.
    """
    identity.guard_intake(request.intake_id, user, settings, f"Intake not found: {request.intake_id}")
    return start_package(request, background_tasks, settings)


def _stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")


def _move_aside(base: Path, package_id: str) -> None:
    """Move a package out of the way to packages/.replaced/{id}-{time}, whole and unread."""
    aside = base / "packages" / REPLACED
    aside.mkdir(parents=True, exist_ok=True)
    stamp = _stamp()
    for attempt in itertools.count():
        target = aside / (f"{package_id}-{stamp}" + (f"-{attempt}" if attempt else ""))
        if not os.path.lexists(target):       # never onto a copy moved here before
            break
    os.rename(base / "packages" / package_id, target)
    logger.info("Package %s was made for another owner; moved aside before generating", package_id)


def _publish(staging: Path, package_dir: Path) -> None:
    """Make the package's folder hold what was built, and nothing else beside its record.

    Called once every document has been made, by the generation that is still
    the package's latest. The new files are moved in first; what an earlier
    generation left that this one did not make (a form the package no longer
    has, files with no owner on them) is removed after.
    """
    made = {"package.json"}
    for entry in staging.iterdir():
        os.replace(entry, package_dir / entry.name)
        made.add(entry.name)
    for entry in package_dir.iterdir():
        if entry.name in made:
            continue
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry)
        else:
            entry.unlink()


def _record_of(package_dir: Path) -> dict | None:
    """The record in the folder as it is now, or None when there is none that can be read."""
    try:
        record = json.loads((package_dir / "package.json").read_text())
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def _still_latest(package_dir: Path, generation: str, owner: str | None) -> dict | None:
    """The package's record when this generation is still the one it is waiting for, otherwise None.

    A generation takes a while. Meanwhile the package may have been removed,
    moved aside for another owner or asked for again; the number may even be
    someone else's by now, with a package of their own in this very folder.
    The record then carries another generation's token, or another owner, or
    is gone, and what this generation built is nobody's: it is thrown away.
    Called holding the package's lock.
    """
    record = _record_of(package_dir)
    if record is None or record.get("generation") != generation or identity.owner_of(record) != owner:
        return None
    return record


def _earlier_to_keep(prior: dict | None) -> dict | None:
    """The record to go back to if the generation now starting fails, or None when there is none worth keeping.

    A package that is ready stays the package until another has been made. One
    that was itself being generated again hands on the record it was keeping.
    """
    if prior is None:
        return None
    if prior.get("status") in READY:
        return {k: v for k, v in prior.items() if k != "earlier"}
    kept = prior.get("earlier")
    if prior.get("status") == PackageStatus.GENERATING.value and isinstance(kept, dict) and kept.get("status") in READY:
        return kept
    return None


def start_package(
    request: PackageGenerateRequest, background_tasks: BackgroundTasks, settings: Settings
) -> PackageResponse:
    """Record a new package for the intake and queue its documents.

    A plain function with no ``Depends`` defaults, for callers inside the app.
    It does NOT check who is asking: the route above does that, and any other
    caller must have settled it already (the service API has its own token).
    """
    # The id becomes a file name and a directory name: one plain name or nothing.
    if not identity.plain_name(request.intake_id):
        raise HTTPException(status_code=404, detail="Intake not found")
    # Load intake data
    sessions_dir = Path(settings.OUTPUT_DIR) / "sessions"
    intake_file = sessions_dir / f"intake-{request.intake_id}.json"

    if not intake_file.exists():
        raise HTTPException(status_code=404, detail=f"Intake not found: {request.intake_id}")

    with open(intake_file, "r") as f:
        intake_data = json.load(f)
    migrate_intake(intake_data)

    # Prices come from the independent estimate, some of whose lines a person
    # may have priced from the quote where research found nothing; the linked
    # quote itself contributes descriptive fields only (see app.estimates.merge).
    try:
        intake_data = build_generation_data(
            request.intake_id, intake_data, Path(settings.OUTPUT_DIR)
        )
    except EstimateNotReadyError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e

    # Create package ID
    package_id = f"pkg-{request.intake_id}"
    now = datetime.now(UTC).isoformat()

    # Create package output directory
    base = Path(settings.OUTPUT_DIR)
    output_dir = base / "packages" / package_id
    owner = identity.owner_of(intake_data)
    # Told apart from every other generation of this package, before and after
    # it: only the one whose token the record carries may publish into it.
    generation = uuid.uuid4().hex

    # Create initial package record
    package_data = {
        "id": package_id,
        "intake_id": request.intake_id,
        "requisition_number": intake_data["requisition_number"],
        "procurement_name": intake_data["procurement_name"],
        "status": PackageStatus.GENERATING.value,
        "documents": [],
        "created_at": now,
        # Snapshot of the estimate total these documents are generated from.
        # Later edits to the estimate must not relabel an existing package.
        "total_amount": intake_data["total_amount"],
        "price_basis": basis.package_price_basis(intake_data),
        # The purchase path these documents are generated for (None = no limit).
        "purchase_path": intake_data.get("purchase_path"),
        # Which checklist items apply, decided now so later intake edits do not
        # change what this package says about itself. Statuses are filled in
        # by the background task.
        "checklist": [e.model_dump() for e in package_rules.build_checklist(intake_data)],
    }
    # The package belongs to the intake's owner from now on, whoever asked for
    # it and whoever holds the requisition number later.
    if owner:
        package_data["owner_email"] = owner
    package_data["generation"] = generation

    with package_lock(base, package_id):
        # What an earlier generation left under this id is never removed here:
        # nothing new exists yet. The files stay where they are until this
        # generation has made its own (see _publish), and if it fails.
        prior = identity.package_record(package_id, settings)
        earlier_owner = identity.owner_of(prior)
        if owner and earlier_owner and earlier_owner != owner:
            # Another person's package (the number was theirs once), and perhaps
            # their only copy. It is moved aside, where only an administrator can
            # reach it, and this generation starts in a fresh folder.
            _move_aside(base, package_id)
            prior = None
        output_dir.mkdir(parents=True, exist_ok=True)
        # The same holds for the record: an earlier package that is ready is
        # kept inside the new record, and is the record again if this fails.
        earlier = _earlier_to_keep(prior)
        if earlier is not None:
            package_data["earlier"] = earlier
        json_file.write_atomic(output_dir / "package.json", package_data)

    # Queue background generation
    background_tasks.add_task(
        generate_package_documents,
        package_id,
        intake_data,
        output_dir,
        request.convert_to_pdf,
        settings,
        generation,
    )

    return PackageResponse(**package_data)


def generate_package_documents(
    package_id: str,
    intake_data: dict,
    output_dir: Path,
    convert_to_pdf: bool,
    settings: Settings,
    generation: str,
) -> None:
    """Background task to generate all package documents.

    Deliberately synchronous: everything here (form filling, LibreOffice
    conversion, file I/O) blocks, so Starlette runs it in a worker thread
    instead of on the event loop.

    The documents and the ZIP are built in a folder of their own beside the
    packages and moved into ``output_dir`` only when all of them exist. Until
    then, and when generation fails, whatever an earlier generation left in
    ``output_dir`` is untouched, and so is its record: a package that was
    ready is ready still, and says that the last attempt failed.

    ``generation`` is the token ``start_package`` wrote into the record. By
    the time the documents exist the folder may be another generation's, or
    another person's: this one then publishes nothing and records nothing
    (see ``_still_latest``), whether it worked or not.
    """
    from app.processors.form_filler import NOAAFormFiller

    base = output_dir.parent.parent
    owner = identity.owner_of(intake_data)
    staging = output_dir.parent / BUILDING / f"{package_id}-{uuid.uuid4().hex}"
    try:
        staging.mkdir(parents=True)
        # Initialize form filler
        filler = NOAAFormFiller(
            intake_data=intake_data,
            output_dir=staging,
            templates_dir=Path(settings.TEMPLATES_DIR),
        )

        documents = []

        def wants(name: str) -> bool:
            # A purchase path may limit the package to some of the documents, and
            # the checklist rules decide the sole-source and Section 508 forms.
            # The Package Summary lists its contents by the same decision.
            return package_rules.generates(intake_data, name)

        # Generate IGCE
        if wants("IGCE"):
            igce_path = filler.fill_igce()
            if igce_path:
                documents.append(create_document_record(igce_path, "IGCE", settings))

        # Generate Statement of Need (Word source kept for editing + PDF)
        if wants("Statement of Need"):
            son_path = filler.fill_statement_of_need()
            add_document_with_word_source(documents, son_path, "Statement of Need", settings)

        # Generate IAA Attachment B (Word source kept for editing + PDF)
        if wants("IAA Attachment B"):
            iaa_path = filler.fill_iaa_attachment_b()
            add_document_with_word_source(documents, iaa_path, "IAA Attachment B", settings)

        # Generate Brand/Sole Source (when the checklist rules say so; Word source kept for editing + PDF)
        if wants("Brand/Sole Source"):
            bss_path = filler.fill_brand_sole_source()
            add_document_with_word_source(documents, bss_path, "Brand/Sole Source", settings)

        # Generate Section 508 Checklist (IT purchases only, per the checklist rules)
        if wants("Section 508"):
            s508_path = filler.fill_section_508()
            if s508_path:
                documents.append(create_document_record(s508_path, "Section 508", settings))

        # Generate NOAALink Worksheet
        if wants("NOAALink"):
            noaalink_path = filler.fill_noaalink()
            if noaalink_path:
                documents.append(create_document_record(noaalink_path, "NOAALink", settings))

        # Generate FITARA Checklist
        if wants("FITARA Checklist"):
            fitara_path = filler.fill_fitara()
            if fitara_path:
                documents.append(create_document_record(fitara_path, "FITARA Checklist", settings))

        # Generate IT Compliance in Acquisition Checklist
        if wants("IT Compliance Checklist"):
            it_compliance_path = filler.fill_it_compliance_checklist()
            if it_compliance_path:
                documents.append(create_document_record(it_compliance_path, "IT Compliance Checklist", settings))

        # Create package summary
        if wants("Package Summary"):
            summary_path = filler.create_package_summary()
            if summary_path:
                documents.append(create_document_record(summary_path, "Package Summary", settings))

        # Create ZIP file — final-submission set only. Editable .docx originals
        # are downloadable individually but excluded here (see documents_for_zip).
        zip_path = staging / f"{package_id}.zip"
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for doc in documents_for_zip(documents):
                doc_path = staging / doc["filename"]
                if doc_path.exists():
                    zf.write(doc_path, doc["filename"])

        # The records were made where the files were built; they are served from the package's folder.
        for doc in documents:
            doc["download_url"] = f"/api/files/{(output_dir / doc['filename']).relative_to(settings.OUTPUT_DIR)}"
        # Built from this task's intake, not re-read from the file, so it always
        # matches the applies() calls that picked the documents above.
        checklist = package_rules.finalize_checklist(package_rules.build_checklist(intake_data), documents)
        issues = [f"{e.title} was not generated." for e in checklist if e.status == "missing"]
        warnings = (
            package_rules.validation_warnings(intake_data)
            + basis.quote_priced_warnings(intake_data)
            + _sourcing_warnings(Path(settings.OUTPUT_DIR), intake_data)
        )

        # Everything has been made: only now does the package's folder change,
        # and only if it is still waiting for this generation. Asked and done
        # under the package's lock, so nothing can start in between.
        with package_lock(base, package_id):
            package_data = _still_latest(output_dir, generation, owner)
            if package_data is None:
                logger.info("Package %s: a generation that was overtaken is discarded", package_id)
                return
            _publish(staging, output_dir)

            # Update package metadata. The record kept in case of failure is no longer needed.
            package_data.pop("earlier", None)
            package_data["status"] = PackageStatus.COMPLETED.value
            package_data["documents"] = documents
            package_data["checklist"] = [e.model_dump() for e in checklist]
            package_data["validation_issues"] = issues
            package_data["validation_warnings"] = warnings
            package_data["validation_passed"] = not issues
            package_data["completed_at"] = datetime.now(UTC).isoformat()
            package_data["download_url"] = f"/api/packages/{package_id}/download"
            json_file.write_atomic(output_dir / "package.json", package_data)

    except Exception as e:
        _record_failure(base, package_id, output_dir, generation, owner, e)
    finally:
        # Whatever was built and not moved in. The folder it was built under stays:
        # another generation may be about to make its own there.
        shutil.rmtree(staging, ignore_errors=True)


def _record_failure(
    base: Path, package_id: str, output_dir: Path, generation: str, owner: str | None, error: Exception
) -> None:
    """Record that a generation failed, in the record that is still waiting for it and in no other.

    A package that was ready before stays the package: its record comes back
    as it was, with a note that the last attempt failed. Only when there was
    nothing to keep does the record say ``failed``.
    """
    with package_lock(base, package_id):
        package_data = _still_latest(output_dir, generation, owner)
        if package_data is None:
            logger.info("Package %s: a generation that was overtaken failed; nothing is recorded", package_id)
            return
        earlier = package_data.get("earlier")
        if isinstance(earlier, dict):
            package_data = {k: v for k, v in earlier.items() if k not in ATTEMPT_KEYS}
            package_data["last_attempt_failed"] = True
            package_data["last_attempt_at"] = datetime.now(UTC).isoformat()
            package_data["last_attempt_error"] = str(error)
        else:
            package_data["status"] = PackageStatus.FAILED.value
            package_data["error"] = str(error)
            try:  # nothing was recorded, so generated items are missing, not pending
                stored = [ChecklistEntry(**c) for c in package_data.get("checklist") or []]
                if stored:
                    settled = package_rules.finalize_checklist(stored, [])
                    package_data["checklist"] = [c.model_dump() for c in settled]
            except (ValidationError, TypeError):
                pass
        json_file.write_atomic(output_dir / "package.json", package_data)


def create_document_record(file_path: Path, name: str, settings: Settings) -> dict:
    """Create a document record for the response."""
    return {
        "name": name,
        "filename": file_path.name,
        "file_type": file_path.suffix[1:],
        "file_size": file_path.stat().st_size if file_path.exists() else 0,
        "download_url": f"/api/files/{file_path.relative_to(settings.OUTPUT_DIR)}",
        "generated_at": datetime.now(UTC).isoformat(),
    }


def add_document_with_word_source(
    documents: list,
    primary_path: Path | None,
    name: str,
    settings: Settings,
) -> None:
    """Record a generated document, plus its editable Word original when present.

    The three Word-based documents (Statement of Need, IAA Attachment B,
    Brand/Sole Source) are filled as .docx, then converted to a PDF that lands
    next to the .docx on disk. When the primary record is the PDF and the
    sibling .docx exists, add a second '<name> (Word)' record so the editable
    original is downloadable. If conversion failed the primary is already the
    .docx, so the .pdf guard avoids a duplicate row.
    """
    if not primary_path:
        return
    documents.append(create_document_record(primary_path, name, settings))
    if primary_path.suffix.lower() == ".pdf":
        docx_path = primary_path.with_suffix(".docx")
        if docx_path.exists():
            documents.append(
                create_document_record(docx_path, f"{name} (Word)", settings)
            )


def documents_for_zip(documents: list) -> list:
    """Return the document records to include in the package ZIP.

    Excludes editable .docx originals that have a sibling .pdf record so the ZIP
    stays the final-submission set. A .docx with no sibling .pdf (e.g. PDF
    conversion failed) is kept so the document isn't lost.
    """
    pdf_stems = {
        Path(d["filename"]).stem
        for d in documents
        if Path(d["filename"]).suffix.lower() == ".pdf"
    }
    included = []
    for d in documents:
        path = Path(d["filename"])
        if path.suffix.lower() == ".docx" and path.stem in pdf_stems:
            continue
        included.append(d)
    return included


def _read_intake(pkg_data: dict, output_dir: Path) -> dict | None:
    """The package's intake as it is stored now, or None when it is gone, unreadable or no longer its own.

    The intake's id is its requisition number, which can come to be held by
    someone else while this package stays with the person it was made for.
    When both records name an owner and the two differ, the intake found under
    the number is another person's: nothing of it is shown with this package.
    """
    intake_file = output_dir / "sessions" / f"intake-{pkg_data['intake_id']}.json"
    if not intake_file.exists():
        return None
    try:
        intake = json.loads(intake_file.read_text())
    except (OSError, ValueError) as e:
        logger.warning("Couldn't read intake %s (%s)", pkg_data["intake_id"], type(e).__name__)
        return None
    if not isinstance(intake, dict):
        logger.warning("Intake %s is not a JSON object", pkg_data["intake_id"])
        return None
    package_owner, intake_owner = identity.owner_of(pkg_data), identity.owner_of(intake)
    if package_owner and intake_owner and package_owner != intake_owner:
        return None
    return intake


def _package_summary(
    pkg_data: dict, intake: dict | None, output_dir: Path
) -> tuple[str | None, float | None]:
    """Look up the vendor name and total for a package.

    The vendor comes from the linked quote. The total is the estimate total
    recorded when the package was generated; packages generated before
    estimates existed have none recorded and fall back to the quote total they
    were built from.
    """
    extracted: dict = {}
    if intake is not None:
        extracted = load_quote_extracted(output_dir, intake.get("quote_id")) or {}

    total = pkg_data["total_amount"] if "total_amount" in pkg_data else extracted.get("total_amount")
    return extracted.get("vendor_name"), total


def _merge_checklist(pkg_data: dict, intake: dict | None) -> None:
    """Fold the intake's current ticks into the package's stored checklist.

    Packages generated before the checklist existed stay ``None``, and a stored
    snapshot that no longer validates reads as ``None``. When the intake is gone
    or cannot be read, the stored snapshot is returned unchanged.
    """
    stored = pkg_data.get("checklist")
    if stored is None:
        return
    try:
        if not isinstance(stored, list):
            raise TypeError(f"checklist is a {type(stored).__name__}, not a list")
        entries = [ChecklistEntry(**c) for c in stored]
    except (ValidationError, TypeError) as exc:
        # Type only: a validation error's text repeats what the record holds.
        logger.warning("Ignoring unreadable checklist on package %s (%s)", pkg_data.get("id"), type(exc).__name__)
        pkg_data["checklist"] = None
        return
    if intake is None:
        return
    pkg_data["checklist"] = [e.model_dump() for e in package_rules.merge_ticks(entries, intake)]


@router.get("/packages", response_model=PackageListResponse)
async def list_packages(
    page: int = 1,
    per_page: int = 20,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings)
) -> PackageListResponse:
    """List all generated packages with vendor and estimated-total summary fields."""
    base = Path(settings.OUTPUT_DIR)
    packages_dir = base / "packages"
    packages_dir.mkdir(parents=True, exist_ok=True)

    packages: list[PackageResponse] = []
    for pkg_dir in packages_dir.iterdir():
        if not pkg_dir.is_dir() or not identity.package_name(pkg_dir.name):
            continue
        package_file = pkg_dir / "package.json"
        if not package_file.exists():
            continue
        if not identity.package_allowed(pkg_dir.name, user, settings):
            continue
        try:
            pkg_data = json.loads(package_file.read_text())
            intake = _read_intake(pkg_data, base)
            vendor, total = _package_summary(pkg_data, intake, base)
            pkg_data["vendor_name"] = vendor
            pkg_data["total_amount"] = total
            _merge_checklist(pkg_data, intake)
            packages.append(PackageResponse(**pkg_data))
        except (json.JSONDecodeError, KeyError, ValidationError) as e:
            logger.warning("Skipping unreadable package %s (%s)", pkg_dir.name, type(e).__name__)
            continue

    packages.sort(key=lambda x: x.created_at, reverse=True)
    start = (page - 1) * per_page
    end = start + per_page
    return PackageListResponse(
        packages=packages[start:end],
        total=len(packages),
        page=page,
        per_page=per_page,
    )


@router.get("/packages/{package_id}", response_model=PackageResponse)
def get_package(
    package_id: str,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings)
) -> PackageResponse:
    """Get package details."""
    # Not a plain name, or not this person's: the same answer as a package that is not there.
    identity.guard_package(package_id, user, settings, f"Package not found: {package_id}")
    package_dir = Path(settings.OUTPUT_DIR) / "packages" / package_id
    package_file = package_dir / "package.json"

    if not package_file.exists():
        raise HTTPException(status_code=404, detail=f"Package not found: {package_id}")

    with open(package_file, "r") as f:
        pkg_data = json.load(f)

    intake = _read_intake(pkg_data, Path(settings.OUTPUT_DIR))
    vendor, total = _package_summary(pkg_data, intake, Path(settings.OUTPUT_DIR))
    pkg_data["vendor_name"] = vendor
    pkg_data["total_amount"] = total
    _merge_checklist(pkg_data, intake)

    return PackageResponse(**pkg_data)


@router.delete("/packages/{package_id}", response_model=SuccessResponse)
async def delete_package(
    package_id: str,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings)
) -> SuccessResponse:
    """Delete a completed package, its source intake, and the linked quote.

    Cascading cleanup is intentional — once a package is removed the intake
    and the quote it consumed have no other consumers, and leaving them
    behind shows up as ghost rows on the dashboard.

    The cleanup stops where the records stop belonging together: an intake
    that now belongs to someone other than the package's owner stays, and so
    does a quote that was uploaded for a different intake.
    """
    base = Path(settings.OUTPUT_DIR)
    package_dir = base / "packages" / package_id

    # Everything below removes files. An id that could be no package's is not repeated.
    if not identity.package_name(package_id):
        raise HTTPException(status_code=404, detail="Package not found")
    if not _is_package_dir(base, package_id):
        raise HTTPException(status_code=404, detail=f"Package not found: {package_id}")
    identity.guard_package(package_id, user, settings, f"Package not found: {package_id}")

    # Read the package's metadata first to find the linked intake (and via it, the quote).
    pkg_data = identity.package_record(package_id, settings)
    if pkg_data is None and (package_dir / "package.json").exists():
        logger.warning("Couldn't read package.json for %s; deleting dir only", package_id)
    # What a record names becomes file names too: only a plain name is followed.
    intake_id = (pkg_data or {}).get("intake_id")
    if not identity.plain_name(intake_id):
        intake_id = None

    quote_id: str | None = None
    if intake_id:
        intake_data = identity.intake_record(intake_id, settings)
        if intake_data is not None:
            quote_id = intake_data.get("quote_id")
            package_owner, intake_owner = identity.owner_of(pkg_data), identity.owner_of(intake_data)
            if package_owner and intake_owner and package_owner != intake_owner:
                intake_id = None            # the number has changed hands: not this package's intake
        if intake_id and user is not None and not identity.is_admin(user, settings) and (
            intake_data is None or not identity.can_access(intake_data, user, settings)
        ):
            intake_id = None                # not shown to be this person's

    # Remove package directory. A generation still running for it finds it gone and publishes nothing.
    with package_lock(base, package_id):
        shutil.rmtree(package_dir)

    # Remove intake JSON and its estimate.
    if intake_id:
        intake_file = base / "sessions" / f"intake-{intake_id}.json"
        intake_file.unlink(missing_ok=True)
        estimate_store.delete(base, intake_id)
        sourcing_store.delete(base, intake_id)
        preparation_store.delete(base, intake_id)

    # Remove linked quote metadata + the uploaded PDF. The intake's quote_id is
    # text a client can set, so the quote goes only when it is a real quote id
    # and the quote itself says it was uploaded for this intake.
    if intake_id and identity.quote_id_ok(quote_id):
        quote_data = identity.quote_record(quote_id, settings)
        if quote_data is not None and quote_data.get("intake_id") == intake_id:
            upload_path = quote_data.get("upload_path")
            if upload_path and isinstance(upload_path, str):
                Path(upload_path).unlink(missing_ok=True)
            (base / "quote-analysis" / f"{quote_id}.json").unlink(missing_ok=True)

    return SuccessResponse(message=f"Package {package_id} and its source intake/quote deleted")


@router.get("/packages/{package_id}/download")
async def download_package(
    package_id: str,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings)
) -> FileResponse:
    """Download package as ZIP file."""
    identity.guard_package(package_id, user, settings, f"Package ZIP not found: {package_id}")
    package_dir = Path(settings.OUTPUT_DIR) / "packages" / package_id
    zip_path = package_dir / f"{package_id}.zip"

    if not zip_path.exists():
        raise HTTPException(status_code=404, detail=f"Package ZIP not found: {package_id}")

    return FileResponse(
        path=zip_path,
        filename=f"{package_id}.zip",
        media_type="application/zip"
    )
