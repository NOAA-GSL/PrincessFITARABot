# PR 5 — Settings (defaults editor) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship the Settings page so non-engineers can edit `defaults.json` (office, three contacts, IAA Attachment B boilerplate) through the web UI, plus the backend `GET`/`PUT /api/defaults` endpoints that read & write the same file the CLI wizard uses.

**Architecture:** Backend exposes `defaults.json` via two new endpoints in a new `defaults` router. Pydantic models validate the schema before any write; writes go directly to the bind-mounted file in a single open-write-close (validate-first guarantees we never persist a structurally invalid payload, single write minimizes the partial-read window for the CLI wizard). The `lru_cache` on `load_defaults()` is invalidated on each successful write. Frontend uses react-query + react-hook-form, lays out three section cards plus an About footer card (LLM provider from `/health`, app version from `package.json`), with a sticky Save bar that activates only when the form is dirty and valid.

**Tech Stack:** FastAPI + Pydantic v2 (backend), React 18 + react-query + react-hook-form + Tailwind (frontend). No new dependencies — react-hook-form, react-query, react-hot-toast, axios all already in `package.json`.

**Spec source:** `docs/superpowers/specs/2026-05-01-frontend-pages-design.md` § PR 4 (the spec uses the original numbering — this is PR 5 in the rebuild after the unplanned post-PR-4 fixes PR landed).

---

## File Structure

**Backend (created):**
- `noaa-procurement-system/backend/app/models/defaults.py` — Pydantic models (`OfficeDefaults`, `ContactDefaults`, `IaaAttachmentBDefaults`, `Defaults`) with validators
- `noaa-procurement-system/backend/app/api/routes/defaults.py` — `GET` and `PUT /defaults` endpoints
- `noaa-procurement-system/backend/tests/test_api/test_defaults.py` — endpoint tests

**Backend (modified):**
- `noaa-procurement-system/backend/app/models/__init__.py` — export the new models
- `noaa-procurement-system/backend/app/api/routes/__init__.py` — export the new router
- `noaa-procurement-system/backend/app/main.py` — register the router
- `noaa-procurement-system/backend/app/defaults.py` — add `defaults_path()` helper + `invalidate_cache()` helper used by writer
- `noaa-procurement-system/backend/app/models/responses.py` — `HealthResponse` adds `llm_provider: str`
- `noaa-procurement-system/backend/app/api/routes/health.py` — populate `llm_provider`
- `noaa-procurement-system/docker-compose.yml` — drop `:ro` on the `defaults.json` mount so the backend can write

**Frontend (created):**
- `noaa-procurement-system/frontend/src/api/defaults.ts` — `defaultsApi` (`get`, `update`)
- `noaa-procurement-system/frontend/src/hooks/useDefaults.ts` — `useDefaults`, `useUpdateDefaults`
- `noaa-procurement-system/frontend/src/hooks/useHealth.ts` — `useHealth` (read-only, used by Settings About card)
- `noaa-procurement-system/frontend/src/api/health.ts` — `healthApi.get`
- `noaa-procurement-system/frontend/src/components/settings/OfficeSection.tsx`
- `noaa-procurement-system/frontend/src/components/settings/ContactsSection.tsx`
- `noaa-procurement-system/frontend/src/components/settings/IaaSection.tsx`
- `noaa-procurement-system/frontend/src/components/settings/AboutCard.tsx`
- `noaa-procurement-system/frontend/tests/pages/Settings.test.tsx`

**Frontend (modified):**
- `noaa-procurement-system/frontend/src/types/index.ts` — add `Defaults`, `OfficeDefaults`, `ContactDefaults`, `IaaAttachmentBDefaults`, `HealthResponse`
- `noaa-procurement-system/frontend/src/pages/Settings.tsx` — replace stub with the real page
- `noaa-procurement-system/frontend/tests/mocks/handlers.ts` — add MSW handlers for `/defaults` and update `/health`

---

## Task 1: Backend — Pydantic models for defaults

**Files:**
- Create: `noaa-procurement-system/backend/app/models/defaults.py`
- Test: `noaa-procurement-system/backend/tests/test_api/test_defaults.py` (test_models section only)
- Modify: `noaa-procurement-system/backend/app/models/__init__.py`

The models mirror `defaults.example.json` exactly, drop the `_comment` keys, and validate the things the form will validate (phone format, email format, three Yes/No fields, one solicitation_procedures enum). `deployment` block (only `ingress_host`) is excluded — Settings does not edit it; the loader will preserve any unknown keys verbatim on PUT (Task 2).

- [ ] **Step 1: Write the failing model tests**

Create `noaa-procurement-system/backend/tests/test_api/test_defaults.py`:

```python
"""Tests for defaults models, GET /api/defaults, and PUT /api/defaults."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError


# ---------------- Model tests ----------------

def test_contact_defaults_accepts_valid() -> None:
    from app.models.defaults import ContactDefaults

    c = ContactDefaults(name="Jane Doe", phone="303-555-1212", email="jane.doe@noaa.gov")
    assert c.phone == "303-555-1212"


def test_contact_defaults_rejects_bad_phone() -> None:
    from app.models.defaults import ContactDefaults

    with pytest.raises(ValidationError):
        ContactDefaults(name="X", phone="3035551212", email="x@noaa.gov")


def test_contact_defaults_rejects_bad_email() -> None:
    from app.models.defaults import ContactDefaults

    with pytest.raises(ValidationError):
        ContactDefaults(name="X", phone="303-555-1212", email="not-an-email")


def test_iaa_defaults_yes_no_fields_validated() -> None:
    from app.models.defaults import IaaAttachmentBDefaults

    base = {
        "poc_name": "Jane Doe",
        "poc_email": "jane.doe@noaa.gov",
        "ppa_title": "PPA",
        "fy25_carryover": "No",
        "bil_ira_funds": "No",
        "solicitation_procedures": "SIMPLIFIED ACQUISITION",
        "protech_nmits": "No",
        "statutory_requirement": "stuff",
        "maintain_improve_operations": "stuff",
    }

    IaaAttachmentBDefaults(**base)  # ok
    with pytest.raises(ValidationError):
        IaaAttachmentBDefaults(**{**base, "fy25_carryover": "maybe"})


def test_iaa_defaults_solicitation_procedures_enum() -> None:
    from app.models.defaults import IaaAttachmentBDefaults

    base = {
        "poc_name": "Jane Doe",
        "poc_email": "jane.doe@noaa.gov",
        "ppa_title": "PPA",
        "fy25_carryover": "No",
        "bil_ira_funds": "No",
        "solicitation_procedures": "OTHER",
        "protech_nmits": "No",
        "statutory_requirement": "stuff",
        "maintain_improve_operations": "stuff",
    }
    with pytest.raises(ValidationError):
        IaaAttachmentBDefaults(**base)


def test_defaults_root_round_trips_example() -> None:
    """The defaults.example.json (minus _comment keys) round-trips through Defaults."""
    from app.models.defaults import Defaults

    repo_root = Path(__file__).resolve().parents[3]
    with (repo_root / "defaults.example.json").open() as f:
        raw = json.load(f)

    def strip_comments(obj):
        if isinstance(obj, dict):
            return {k: strip_comments(v) for k, v in obj.items() if k != "_comment"}
        return obj

    cleaned = strip_comments(raw)
    # The example uses placeholder values like "First Last" (valid) and
    # "XXX-XXX-XXXX" (invalid phone). Patch the placeholder phones for this test.
    for c in cleaned["contacts"].values():
        c["phone"] = "303-555-1212"
        c["email"] = "first.last@noaa.gov"
    cleaned["iaa_attachment_b"]["poc_email"] = "first.last@noaa.gov"

    d = Defaults(**cleaned)
    assert d.office.name.startswith("NOAA")
    assert "task_manager" in d.contacts
```

