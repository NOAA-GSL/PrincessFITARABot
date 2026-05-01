# PR 1 — Skeleton Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Get the NOAA Procurement frontend building and runnable end-to-end with a working Dashboard, while landing the backend additions and frontend type alignment that the rest of the work depends on.

**Architecture:** Frontend types/index.ts is rewritten to mirror the backend Pydantic models. Two new backend additions (`GET /intake` list, `GET /packages` summary fields). Frontend gets a Layout shell, react-query setup, react-hot-toast, vitest+RTL+MSW test infrastructure, UI primitive components, and a real Dashboard backed by the backend. Other pages land as one-line stubs so all routes resolve.

**Tech Stack:** React 18 + Vite + TypeScript + Tailwind, react-router-dom v6, @tanstack/react-query v5, react-hook-form (added in PR 2 — not this PR), react-hot-toast, Vitest + @testing-library/react + MSW. Backend: FastAPI + Pydantic, pytest + pytest-asyncio.

**Spec reference:** `docs/superpowers/specs/2026-05-01-frontend-pages-design.md`

**Working directory note:** All paths below are relative to the repo root `/root/noaaProcurement`.

---

## File Structure

### Backend changes

**Modify:**
- `noaa-procurement-system/backend/app/models/intake.py` — add `IntakeListResponse` model
- `noaa-procurement-system/backend/app/models/package.py` — add summary fields to `PackageResponse`
- `noaa-procurement-system/backend/app/models/__init__.py` — export new model
- `noaa-procurement-system/backend/app/api/routes/intake.py` — add `GET /intake` list endpoint
- `noaa-procurement-system/backend/app/api/routes/packages.py` — extend list endpoint with quote summary join

**Create:**
- `noaa-procurement-system/backend/tests/__init__.py`
- `noaa-procurement-system/backend/tests/conftest.py` — pytest fixtures (TestClient, temp output dir)
- `noaa-procurement-system/backend/tests/test_api/__init__.py`
- `noaa-procurement-system/backend/tests/test_api/test_intake_list.py`
- `noaa-procurement-system/backend/tests/test_api/test_packages_summary.py`

### Frontend changes

**Modify:**
- `noaa-procurement-system/frontend/tsconfig.json` — add `vite/client` types
- `noaa-procurement-system/frontend/package.json` — add deps
- `noaa-procurement-system/frontend/vite.config.ts` — add Vitest config
- `noaa-procurement-system/frontend/src/types/index.ts` — full rewrite to mirror backend
- `noaa-procurement-system/frontend/src/api/intake.ts` — type updates + envelope unwrap on list
- `noaa-procurement-system/frontend/src/api/packages.ts` — envelope unwrap on list
- `noaa-procurement-system/frontend/src/api/quotes.ts` — type updates
- `noaa-procurement-system/frontend/src/api/client.ts` — fix `import.meta.env` typing
- `noaa-procurement-system/frontend/src/components/layout/Header.tsx` — trim to logo + "+ New" CTA
- `noaa-procurement-system/frontend/src/components/layout/Sidebar.tsx` — remove `/templates`, gate `/packages` behind PR 3 flag
- `noaa-procurement-system/frontend/src/main.tsx` — wrap with QueryClientProvider + Toaster
- `noaa-procurement-system/frontend/src/App.tsx` — wire all routes including stubs

**Create:**
- `noaa-procurement-system/frontend/src/lib/queryClient.ts`
- `noaa-procurement-system/frontend/src/lib/format.ts` — currency/date helpers
- `noaa-procurement-system/frontend/src/lib/toast.ts` — typed wrapper around react-hot-toast
- `noaa-procurement-system/frontend/src/components/ui/Button.tsx`
- `noaa-procurement-system/frontend/src/components/ui/Card.tsx`
- `noaa-procurement-system/frontend/src/components/ui/Badge.tsx`
- `noaa-procurement-system/frontend/src/components/ui/Spinner.tsx`
- `noaa-procurement-system/frontend/src/components/ui/Skeleton.tsx`
- `noaa-procurement-system/frontend/src/components/ui/EmptyState.tsx`
- `noaa-procurement-system/frontend/src/components/layout/Layout.tsx`
- `noaa-procurement-system/frontend/src/hooks/useIntakes.ts`
- `noaa-procurement-system/frontend/src/hooks/usePackages.ts`
- `noaa-procurement-system/frontend/src/pages/Dashboard.tsx`
- `noaa-procurement-system/frontend/src/pages/NewProcurement.tsx` (stub)
- `noaa-procurement-system/frontend/src/pages/PackageDetails.tsx` (stub)
- `noaa-procurement-system/frontend/src/pages/Packages.tsx` (stub)
- `noaa-procurement-system/frontend/src/pages/Settings.tsx` (stub)
- `noaa-procurement-system/frontend/tests/setup.ts`
- `noaa-procurement-system/frontend/tests/lib/format.test.ts`
- `noaa-procurement-system/frontend/tests/components/ui/Badge.test.tsx`
- `noaa-procurement-system/frontend/tests/pages/Dashboard.test.tsx`
- `noaa-procurement-system/frontend/tests/mocks/server.ts` — MSW server setup
- `noaa-procurement-system/frontend/tests/mocks/handlers.ts` — default MSW handlers

---

## Tasks

### Task 1 — Backend: pytest scaffold

**Files:**
- Create: `noaa-procurement-system/backend/tests/__init__.py`
- Create: `noaa-procurement-system/backend/tests/test_api/__init__.py`
- Create: `noaa-procurement-system/backend/tests/conftest.py`
- Create: `noaa-procurement-system/backend/tests/test_api/test_smoke.py`

- [ ] **Step 1: Create empty `__init__.py` files**

```bash
cd noaa-procurement-system/backend
touch tests/__init__.py tests/test_api/__init__.py
```

- [ ] **Step 2: Create `tests/conftest.py`**

```python
"""Shared pytest fixtures."""
import shutil
from pathlib import Path
from typing import Generator

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app


@pytest.fixture
def temp_output_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path, None, None]:
    """Override the OUTPUT_DIR setting to a temp dir for the duration of one test."""
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    (output_dir / "sessions").mkdir()
    (output_dir / "packages").mkdir()
    (output_dir / "uploads").mkdir()

    settings = get_settings()
    monkeypatch.setattr(settings, "OUTPUT_DIR", str(output_dir))
    yield output_dir
    shutil.rmtree(output_dir, ignore_errors=True)


@pytest.fixture
def client(temp_output_dir: Path) -> TestClient:
    """FastAPI TestClient that uses the temp output dir."""
    return TestClient(app)
```

- [ ] **Step 3: Create `tests/test_api/test_smoke.py`**

```python
"""Smoke test confirming the test scaffold works."""
from fastapi.testclient import TestClient


def test_health_endpoint(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
```

- [ ] **Step 4: Run the smoke test**

Run: `cd noaa-procurement-system/backend && pytest tests/test_api/test_smoke.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
cd /root/noaaProcurement
git add noaa-procurement-system/backend/tests/
git commit -m "Add pytest scaffold for backend tests

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

### Task 2 — Backend: `IntakeListResponse` model

**Files:**
- Modify: `noaa-procurement-system/backend/app/models/intake.py` (append to end)
- Modify: `noaa-procurement-system/backend/app/models/__init__.py`

- [ ] **Step 1: Append `IntakeListResponse` to `app/models/intake.py`**

Add at the bottom of the file:

```python
class IntakeListResponse(BaseModel):
    """Response model for listing intakes."""
    intakes: List[IntakeResponse]
    total: int
    page: int = 1
    per_page: int = 20
```

- [ ] **Step 2: Export from `app/models/__init__.py`**

Read the file first, then add `IntakeListResponse` to the import list and `__all__` if it exists. The module re-exports models from `intake.py`/`quote.py`/`package.py`/`responses.py`.

- [ ] **Step 3: Verify import works**

Run: `cd noaa-procurement-system/backend && python -c "from app.models import IntakeListResponse; print(IntakeListResponse.model_json_schema())"`
Expected: prints JSON schema, no ImportError.

- [ ] **Step 4: Commit**

```bash
cd /root/noaaProcurement
git add noaa-procurement-system/backend/app/models/
git commit -m "Add IntakeListResponse model

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

