"""Quote upload and analysis API endpoints."""
import json
import logging
import re
import time
import unicodedata
import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import ValidationError
from pydantic_core import PydanticSerializationError

from app import identity
from app.config import Settings, get_settings
from app.llm import get_llm_provider
from app.log_detail import error_detail
from app.models import (
    ExtractedQuoteBody,
    ExtractedQuoteData,
    QuoteAnalysisRequest,
    QuoteAnalysisResponse,
    QuoteListResponse,
    QuoteUploadResponse,
)

logger = logging.getLogger(__name__)

# What is stored and answered for an analysis that failed: this sentence and the type of the error.
ANALYSIS_FAILED = "The analysis of the quote could not be completed ({kind})."

router = APIRouter()

# The stored upload is named {quote id}-{file name}: 32 characters and a dash go in front.
MAX_UPLOAD_NAME_BYTES = 200


def _upload_name(sent: str | None) -> str:
    """The name to store an upload under: the last part of the name the browser sent.

    A browser may send a whole path, with either kind of separator. Only its
    final component is used, and one that is empty or could not be a file name
    is refused: the upload is never written anywhere but the quotes folder.
    """
    name = re.split(r"[/\\]", sent or "")[-1]
    try:
        too_long = len(name.encode()) > MAX_UPLOAD_NAME_BYTES
    except UnicodeEncodeError:
        too_long = True
    if not name or too_long or any(unicodedata.category(c) == "Cc" for c in name):
        raise HTTPException(status_code=422, detail="That file name cannot be used.")
    return name


def _store_new_quote(content: bytes, filename: str, settings: Settings) -> tuple[str, Path, Path]:
    """Write the upload under a new quote id and claim that id's record. Returns id, upload path, record path.

    Both files are created, never opened over one that is there: should an id
    ever come up twice, the earlier quote and its upload stay as they are and
    another id is drawn.
    """
    upload_dir = Path(settings.UPLOAD_DIR) / "quotes"
    upload_dir.mkdir(parents=True, exist_ok=True)
    metadata_dir = Path(settings.OUTPUT_DIR) / "quote-analysis"
    metadata_dir.mkdir(parents=True, exist_ok=True)
    while True:
        quote_id = uuid.uuid4().hex
        file_path, metadata_file = upload_dir / f"{quote_id}-{filename}", metadata_dir / f"{quote_id}.json"
        # A name that cannot be looked at just now is not free: the request ends, with nothing written.
        if identity.is_taken(file_path) or identity.is_taken(metadata_file):
            continue
        try:
            with open(metadata_file, "x"):
                pass
        except FileExistsError:
            continue
        try:
            with open(file_path, "xb") as f:
                f.write(content)
        except FileExistsError:
            metadata_file.unlink()
            continue
        except BaseException:
            metadata_file.unlink(missing_ok=True)
            file_path.unlink(missing_ok=True)
            raise
        return quote_id, file_path, metadata_file


def _stored_quote(quote_id: str, settings: Settings) -> tuple[Path, dict]:
    """The file of the quote's record, and the record in it.

    "Not found" (404) only when the filesystem says that there is no such
    file. One that cannot be looked at or read just now raises
    ``identity.CannotReadError`` (503): the quote is not said to be
    missing, on any version of Python, and nothing has been written.
    """
    metadata_file = Path(settings.OUTPUT_DIR) / "quote-analysis" / f"{quote_id}.json"
    not_found = HTTPException(status_code=404, detail=f"Quote not found: {quote_id}")
    if not identity.is_there(metadata_file):
        raise not_found
    try:
        text = metadata_file.read_text()
    except (*identity.NOT_THERE, IsADirectoryError):    # gone since it was looked at; a folder is no quote
        raise not_found from None
    except OSError as e:
        raise identity.cannot_read(e) from None
    return metadata_file, json.loads(text)


def _guard(quote_id: str, user: str | None, settings: Settings) -> None:
    """Someone else's quote answers exactly as one that is not there (see identity.guard_intake)."""
    identity.guard_quote(quote_id, user, settings, f"Quote not found: {quote_id}")