- [ ] **Step 2: Run model tests — expect ImportError**

```bash
cd noaa-procurement-system/backend
pytest tests/test_api/test_defaults.py -v
```

Expected: collection or import errors — `app.models.defaults` does not exist.

- [ ] **Step 3: Implement `app/models/defaults.py`**

```python
"""Pydantic models for defaults.json."""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


_PHONE_RE = re.compile(r"^\d{3}-\d{3}-\d{4}$")
YesNo = Literal["Yes", "No"]
SolicitationProcedures = Literal["SIMPLIFIED ACQUISITION", "FAR PART 12", "FAR PART 15"]


class OfficeDefaults(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str = Field(..., min_length=1)
    line_office: str = Field(..., min_length=1)
    fisma_id: str = Field(..., min_length=1)


class ContactDefaults(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str = Field(..., min_length=1)
    phone: str
    email: EmailStr

    @field_validator("phone")
    @classmethod
    def _phone_format(cls, v: str) -> str:
        if not _PHONE_RE.match(v):
            raise ValueError("phone must be XXX-XXX-XXXX")
        return v


class IaaAttachmentBDefaults(BaseModel):
    model_config = ConfigDict(extra="ignore")
    poc_name: str = Field(..., min_length=1)
    poc_email: EmailStr
    ppa_title: str = Field(..., min_length=1)
    fy25_carryover: YesNo
    bil_ira_funds: YesNo
    solicitation_procedures: SolicitationProcedures
    protech_nmits: YesNo
    statutory_requirement: str = Field(..., min_length=1)
    maintain_improve_operations: str = Field(..., min_length=1)


class Defaults(BaseModel):
    """Editable subset of defaults.json. Unknown top-level keys (e.g. `deployment`)
    are preserved by the writer in the route layer — they are not part of this model."""
    model_config = ConfigDict(extra="ignore")
    office: OfficeDefaults
    contacts: dict[str, ContactDefaults]
    iaa_attachment_b: IaaAttachmentBDefaults

    @field_validator("contacts")
    @classmethod
    def _required_contact_keys(cls, v: dict[str, ContactDefaults]) -> dict[str, ContactDefaults]:
        required = {"task_manager", "requisitioner", "other_poc"}
        missing = required - set(v.keys())
        if missing:
            raise ValueError(f"contacts is missing required keys: {sorted(missing)}")
        return v
```

Note: `EmailStr` requires `email-validator`. Confirm it's already a transitive dep — Pydantic v2 lists it under `pydantic[email]`. If `pip install` fails, add `email-validator` to `backend/requirements.txt`.

- [ ] **Step 4: Add the new types to `app/models/__init__.py`**

Modify `noaa-procurement-system/backend/app/models/__init__.py` — add an import block and `__all__` entries:

```python
from app.models.defaults import (
    Defaults,
    OfficeDefaults,
    ContactDefaults,
    IaaAttachmentBDefaults,
)
```

And append to `__all__`:

```python
    "Defaults",
    "OfficeDefaults",
    "ContactDefaults",
    "IaaAttachmentBDefaults",
```

- [ ] **Step 5: Run model tests to verify they pass**

```bash
cd noaa-procurement-system/backend
pytest tests/test_api/test_defaults.py -v
```

Expected: 5 tests pass.

- [ ] **Step 6: Run the full backend suite to confirm no regressions**

```bash
cd noaa-procurement-system/backend
pytest -q
```

Expected: all existing tests still pass.

- [ ] **Step 7: Commit**

```bash
git add noaa-procurement-system/backend/app/models/defaults.py \
        noaa-procurement-system/backend/app/models/__init__.py \
        noaa-procurement-system/backend/tests/test_api/test_defaults.py
git commit -m "feat(backend): add Pydantic models for defaults.json schema"
```

---

## Task 2: Backend — `GET /api/defaults` and `PUT /api/defaults`

**Files:**
- Create: `noaa-procurement-system/backend/app/api/routes/defaults.py`
- Modify: `noaa-procurement-system/backend/app/defaults.py` (add path + cache-invalidation helpers)
- Modify: `noaa-procurement-system/backend/app/api/routes/__init__.py`
- Modify: `noaa-procurement-system/backend/app/main.py`
- Modify: `noaa-procurement-system/backend/tests/test_api/test_defaults.py` (extend with route tests)

**Atomic-write decision:** the spec calls for tempfile + `os.replace`. In production this runs inside Docker where `defaults.json` is bind-mounted as a single file — `os.replace` to a bind-mounted single-file destination does NOT propagate to the host (Linux unlinks the bind-mount and creates a new container-local file). The intent of the spec ("a half-written file would break both [web and CLI]") is met by **validate-first + single open-write-close**: Pydantic guarantees the payload is valid before we open the file, and a single `Path.write_text(...)` produces one short write that no concurrent reader can catch in a structurally-broken state. We document this in a comment on the writer.

**Unknown-key preservation:** `Defaults` only models `office`, `contacts`, `iaa_attachment_b`. `defaults.json` may contain other top-level keys (`_comment`, `deployment`). The writer reads the existing file, replaces only the modeled keys with the validated payload, leaves everything else untouched.

- [ ] **Step 1: Add helpers to `app/defaults.py`**

Append to `noaa-procurement-system/backend/app/defaults.py`:

```python
def defaults_path() -> Path:
    """Path the writer targets (always defaults.json, never .example)."""
    return _repo_root() / "defaults.json"


def example_path() -> Path:
    return _repo_root() / "defaults.example.json"


def invalidate_cache() -> None:
    """Drop memoized defaults so the next read picks up freshly written values."""
    load_defaults.cache_clear()
```