### Task 3 — Backend: `GET /intake` list endpoint (TDD)

**Files:**
- Create: `noaa-procurement-system/backend/tests/test_api/test_intake_list.py`
- Modify: `noaa-procurement-system/backend/app/api/routes/intake.py`

- [ ] **Step 1: Write failing test**

Create `noaa-procurement-system/backend/tests/test_api/test_intake_list.py`:

```python
"""Tests for GET /api/intake (list)."""
import json
from pathlib import Path

from fastapi.testclient import TestClient


def _write_intake(output_dir: Path, intake_id: str, name: str, updated_at: str) -> None:
    """Helper to drop an intake JSON file directly into the sessions dir."""
    sessions_dir = output_dir / "sessions"
    sessions_dir.mkdir(exist_ok=True)
    payload = {
        "id": intake_id,
        "status": "draft",
        "created_at": updated_at,
        "updated_at": updated_at,
        "requisition_number": intake_id,
        "procurement_name": name,
        "contract_type": "FFP",
        "requirement_type": "IT",
    }
    (sessions_dir / f"intake-{intake_id}.json").write_text(json.dumps(payload))


def test_list_returns_empty_envelope_when_no_intakes(client: TestClient, temp_output_dir: Path) -> None:
    response = client.get("/api/intake")
    assert response.status_code == 200
    body = response.json()
    assert body == {"intakes": [], "total": 0, "page": 1, "per_page": 20}


def test_list_returns_intakes_sorted_by_updated_desc(client: TestClient, temp_output_dir: Path) -> None:
    _write_intake(temp_output_dir, "PR-001", "Older", "2026-01-01T00:00:00")
    _write_intake(temp_output_dir, "PR-002", "Newer", "2026-02-01T00:00:00")
    _write_intake(temp_output_dir, "PR-003", "Newest", "2026-03-01T00:00:00")

    response = client.get("/api/intake")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3
    assert [i["requisition_number"] for i in body["intakes"]] == ["PR-003", "PR-002", "PR-001"]


def test_list_paginates(client: TestClient, temp_output_dir: Path) -> None:
    for i in range(25):
        _write_intake(temp_output_dir, f"PR-{i:03d}", f"Intake {i}", f"2026-01-{i+1:02d}T00:00:00")

    response = client.get("/api/intake?page=2&per_page=10")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 25
    assert body["page"] == 2
    assert body["per_page"] == 10
    assert len(body["intakes"]) == 10
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd noaa-procurement-system/backend && pytest tests/test_api/test_intake_list.py -v`
Expected: FAIL with 405 Method Not Allowed (no GET /intake handler).

- [ ] **Step 3: Implement endpoint**

In `noaa-procurement-system/backend/app/api/routes/intake.py`, add this handler immediately AFTER the imports/`router = APIRouter()` line and BEFORE the existing `@router.post("/intake", ...)` handler:

```python
from app.models import IntakeListResponse  # add to existing model imports if missing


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

    records.sort(key=lambda r: r.updated_at, reverse=True)
    start = (page - 1) * per_page
    end = start + per_page
    return IntakeListResponse(
        intakes=records[start:end],
        total=len(records),
        page=page,
        per_page=per_page,
    )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd noaa-procurement-system/backend && pytest tests/test_api/test_intake_list.py -v`
Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
cd /root/noaaProcurement
git add noaa-procurement-system/backend/app/api/routes/intake.py noaa-procurement-system/backend/tests/test_api/test_intake_list.py
git commit -m "Add GET /api/intake list endpoint

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

### Task 4 — Backend: Package summary fields + extend list endpoint (TDD)

**Files:**
- Modify: `noaa-procurement-system/backend/app/models/package.py`
- Modify: `noaa-procurement-system/backend/app/api/routes/packages.py`
- Create: `noaa-procurement-system/backend/tests/test_api/test_packages_summary.py`

- [ ] **Step 1: Add optional summary fields to `PackageResponse`**

In `noaa-procurement-system/backend/app/models/package.py`, add two fields to the `PackageResponse` class (anywhere among the existing fields, before `class Config` if any):

```python
    # Summary fields populated by the list endpoint from the linked intake's quote
    vendor_name: Optional[str] = None
    total_amount: Optional[float] = None
```

- [ ] **Step 2: Write failing test**

Create `noaa-procurement-system/backend/tests/test_api/test_packages_summary.py`:

```python
"""Tests for the GET /api/packages summary fields."""
import json
from pathlib import Path

from fastapi.testclient import TestClient


def _write_intake_with_quote(output_dir: Path, intake_id: str, quote_id: str) -> None:
    intake = {
        "id": intake_id,
        "status": "draft",
        "created_at": "2026-04-01T00:00:00",
        "updated_at": "2026-04-01T00:00:00",
        "requisition_number": intake_id,
        "procurement_name": "Test procurement",
        "contract_type": "FFP",
        "requirement_type": "IT",
        "quote_id": quote_id,
    }
    (output_dir / "sessions" / f"intake-{intake_id}.json").write_text(json.dumps(intake))

    quote = {
        "id": quote_id,
        "filename": "vendor.pdf",
        "intake_id": intake_id,
        "extracted_data": {
            "vendor_name": "Acme Corp",
            "total_amount": 12345.67,
            "line_items": [],
            "currency": "USD",
            "confidence_score": 0.9,
        },
    }
    quotes_dir = output_dir / "uploads"
    quotes_dir.mkdir(exist_ok=True)
    (quotes_dir / f"quote-{quote_id}.json").write_text(json.dumps(quote))


def _write_package(output_dir: Path, package_id: str, intake_id: str) -> None:
    pkg_dir = output_dir / "packages" / package_id
    pkg_dir.mkdir(parents=True, exist_ok=True)
    (pkg_dir / "package.json").write_text(json.dumps({
        "id": package_id,
        "intake_id": intake_id,
        "requisition_number": intake_id,
        "procurement_name": "Test procurement",
        "status": "completed",
        "documents": [],
        "created_at": "2026-04-02T00:00:00",
    }))


def test_list_packages_includes_vendor_and_total_from_linked_quote(client: TestClient, temp_output_dir: Path) -> None:
    _write_intake_with_quote(temp_output_dir, "PR-100", "q-abc")
    _write_package(temp_output_dir, "pkg-PR-100", "PR-100")

    response = client.get("/api/packages")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    pkg = body["packages"][0]
    assert pkg["vendor_name"] == "Acme Corp"
    assert pkg["total_amount"] == 12345.67


def test_list_packages_handles_missing_quote_gracefully(client: TestClient, temp_output_dir: Path) -> None:
    intake = {
        "id": "PR-200", "status": "draft",
        "created_at": "2026-04-01T00:00:00", "updated_at": "2026-04-01T00:00:00",
        "requisition_number": "PR-200", "procurement_name": "No quote",
        "contract_type": "FFP", "requirement_type": "IT",
    }
    (temp_output_dir / "sessions" / "intake-PR-200.json").write_text(json.dumps(intake))
    _write_package(temp_output_dir, "pkg-PR-200", "PR-200")

    response = client.get("/api/packages")
    assert response.status_code == 200
    pkg = response.json()["packages"][0]
    assert pkg["vendor_name"] is None
    assert pkg["total_amount"] is None
```

- [ ] **Step 3: Run test to verify it fails**

Run: `cd noaa-procurement-system/backend && pytest tests/test_api/test_packages_summary.py -v`
Expected: FAIL — `vendor_name` and `total_amount` are `None` because the list handler doesn't populate them.

- [ ] **Step 4: Modify `list_packages` in `app/api/routes/packages.py`**

Replace the body of the `list_packages` function with the version below (which loads the linked intake → quote and populates summary fields):

```python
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
    quotes_dir = base / "uploads"
    packages_dir.mkdir(parents=True, exist_ok=True)

    def _summary(intake_id: str) -> tuple[Optional[str], Optional[float]]:
        intake_file = sessions_dir / f"intake-{intake_id}.json"
        if not intake_file.exists():
            return None, None
        intake = json.loads(intake_file.read_text())
        quote_id = intake.get("quote_id")
        if not quote_id:
            return None, None
        quote_file = quotes_dir / f"quote-{quote_id}.json"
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
        pkg_data = json.loads(package_file.read_text())
        vendor, total = _summary(pkg_data["intake_id"])
        pkg_data["vendor_name"] = vendor
        pkg_data["total_amount"] = total
        packages.append(PackageResponse(**pkg_data))

    packages.sort(key=lambda x: x.created_at, reverse=True)
    start = (page - 1) * per_page
    end = start + per_page
    return PackageListResponse(
        packages=packages[start:end],
        total=len(packages),
        page=page,
        per_page=per_page,
    )
```