@router.post("/quotes/upload", response_model=QuoteUploadResponse)
async def upload_quote(
    file: UploadFile = File(...),
    intake_id: str | None = Form(None),
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings),
) -> QuoteUploadResponse:
    """Upload a vendor quote PDF and persist metadata."""
    if intake_id:
        # With sign-in on, a quote is uploaded for an intake that exists and is the caller's.
        identity.guard_intake(intake_id, user, settings, f"Intake session not found: {intake_id}")
        # A quote left under one of the workflow app's numbers would keep the
        # workflow app from starting it. After the guard: with sign-in on only
        # an administrator gets this far for a number that has no intake.
        sessions_dir = Path(settings.OUTPUT_DIR) / "sessions"
        if identity.reserved_for_service(intake_id, settings) and not identity.is_taken(
            sessions_dir / f"intake-{intake_id}.json"
        ):
            raise HTTPException(status_code=422, detail=identity.RESERVED)
    filename = _upload_name(file.filename)
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported")

    # A quote uploaded for an intake belongs to that intake's owner, whoever
    # uploads it (an administrator helping out, say). Otherwise to the uploader.
    intake = identity.intake_record(intake_id, settings) if intake_id else None
    owner = identity.owner_of(intake) if intake is not None else user

    # Save the PDF under a new id
    content = await file.read()
    quote_id, file_path, metadata_file = _store_new_quote(content, filename, settings)

    # Persist metadata
    now = datetime.now(UTC).isoformat()
    metadata = {
        "quote_id": quote_id,
        "status": "uploaded",
        "intake_id": intake_id,
        "filename": filename,
        "file_size": len(content),
        "uploaded_at": now,
        "upload_path": str(file_path),
        "extracted_data": None,
        "llm_provider": None,
        "processing_time_ms": None,
        "error_message": None,
    }
    if owner:
        metadata["owner_email"] = owner         # as on an intake: written only when there is one
    metadata_file.write_text(json.dumps(metadata, indent=2))

    return QuoteUploadResponse(
        id=quote_id,
        filename=filename,
        file_size=len(content),
        mime_type="application/pdf",
        upload_path=str(file_path),
        status="uploaded",
    )


@router.post("/quotes/{quote_id}/analyze", response_model=QuoteAnalysisResponse)
async def analyze_quote(
    quote_id: str,
    request: QuoteAnalysisRequest | None = None,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings),
) -> QuoteAnalysisResponse:
    """Analyze an uploaded quote and persist the result."""
    _guard(quote_id, user, settings)
    start_time = time.time()

    metadata_file, metadata = _stored_quote(quote_id, settings)

    upload_dir = Path(settings.UPLOAD_DIR) / "quotes"
    quote_files = list(upload_dir.glob(f"{quote_id}-*.pdf"))
    if not quote_files:
        raise HTTPException(status_code=404, detail=f"Quote PDF not found: {quote_id}")
    quote_file = quote_files[0]

    try:
        from pypdf import PdfReader

        reader = PdfReader(str(quote_file))
        text = ""
        for page in reader.pages:
            text += page.extract_text() or ""

        use_llm = request.use_llm if request else True
        if use_llm and (settings.BEDROCK_MODEL_ID or settings.VERTEX_PROJECT_ID):
            llm = get_llm_provider()
            extracted_data = await llm.extract_quote_data(text)
            llm_provider = settings.LLM_PROVIDER
        else:
            extracted_data = extract_with_regex(text)
            llm_provider = None

        processing_time = int((time.time() - start_time) * 1000)

        metadata.update({
            "status": "completed",
            "extracted_data": extracted_data.model_dump(),
            "llm_provider": llm_provider,
            "processing_time_ms": processing_time,
            "error_message": None,
        })
        metadata_file.write_text(json.dumps(metadata, indent=2))

        return QuoteAnalysisResponse(**metadata)

    except Exception as e:
        # Never the error's own text, stored or answered: a provider's error can repeat the
        # quote's text, a model's reply or the address it was sent to. The log has the cause
        # as far as a log may say it.
        logger.warning("The analysis of quote %s could not be completed (%s)", quote_id, error_detail(e))
        processing_time = int((time.time() - start_time) * 1000)
        metadata.update({
            "status": "failed",
            "error_message": ANALYSIS_FAILED.format(kind=type(e).__name__),
            "processing_time_ms": processing_time,
        })
        metadata_file.write_text(json.dumps(metadata, indent=2))
        return QuoteAnalysisResponse(**metadata)


