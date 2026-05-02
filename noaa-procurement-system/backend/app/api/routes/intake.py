"""Intake wizard API endpoints."""
import json
import logging
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Depends
from pydantic import ValidationError
from app import defaults
from app.config import get_settings, Settings
from app.models import (
    IntakeCreate,
    IntakeListResponse,
    IntakeUpdate,
    IntakeResponse,
    IntakeData,
    SuccessResponse,
)

router = APIRouter()
logger = logging.getLogger(__name__)


def get_sessions_dir(settings: Settings = Depends(get_settings)) -> Path:
    """Get sessions directory path."""
    sessions_dir = Path(settings.OUTPUT_DIR) / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    return sessions_dir


def load_intake(intake_id: str, sessions_dir: Path) -> dict:
    """Load intake data from file."""
    intake_file = sessions_dir / f"intake-{intake_id}.json"
    if not intake_file.exists():
        raise HTTPException(status_code=404, detail=f"Intake session not found: {intake_id}")
    with open(intake_file, "r") as f:
        return json.load(f)


def save_intake(intake_id: str, data: dict, sessions_dir: Path) -> None:
    """Save intake data to file."""
    intake_file = sessions_dir / f"intake-{intake_id}.json"
    with open(intake_file, "w") as f:
        json.dump(data, f, indent=2)


@router.get("/intake", response_model=IntakeListResponse)
async def list_intakes(
    page: int = 1,
    per_page: int = 20,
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
            records.append(
                IntakeResponse(
                    id=data["id"],
                    requisition_number=data["requisition_number"],
                    procurement_name=data["procurement_name"],
                    status=data.get("status", "draft"),
                    data=IntakeData(
                        **{k: v for k, v in data.items() if k not in ("id", "status", "created_at", "updated_at")}
                    ),
                    created_at=data["created_at"],
                    updated_at=data["updated_at"],
                )
            )
        except (json.JSONDecodeError, KeyError, ValidationError) as e:
            logger.warning("Skipping unreadable intake %s: %s", intake_file.name, e)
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
async def create_intake(
    request: IntakeCreate,
    settings: Settings = Depends(get_settings)
) -> IntakeResponse:
    """Create a new intake session."""
    sessions_dir = Path(settings.OUTPUT_DIR) / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)

    # Use requisition number as ID (sanitized)
    intake_id = request.requisition_number.replace("/", "-").replace(" ", "-")
    now = datetime.utcnow().isoformat()

    # Initialize intake data with per-team defaults from defaults.json
    tm = defaults.contacts()["task_manager"]
    off = defaults.office()
    intake_data = IntakeData(
        requisition_number=request.requisition_number,
        procurement_name=request.procurement_name,
        contract_type=request.contract_type,
        requirement_type=request.requirement_type,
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

    save_intake(intake_id, session_data, sessions_dir)

    return IntakeResponse(
        id=intake_id,
        requisition_number=request.requisition_number,
        procurement_name=request.procurement_name,
        status="draft",
        data=intake_data,
        created_at=now,
        updated_at=now,
    )


@router.get("/intake/{intake_id}", response_model=IntakeResponse)
async def get_intake(
    intake_id: str,
    settings: Settings = Depends(get_settings)
) -> IntakeResponse:
    """Get intake session data."""
    sessions_dir = Path(settings.OUTPUT_DIR) / "sessions"
    data = load_intake(intake_id, sessions_dir)

    return IntakeResponse(
        id=data["id"],
        requisition_number=data["requisition_number"],
        procurement_name=data["procurement_name"],
        status=data.get("status", "draft"),
        data=IntakeData(**{k: v for k, v in data.items() if k not in ["id", "status", "created_at", "updated_at"]}),
        created_at=data["created_at"],
        updated_at=data["updated_at"],
    )


@router.put("/intake/{intake_id}", response_model=IntakeResponse)
async def update_intake(
    intake_id: str,
    request: IntakeUpdate,
    settings: Settings = Depends(get_settings)
) -> IntakeResponse:
    """Update intake session data."""
    sessions_dir = Path(settings.OUTPUT_DIR) / "sessions"
    data = load_intake(intake_id, sessions_dir)

    # Update with provided fields
    update_data = request.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        if value is not None:
            data[key] = value

    data["updated_at"] = datetime.utcnow().isoformat()

    save_intake(intake_id, data, sessions_dir)

    return IntakeResponse(
        id=data["id"],
        requisition_number=data["requisition_number"],
        procurement_name=data["procurement_name"],
        status=data.get("status", "draft"),
        data=IntakeData(**{k: v for k, v in data.items() if k not in ["id", "status", "created_at", "updated_at"]}),
        created_at=data["created_at"],
        updated_at=data["updated_at"],
    )


@router.delete("/intake/{intake_id}", response_model=SuccessResponse)
async def delete_intake(
    intake_id: str,
    settings: Settings = Depends(get_settings)
) -> SuccessResponse:
    """Delete an intake session."""
    sessions_dir = Path(settings.OUTPUT_DIR) / "sessions"
    intake_file = sessions_dir / f"intake-{intake_id}.json"

    if not intake_file.exists():
        raise HTTPException(status_code=404, detail=f"Intake session not found: {intake_id}")

    intake_file.unlink()

    return SuccessResponse(message=f"Intake session {intake_id} deleted")