Also add `from typing import Optional` at the top of the file if not already present.

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd noaa-procurement-system/backend && pytest tests/test_api/ -v`
Expected: all tests pass (smoke + intake list + packages summary).

- [ ] **Step 6: Commit**

```bash
cd /root/noaaProcurement
git add noaa-procurement-system/backend/app/models/package.py noaa-procurement-system/backend/app/api/routes/packages.py noaa-procurement-system/backend/tests/test_api/test_packages_summary.py
git commit -m "Add vendor/total summary fields to GET /api/packages

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

### Task 5 — Frontend: type rewrite

**Files:**
- Modify: `noaa-procurement-system/frontend/src/types/index.ts` (full replace)

- [ ] **Step 1: Replace contents of `src/types/index.ts`**

Use the `Write` tool with the entire content below (after reading the file once to satisfy the tool's read-first requirement):

```typescript
// Generated to mirror the backend Pydantic models in
// noaa-procurement-system/backend/app/models/.
// Keep in sync with backend changes.

export type ContractType = 'FFP' | 'CPFF' | 'TM';
export type RequirementType = 'IT' | 'Services' | 'Supplies';

export type IntakeStatus = 'draft' | 'complete' | 'generated';

export interface IntakeData {
  // Required (set on create)
  requisition_number: string;
  procurement_name: string;
  contract_type: ContractType;
  requirement_type: RequirementType;

  // Wizard progress (added by PR 2)
  current_step?: number;

  // Contact information
  contact_name?: string | null;
  contact_phone?: string | null;
  contact_email?: string | null;
  office?: string | null;
  field_delegate?: string | null;

  // Quote reference
  quote_file?: string | null;
  quote_id?: string | null;

  // Period of performance
  base_year_start?: string | null;
  base_year_end?: string | null;
  option_years?: number | null;

  // Cost
  estimated_value?: string | null;
  delivery_schedule?: string | null;

  // Compliance
  is_it_purchase?: boolean | null;
  section_508_applicable?: boolean | null;
  ict_item_name?: string | null;
  system_name?: string | null;
  faaps_number?: string | null;
  itia_number?: string | null;
  fisma_id?: string | null;

  // Time
  time_constraint?: string | null;

  // Renewal/Sole source
  is_renewal?: boolean | null;
  is_sole_source?: boolean | null;
  sole_source_rationale_type?: string | null;
  sole_source_rationale?: string | null;

  // Generated content
  purpose?: string | null;
  background?: string | null;
  technical_specifications?: string | null;
  special_requirements?: string | null;
  basis_of_estimate?: string | null;

  // FITARA-specific
  existing_itia_number?: string | null;
  itia_expiration_date?: string | null;
  itia_approved_limit?: string | null;
  federal_acquisition_cert?: string | null;
  ecpic_business_case?: string | null;
  non_it_description?: string | null;
  it_description?: string | null;
  mission_purpose?: string | null;
  life_cycle_it_total?: string | null;
  life_cycle_non_it_total?: string | null;
  acquisition_strategy?: string | null;
  requires_new_fisma?: boolean | null;
  it_cost_breakdown?: string | null;
  shared_service?: string | null;
  fitara_comment?: string | null;
  ird_number?: string | null;
}

export interface IntakeResponse {
  id: string;
  requisition_number: string;
  procurement_name: string;
  status: string; // backend free-form string today; "draft" | "complete" | "generated"
  data: IntakeData;
  created_at: string;
  updated_at: string;
}

export interface IntakeListResponse {
  intakes: IntakeResponse[];
  total: number;
  page: number;
  per_page: number;
}

// Quote types ----------------------------------------------------------------

export interface LineItem {
  description: string;
  quantity: number;
  unit_price: number;
  total: number;
  part_number?: string | null;
}

export interface ExtractedQuoteData {
  quote_number?: string | null;
  vendor_name?: string | null;
  product_name?: string | null;
  product_description?: string | null;
  quote_date?: string | null;
  valid_until?: string | null;
  total_amount?: number | null;
  currency: string;
  line_items: LineItem[];
  period_start?: string | null;
  period_end?: string | null;
  terms_and_conditions?: string | null;
  confidence_score: number;
  raw_text?: string | null;
}

export interface QuoteUploadResponse {
  id: string;
  filename: string;
  file_size: number;
  mime_type: string;
  upload_path: string;
  status: string; // "uploaded" | "analyzing" | "analyzed" | "error"
}

export interface QuoteAnalysisResponse {
  quote_id: string;
  status: string; // "analyzing" | "completed" | "failed"
  extracted_data?: ExtractedQuoteData | null;
  llm_provider?: string | null;
  processing_time_ms?: number | null;
  error_message?: string | null;
}

// Package types --------------------------------------------------------------

export type PackageStatus =
  | 'pending'
  | 'generating'
  | 'completed'
  | 'failed'
  | 'validated';

export interface GeneratedDocument {
  name: string;
  filename: string;
  file_type: string; // "xlsx" | "docx" | "pdf" | "md"
  file_size: number;
  download_url: string;
  generated_at: string;
}

export interface PackageGenerateRequest {
  intake_id: string;
  include_sole_source?: boolean;
  convert_to_pdf?: boolean;
}

export interface PackageResponse {
  id: string;
  intake_id: string;
  requisition_number: string;
  procurement_name: string;
  status: PackageStatus;
  documents: GeneratedDocument[];
  validation_passed?: boolean | null;
  validation_issues: string[];
  validation_warnings: string[];
  created_at: string;
  completed_at?: string | null;
  download_url?: string | null;

  // Summary fields populated by GET /packages from the linked quote
  vendor_name?: string | null;
  total_amount?: number | null;
}

export interface PackageListResponse {
  packages: PackageResponse[];
  total: number;
  page: number;
  per_page: number;
}
```

- [ ] **Step 2: Verify TypeScript still parses (will fail in code that imported old names — that's expected and gets fixed in Tasks 6, 7)**

Don't run `npm run build` yet — API client files still reference the old types. Move to the next task.

- [ ] **Step 3: Commit**

```bash
cd /root/noaaProcurement
git add noaa-procurement-system/frontend/src/types/index.ts
git commit -m "Rewrite frontend types to mirror backend Pydantic models

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

### Task 6 — Frontend: API client updates (intake)

**Files:**
- Modify: `noaa-procurement-system/frontend/src/api/intake.ts` (full replace)

- [ ] **Step 1: Read existing file to satisfy Edit tool**

Use Read on `noaa-procurement-system/frontend/src/api/intake.ts`.

- [ ] **Step 2: Replace contents**

```typescript
import apiClient from './client';
import type { IntakeData, IntakeResponse, IntakeListResponse, ContractType, RequirementType } from '@/types';

export interface CreateIntakeRequest {
  requisition_number: string;
  procurement_name: string;
  contract_type?: ContractType;
  requirement_type?: RequirementType;
}

export type UpdateIntakeRequest = Partial<IntakeData>;

export const intakeApi = {
  create: async (data: CreateIntakeRequest): Promise<IntakeResponse> => {
    const response = await apiClient.post<IntakeResponse>('/intake', data);
    return response.data;
  },

  getById: async (id: string): Promise<IntakeResponse> => {
    const response = await apiClient.get<IntakeResponse>(`/intake/${id}`);
    return response.data;
  },

  update: async (id: string, data: UpdateIntakeRequest): Promise<IntakeResponse> => {
    const response = await apiClient.put<IntakeResponse>(`/intake/${id}`, data);
    return response.data;
  },

  delete: async (id: string): Promise<void> => {
    await apiClient.delete(`/intake/${id}`);
  },

  list: async (page = 1, perPage = 50): Promise<IntakeResponse[]> => {
    const response = await apiClient.get<IntakeListResponse>('/intake', {
      params: { page, per_page: perPage },
    });
    return response.data.intakes;
  },
};

export default intakeApi;
```

- [ ] **Step 3: Commit**

```bash
cd /root/noaaProcurement
git add noaa-procurement-system/frontend/src/api/intake.ts
git commit -m "Update intake API client for backend-aligned types and list envelope

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

### Task 7 — Frontend: API client updates (packages and quotes)

**Files:**
- Modify: `noaa-procurement-system/frontend/src/api/packages.ts`
- Modify: `noaa-procurement-system/frontend/src/api/quotes.ts`

- [ ] **Step 1: Read existing files**

Use Read on both files.

- [ ] **Step 2: Replace `src/api/packages.ts`**

```typescript
import apiClient from './client';
import type { PackageResponse, PackageListResponse, PackageGenerateRequest } from '@/types';

export const packagesApi = {
  generate: async (request: PackageGenerateRequest): Promise<PackageResponse> => {
    const response = await apiClient.post<PackageResponse>('/packages/generate', request);
    return response.data;
  },

  getById: async (packageId: string): Promise<PackageResponse> => {
    const response = await apiClient.get<PackageResponse>(`/packages/${packageId}`);
    return response.data;
  },

  list: async (page = 1, perPage = 50): Promise<PackageResponse[]> => {
    const response = await apiClient.get<PackageListResponse>('/packages', {
      params: { page, per_page: perPage },
    });
    return response.data.packages;
  },

  download: async (packageId: string): Promise<Blob> => {
    const response = await apiClient.get(`/packages/${packageId}/download`, {
      responseType: 'blob',
    });
    return response.data;
  },

  downloadAndSave: async (packageId: string, filename?: string): Promise<void> => {
    const blob = await packagesApi.download(packageId);
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename || `procurement-package-${packageId}.zip`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.URL.revokeObjectURL(url);
  },
};

export default packagesApi;
```

- [ ] **Step 3: Replace `src/api/quotes.ts`**

```typescript
import apiClient from './client';
import type { QuoteUploadResponse, QuoteAnalysisResponse } from '@/types';

export const quotesApi = {
  upload: async (file: File, intakeId?: string): Promise<QuoteUploadResponse> => {
    const formData = new FormData();
    formData.append('file', file);
    if (intakeId) formData.append('intake_id', intakeId);

    const response = await apiClient.post<QuoteUploadResponse>('/quotes/upload', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
    return response.data;
  },

  analyze: async (quoteId: string): Promise<QuoteAnalysisResponse> => {
    const response = await apiClient.post<QuoteAnalysisResponse>(`/quotes/${quoteId}/analyze`);
    return response.data;
  },

  getById: async (quoteId: string): Promise<QuoteAnalysisResponse> => {
    const response = await apiClient.get<QuoteAnalysisResponse>(`/quotes/${quoteId}`);
    return response.data;
  },
};

export default quotesApi;
```

- [ ] **Step 4: Commit**

```bash
cd /root/noaaProcurement
git add noaa-procurement-system/frontend/src/api/packages.ts noaa-procurement-system/frontend/src/api/quotes.ts
git commit -m "Update packages/quotes API clients for backend-aligned types

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

### Task 8 — Frontend: tsconfig fix + dependencies

**Files:**
- Modify: `noaa-procurement-system/frontend/tsconfig.json`
- Modify: `noaa-procurement-system/frontend/package.json`

- [ ] **Step 1: Add `vite/client` types to tsconfig**

In `noaa-procurement-system/frontend/tsconfig.json`, add `"types": ["vite/client"]` inside `compilerOptions` (after `"strict": true,` is fine):

Use Edit on the file. Find:
```
    "strict": true,
    "noUnusedLocals": true,
```
Replace with:
```
    "strict": true,
    "types": ["vite/client"],
    "noUnusedLocals": true,
```

- [ ] **Step 2: Add runtime + dev dependencies to `package.json`**

Use Edit. Find the `"dependencies"` and `"devDependencies"` blocks and add:

In `dependencies`, add `"react-hot-toast": "^2.4.1"`.

In `devDependencies`, add:
```json
    "vitest": "^1.6.0",
    "@vitest/ui": "^1.6.0",
    "jsdom": "^24.0.0",
    "@testing-library/react": "^14.2.0",
    "@testing-library/jest-dom": "^6.4.0",
    "@testing-library/user-event": "^14.5.0",
    "msw": "^2.2.0",
    "@types/node": "^20.11.0"
```

Also add a test script to the `scripts` section: `"test": "vitest",` and `"test:run": "vitest run"`.

- [ ] **Step 3: Install**

Run: `cd noaa-procurement-system/frontend && npm install`
Expected: completes without errors. Note: this generates a `package-lock.json` if one doesn't exist; that's fine and gets committed.

- [ ] **Step 4: Commit**

```bash
cd /root/noaaProcurement
git add noaa-procurement-system/frontend/tsconfig.json noaa-procurement-system/frontend/package.json noaa-procurement-system/frontend/package-lock.json
git commit -m "Add test infrastructure (vitest+RTL+MSW), react-hot-toast, vite/client types

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

### Task 9 — Frontend: Vitest config + test setup

**Files:**
- Modify: `noaa-procurement-system/frontend/vite.config.ts`
- Create: `noaa-procurement-system/frontend/tests/setup.ts`
- Create: `noaa-procurement-system/frontend/tests/mocks/handlers.ts`
- Create: `noaa-procurement-system/frontend/tests/mocks/server.ts`

- [ ] **Step 1: Replace `vite.config.ts`**

Read first, then write:

```typescript
/// <reference types="vitest" />
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import path from 'path';

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    port: 3000,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    sourcemap: true,
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./tests/setup.ts'],
    css: false,
  },
});
```

- [ ] **Step 2: Create `tests/setup.ts`**

```typescript
import '@testing-library/jest-dom';
import { afterAll, afterEach, beforeAll } from 'vitest';
import { server } from './mocks/server';

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());
```

- [ ] **Step 3: Create `tests/mocks/handlers.ts`**

```typescript
import { http, HttpResponse } from 'msw';

const API = 'http://localhost/api';

export const handlers = [
  http.get(`${API}/intake`, () =>
    HttpResponse.json({ intakes: [], total: 0, page: 1, per_page: 20 })
  ),
  http.get(`${API}/packages`, () =>
    HttpResponse.json({ packages: [], total: 0, page: 1, per_page: 20 })
  ),
];
```

- [ ] **Step 4: Create `tests/mocks/server.ts`**

```typescript
import { setupServer } from 'msw/node';
import { handlers } from './handlers';

export const server = setupServer(...handlers);
```

- [ ] **Step 5: Smoke-test the test runner**

Create `noaa-procurement-system/frontend/tests/smoke.test.ts`:

```typescript
import { describe, expect, it } from 'vitest';

describe('smoke', () => {
  it('runs', () => {
    expect(1 + 1).toBe(2);
  });
});
```

Run: `cd noaa-procurement-system/frontend && npm run test:run`
Expected: 1 passed.

Then DELETE the smoke file:
```bash
rm noaa-procurement-system/frontend/tests/smoke.test.ts
```

- [ ] **Step 6: Commit**

```bash
cd /root/noaaProcurement
git add noaa-procurement-system/frontend/vite.config.ts noaa-procurement-system/frontend/tests/
git commit -m "Configure Vitest with jsdom and MSW

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

### Task 10 — Frontend: format helpers (TDD)

**Files:**
- Create: `noaa-procurement-system/frontend/src/lib/format.ts`
- Create: `noaa-procurement-system/frontend/tests/lib/format.test.ts`

- [ ] **Step 1: Write failing tests**

Create `noaa-procurement-system/frontend/tests/lib/format.test.ts`:

```typescript
import { describe, expect, it } from 'vitest';
import { formatCurrency, formatDate } from '@/lib/format';

describe('formatCurrency', () => {
  it('formats whole-dollar values', () => {
    expect(formatCurrency(1234)).toBe('$1,234.00');
  });
  it('formats sub-dollar values', () => {
    expect(formatCurrency(0.5)).toBe('$0.50');
  });
  it('returns em-dash for null', () => {
    expect(formatCurrency(null)).toBe('—');
  });
  it('returns em-dash for undefined', () => {
    expect(formatCurrency(undefined)).toBe('—');
  });
});

describe('formatDate', () => {
  it('formats ISO timestamps to MMM D, YYYY', () => {
    expect(formatDate('2026-04-15T12:00:00Z')).toBe('Apr 15, 2026');
  });
  it('returns em-dash for null', () => {
    expect(formatDate(null)).toBe('—');
  });
  it('returns em-dash for empty string', () => {
    expect(formatDate('')).toBe('—');
  });
});
```

- [ ] **Step 2: Run tests to verify failure**

Run: `cd noaa-procurement-system/frontend && npm run test:run -- format`
Expected: FAIL — module `@/lib/format` not found.

- [ ] **Step 3: Implement `src/lib/format.ts`**

```typescript
export function formatCurrency(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—';
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
  }).format(value);
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return '—';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return '—';
  return d.toLocaleDateString('en-US', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  });
}
```

- [ ] **Step 4: Run tests to verify pass**

Run: `cd noaa-procurement-system/frontend && npm run test:run -- format`
Expected: 7 passed.

- [ ] **Step 5: Commit**

```bash
cd /root/noaaProcurement
git add noaa-procurement-system/frontend/src/lib/format.ts noaa-procurement-system/frontend/tests/lib/format.test.ts
git commit -m "Add formatCurrency and formatDate helpers

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