- [ ] **Step 2: Write the failing route tests**

Append to `noaa-procurement-system/backend/tests/test_api/test_defaults.py`:

```python
# ---------------- Route tests ----------------

import shutil


@pytest.fixture
def temp_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the defaults loader at a writeable copy of defaults.example.json."""
    from app import defaults as defaults_module

    repo_root = Path(__file__).resolve().parents[3]
    src = repo_root / "defaults.example.json"
    dst_dir = tmp_path / "repo"
    dst_dir.mkdir()
    # Copy example -> defaults.json (writeable target) AND keep example alongside it
    shutil.copy(src, dst_dir / "defaults.example.json")
    shutil.copy(src, dst_dir / "defaults.json")

    monkeypatch.setattr(defaults_module, "_repo_root", lambda: dst_dir)
    defaults_module.invalidate_cache()
    yield dst_dir / "defaults.json"
    defaults_module.invalidate_cache()


def _valid_payload() -> dict:
    return {
        "office": {"name": "NOAA Test Lab", "line_office": "OAR/GSL", "fisma_id": "NOAA0001"},
        "contacts": {
            "task_manager": {"name": "TM", "phone": "303-555-1212", "email": "tm@noaa.gov"},
            "requisitioner": {"name": "RQ", "phone": "303-555-1213", "email": "rq@noaa.gov"},
            "other_poc": {"name": "OP", "phone": "303-555-1214", "email": "op@noaa.gov"},
        },
        "iaa_attachment_b": {
            "poc_name": "Jane Doe",
            "poc_email": "jane@noaa.gov",
            "ppa_title": "Test PPA",
            "fy25_carryover": "No",
            "bil_ira_funds": "No",
            "solicitation_procedures": "SIMPLIFIED ACQUISITION",
            "protech_nmits": "No",
            "statutory_requirement": "Stat citation",
            "maintain_improve_operations": "Justification paragraph",
        },
    }


def test_get_defaults_returns_modeled_subset_without_comments(
    client: TestClient, temp_defaults: Path
) -> None:
    response = client.get("/api/defaults")
    assert response.status_code == 200
    body = response.json()
    assert set(body.keys()) == {"office", "contacts", "iaa_attachment_b"}
    assert "_comment" not in body
    assert "_comment" not in body["contacts"]
    assert "_comment" not in body["iaa_attachment_b"]
    assert set(body["contacts"].keys()) == {"task_manager", "requisitioner", "other_poc"}


def test_put_defaults_writes_validated_payload(
    client: TestClient, temp_defaults: Path
) -> None:
    payload = _valid_payload()
    response = client.put("/api/defaults", json=payload)
    assert response.status_code == 200

    on_disk = json.loads(temp_defaults.read_text())
    assert on_disk["office"]["name"] == "NOAA Test Lab"
    assert on_disk["contacts"]["task_manager"]["email"] == "tm@noaa.gov"


def test_put_defaults_preserves_unknown_top_level_keys(
    client: TestClient, temp_defaults: Path
) -> None:
    """`deployment` and `_comment` keys must survive a PUT round-trip."""
    pre = json.loads(temp_defaults.read_text())
    pre["deployment"] = {"ingress_host": "procurement.example.noaa.gov"}
    pre["_comment"] = "hello"
    temp_defaults.write_text(json.dumps(pre))

    response = client.put("/api/defaults", json=_valid_payload())
    assert response.status_code == 200

    post = json.loads(temp_defaults.read_text())
    assert post["deployment"] == {"ingress_host": "procurement.example.noaa.gov"}
    assert post["_comment"] == "hello"


def test_put_defaults_rejects_invalid_payload_without_writing(
    client: TestClient, temp_defaults: Path
) -> None:
    pre_bytes = temp_defaults.read_bytes()
    bad = _valid_payload()
    bad["contacts"]["task_manager"]["phone"] = "5551212"  # invalid format
    response = client.put("/api/defaults", json=bad)
    assert response.status_code == 422
    assert temp_defaults.read_bytes() == pre_bytes


def test_put_defaults_invalidates_cache(client: TestClient, temp_defaults: Path) -> None:
    """A subsequent GET reflects the just-PUT values (cache must be cleared)."""
    client.get("/api/defaults")  # warm the cache
    payload = _valid_payload()
    payload["office"]["name"] = "NOAA Refreshed Lab"
    client.put("/api/defaults", json=payload)

    response = client.get("/api/defaults")
    assert response.json()["office"]["name"] == "NOAA Refreshed Lab"
```

- [ ] **Step 3: Run the route tests — expect 404 / import errors**

```bash
cd noaa-procurement-system/backend
pytest tests/test_api/test_defaults.py -v
```

Expected: route tests fail (router not registered).

- [ ] **Step 4: Implement the routes module**

Create `noaa-procurement-system/backend/app/api/routes/defaults.py`:

```python
"""Defaults editor endpoints — read & write defaults.json.

Notes on durability:
  defaults.json is bind-mounted as a single file in the Docker setup, so
  tempfile+os.replace would not propagate to the host. We rely instead on
  validate-first (Pydantic) + a single open-write-close to keep the on-disk
  file structurally valid for any concurrent reader (the CLI wizard).
"""
from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, HTTPException

from app import defaults as defaults_module
from app.models.defaults import Defaults

router = APIRouter()
logger = logging.getLogger(__name__)


def _strip_comments(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _strip_comments(v) for k, v in obj.items() if k != "_comment"}
    if isinstance(obj, list):
        return [_strip_comments(v) for v in obj]
    return obj


@router.get("/defaults", response_model=Defaults)
async def get_defaults() -> Defaults:
    raw = defaults_module.load_defaults()
    cleaned = _strip_comments(raw)
    try:
        return Defaults(**cleaned)
    except Exception as exc:  # noqa: BLE001
        logger.exception("defaults.json failed validation on read")
        raise HTTPException(
            status_code=500,
            detail=f"defaults.json on disk is invalid: {exc}",
        )


@router.put("/defaults", response_model=Defaults)
async def update_defaults(payload: Defaults) -> Defaults:
    target = defaults_module.defaults_path()

    # Read the existing file (may be defaults.example.json on a fresh checkout)
    # so we can preserve unmodeled top-level keys (_comment, deployment, ...).
    if target.exists():
        existing = json.loads(target.read_text(encoding="utf-8"))
    elif defaults_module.example_path().exists():
        existing = json.loads(defaults_module.example_path().read_text(encoding="utf-8"))
    else:
        existing = {}

    merged = dict(existing)
    merged["office"] = payload.office.model_dump()
    merged["contacts"] = {k: v.model_dump() for k, v in payload.contacts.items()}
    merged["iaa_attachment_b"] = payload.iaa_attachment_b.model_dump()

    target.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    defaults_module.invalidate_cache()

    return payload
```

