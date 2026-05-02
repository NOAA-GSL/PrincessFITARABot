"""Package generation API endpoints."""
import json
import logging
import zipfile
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Depends, BackgroundTasks
from fastapi.responses import FileResponse
from pydantic import ValidationError
from app.config import get_settings, Settings
from app.models import (
    PackageGenerateRequest,
    PackageResponse,
    PackageListResponse,
    PackageStatus,
    GeneratedDocument,
    SuccessResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/packages/generate", response_model=PackageResponse)
async def generate_package(
    request: PackageGenerateRequest,
    background_tasks: BackgroundTasks,
    settings: Settings = Depends(get_settings)
) -> PackageResponse:
    """Generate a procurement package from intake data."""
    # Load intake data
    sessions_dir = Path(settings.OUTPUT_DIR) / "sessions"
    intake_file = sessions_dir / f"intake-{request.intake_id}.json"

    if not intake_file.exists():
        raise HTTPException(status_code=404, detail=f"Intake not found: {request.intake_id}")

    with open(intake_file, "r") as f:
        intake_data = json.load(f)

    # Create package ID
    package_id = f"pkg-{request.intake_id}"
    now = datetime.utcnow().isoformat()

    # Create package output directory
    output_dir = Path(settings.OUTPUT_DIR) / "packages" / package_id
    output_dir.mkdir(parents=True, exist_ok=True)

    # Create initial package record
    package_data = {
        "id": package_id,
        "intake_id": request.intake_id,
        "requisition_number": intake_data["requisition_number"],
        "procurement_name": intake_data["procurement_name"],
        "status": PackageStatus.GENERATING.value,
        "documents": [],
        "created_at": now,
    }

    # Save package metadata
    package_file = output_dir / "package.json"
    with open(package_file, "w") as f:
        json.dump(package_data, f, indent=2)

    # Queue background generation
    background_tasks.add_task(
        generate_package_documents,
        package_id,
        intake_data,
        output_dir,
        request.include_sole_source,
        request.convert_to_pdf,
        settings,
    )

    return PackageResponse(
        id=package_id,
        intake_id=request.intake_id,
        requisition_number=intake_data["requisition_number"],
        procurement_name=intake_data["procurement_name"],
        status=PackageStatus.GENERATING,
        documents=[],
        created_at=now,
    )


async def generate_package_documents(
    package_id: str,
    intake_data: dict,
    output_dir: Path,
    include_sole_source: bool,
    convert_to_pdf: bool,
    settings: Settings,
) -> None:
    """Background task to generate all package documents."""
    from app.processors.form_filler import NOAAFormFiller

    try:
        # Initialize form filler
        filler = NOAAFormFiller(
            intake_data=intake_data,
            output_dir=output_dir,
            templates_dir=Path(settings.TEMPLATES_DIR),
        )

        documents = []

        # Generate IGCE
        igce_path = filler.fill_igce()
        if igce_path:
            documents.append(create_document_record(igce_path, "IGCE", settings))

        # Generate Statement of Need
        son_path = filler.fill_statement_of_need()
        if son_path:
            documents.append(create_document_record(son_path, "Statement of Need", settings))

        # Generate Brand/Sole Source (if applicable)
        if include_sole_source and intake_data.get("is_sole_source"):
            bss_path = filler.fill_brand_sole_source()
            if bss_path:
                documents.append(create_document_record(bss_path, "Brand/Sole Source", settings))

        # Generate Section 508 Checklist
        s508_path = filler.fill_section_508()
        if s508_path:
            documents.append(create_document_record(s508_path, "Section 508", settings))

        # Generate NOAALink Worksheet
        noaalink_path = filler.fill_noaalink()
        if noaalink_path:
            documents.append(create_document_record(noaalink_path, "NOAALink", settings))

        # Generate FITARA Checklist
        fitara_path = filler.fill_fitara()
        if fitara_path:
            documents.append(create_document_record(fitara_path, "FITARA Checklist", settings))

        # Create package summary
        summary_path = filler.create_package_summary()
        if summary_path:
            documents.append(create_document_record(summary_path, "Package Summary", settings))

        # Create ZIP file
        zip_path = output_dir / f"{package_id}.zip"
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for doc in documents:
                doc_path = Path(doc["download_url"].replace("/api/files/", str(settings.OUTPUT_DIR) + "/"))
                if doc_path.exists():
                    zf.write(doc_path, doc["filename"])

        # Update package metadata
        package_file = output_dir / "package.json"
        with open(package_file, "r") as f:
            package_data = json.load(f)

        package_data["status"] = PackageStatus.COMPLETED.value
        package_data["documents"] = documents
        package_data["completed_at"] = datetime.utcnow().isoformat()
        package_data["download_url"] = f"/api/packages/{package_id}/download"

        with open(package_file, "w") as f:
            json.dump(package_data, f, indent=2)

    except Exception as e:
        # Update status to failed
        package_file = output_dir / "package.json"
        if package_file.exists():
            with open(package_file, "r") as f:
                package_data = json.load(f)
            package_data["status"] = PackageStatus.FAILED.value
            package_data["error"] = str(e)
            with open(package_file, "w") as f:
                json.dump(package_data, f, indent=2)


def create_document_record(file_path: Path, name: str, settings: Settings) -> dict:
    """Create a document record for the response."""
    return {
        "name": name,
        "filename": file_path.name,
        "file_type": file_path.suffix[1:],
        "file_size": file_path.stat().st_size if file_path.exists() else 0,
        "download_url": f"/api/files/{file_path.relative_to(settings.OUTPUT_DIR)}",
        "generated_at": datetime.utcnow().isoformat(),
    }


@router.get("/packages", response_model=PackageListResponse)
async def list_packages(
    page: int = 1,
    per_page: int = 20,
    settings: Settings = Depends(get_settings)
) -> PackageListResponse:
    """List all generated packages with summary fields from linked quotes."""
    base = Path(settings.OUTPUT_DIR)
    packages_dir = base / "packages"
    sessions_dir = base / "sessions"
    quotes_dir = base / "quote-analysis"
    packages_dir.mkdir(parents=True, exist_ok=True)

    def _summary(intake_id: str) -> tuple[Optional[str], Optional[float]]:
        intake_file = sessions_dir / f"intake-{intake_id}.json"
        if not intake_file.exists():
            return None, None
        intake = json.loads(intake_file.read_text())
        quote_id = intake.get("quote_id")
        if not quote_id:
            return None, None
        quote_file = quotes_dir / f"{quote_id}.json"
        if not quote_file.exists():
            return None, None
        extracted = json.loads(quote_file.read_text()).get("extracted_data") or {}
        return extracted.get("vendor_name"), extracted.get("total_amount")

    packages: list[PackageResponse] = []
    for pkg_dir in packages_dir.iterdir():
        if not pkg_dir.is_dir():
            continue
        package_file = pkg_dir / "package.json"
        if not package_file.exists():
            continue
        try:
            pkg_data = json.loads(package_file.read_text())
            vendor, total = _summary(pkg_data["intake_id"])
            pkg_data["vendor_name"] = vendor
            pkg_data["total_amount"] = total
            packages.append(PackageResponse(**pkg_data))
        except (json.JSONDecodeError, KeyError, ValidationError) as e:
            logger.warning("Skipping unreadable package %s: %s", pkg_dir.name, e)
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
async def get_package(
    package_id: str,
    settings: Settings = Depends(get_settings)
) -> PackageResponse:
    """Get package details."""
    package_dir = Path(settings.OUTPUT_DIR) / "packages" / package_id
    package_file = package_dir / "package.json"

    if not package_file.exists():
        raise HTTPException(status_code=404, detail=f"Package not found: {package_id}")

    with open(package_file, "r") as f:
        pkg_data = json.load(f)

    return PackageResponse(**pkg_data)


@router.get("/packages/{package_id}/download")
async def download_package(
    package_id: str,
    settings: Settings = Depends(get_settings)
) -> FileResponse:
    """Download package as ZIP file."""
    package_dir = Path(settings.OUTPUT_DIR) / "packages" / package_id
    zip_path = package_dir / f"{package_id}.zip"

    if not zip_path.exists():
        raise HTTPException(status_code=404, detail=f"Package ZIP not found: {package_id}")

    return FileResponse(
        path=zip_path,
        filename=f"{package_id}.zip",
        media_type="application/zip"
    )