### Task 11 — Frontend: queryClient and toast lib

**Files:**
- Create: `noaa-procurement-system/frontend/src/lib/queryClient.ts`
- Create: `noaa-procurement-system/frontend/src/lib/toast.ts`

- [ ] **Step 1: Create `src/lib/queryClient.ts`**

```typescript
import { QueryCache, QueryClient, MutationCache } from '@tanstack/react-query';
import type { AxiosError } from 'axios';
import { toast } from './toast';

function describe(error: unknown): string {
  const ax = error as AxiosError<{ detail?: string }>;
  if (ax?.response) {
    if (ax.response.status === 404) return 'Not found';
    if (ax.response.status === 422) return 'Invalid input';
    if (ax.response.status >= 500) return 'Server error, please retry';
    const detail = ax.response.data?.detail;
    return typeof detail === 'string' ? detail : ax.message;
  }
  if (ax?.request) return 'Network error';
  return (error as Error)?.message ?? 'Unknown error';
}

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      refetchOnWindowFocus: true,
      retry: 1,
    },
  },
  queryCache: new QueryCache({
    onError: (error) => {
      console.error('Query error:', error);
      // Queries render their own inline error UI; no toast (avoids loops).
    },
  }),
  mutationCache: new MutationCache({
    onError: (error) => {
      console.error('Mutation error:', error);
      toast.error(describe(error));
    },
  }),
});
```