- [ ] **Step 5: Wire the router into the app**

Modify `noaa-procurement-system/backend/app/api/routes/__init__.py`:

```python
"""API route modules."""
from app.api.routes import health, intake, quotes, packages, files, defaults

__all__ = ["health", "intake", "quotes", "packages", "files", "defaults"]
```

(Note: `files` was already added in PR 3 — keep whatever the current state is, append `defaults`.)

Modify `noaa-procurement-system/backend/app/main.py` (after the existing `include_router` calls around line 67):

```python
    app.include_router(defaults.router, prefix=settings.API_V1_PREFIX, tags=["Defaults"])
```

Add `defaults` to the route imports if needed.

- [ ] **Step 6: Run the route tests to confirm pass**

```bash
cd noaa-procurement-system/backend
pytest tests/test_api/test_defaults.py -v
```

Expected: all 10 tests in the file pass (5 model + 5 route).

- [ ] **Step 7: Run the full backend suite**

```bash
cd noaa-procurement-system/backend
pytest -q
```

Expected: green.

- [ ] **Step 8: Commit**

```bash
git add noaa-procurement-system/backend/app/api/routes/defaults.py \
        noaa-procurement-system/backend/app/api/routes/__init__.py \
        noaa-procurement-system/backend/app/defaults.py \
        noaa-procurement-system/backend/app/main.py \
        noaa-procurement-system/backend/tests/test_api/test_defaults.py
git commit -m "feat(backend): GET/PUT /api/defaults with validate-first writes"
```

---

## Task 3: Backend — Health endpoint exposes `llm_provider`

**Files:**
- Modify: `noaa-procurement-system/backend/app/models/responses.py`
- Modify: `noaa-procurement-system/backend/app/api/routes/health.py`
- Create test: `noaa-procurement-system/backend/tests/test_api/test_health_provider.py`

The Settings About card displays the configured LLM provider. `Settings.LLM_PROVIDER` exists (`app/config.py:27`) but isn't surfaced. Add it to `HealthResponse`.

- [ ] **Step 1: Write the failing test**

Create `noaa-procurement-system/backend/tests/test_api/test_health_provider.py`:

```python
"""Health endpoint must surface llm_provider for the Settings About card."""
from fastapi.testclient import TestClient


def test_health_includes_llm_provider(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert "llm_provider" in body
    assert body["llm_provider"] in {"anthropic", "gemini", "ollama"}
```

- [ ] **Step 2: Run — expect failure**

```bash
cd noaa-procurement-system/backend
pytest tests/test_api/test_health_provider.py -v
```

Expected: assertion error — `llm_provider` not in body.

- [ ] **Step 3: Add `llm_provider` to `HealthResponse`**

Read `app/models/responses.py` and add to `HealthResponse`:

```python
class HealthResponse(BaseModel):
    status: str
    version: str
    environment: str
    checks: dict[str, bool] = {}
    llm_provider: str = "gemini"  # set per-request from Settings
```

(Match the existing field style — if `checks` uses `Field(default_factory=dict)`, mirror that.)

- [ ] **Step 4: Populate it in the route**

Modify `app/api/routes/health.py`:

```python
@router.get("/health", response_model=HealthResponse)
async def health_check(settings: Settings = Depends(get_settings)) -> HealthResponse:
    return HealthResponse(
        status="healthy",
        version="1.0.0",
        environment=settings.APP_ENV,
        checks={"api": True},
        llm_provider=settings.LLM_PROVIDER,
    )
```

Do the same in `readiness_check`.

- [ ] **Step 5: Run tests to verify**

```bash
cd noaa-procurement-system/backend
pytest tests/test_api/test_health_provider.py tests/test_api/test_smoke.py -v
```

Expected: pass; smoke unaffected.

- [ ] **Step 6: Commit**

```bash
git add noaa-procurement-system/backend/app/models/responses.py \
        noaa-procurement-system/backend/app/api/routes/health.py \
        noaa-procurement-system/backend/tests/test_api/test_health_provider.py
git commit -m "feat(backend): expose llm_provider in /api/health"
```

---

## Task 4: docker-compose — make `defaults.json` writeable

**Files:**
- Modify: `noaa-procurement-system/docker-compose.yml`

