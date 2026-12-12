"""Sourcing check endpoints (FAR Part 8 and SAM)."""
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException

from app import identity
from app.api.routes.intake import _intake_response
from app.config import Settings, get_settings
from app.models import IntakeResponse
from app.models.sourcing import (
    CheckResult,
    Decision,
    DecisionRequest,
    Sourcing,
    SourcingResponse,
    SourcingRunRequest,
)
from app.sourcing import rules, sam, service, store, suggest

router = APIRouter()


def _intake(output_dir: Path, intake_id: str) -> dict:
    # One that cannot be read just now is not one that is not there: 503.
    try:
        data = service.read_intake(output_dir, intake_id)
    except OSError as e:
        raise identity.cannot_read(e) from None
    if data is None:
        raise HTTPException(status_code=404, detail=f"Intake session not found: {intake_id}")
    return data


def _guard(intake_id: str, user: str | None, settings: Settings) -> None:
    """Someone else's intake answers exactly as one that is not there (see identity.guard_intake)."""
    identity.guard_intake(intake_id, user, settings, f"Intake session not found: {intake_id}")


def _respond(intake: dict, sourcing: Sourcing) -> SourcingResponse:
    """The answer, from the intake as the request read it before it wrote or started anything.

    Nothing is read here: an error after the write would be said of a
    request that was carried out, and would drop the run it had queued.
    """
    return SourcingResponse(
        **sourcing.model_dump(),
        warnings=rules.warnings(intake, sourcing),
        sam_configured=sam.get_client() is not None,
        suggestion_pending=service.suggestion_pending(intake),
        intake_updated_at=intake.get("updated_at"),
    )


@router.get("/intake/{intake_id}/sourcing", response_model=SourcingResponse)
def get_sourcing(
    intake_id: str, background_tasks: BackgroundTasks,
    user: str | None = Depends(identity.current_user), settings: Settings = Depends(get_settings),
) -> SourcingResponse:
    """The intake's sourcing results. Starts any check that is due."""
    _guard(intake_id, user, settings)
    output_dir = Path(settings.OUTPUT_DIR)
    # Only the reading of the intake is a 503 (see _intake). A stored estimate
    # or sourcing file that cannot be read, and a write that failed, are not
    # caught: a server error, with nothing started.
    intake = _intake(output_dir, intake_id)
    sourcing = service.schedule(background_tasks, output_dir, intake_id, intake=intake)
    return _respond(intake, sourcing)


@router.post("/intake/{intake_id}/sourcing/run", response_model=SourcingResponse, status_code=202)
def run_sourcing(
    intake_id: str,
    request: SourcingRunRequest,
    background_tasks: BackgroundTasks,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings),
) -> SourcingResponse:
    """Check again: all checks with ``force``, or only the given entries."""
    _guard(intake_id, user, settings)
    output_dir = Path(settings.OUTPUT_DIR)
    intake = _intake(output_dir, intake_id)             # as in get_sourcing
    sourcing = service.schedule(
        background_tasks, output_dir, intake_id,
        force=request.force, entry_ids=request.entry_ids, intake=intake,
    )
    return _respond(intake, sourcing)


def _find(sourcing: Sourcing | None, entry_id: str, check: str) -> CheckResult:
    entry = next((e for e in sourcing.entries if e.id == entry_id), None) if sourcing else None
    if entry is None:
        raise HTTPException(status_code=404, detail=f"Sourcing entry not found: {entry_id}")
    if check not in entry.checks:
        raise HTTPException(status_code=404, detail=f"No {check} check on {entry_id}")
    return entry.checks[check]


MAX_COMMENT = 500


def _validate(result: CheckResult, request: DecisionRequest) -> None:
    if result.status != "done" or result.sam is None:
        raise HTTPException(status_code=422, detail="Only a finished check can take a decision.")
    if request.kind == "sam_pick":
        if result.sam.match != "ambiguous":
            raise HTTPException(status_code=422, detail="A pick is only for several possible registrations.")
        if request.uei is not None and request.uei not in {c.uei for c in result.sam.candidates}:
            raise HTTPException(status_code=422, detail="That registration is not one of the candidates.")
    if request.kind == "noted" and result.sam.match != "not_found":
        raise HTTPException(status_code=422, detail="Noted is for a company SAM did not find.")


@router.put("/intake/{intake_id}/sourcing/{entry_id}/{check}/decision", response_model=SourcingResponse)
def set_decision(
    intake_id: str, entry_id: str, check: str, request: DecisionRequest,
    user: str | None = Depends(identity.current_user), settings: Settings = Depends(get_settings),
) -> SourcingResponse:
    _guard(intake_id, user, settings)
    output_dir = Path(settings.OUTPUT_DIR)
    intake = _intake(output_dir, intake_id)
    comment = (request.comment or "").strip() or None
    if comment is not None and len(comment) > MAX_COMMENT:
        raise HTTPException(status_code=422, detail=f"The comment is limited to {MAX_COMMENT} characters.")

    def apply(current: Sourcing | None) -> Sourcing:
        result = _find(current, entry_id, check)
        _validate(result, request)
        result.decision = Decision(
            kind=request.kind, uei=request.uei,
            comment=comment,
            decided_at=datetime.now(UTC).isoformat(),
        )
        return current

    return _respond(intake, store.mutate(output_dir, intake_id, apply))


@router.delete("/intake/{intake_id}/sourcing/{entry_id}/{check}/decision", response_model=SourcingResponse)
def clear_decision(
    intake_id: str, entry_id: str, check: str,
    user: str | None = Depends(identity.current_user), settings: Settings = Depends(get_settings),
) -> SourcingResponse:
    _guard(intake_id, user, settings)
    output_dir = Path(settings.OUTPUT_DIR)
    intake = _intake(output_dir, intake_id)

    def apply(current: Sourcing | None) -> Sourcing:
        _find(current, entry_id, check).decision = None
        return current

    return _respond(intake, store.mutate(output_dir, intake_id, apply))


@router.post("/intake/{intake_id}/sourcing/suggest-fields", response_model=IntakeResponse)
async def suggest_fields(
    intake_id: str,
    user: str | None = Depends(identity.current_user), settings: Settings = Depends(get_settings),
) -> IntakeResponse:
    """Suggest PSC, NAICS and salient characteristics now (an intake without a quote)."""
    _guard(intake_id, user, settings)
    output_dir = Path(settings.OUTPUT_DIR)
    _intake(output_dir, intake_id)
    if suggest.get_provider() is None:
        raise HTTPException(status_code=503, detail="No language model is available to suggest codes.")
    await service.suggest_and_store(output_dir, intake_id)
    return _intake_response(_intake(output_dir, intake_id), output_dir)