- [ ] **Step 2: Create `src/lib/toast.ts`**

```typescript
import toastLib from 'react-hot-toast';

export const toast = {
  success: (msg: string) => toastLib.success(msg),
  error: (msg: string) => toastLib.error(msg),
  info: (msg: string) => toastLib(msg),
};
```

- [ ] **Step 3: Commit**

```bash
cd /root/noaaProcurement
git add noaa-procurement-system/frontend/src/lib/queryClient.ts noaa-procurement-system/frontend/src/lib/toast.ts
git commit -m "Add react-query client with global error mapping and toast helper

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

### Task 12 — Frontend: UI primitive components

**Files:**
- Create: `noaa-procurement-system/frontend/src/components/ui/Button.tsx`
- Create: `noaa-procurement-system/frontend/src/components/ui/Card.tsx`
- Create: `noaa-procurement-system/frontend/src/components/ui/Spinner.tsx`
- Create: `noaa-procurement-system/frontend/src/components/ui/Skeleton.tsx`
- Create: `noaa-procurement-system/frontend/src/components/ui/EmptyState.tsx`

- [ ] **Step 1: Create `Button.tsx`**

```tsx
import { ButtonHTMLAttributes, forwardRef } from 'react';
import { clsx } from 'clsx';

type Variant = 'primary' | 'secondary' | 'ghost' | 'danger';
type Size = 'sm' | 'md' | 'lg';

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: Size;
}

const VARIANTS: Record<Variant, string> = {
  primary: 'bg-noaa-blue text-white hover:bg-noaa-navy disabled:bg-gray-300',
  secondary: 'bg-white text-noaa-blue border border-noaa-blue hover:bg-noaa-lightblue/10 disabled:opacity-50',
  ghost: 'bg-transparent text-gray-700 hover:bg-gray-100 disabled:opacity-50',
  danger: 'bg-red-600 text-white hover:bg-red-700 disabled:bg-gray-300',
};

const SIZES: Record<Size, string> = {
  sm: 'px-2.5 py-1.5 text-sm',
  md: 'px-4 py-2 text-sm',
  lg: 'px-6 py-3 text-base',
};

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(
  ({ variant = 'primary', size = 'md', className, ...props }, ref) => (
    <button
      ref={ref}
      className={clsx(
        'inline-flex items-center justify-center rounded-md font-medium transition-colors',
        'focus:outline-none focus:ring-2 focus:ring-noaa-lightblue focus:ring-offset-2',
        'disabled:cursor-not-allowed',
        VARIANTS[variant],
        SIZES[size],
        className
      )}
      {...props}
    />
  )
);
Button.displayName = 'Button';
```

- [ ] **Step 2: Create `Card.tsx`**

```tsx
import { HTMLAttributes } from 'react';
import { clsx } from 'clsx';

export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={clsx('bg-white rounded-lg border border-gray-200 shadow-sm', className)}
      {...props}
    />
  );
}