The current mount is `:ro`. The Settings PUT must be able to update the file from inside the container, so we drop the read-only flag from `defaults.json` (keeping `defaults.example.json` read-only — it's a checked-in template). Single-file bind-mounts persist `write_text` calls back to the host inode, which is what we need.

- [ ] **Step 1: Read `noaa-procurement-system/docker-compose.yml`**

Find the lines (added in the post-PR-4 fixes commit):

```yaml
      - ../defaults.json:/app/defaults.json:ro
      - ../defaults.example.json:/app/defaults.example.json:ro
```

- [ ] **Step 2: Edit — drop `:ro` from the first**

Change to:

```yaml
      - ../defaults.json:/app/defaults.json
      - ../defaults.example.json:/app/defaults.example.json:ro
```

- [ ] **Step 3: Smoke-check the YAML parses**

```bash
docker compose -f noaa-procurement-system/docker-compose.yml config >/dev/null
```

Expected: exits 0.

- [ ] **Step 4: Commit**

```bash
git add noaa-procurement-system/docker-compose.yml
git commit -m "fix(docker): allow backend to write defaults.json"
```

---

## Task 5: Frontend — types, API client, hooks

**Files:**
- Modify: `noaa-procurement-system/frontend/src/types/index.ts`
- Create: `noaa-procurement-system/frontend/src/api/defaults.ts`
- Create: `noaa-procurement-system/frontend/src/api/health.ts`
- Create: `noaa-procurement-system/frontend/src/hooks/useDefaults.ts`
- Create: `noaa-procurement-system/frontend/src/hooks/useHealth.ts`

Pure plumbing — no UI yet, no tests beyond what the Settings page test will exercise.

- [ ] **Step 1: Add types**

Append to `noaa-procurement-system/frontend/src/types/index.ts`:

```typescript
// ----- Defaults (Settings) -----

export interface OfficeDefaults {
  name: string;
  line_office: string;
  fisma_id: string;
}

export interface ContactDefaults {
  name: string;
  phone: string;
  email: string;
}

export type SolicitationProcedures =
  | 'SIMPLIFIED ACQUISITION'
  | 'FAR PART 12'
  | 'FAR PART 15';

export interface IaaAttachmentBDefaults {
  poc_name: string;
  poc_email: string;
  ppa_title: string;
  fy25_carryover: 'Yes' | 'No';
  bil_ira_funds: 'Yes' | 'No';
  solicitation_procedures: SolicitationProcedures;
  protech_nmits: 'Yes' | 'No';
  statutory_requirement: string;
  maintain_improve_operations: string;
}

export interface Defaults {
  office: OfficeDefaults;
  contacts: {
    task_manager: ContactDefaults;
    requisitioner: ContactDefaults;
    other_poc: ContactDefaults;
  };
  iaa_attachment_b: IaaAttachmentBDefaults;
}

// ----- Health -----

export interface HealthResponse {
  status: string;
  version: string;
  environment: string;
  checks: Record<string, boolean>;
  llm_provider: string;
}
```

- [ ] **Step 2: Create `src/api/defaults.ts`**

```typescript
import apiClient from './client';
import type { Defaults } from '@/types';

export const defaultsApi = {
  get: async (): Promise<Defaults> => {
    const response = await apiClient.get<Defaults>('/defaults');
    return response.data;
  },
  update: async (data: Defaults): Promise<Defaults> => {
    const response = await apiClient.put<Defaults>('/defaults', data);
    return response.data;
  },
};

export default defaultsApi;
```

- [ ] **Step 3: Create `src/api/health.ts`**

```typescript
import apiClient from './client';
import type { HealthResponse } from '@/types';

export const healthApi = {
  get: async (): Promise<HealthResponse> => {
    const response = await apiClient.get<HealthResponse>('/health');
    return response.data;
  },
};

export default healthApi;
```

- [ ] **Step 4: Create `src/hooks/useDefaults.ts`**

```typescript
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import toast from 'react-hot-toast';
import { defaultsApi } from '@/api/defaults';
import type { Defaults } from '@/types';

export const defaultsKey = ['defaults'] as const;

export function useDefaults() {
  return useQuery({
    queryKey: defaultsKey,
    queryFn: defaultsApi.get,
    staleTime: 60_000,
  });
}

export function useUpdateDefaults() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: Defaults) => defaultsApi.update(data),
    onSuccess: (data) => {
      qc.setQueryData(defaultsKey, data);
      toast.success('Settings saved.');
    },
    onError: (err: unknown) => {
      const msg = (err as { message?: string })?.message || 'Failed to save settings';
      toast.error(msg);
    },
  });
}
```

- [ ] **Step 5: Create `src/hooks/useHealth.ts`**

```typescript
import { useQuery } from '@tanstack/react-query';
import { healthApi } from '@/api/health';

export const healthKey = ['health'] as const;

export function useHealth() {
  return useQuery({
    queryKey: healthKey,
    queryFn: healthApi.get,
    staleTime: 5 * 60_000,
  });
}
```

- [ ] **Step 6: Type-check passes**

```bash
cd noaa-procurement-system/frontend
npx tsc --noEmit
```

Expected: no errors. (Hooks are unused so far — that's fine, tsc doesn't flag unused exports.)

- [ ] **Step 7: Commit**

```bash
git add noaa-procurement-system/frontend/src/types/index.ts \
        noaa-procurement-system/frontend/src/api/defaults.ts \
        noaa-procurement-system/frontend/src/api/health.ts \
        noaa-procurement-system/frontend/src/hooks/useDefaults.ts \
        noaa-procurement-system/frontend/src/hooks/useHealth.ts
git commit -m "feat(frontend): defaults + health api clients and hooks"
```

---

## Task 6: Frontend — section components

**Files:**
- Create: `noaa-procurement-system/frontend/src/components/settings/OfficeSection.tsx`
- Create: `noaa-procurement-system/frontend/src/components/settings/ContactsSection.tsx`
- Create: `noaa-procurement-system/frontend/src/components/settings/IaaSection.tsx`
- Create: `noaa-procurement-system/frontend/src/components/settings/AboutCard.tsx`

Each section is a pure-presentational component that takes a react-hook-form `register`/`control`/`errors` set scoped to its slice of the schema. The parent (`Settings.tsx` in Task 7) owns the `useForm` instance, the `useUpdateDefaults` mutation, and the sticky save bar.

We use `react-hook-form`'s `<Controller>` only where needed (selects). Plain `register` covers text inputs.

Reuse existing UI primitives from `frontend/src/components/ui/`: `FormField`, `Input`, `Select`, `Textarea`, `Card`.

- [ ] **Step 1: Create `OfficeSection.tsx`**

```tsx
import type { UseFormRegister, FieldErrors } from 'react-hook-form';
import { Card } from '@/components/ui/Card';
import { FormField } from '@/components/ui/FormField';
import { Input } from '@/components/ui/Input';
import type { Defaults } from '@/types';

interface Props {
  register: UseFormRegister<Defaults>;
  errors: FieldErrors<Defaults>;
}

export function OfficeSection({ register, errors }: Props) {
  return (
    <Card>
      <h2 className="text-lg font-semibold text-gray-900">Office</h2>
      <p className="mt-1 text-sm text-gray-500">
        Identifies your lab on every generated package.
      </p>
      <div className="mt-4 grid gap-4 sm:grid-cols-2">
        <FormField label="Name" htmlFor="office-name" required error={errors.office?.name?.message}>
          <Input id="office-name" {...register('office.name', { required: 'Required' })} />
        </FormField>
        <FormField label="Line office" htmlFor="office-lo" required error={errors.office?.line_office?.message}>
          <Input id="office-lo" {...register('office.line_office', { required: 'Required' })} />
        </FormField>
        <FormField label="FISMA ID" htmlFor="office-fisma" required error={errors.office?.fisma_id?.message}>
          <Input id="office-fisma" {...register('office.fisma_id', { required: 'Required' })} />
        </FormField>
      </div>
    </Card>
  );
}
```

- [ ] **Step 2: Create `ContactsSection.tsx`**

```tsx
import type { UseFormRegister, FieldErrors } from 'react-hook-form';
import { Card } from '@/components/ui/Card';
import { FormField } from '@/components/ui/FormField';
import { Input } from '@/components/ui/Input';
import type { Defaults } from '@/types';

const PHONE_RE = /^\d{3}-\d{3}-\d{4}$/;
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const KEYS = ['task_manager', 'requisitioner', 'other_poc'] as const;
const LABELS: Record<typeof KEYS[number], string> = {
  task_manager: 'Task Manager',
  requisitioner: 'Requisitioner',
  other_poc: 'Other POC',
};

interface Props {
  register: UseFormRegister<Defaults>;
  errors: FieldErrors<Defaults>;
}

export function ContactsSection({ register, errors }: Props) {
  return (
    <Card>
      <h2 className="text-lg font-semibold text-gray-900">NOAALink Contacts</h2>
      <p className="mt-1 text-sm text-gray-500">
        Pre-fills NOAALink Worksheet fields Text4–Text12 on every package.
      </p>
      <div className="mt-4 space-y-6">
        {KEYS.map((key) => (
          <div key={key}>
            <h3 className="text-sm font-medium text-gray-900">{LABELS[key]}</h3>
            <div className="mt-2 grid gap-4 sm:grid-cols-3">
              <FormField label="Name" htmlFor={`${key}-name`} required error={errors.contacts?.[key]?.name?.message}>
                <Input id={`${key}-name`} {...register(`contacts.${key}.name`, { required: 'Required' })} />
              </FormField>
              <FormField label="Phone" htmlFor={`${key}-phone`} required helpText="XXX-XXX-XXXX" error={errors.contacts?.[key]?.phone?.message}>
                <Input
                  id={`${key}-phone`}
                  {...register(`contacts.${key}.phone`, {
                    required: 'Required',
                    pattern: { value: PHONE_RE, message: 'Use XXX-XXX-XXXX' },
                  })}
                />
              </FormField>
              <FormField label="Email" htmlFor={`${key}-email`} required error={errors.contacts?.[key]?.email?.message}>
                <Input
                  id={`${key}-email`}
                  type="email"
                  {...register(`contacts.${key}.email`, {
                    required: 'Required',
                    pattern: { value: EMAIL_RE, message: 'Invalid email' },
                  })}
                />
              </FormField>
            </div>
          </div>
        ))}
      </div>
    </Card>
  );
}
```

- [ ] **Step 3: Create `IaaSection.tsx`**

```tsx
import type { UseFormRegister, FieldErrors } from 'react-hook-form';
import { Card } from '@/components/ui/Card';
import { FormField } from '@/components/ui/FormField';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { Textarea } from '@/components/ui/Textarea';
import type { Defaults } from '@/types';

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

interface Props {
  register: UseFormRegister<Defaults>;
  errors: FieldErrors<Defaults>;
}

export function IaaSection({ register, errors }: Props) {
  const e = errors.iaa_attachment_b;
  return (
    <Card>
      <h2 className="text-lg font-semibold text-gray-900">IAA Attachment B Boilerplate</h2>
      <p className="mt-1 text-sm text-gray-500">
        Appears on every IAA Attachment B your team generates.
      </p>
      <div className="mt-4 grid gap-4 sm:grid-cols-2">
        <FormField label="POC name" htmlFor="iaa-poc-name" required error={e?.poc_name?.message}>
          <Input id="iaa-poc-name" {...register('iaa_attachment_b.poc_name', { required: 'Required' })} />
        </FormField>
        <FormField label="POC email" htmlFor="iaa-poc-email" required error={e?.poc_email?.message}>
          <Input
            id="iaa-poc-email"
            type="email"
            {...register('iaa_attachment_b.poc_email', {
              required: 'Required',
              pattern: { value: EMAIL_RE, message: 'Invalid email' },
            })}
          />
        </FormField>
        <FormField label="PPA title" htmlFor="iaa-ppa" required error={e?.ppa_title?.message}>
          <Input id="iaa-ppa" {...register('iaa_attachment_b.ppa_title', { required: 'Required' })} />
        </FormField>
        <FormField label="FY25 carryover" htmlFor="iaa-fy25" required error={e?.fy25_carryover?.message}>
          <Select id="iaa-fy25" {...register('iaa_attachment_b.fy25_carryover')}>
            <option value="No">No</option>
            <option value="Yes">Yes</option>
          </Select>
        </FormField>
        <FormField label="BIL/IRA funds" htmlFor="iaa-bil" required error={e?.bil_ira_funds?.message}>
          <Select id="iaa-bil" {...register('iaa_attachment_b.bil_ira_funds')}>
            <option value="No">No</option>
            <option value="Yes">Yes</option>
          </Select>
        </FormField>
        <FormField label="ProTech NMITS" htmlFor="iaa-protech" required error={e?.protech_nmits?.message}>
          <Select id="iaa-protech" {...register('iaa_attachment_b.protech_nmits')}>
            <option value="No">No</option>
            <option value="Yes">Yes</option>
          </Select>
        </FormField>
        <FormField label="Solicitation procedures" htmlFor="iaa-sol" required error={e?.solicitation_procedures?.message}>
          <Select id="iaa-sol" {...register('iaa_attachment_b.solicitation_procedures')}>
            <option value="SIMPLIFIED ACQUISITION">Simplified acquisition</option>
            <option value="FAR PART 12">FAR Part 12</option>
            <option value="FAR PART 15">FAR Part 15</option>
          </Select>
        </FormField>
      </div>
      <div className="mt-4 grid gap-4">
        <FormField label="Statutory requirement" htmlFor="iaa-stat" required error={e?.statutory_requirement?.message}>
          <Textarea id="iaa-stat" rows={3} {...register('iaa_attachment_b.statutory_requirement', { required: 'Required' })} />
        </FormField>
        <FormField label="Maintain/improve operations" htmlFor="iaa-mio" required error={e?.maintain_improve_operations?.message}>
          <Textarea id="iaa-mio" rows={3} {...register('iaa_attachment_b.maintain_improve_operations', { required: 'Required' })} />
        </FormField>
      </div>
    </Card>
  );
}
```

- [ ] **Step 4: Create `AboutCard.tsx`**

```tsx
import { Card } from '@/components/ui/Card';
import { useHealth } from '@/hooks/useHealth';

const APP_VERSION = (typeof __APP_VERSION__ !== 'undefined' ? __APP_VERSION__ : 'dev') as string;

export function AboutCard() {
  const { data: health, isLoading } = useHealth();

  return (
    <Card>
      <h2 className="text-lg font-semibold text-gray-900">About</h2>
      <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
        <dt className="text-gray-500">App version</dt>
        <dd className="text-gray-900">{APP_VERSION}</dd>

        <dt className="text-gray-500">Backend status</dt>
        <dd className="text-gray-900">{isLoading ? '…' : health?.status ?? 'unknown'}</dd>

        <dt className="text-gray-500">LLM provider</dt>
        <dd className="text-gray-900">{isLoading ? '…' : health?.llm_provider ?? 'unknown'}</dd>

        <dt className="text-gray-500">Environment</dt>
        <dd className="text-gray-900">{isLoading ? '…' : health?.environment ?? 'unknown'}</dd>
      </dl>
    </Card>
  );
}
```

The `__APP_VERSION__` global comes from a Vite `define` in `vite.config.ts`. Add it now:

- [ ] **Step 5: Wire `__APP_VERSION__` through Vite**

Read `noaa-procurement-system/frontend/vite.config.ts`. Inside the `defineConfig({ ... })` call, add a `define` block (or extend an existing one):

```typescript
import pkg from './package.json' with { type: 'json' };
// ...
define: {
  __APP_VERSION__: JSON.stringify(pkg.version),
},
```

And declare it for TS in `noaa-procurement-system/frontend/src/vite-env.d.ts` (create if missing) or `src/types/index.ts` — append:

```typescript
declare const __APP_VERSION__: string;
```

- [ ] **Step 6: Type-check**

```bash
cd noaa-procurement-system/frontend
npx tsc --noEmit
```

Expected: pass. (Components are unused but exported — fine.)

- [ ] **Step 7: Commit**

```bash
git add noaa-procurement-system/frontend/src/components/settings/ \
        noaa-procurement-system/frontend/vite.config.ts \
        noaa-procurement-system/frontend/src/types/index.ts
git commit -m "feat(frontend): Settings section components"
```

---

## Task 7: Frontend — `Settings.tsx` page + tests

**Files:**
- Modify: `noaa-procurement-system/frontend/src/pages/Settings.tsx` (replace stub)
- Create: `noaa-procurement-system/frontend/tests/pages/Settings.test.tsx`
- Modify: `noaa-procurement-system/frontend/tests/mocks/handlers.ts` (add defaults handlers)

The page does:
1. `useDefaults()` to load. While loading: skeleton card layout. On error: inline error card with retry button.
2. `useForm<Defaults>({ defaultValues: data })` populated from the query (use `reset(data)` once loaded).
3. Renders the four section cards.
4. Sticky bottom bar with a Save button — disabled when `!formState.isDirty` or `!formState.isValid` or mutation pending.
5. On submit: `useUpdateDefaults().mutate(data, { onSuccess: () => reset(data) })` so `isDirty` resets to false.

- [ ] **Step 1: Add MSW handlers**

Read `noaa-procurement-system/frontend/tests/mocks/handlers.ts`. Append:

```typescript
import { http, HttpResponse } from 'msw';

const SAMPLE_DEFAULTS = {
  office: { name: 'NOAA Test', line_office: 'OAR/GSL', fisma_id: 'NOAA0001' },
  contacts: {
    task_manager: { name: 'TM', phone: '303-555-1212', email: 'tm@noaa.gov' },
    requisitioner: { name: 'RQ', phone: '303-555-1213', email: 'rq@noaa.gov' },
    other_poc: { name: 'OP', phone: '303-555-1214', email: 'op@noaa.gov' },
  },
  iaa_attachment_b: {
    poc_name: 'PN',
    poc_email: 'pn@noaa.gov',
    ppa_title: 'PPA',
    fy25_carryover: 'No',
    bil_ira_funds: 'No',
    solicitation_procedures: 'SIMPLIFIED ACQUISITION',
    protech_nmits: 'No',
    statutory_requirement: 'stat',
    maintain_improve_operations: 'mio',
  },
};

export const defaultsHandlers = [
  http.get('/api/defaults', () => HttpResponse.json(SAMPLE_DEFAULTS)),
  http.put('/api/defaults', async ({ request }) => HttpResponse.json(await request.json())),
  http.get('/api/health', () =>
    HttpResponse.json({
      status: 'healthy',
      version: '1.0.0',
      environment: 'test',
      checks: { api: true },
      llm_provider: 'gemini',
    })
  ),
];
```

Then merge `defaultsHandlers` into the exported `handlers` array (extend whichever array is already exported). If a `/api/health` handler already exists, replace it with the new one — same path.

- [ ] **Step 2: Write the failing test**

Create `noaa-procurement-system/frontend/tests/pages/Settings.test.tsx`:

```tsx
import { describe, it, expect, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { Toaster } from 'react-hot-toast';
import Settings from '@/pages/Settings';

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <Toaster />
        <Settings />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe('Settings page', () => {
  it('loads defaults and pre-fills the form', async () => {
    renderPage();
    expect(await screen.findByLabelText(/^Name$/i)).toHaveValue('NOAA Test');
    expect(screen.getByLabelText(/Line office/i)).toHaveValue('OAR/GSL');
    expect(screen.getByLabelText(/PPA title/i)).toHaveValue('PPA');
  });

  it('Save button is disabled until the form is dirty', async () => {
    renderPage();
    const save = await screen.findByRole('button', { name: /save/i });
    expect(save).toBeDisabled();

    const user = userEvent.setup();
    const name = screen.getByLabelText(/^Name$/i);
    await user.clear(name);
    await user.type(name, 'NOAA Refreshed');
    expect(save).toBeEnabled();
  });

  it('shows inline phone validation error and keeps Save disabled', async () => {
    renderPage();
    await screen.findByLabelText(/^Name$/i);
    const user = userEvent.setup();
    const phone = screen.getByLabelText(/Phone/i, { selector: 'input#task_manager-phone' });
    await user.clear(phone);
    await user.type(phone, '5551212');
    const save = screen.getByRole('button', { name: /save/i });
    await user.click(save); // triggers validation
    expect(await screen.findByText(/Use XXX-XXX-XXXX/i)).toBeInTheDocument();
  });

  it('submits a PUT and resets the dirty state on success', async () => {
    renderPage();
    const user = userEvent.setup();
    const name = await screen.findByLabelText(/^Name$/i);
    await user.clear(name);
    await user.type(name, 'NOAA Refreshed');

    const save = screen.getByRole('button', { name: /save/i });
    await user.click(save);

    await waitFor(() => expect(save).toBeDisabled());
    expect(name).toHaveValue('NOAA Refreshed');
  });

  it('renders the About card with health data', async () => {
    renderPage();
    expect(await screen.findByText(/LLM provider/i)).toBeInTheDocument();
    expect(await screen.findByText('gemini')).toBeInTheDocument();
  });
});
```

- [ ] **Step 3: Run — expect failure**

```bash
cd noaa-procurement-system/frontend
npx vitest run tests/pages/Settings.test.tsx
```

Expected: tests fail because `Settings` is still the stub (no labels match).

- [ ] **Step 4: Implement `Settings.tsx`**

Replace `noaa-procurement-system/frontend/src/pages/Settings.tsx`:

```tsx
import { useEffect } from 'react';
import { useForm } from 'react-hook-form';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Skeleton } from '@/components/ui/Skeleton';
import { OfficeSection } from '@/components/settings/OfficeSection';
import { ContactsSection } from '@/components/settings/ContactsSection';
import { IaaSection } from '@/components/settings/IaaSection';
import { AboutCard } from '@/components/settings/AboutCard';
import { useDefaults, useUpdateDefaults } from '@/hooks/useDefaults';
import type { Defaults } from '@/types';

export default function Settings() {
  const { data, isLoading, isError, refetch } = useDefaults();
  const update = useUpdateDefaults();

  const form = useForm<Defaults>({ mode: 'onTouched' });
  const { register, handleSubmit, reset, formState } = form;
  const { errors, isDirty, isValid } = formState;

  useEffect(() => {
    if (data) reset(data);
  }, [data, reset]);

  if (isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-64 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  if (isError || !data) {
    return (
      <Card>
        <h2 className="text-lg font-semibold text-gray-900">Couldn't load settings</h2>
        <p className="mt-1 text-sm text-gray-500">Try again — the backend may be starting up.</p>
        <Button className="mt-3" onClick={() => refetch()}>Retry</Button>
      </Card>
    );
  }

  const onSubmit = (values: Defaults) =>
    update.mutate(values, { onSuccess: (saved) => reset(saved) });

  return (
    <form onSubmit={handleSubmit(onSubmit)} className="pb-24">
      <header className="mb-6">
        <h1 className="text-2xl font-bold text-gray-900">Settings</h1>
        <p className="mt-1 text-sm text-gray-500">
          Team defaults shared by the web app and the CLI wizard. Saved to <code>defaults.json</code>.
        </p>
      </header>

      <div className="space-y-4">
        <OfficeSection register={register} errors={errors} />
        <ContactsSection register={register} errors={errors} />
        <IaaSection register={register} errors={errors} />
        <AboutCard />
      </div>

      <div className="fixed inset-x-0 bottom-0 border-t border-gray-200 bg-white py-3 px-6 shadow-md">
        <div className="mx-auto flex max-w-6xl items-center justify-end gap-3">
          {isDirty && <span className="text-sm text-gray-500">Unsaved changes</span>}
          <Button type="submit" disabled={!isDirty || !isValid || update.isPending}>
            {update.isPending ? 'Saving…' : 'Save'}
          </Button>
        </div>
      </div>
    </form>
  );
}
```

Notes:
- `mode: 'onTouched'` makes inline validation appear after the user blurs a field, not on every keystroke.
- `reset(saved)` after PUT clears `isDirty`, which disables the Save button — the test in Step 2 relies on this.
- The sticky save bar uses `fixed inset-x-0 bottom-0`. The form has `pb-24` so content scrolls clear of the bar.

- [ ] **Step 5: Run the tests**

```bash
cd noaa-procurement-system/frontend
npx vitest run tests/pages/Settings.test.tsx
```

Expected: all 5 tests pass.

- [ ] **Step 6: Run the full vitest suite**

```bash
cd noaa-procurement-system/frontend
npm run test:run
```

Expected: green. (Existing 120+ tests + 5 new = ~125+.)

- [ ] **Step 7: Commit**

```bash
git add noaa-procurement-system/frontend/src/pages/Settings.tsx \
        noaa-procurement-system/frontend/tests/pages/Settings.test.tsx \
        noaa-procurement-system/frontend/tests/mocks/handlers.ts
git commit -m "feat(frontend): Settings page with defaults editor"
```

---

## Task 8: Final verification & PR

**Files:** none (verification only).

- [ ] **Step 1: Backend full suite**

```bash
cd noaa-procurement-system/backend
pytest -q
```

Expected: all tests pass.

- [ ] **Step 2: Frontend full suite + type-check + build**

```bash
cd noaa-procurement-system/frontend
npm run test:run
npx tsc --noEmit
npm run build
```

Expected: vitest green, tsc clean, vite build succeeds.

- [ ] **Step 3: Lint**

```bash
cd noaa-procurement-system/frontend
npm run lint
```

Expected: no errors. Fix any warnings introduced by the new files inline.

- [ ] **Step 4: Manual smoke (optional, recommended)**

```bash
cd noaa-procurement-system && docker compose up --build
```

In the browser:
1. Visit `http://localhost:3000/settings` — loads pre-filled defaults.
2. Change an office name. Save button enables.
3. Click Save — toast appears, button disables again, name persisted.
4. On the host, `cat defaults.json` shows the new name.
5. Change a phone to `5551212` — inline error appears; Save disabled.

- [ ] **Step 5: Push branch and open PR**

```bash
git push -u origin pr5-settings
gh pr create --title "PR 5: Settings — defaults editor" --body "$(cat <<'EOF'
## Summary
- New `GET`/`PUT /api/defaults` endpoints with Pydantic validation
- New Settings page (Office, Contacts, IAA Attachment B sections + About card)
- Health endpoint exposes `llm_provider`
- `defaults.json` mount made writeable in docker-compose

## Test plan
- [ ] `pytest` (backend) — all tests pass
- [ ] `npm run test:run` (frontend) — all tests pass
- [ ] `npm run build` succeeds
- [ ] Manual: edit office name → save → reload → persisted
- [ ] Manual: bad phone → inline error → Save disabled

🤖 Generated with [Claude Code](https://claude.com/claude-code)
EOF
)"
```

---

## Self-review

**Spec coverage:**
- §3 Office name/line_office/fisma_id → Task 6 OfficeSection.
- §3 Three contacts × name/phone/email with phone XXX-XXX-XXXX + standard email validation → Task 1 (server) + Task 6 (client).
- §3 IAA Attachment B fields incl. three Yes/No selects + solicitation_procedures select + two textareas → Task 1 + Task 6 IaaSection.
- §3 Sticky Save disabled until dirty + valid → Task 7 button logic.
- §3 Toast on success → Task 5 mutation `onSuccess`.
- §3 React-query invalidates `defaults` → Task 5 sets `defaultsKey` data directly (equivalent + avoids extra GET).
- §3 About footer (LLM_PROVIDER, version, /health) → Task 6 AboutCard.
- §4 Backend additions: `GET /defaults` (no `_comment`) → Task 2; `PUT /defaults` with schema validation + cache invalidation + crash-safe-ish write → Task 2; the original spec's tempfile+os.replace is replaced with validate-first + single-call write, with the rationale documented in code (Docker bind-mount-single-file constraint).
- §6.2 Backend tests: GET shape, PUT happy, PUT 422, atomic-write integrity (we test "invalid input does not modify on-disk file" — equivalent to the spec's atomic-integrity intent), summary tests already covered → Task 2.

**Placeholder scan:** none — every step lists exact code or exact commands.

**Type consistency:**
- Backend `Defaults` shape (office/contacts/iaa_attachment_b) matches the frontend `Defaults` interface 1:1.
- `ContactDefaults` keys (`name`/`phone`/`email`) consistent across Pydantic + TS.
- `IaaAttachmentBDefaults` field names match between backend Pydantic model and frontend TS — verified field-by-field against `defaults.example.json`.
- Hook names `useDefaults` / `useUpdateDefaults` consistent between Task 5 (definition) and Task 7 (consumer).
- `defaultsKey` from Task 5 used implicitly via the mutation's `setQueryData` — consistent.

No fixes needed.