@router.get("/quotes/{quote_id}", response_model=QuoteAnalysisResponse)
async def get_quote(
    quote_id: str,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings),
) -> QuoteAnalysisResponse:
    """Get quote metadata and analysis results (if any)."""
    _guard(quote_id, user, settings)
    _, metadata = _stored_quote(quote_id, settings)
    return QuoteAnalysisResponse(**metadata)


@router.put("/quotes/{quote_id}", response_model=QuoteAnalysisResponse)
async def update_quote(
    quote_id: str,
    extracted_data: ExtractedQuoteBody,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings),
) -> QuoteAnalysisResponse:
    """Overwrite the extracted_data for a quote (manual edit after LLM extraction)."""
    _guard(quote_id, user, settings)
    metadata_file, metadata = _stored_quote(quote_id, settings)
    metadata["extracted_data"] = extracted_data.model_dump()
    metadata["status"] = "completed"
    metadata["error_message"] = None
    metadata_file.write_text(json.dumps(metadata, indent=2))
    return QuoteAnalysisResponse(**metadata)


@router.get("/quotes", response_model=QuoteListResponse)
async def list_quotes(
    intake_id: str,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings),
) -> QuoteListResponse:
    """List quotes for a given intake.

    With sign-in on, the intake must exist and be the caller's. Otherwise the
    answer is an empty list, the same whether the intake is someone else's or
    is not there: quotes outlive a deleted intake, and a 404 for one case only
    would tell which numbers are in use.
    """
    if not identity.intake_allowed(intake_id, user, settings):
        return QuoteListResponse(quotes=[], total=0)
    metadata_dir = Path(settings.OUTPUT_DIR) / "quote-analysis"
    metadata_dir.mkdir(parents=True, exist_ok=True)

    quotes: list[QuoteAnalysisResponse] = []
    for metadata_file in metadata_dir.glob("*.json"):
        try:
            data = json.loads(metadata_file.read_text())
            if data.get("intake_id") != intake_id:
                continue
            # A quote left under this number by an earlier owner is not the present owner's.
            if not identity.can_access(data, user, settings):
                continue
            quote = QuoteAnalysisResponse(**data)
            # One record that cannot be sent (text that is not valid Unicode,
            # stored before bodies were checked for it) must not fail the list.
            quote.model_dump_json().encode()
            quotes.append(quote)
        except (json.JSONDecodeError, KeyError, ValidationError, UnicodeEncodeError, PydanticSerializationError) as e:
            # Type and count only: a validation error's text repeats the quote's content.
            count = e.error_count() if isinstance(e, ValidationError) else 1
            logger.warning(
                "Skipping unreadable quote metadata %s (%s, %d error%s)",
                metadata_file.name, type(e).__name__, count, "" if count == 1 else "s",
            )
            continue

    quotes.sort(key=lambda q: q.uploaded_at or "", reverse=True)
    return QuoteListResponse(quotes=quotes, total=len(quotes))


def extract_with_regex(text: str) -> ExtractedQuoteData:
    """Fallback regex-based extraction."""
    import re

    data = ExtractedQuoteData(raw_text=text[:2000])

    # Extract quote number
    quote_patterns = [
        r'Quote\s*(?:Number|#|No\.?)[:\s]*([A-Z0-9\-]+)',
        r'([A-Z]-\d{6})',
        r'(\d{4}-[A-Z]{2}-\d{2}-\d{2})',
    ]
    for pattern in quote_patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            data.quote_number = match.group(1).strip()
            break

    # Extract total amount
    total_patterns = [
        r'(?:Grand\s+)?Total[:\s]*\$\s*([\d,]+\.?\d*)',
        r'Amount\s+Due[:\s]*\$\s*([\d,]+\.?\d*)',
    ]
    for pattern in total_patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            try:
                data.total_amount = float(match.group(1).replace(',', ''))
                break
            except ValueError:
                pass

    # Extract vendor name
    vendor_match = re.search(r'([A-Z][A-Za-z\s&,\.]+(?:Inc|LLC|Corp|Corporation))', text)
    if vendor_match:
        data.vendor_name = vendor_match.group(1).strip()

    # Extract dates
    date_pattern = r'(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})'
    dates = re.findall(date_pattern, text)
    if dates:
        data.quote_date = dates[0]

    data.confidence_score = 0.5  # Lower confidence for regex

    return data