export function CardHeader({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={clsx('px-6 py-4 border-b border-gray-200', className)} {...props} />;
}

export function CardBody({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={clsx('px-6 py-4', className)} {...props} />;
}

export function CardTitle({ className, ...props }: HTMLAttributes<HTMLHeadingElement>) {
  return <h2 className={clsx('text-lg font-semibold text-gray-900', className)} {...props} />;
}
```

- [ ] **Step 3: Create `Spinner.tsx`**

```tsx
import { Loader2 } from 'lucide-react';
import { clsx } from 'clsx';

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={clsx('animate-spin h-5 w-5', className)} aria-label="Loading" />;
}
```

- [ ] **Step 4: Create `Skeleton.tsx`**

```tsx
import { clsx } from 'clsx';

export function Skeleton({ className }: { className?: string }) {
  return (
    <div
      className={clsx('animate-pulse bg-gray-200 rounded', className)}
      aria-label="Loading"
    />
  );
}
```

- [ ] **Step 5: Create `EmptyState.tsx`**

```tsx
import { ReactNode } from 'react';
import { Card, CardBody } from './Card';

interface EmptyStateProps {
  title: string;
  description?: string;
  action?: ReactNode;
  icon?: ReactNode;
}

export function EmptyState({ title, description, action, icon }: EmptyStateProps) {
  return (
    <Card>
      <CardBody className="text-center py-12">
        {icon && <div className="flex justify-center mb-3 text-gray-400">{icon}</div>}
        <h3 className="text-base font-semibold text-gray-900">{title}</h3>
        {description && <p className="mt-1 text-sm text-gray-500">{description}</p>}
        {action && <div className="mt-4">{action}</div>}
      </CardBody>
    </Card>
  );
}
```

- [ ] **Step 6: Commit**

```bash
cd /root/noaaProcurement
git add noaa-procurement-system/frontend/src/components/ui/
git commit -m "Add UI primitive components (Button, Card, Spinner, Skeleton, EmptyState)

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

### Task 13 — Frontend: Badge component (TDD)

**Files:**
- Create: `noaa-procurement-system/frontend/src/components/ui/Badge.tsx`
- Create: `noaa-procurement-system/frontend/tests/components/ui/Badge.test.tsx`

- [ ] **Step 1: Write failing test**

```tsx
import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { PackageStatusBadge, IntakeStatusBadge } from '@/components/ui/Badge';

describe('PackageStatusBadge', () => {
  it('renders the status text', () => {
    render(<PackageStatusBadge status="completed" />);
    expect(screen.getByText('Completed')).toBeInTheDocument();
  });
  it('uses green styling for completed', () => {
    const { container } = render(<PackageStatusBadge status="completed" />);
    expect(container.firstChild).toHaveClass('bg-green-100');
  });
  it('uses blue styling for generating', () => {
    const { container } = render(<PackageStatusBadge status="generating" />);
    expect(container.firstChild).toHaveClass('bg-blue-100');
  });
  it('uses red styling for failed', () => {
    const { container } = render(<PackageStatusBadge status="failed" />);
    expect(container.firstChild).toHaveClass('bg-red-100');
  });
});

describe('IntakeStatusBadge', () => {
  it('renders Draft for draft', () => {
    render(<IntakeStatusBadge status="draft" />);
    expect(screen.getByText('Draft')).toBeInTheDocument();
  });
  it('renders Generated for generated', () => {
    render(<IntakeStatusBadge status="generated" />);
    expect(screen.getByText('Generated')).toBeInTheDocument();
  });
});
```

- [ ] **Step 2: Run test to verify failure**

Run: `cd noaa-procurement-system/frontend && npm run test:run -- Badge`
Expected: FAIL — module not found.

- [ ] **Step 3: Implement `Badge.tsx`**

```tsx
import { clsx } from 'clsx';
import type { PackageStatus } from '@/types';

const PACKAGE_STATUS: Record<PackageStatus, { label: string; classes: string }> = {
  pending: { label: 'Pending', classes: 'bg-blue-100 text-blue-800' },
  generating: { label: 'Generating', classes: 'bg-blue-100 text-blue-800' },
  completed: { label: 'Completed', classes: 'bg-green-100 text-green-800' },
  validated: { label: 'Validated', classes: 'bg-green-100 text-green-800' },
  failed: { label: 'Failed', classes: 'bg-red-100 text-red-800' },
};

const INTAKE_STATUS: Record<string, { label: string; classes: string }> = {
  draft: { label: 'Draft', classes: 'bg-gray-100 text-gray-800' },
  complete: { label: 'Complete', classes: 'bg-blue-100 text-blue-800' },
  generated: { label: 'Generated', classes: 'bg-green-100 text-green-800' },
};

const BASE = 'inline-flex items-center px-2 py-0.5 rounded text-xs font-medium';

export function PackageStatusBadge({ status }: { status: PackageStatus }) {
  const { label, classes } = PACKAGE_STATUS[status];
  return <span className={clsx(BASE, classes)}>{label}</span>;
}

export function IntakeStatusBadge({ status }: { status: string }) {
  const variant = INTAKE_STATUS[status] ?? { label: status, classes: 'bg-gray-100 text-gray-800' };
  return <span className={clsx(BASE, variant.classes)}>{variant.label}</span>;
}
```

- [ ] **Step 4: Run tests to verify pass**

Run: `cd noaa-procurement-system/frontend && npm run test:run -- Badge`
Expected: 6 passed.

- [ ] **Step 5: Commit**

```bash
cd /root/noaaProcurement
git add noaa-procurement-system/frontend/src/components/ui/Badge.tsx noaa-procurement-system/frontend/tests/components/ui/Badge.test.tsx
git commit -m "Add status badges (PackageStatusBadge, IntakeStatusBadge)

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

### Task 14 — Frontend: react-query hooks

**Files:**
- Create: `noaa-procurement-system/frontend/src/hooks/useIntakes.ts`
- Create: `noaa-procurement-system/frontend/src/hooks/usePackages.ts`

- [ ] **Step 1: Create `useIntakes.ts`**

```typescript
import { useQuery } from '@tanstack/react-query';
import { intakeApi } from '@/api/intake';

export const intakesKey = ['intakes'] as const;

export function useIntakes() {
  return useQuery({
    queryKey: intakesKey,
    queryFn: () => intakeApi.list(),
  });
}
```

- [ ] **Step 2: Create `usePackages.ts`**

```typescript
import { useQuery } from '@tanstack/react-query';
import { packagesApi } from '@/api/packages';

export const packagesKey = ['packages'] as const;

export function usePackages() {
  return useQuery({
    queryKey: packagesKey,
    queryFn: () => packagesApi.list(),
  });
}
```

- [ ] **Step 3: Commit**

```bash
cd /root/noaaProcurement
git add noaa-procurement-system/frontend/src/hooks/
git commit -m "Add useIntakes and usePackages react-query hooks

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

### Task 15 — Frontend: Layout component

**Files:**
- Create: `noaa-procurement-system/frontend/src/components/layout/Layout.tsx`

- [ ] **Step 1: Create `Layout.tsx`**

```tsx
import { Outlet } from 'react-router-dom';
import Header from './Header';
import Sidebar from './Sidebar';

export default function Layout() {
  return (
    <div className="min-h-screen bg-gray-50">
      <Header />
      <Sidebar />
      <main className="lg:pl-64 pt-4">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
```

- [ ] **Step 2: Commit**

```bash
cd /root/noaaProcurement
git add noaa-procurement-system/frontend/src/components/layout/Layout.tsx
git commit -m "Add Layout shell wrapping Header + Sidebar + Outlet

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

### Task 16 — Frontend: trim Header and Sidebar

**Files:**
- Modify: `noaa-procurement-system/frontend/src/components/layout/Header.tsx`
- Modify: `noaa-procurement-system/frontend/src/components/layout/Sidebar.tsx`

- [ ] **Step 1: Replace `Header.tsx`**

Read first, then write:

```tsx
import { Link } from 'react-router-dom';
import { CloudCog, FilePlus } from 'lucide-react';
import { Button } from '@/components/ui/Button';

export default function Header() {
  return (
    <header className="bg-noaa-navy text-white shadow-lg sticky top-0 z-10">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="flex items-center justify-between h-16">
          <Link to="/" className="flex items-center space-x-3">
            <CloudCog className="h-8 w-8 text-noaa-lightblue" />
            <div>
              <h1 className="text-lg font-semibold">NOAA Procurement</h1>
              <p className="text-xs text-gray-300">Package Generator</p>
            </div>
          </Link>

          <Link to="/new">
            <Button variant="primary" size="md" className="!bg-noaa-lightblue hover:!bg-noaa-blue">
              <FilePlus className="h-4 w-4 mr-2" />
              New procurement
            </Button>
          </Link>
        </div>
      </div>
    </header>
  );
}
```

- [ ] **Step 2: Replace `Sidebar.tsx`**

Read first, then write:

```tsx
import { NavLink } from 'react-router-dom';
import { LayoutDashboard, FilePlus, Package, Settings, HelpCircle } from 'lucide-react';
import { clsx } from 'clsx';

const navigation = [
  { name: 'Dashboard', href: '/', icon: LayoutDashboard },
  { name: 'New Procurement', href: '/new', icon: FilePlus },
  { name: 'Packages', href: '/packages', icon: Package },
  { name: 'Settings', href: '/settings', icon: Settings },
];

export default function Sidebar() {
  return (
    <aside className="hidden lg:flex lg:flex-col lg:w-64 lg:fixed lg:inset-y-0 lg:pt-16 bg-white border-r border-gray-200">
      <div className="flex-1 flex flex-col pt-5 pb-4 overflow-y-auto">
        <nav className="flex-1 px-3 space-y-1">
          {navigation.map((item) => (
            <NavLink
              key={item.name}
              to={item.href}
              end={item.href === '/'}
              className={({ isActive }) =>
                clsx(
                  'group flex items-center px-3 py-2 text-sm font-medium rounded-md transition-colors',
                  isActive
                    ? 'bg-noaa-lightblue/10 text-noaa-blue'
                    : 'text-gray-600 hover:bg-gray-50 hover:text-gray-900'
                )
              }
            >
              {({ isActive }) => (
                <>
                  <item.icon
                    className={clsx(
                      'mr-3 h-5 w-5 flex-shrink-0',
                      isActive ? 'text-noaa-blue' : 'text-gray-400 group-hover:text-gray-500'
                    )}
                  />
                  {item.name}
                </>
              )}
            </NavLink>
          ))}
        </nav>

        <div className="px-3 py-4 border-t border-gray-200">
          <a
            href="#"
            className="group flex items-center px-3 py-2 text-sm font-medium text-gray-600 rounded-md hover:bg-gray-50 hover:text-gray-900"
          >
            <HelpCircle className="mr-3 h-5 w-5 text-gray-400 group-hover:text-gray-500" />
            Help & Documentation
          </a>
        </div>
      </div>
    </aside>
  );
}
```

(Note: `/templates` was removed; `/packages` is kept because PR 1 adds the stub page so the link won't 404.)

- [ ] **Step 3: Commit**

```bash
cd /root/noaaProcurement
git add noaa-procurement-system/frontend/src/components/layout/Header.tsx noaa-procurement-system/frontend/src/components/layout/Sidebar.tsx
git commit -m "Trim Header to logo + CTA; remove /templates from Sidebar

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

### Task 17 — Frontend: stub pages

**Files:**
- Create: `noaa-procurement-system/frontend/src/pages/NewProcurement.tsx`
- Create: `noaa-procurement-system/frontend/src/pages/PackageDetails.tsx`
- Create: `noaa-procurement-system/frontend/src/pages/Packages.tsx`
- Create: `noaa-procurement-system/frontend/src/pages/Settings.tsx`

- [ ] **Step 1: Create each stub page**

Each contains the same shape — just a heading and a "coming soon" notice.

`pages/NewProcurement.tsx`:

```tsx
export default function NewProcurement() {
  return (
    <div>
      <h1 className="text-2xl font-bold text-gray-900">New Procurement</h1>
      <p className="mt-2 text-gray-500">Wizard lands in PR 2.</p>
    </div>
  );
}
```

`pages/PackageDetails.tsx`:

```tsx
export default function PackageDetails() {
  return (
    <div>
      <h1 className="text-2xl font-bold text-gray-900">Package Details</h1>
      <p className="mt-2 text-gray-500">Lands in PR 3.</p>
    </div>
  );
}
```

`pages/Packages.tsx`:

```tsx
export default function Packages() {
  return (
    <div>
      <h1 className="text-2xl font-bold text-gray-900">Packages</h1>
      <p className="mt-2 text-gray-500">Lands in PR 3.</p>
    </div>
  );
}
```

`pages/Settings.tsx`:

```tsx
export default function Settings() {
  return (
    <div>
      <h1 className="text-2xl font-bold text-gray-900">Settings</h1>
      <p className="mt-2 text-gray-500">Lands in PR 4.</p>
    </div>
  );
}
```

- [ ] **Step 2: Commit**

```bash
cd /root/noaaProcurement
git add noaa-procurement-system/frontend/src/pages/NewProcurement.tsx noaa-procurement-system/frontend/src/pages/PackageDetails.tsx noaa-procurement-system/frontend/src/pages/Packages.tsx noaa-procurement-system/frontend/src/pages/Settings.tsx
git commit -m "Add stub pages so all routes resolve

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

### Task 18 — Frontend: Dashboard page (TDD)

**Files:**
- Create: `noaa-procurement-system/frontend/src/pages/Dashboard.tsx`
- Create: `noaa-procurement-system/frontend/tests/pages/Dashboard.test.tsx`

- [ ] **Step 1: Write failing test**

```tsx
import { describe, expect, it } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { server } from '../mocks/server';
import Dashboard from '@/pages/Dashboard';

const API = 'http://localhost/api';

function renderWithProviders(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>
  );
}

describe('Dashboard', () => {
  it('shows empty state when there are no intakes', async () => {
    server.use(
      http.get(`${API}/intake`, () =>
        HttpResponse.json({ intakes: [], total: 0, page: 1, per_page: 20 })
      )
    );
    renderWithProviders(<Dashboard />);
    await waitFor(() =>
      expect(screen.getByText(/No procurements yet/i)).toBeInTheDocument()
    );
  });

  it('renders an in-progress intake row', async () => {
    server.use(
      http.get(`${API}/intake`, () =>
        HttpResponse.json({
          intakes: [
            {
              id: 'PR-001',
              requisition_number: 'PR-001',
              procurement_name: 'Cloud storage',
              status: 'draft',
              data: {
                requisition_number: 'PR-001',
                procurement_name: 'Cloud storage',
                contract_type: 'FFP',
                requirement_type: 'IT',
                estimated_value: '5000',
              },
              created_at: '2026-04-01T00:00:00',
              updated_at: '2026-04-01T00:00:00',
            },
          ],
          total: 1,
          page: 1,
          per_page: 20,
        })
      ),
      http.get(`${API}/packages`, () =>
        HttpResponse.json({ packages: [], total: 0, page: 1, per_page: 20 })
      )
    );

    renderWithProviders(<Dashboard />);
    await waitFor(() =>
      expect(screen.getByText('Cloud storage')).toBeInTheDocument()
    );
    expect(screen.getByText('PR-001')).toBeInTheDocument();
  });

  it('routes a completed intake into the Completed section', async () => {
    server.use(
      http.get(`${API}/intake`, () =>
        HttpResponse.json({
          intakes: [
            {
              id: 'PR-002',
              requisition_number: 'PR-002',
              procurement_name: 'Done already',
              status: 'generated',
              data: {
                requisition_number: 'PR-002',
                procurement_name: 'Done already',
                contract_type: 'FFP',
                requirement_type: 'IT',
              },
              created_at: '2026-04-01T00:00:00',
              updated_at: '2026-04-01T00:00:00',
            },
          ],
          total: 1, page: 1, per_page: 20,
        })
      ),
      http.get(`${API}/packages`, () =>
        HttpResponse.json({
          packages: [{
            id: 'pkg-PR-002',
            intake_id: 'PR-002',
            requisition_number: 'PR-002',
            procurement_name: 'Done already',
            status: 'completed',
            documents: [],
            validation_issues: [],
            validation_warnings: [],
            created_at: '2026-04-02T00:00:00',
            vendor_name: 'Acme',
            total_amount: 4321,
          }],
          total: 1, page: 1, per_page: 20,
        })
      )
    );

    renderWithProviders(<Dashboard />);
    await waitFor(() => expect(screen.getByText('Done already')).toBeInTheDocument());
    expect(screen.getByText('Acme')).toBeInTheDocument();
    expect(screen.getByText('$4,321.00')).toBeInTheDocument();
  });
});
```

- [ ] **Step 2: Run test to verify failure**

Run: `cd noaa-procurement-system/frontend && npm run test:run -- Dashboard`
Expected: FAIL — module `@/pages/Dashboard` not found.

- [ ] **Step 3: Implement `pages/Dashboard.tsx`**

```tsx
import { Link } from 'react-router-dom';
import { FilePlus, Inbox } from 'lucide-react';
import { useIntakes } from '@/hooks/useIntakes';
import { usePackages } from '@/hooks/usePackages';
import { Button } from '@/components/ui/Button';
import { Card, CardHeader, CardTitle, CardBody } from '@/components/ui/Card';
import { Skeleton } from '@/components/ui/Skeleton';
import { EmptyState } from '@/components/ui/EmptyState';
import { PackageStatusBadge, IntakeStatusBadge } from '@/components/ui/Badge';
import { formatCurrency, formatDate } from '@/lib/format';
import type { IntakeResponse, PackageResponse } from '@/types';

function ErrorCard({ message }: { message: string }) {
  return (
    <Card>
      <CardBody>
        <p className="text-sm text-red-700">{message}</p>
      </CardBody>
    </Card>
  );
}

function TableSkeleton({ rows = 3 }: { rows?: number }) {
  return (
    <div className="space-y-2">
      {Array.from({ length: rows }).map((_, i) => (
        <Skeleton key={i} className="h-12 w-full" />
      ))}
    </div>
  );
}

export default function Dashboard() {
  const intakesQuery = useIntakes();
  const packagesQuery = usePackages();

  const intakes: IntakeResponse[] = intakesQuery.data ?? [];
  const packages: PackageResponse[] = packagesQuery.data ?? [];

  // Map intake_id → completed package (if any)
  const completedByIntake = new Map<string, PackageResponse>();
  for (const pkg of packages) {
    if (pkg.status === 'completed' || pkg.status === 'validated') {
      completedByIntake.set(pkg.intake_id, pkg);
    }
  }

  const inProgress = intakes.filter((i) => !completedByIntake.has(i.id));
  const completed = intakes
    .filter((i) => completedByIntake.has(i.id))
    .map((i) => ({ intake: i, pkg: completedByIntake.get(i.id)! }));

  const isLoading = intakesQuery.isLoading || packagesQuery.isLoading;
  const error = intakesQuery.error || packagesQuery.error;

  if (error) {
    return <ErrorCard message="Couldn't load procurements. Refresh to retry." />;
  }

  if (!isLoading && intakes.length === 0) {
    return (
      <EmptyState
        icon={<Inbox className="h-10 w-10" />}
        title="No procurements yet"
        description="Start a new procurement to generate your first package."
        action={
          <Link to="/new">
            <Button>
              <FilePlus className="h-4 w-4 mr-2" />
              New procurement
            </Button>
          </Link>
        }
      />
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold text-gray-900">Dashboard</h1>
        <Link to="/new">
          <Button>
            <FilePlus className="h-4 w-4 mr-2" />
            New procurement
          </Button>
        </Link>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>In progress</CardTitle>
        </CardHeader>
        <CardBody>
          {isLoading ? (
            <TableSkeleton />
          ) : inProgress.length === 0 ? (
            <p className="text-sm text-gray-500">Nothing in progress.</p>
          ) : (
            <table className="min-w-full divide-y divide-gray-200">
              <thead>
                <tr>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">PR #</th>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">Title</th>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">Type</th>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">Estimated</th>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">Status</th>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">Updated</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {inProgress.map((i) => (
                  <tr
                    key={i.id}
                    className="hover:bg-gray-50 cursor-pointer"
                    onClick={() => (window.location.href = `/new/${i.id}`)}
                  >
                    <td className="px-3 py-2 text-sm font-medium text-noaa-blue">{i.requisition_number}</td>
                    <td className="px-3 py-2 text-sm text-gray-900">{i.procurement_name}</td>
                    <td className="px-3 py-2 text-sm text-gray-600">{i.data.contract_type} / {i.data.requirement_type}</td>
                    <td className="px-3 py-2 text-sm text-gray-600">{i.data.estimated_value ? `$${i.data.estimated_value}` : '—'}</td>
                    <td className="px-3 py-2 text-sm"><IntakeStatusBadge status={i.status} /></td>
                    <td className="px-3 py-2 text-sm text-gray-500">{formatDate(i.updated_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </CardBody>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Completed packages</CardTitle>
        </CardHeader>
        <CardBody>
          {isLoading ? (
            <TableSkeleton />
          ) : completed.length === 0 ? (
            <p className="text-sm text-gray-500">No completed packages yet.</p>
          ) : (
            <table className="min-w-full divide-y divide-gray-200">
              <thead>
                <tr>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">PR #</th>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">Title</th>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">Vendor</th>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">Total</th>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">Status</th>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">Generated</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {completed.map(({ intake, pkg }) => (
                  <tr
                    key={pkg.id}
                    className="hover:bg-gray-50 cursor-pointer"
                    onClick={() => (window.location.href = `/packages/${pkg.id}`)}
                  >
                    <td className="px-3 py-2 text-sm font-medium text-noaa-blue">{pkg.requisition_number}</td>
                    <td className="px-3 py-2 text-sm text-gray-900">{intake.procurement_name}</td>
                    <td className="px-3 py-2 text-sm text-gray-600">{pkg.vendor_name ?? '—'}</td>
                    <td className="px-3 py-2 text-sm text-gray-600">{formatCurrency(pkg.total_amount)}</td>
                    <td className="px-3 py-2 text-sm"><PackageStatusBadge status={pkg.status} /></td>
                    <td className="px-3 py-2 text-sm text-gray-500">{formatDate(pkg.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </CardBody>
      </Card>
    </div>
  );
}
```

- [ ] **Step 4: Run tests to verify pass**

Run: `cd noaa-procurement-system/frontend && npm run test:run -- Dashboard`
Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
cd /root/noaaProcurement
git add noaa-procurement-system/frontend/src/pages/Dashboard.tsx noaa-procurement-system/frontend/tests/pages/Dashboard.test.tsx
git commit -m "Add Dashboard with In-progress and Completed sections

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

### Task 19 — Frontend: wire main + App router with QueryClientProvider

**Files:**
- Modify: `noaa-procurement-system/frontend/src/main.tsx`
- Modify: `noaa-procurement-system/frontend/src/App.tsx`

- [ ] **Step 1: Replace `src/main.tsx`**

Read first, then write:

```tsx
import React from 'react';
import ReactDOM from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import { QueryClientProvider } from '@tanstack/react-query';
import { Toaster } from 'react-hot-toast';
import App from './App';
import { queryClient } from './lib/queryClient';
import './styles/globals.css';

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
      <Toaster position="top-right" />
    </QueryClientProvider>
  </React.StrictMode>
);
```

- [ ] **Step 2: Replace `src/App.tsx`**

Read first, then write:

```tsx
import { Routes, Route } from 'react-router-dom';
import Layout from './components/layout/Layout';
import Dashboard from './pages/Dashboard';
import NewProcurement from './pages/NewProcurement';
import PackageDetails from './pages/PackageDetails';
import Packages from './pages/Packages';
import Settings from './pages/Settings';

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Layout />}>
        <Route index element={<Dashboard />} />
        <Route path="new" element={<NewProcurement />} />
        <Route path="new/:intakeId" element={<NewProcurement />} />
        <Route path="new/:intakeId/compliance" element={<NewProcurement />} />
        <Route path="new/:intakeId/quotes" element={<NewProcurement />} />
        <Route path="new/:intakeId/generate" element={<NewProcurement />} />
        <Route path="packages" element={<Packages />} />
        <Route path="packages/:id" element={<PackageDetails />} />
        <Route path="settings" element={<Settings />} />
      </Route>
    </Routes>
  );
}
```

- [ ] **Step 3: Commit**

```bash
cd /root/noaaProcurement
git add noaa-procurement-system/frontend/src/main.tsx noaa-procurement-system/frontend/src/App.tsx
git commit -m "Wire QueryClientProvider, Toaster, and full route table

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

### Task 20 — Verification: build, tests, type-check

**Files:** none

- [ ] **Step 1: Run all backend tests**

Run: `cd noaa-procurement-system/backend && pytest tests/ -v`
Expected: all tests pass.

- [ ] **Step 2: Run all frontend tests**

Run: `cd noaa-procurement-system/frontend && npm run test:run`
Expected: all tests pass.

- [ ] **Step 3: Run frontend type-check + production build**

Run: `cd noaa-procurement-system/frontend && npm run build`
Expected: completes successfully, produces `dist/`. No TypeScript errors.

- [ ] **Step 4: Smoke-test docker compose**

Run from repo root: `cd noaa-procurement-system && docker compose --env-file ../.env build`
Expected: both `frontend` and `backend` images build without errors.

(Bringing the stack up requires real credentials, so a build-only check is sufficient here.)

- [ ] **Step 5: If anything failed, fix it and re-run. Otherwise nothing to commit — this task only verifies.**

---

## Self-Review

Spec coverage check:
- [x] Frontend type rewrite (Task 5)
- [x] API client envelope unwrap (Tasks 6, 7)
- [x] tsconfig vite/client fix (Task 8)
- [x] react-query setup with global error mapping (Task 11)
- [x] react-hot-toast wired (Task 8 dep, Task 11 wrapper, Task 19 Toaster)
- [x] Layout shell (Task 15)
- [x] Header trim + Sidebar cleanup (Task 16)
- [x] Stub pages so all routes resolve (Task 17)
- [x] Dashboard with two sections + empty state + row navigation (Task 18)
- [x] Backend `GET /intake` list (Task 3)
- [x] Backend `GET /packages` summary fields (Task 4)
- [x] Vitest + RTL + MSW infrastructure (Tasks 8, 9)
- [x] format.ts + Badge + Dashboard tests (Tasks 10, 13, 18)
- [x] Backend pytest scaffold + tests for new endpoints (Tasks 1, 3, 4)
- [x] All routes including `/new/:intakeId` (Task 19)
- [x] Final build verification (Task 20)

No placeholders found. Type names referenced (`PackageResponse`, `IntakeListResponse`, `PackageStatus`, `ContractType`, etc.) match between Tasks 5, 6, 7, 13, 14, 18.

One note for the executor: Task 18's Dashboard uses `window.location.href` for row navigation rather than react-router's `useNavigate`. This is intentional for PR 1 simplicity (full page reload after click); PR 2 can switch to `useNavigate` when the wizard logic lands.
