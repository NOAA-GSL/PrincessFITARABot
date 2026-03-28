# NOAA Procurement — Containerized Web Application Implementation Plan

## Current State Assessment

The backend is more complete than it appears. The gaps are concentrated in the frontend
(no page components exist yet) and a handful of missing API endpoints. Nothing needs to be
rewritten — the CLI logic has already been ported to the backend processors.

---

## Architecture

```
Browser (React + Vite + TailwindCSS)
    |
  Nginx (port 3000 → 80) — serves SPA, proxies /api → backend
    |
FastAPI Backend (port 8000)
    ├── LLM Provider (runtime-selected)
    │     ├── Gemini via Vertex AI  ← current default
    │     ├── Anthropic Claude      ← fallback
    │     └── Ollama (local)        ← optional
    ├── File System (Docker named volumes)
    │     ├── /app/uploads/         ← vendor quote PDFs
    │     ├── /app/output/          ← session JSON + generated docs
    │     └── /app/templates/       ← NOAA form templates (read-only)
    └── Redis  ← background task progress tracking

MinIO  ← wired in config, ready for prod file storage migration
Ollama ← optional, activate with --profile local-llm
```

---

## User Flow Through the Web UI

```
Step 1 → Basic Info
         Requisition number, procurement name, contract type, requirement type
         → POST /api/intake

Step 2 → Upload Vendor Quote (optional)
         Drag-and-drop PDF
         → POST /api/quotes/upload
         → POST /api/quotes/{id}/analyze  (LLM extracts vendor, total, dates)
         → Extracted data shown in review table, user can correct

Step 3 → Procurement Details
         Pre-populated from quote extraction:
         Period of performance, estimated value, delivery schedule,
         contact info, FITARA fields (ITIA, FAAPS, FISMA IDs)

Step 4 → Compliance Flags
         Section 508 applicable? (toggles ICT fields)
         Sole source / brand name? (toggles rationale type)
         Renewal? (toggles prior contract fields)

Step 5 → Generate AI Content
         Button triggers → POST /api/content/generate
         LLM writes: Purpose, Background, Technical Specs,
                     Special Requirements, Basis of Estimate,
                     Sole Source Rationale
         All sections editable before proceeding

Step 6 → Generate Package
         Pre-flight validation checklist
         → POST /api/packages/generate (background task)
         Progress bar polls → GET /api/packages/{id}/status
         On complete: document list + individual downloads
         → GET /api/packages/{id}/download  (ZIP of all)
```

---

## What Already Works vs. What Needs Building

### Backend — Complete

| Component | Notes |
|---|---|
| `app/processors/form_filler.py` | All 6 form types + summary: IGCE, SON, Brand/Sole Source, 508, NOAALink, FITARA, Package Summary |
| `app/llm/` (all providers) | Gemini, Anthropic, Ollama — full abstraction with `generate_content()` and `extract_quote_data()` |
| `app/models/` | IntakeData, ExtractedQuoteData, PackageStatus — comprehensive |
| `POST /api/packages/generate` | Background task, ZIP assembly |
| `POST /api/quotes/upload` + `/analyze` | LLM extraction from PDF |
| `POST/GET/PUT/DELETE /api/intake/{id}` | Session CRUD |
| `GET /api/packages` | List all packages (paginated) |
| `GET /api/packages/{id}` | Get individual package details |
| `GET /api/packages/{id}/download` | Download package ZIP |

### Backend — Missing Endpoints

| Endpoint | Why Needed |
|---|---|
| `GET /api/intake` | Dashboard list of all sessions (frontend `intakeApi.list()` calls it) |
| `POST /api/content/generate` | **Most critical** — triggers LLM narrative generation for Step 5 |
| `GET /api/packages/{id}/status` | Progress polling during package generation (frontend `packagesApi.getStatus()` calls it) |
| `GET /api/quotes?intake_id=X` | Step 2 re-visit loads prior uploaded quotes (frontend `quotesApi.listByIntake()` calls it) |
| `DELETE /api/quotes/{id}` | Remove incorrectly uploaded quotes (frontend `quotesApi.delete()` calls it) |
| `GET /api/files/{path}` | Individual document downloads (referenced in `create_document_record()`) |
| `POST /api/intake/{id}/validate` | Pre-flight check before generating package |

### Backend — Bugs to Fix

- **Quote analysis result not persisted to disk** — `POST /api/quotes/{id}/analyze` returns
  the `ExtractedQuoteData` directly but never writes it to
  `output/quote-analysis/{quote_id}.json`. The `GET /api/quotes/{quote_id}` handler looks for
  that file and won't find it.
- **Package ZIP path reconstruction is fragile** — `generate_package_documents()` line 147
  reconstructs the file path from a `download_url` string by doing string replacement
  (`doc["download_url"].replace("/api/files/", ...)`). This breaks if paths contain special
  characters or the API prefix changes. Should use the actual `Path` object directly.
- **LibreOffice does not support concurrent subprocess calls** — `_convert_to_pdf()` runs
  `libreoffice --headless` without any mutex. Concurrent package generation for multiple
  users will fail with LibreOffice lock conflicts. Needs serialization via a task queue or
  per-request `--env:UserInstallation` profile directory.
- **Backend `upload_quote` doesn't accept `intake_id`** — The frontend `quotesApi.upload()`
  sends an `intake_id` field in the form data, but the backend `upload_quote()` handler
  ignores it. There is no way to associate a quote with an intake session after upload.
- **Gemini SDK uses synchronous call in async handler** — `GeminiProvider._call()` uses
  `self.client.models.generate_content()` synchronously. This blocks the event loop during
  LLM calls. Should either use the async variant or run in a thread executor.

### Frontend — Complete

| Component | Notes |
|---|---|
| `api/client.ts` | Axios instance with error interceptor |
| `api/intake.ts` | Full CRUD + `list()` method |
| `api/quotes.ts` | Upload, analyze, get, list-by-intake, delete |
| `api/packages.ts` | Generate, getById, list, getStatus, download, `downloadAndSave()` helper |
| `types/index.ts` | TypeScript type definitions (field name alignment needed — see below) |
| `components/layout/Header.tsx` | NOAA-branded header |
| `components/layout/Sidebar.tsx` | Navigation sidebar |

### Frontend — Needs Building

| Component | Complexity |
|---|---|
| `components/layout/Layout.tsx` | Low — wraps Header + Sidebar + `<Outlet>` |
| `frontend/Dockerfile` | Low — standard node build stage → nginx serve stage |
| `pages/Dashboard.tsx` | Medium — session/package tables, stats cards |
| `pages/NewProcurement.tsx` | High — 6-step wizard, all form fields, quote upload/review |
| `pages/PackageDetails.tsx` | Medium — document list, individual + ZIP download |
| `pages/Settings.tsx` | Low — health status display, LLM provider indicator |

### Type Alignment Required Before Building Forms

The frontend `types/index.ts` and `api/intake.ts` field names diverge from backend model
field names. Align to backend names before building any wizard form components.

| Frontend (current) | Backend (authoritative) | Notes |
|---|---|---|
| `pr_number` | `requisition_number` | In both `IntakeData` type and `CreateIntakeRequest` |
| `pr_title` | `procurement_name` | In both `IntakeData` type and `CreateIntakeRequest` |
| `procurement_type` | `requirement_type` | Enum values also differ: backend uses `IT`, `Services`, `Supplies` |
| `is_508_compliant` | `section_508_applicable` | Boolean field |
| `CreateIntakeRequest.estimated_value` (number) | Not on `IntakeCreate` | Backend `IntakeCreate` has only 4 fields; `estimated_value` belongs on `IntakeUpdate` |
| `CreateIntakeRequest.description` | Not on backend | Backend has no `description` field; purpose/background are generated by LLM |
| `Quote.intake_id` | Not tracked | Backend upload doesn't accept `intake_id` — needs to be added |
| `GeneratedDocument.type` + `.path` | `filename` + `file_type` + `download_url` | Backend uses flat fields, not a `type` enum |
| `PaginatedResponse.items` + `.page_size` + `.total_pages` | `packages` + `.per_page` (no `total_pages`) | Backend package list uses different field names |

### Frontend API Client Mismatches

The API client methods also need fixes to match actual backend request/response shapes:

| Frontend API method | Issue |
|---|---|
| `packagesApi.generate()` | Sends `{ intake_id, include_documents }` but backend expects `PackageGenerateRequest` with `intake_id`, `include_sole_source`, `convert_to_pdf` |
| `packagesApi.getStatus()` | Calls `GET /packages/{id}/status` but endpoint doesn't exist — use `GET /packages/{id}` and check `.status` field |
| `quotesApi.upload()` | Sends `intake_id` in form data but backend doesn't read it |
| `quotesApi.analyze()` | Response type expects `{ extracted_data, confidence_score }` but backend returns `QuoteAnalysisResponse` with `{ extracted_data, status, llm_provider, processing_time_ms }` |
| `intakeApi.list()` | Backend endpoint doesn't exist yet |

---

## Docker Services

```yaml
services:
  backend:    # FastAPI + LibreOffice + all Python deps
              # Dockerfile exists in backend/

  frontend:   # Nginx serving React production build
              # Dockerfile MISSING — must be created

  redis:      # Background task progress cache (configured, not yet called in code)

  minio:      # Object storage (configured, ready for prod migration)

  ollama:     # Optional local LLM — activate with: docker compose --profile local-llm up
```

Credentials volume mount needed in backend service for Gemini/Vertex AI:

```yaml
volumes:
  - ./credentials:/app/credentials:ro
```

Note: The `docker-compose.yml` currently has the credentials volume mount commented out.
Uncomment and set `GOOGLE_APPLICATION_CREDENTIALS=/app/credentials/service-account.json`
in the backend environment for Vertex AI authentication.

---

## CLI Script to Web System Mapping

The scripts in `gov-purchase-packager/` remain usable standalone. Each maps to a
web equivalent already present or planned in the backend.

| CLI Script | Web Equivalent | Status |
|---|---|---|
| `noaa-intake-wizard.py` | Steps 1–4 of wizard + `POST /api/intake` | Needs wizard UI |
| `quote-eval-agent.py` | `POST /api/quotes/{id}/analyze` | Complete |
| `analyze-quote.py` | `extract_with_regex()` in `quotes.py` | Complete |
| `generate-content.py` | `POST /api/content/generate` | Endpoint missing |
| `fill-noaa-forms.py` | `app/processors/form_filler.py` | Complete |
| `assemble-package.py` | Background task in `packages.py` | Complete |
| `validate-package.py` | `POST /api/intake/{id}/validate` | Endpoint missing |

---

## Implementation Phases

### Phase 1 — Make It Run

These items block `docker compose up` or cause an immediate crash on page load.

1. Create `frontend/Dockerfile` (multi-stage: node build → nginx serve, with nginx.conf
   that proxies `/api` to `backend:8000`)
2. Create `components/layout/Layout.tsx` (app crashes on load without it — imported by `App.tsx`)
3. Create stub page components so all routes resolve without error:
   `Dashboard.tsx`, `NewProcurement.tsx`, `PackageDetails.tsx`, `Settings.tsx`
4. Add `GET /api/intake` list endpoint (Dashboard fetch fails with 404 without it)
5. Fix quote analysis persistence — write result JSON to
   `output/quote-analysis/{quote_id}.json` after LLM extraction in `analyze_quote()`
6. Uncomment credentials volume mount in `docker-compose.yml` for Vertex AI auth

### Phase 2 — Type Alignment + Core Wizard

7. Align `types/index.ts` to match backend model field names (see table above)
8. Fix `api/intake.ts` `CreateIntakeRequest` to match backend `IntakeCreate` (4 fields:
   `requisition_number`, `procurement_name`, `contract_type`, `requirement_type`)
9. Fix `api/packages.ts` request/response types to match backend shapes
10. Fix `api/quotes.ts` response types to match backend `QuoteAnalysisResponse`
11. Build wizard Steps 1–2: basic info form + quote upload with LLM review panel
12. Build wizard Steps 3–4: procurement details form + compliance toggle flags
13. Add `POST /api/content/generate` backend endpoint (loads intake → calls
    `llm.generate_content()` per section using `_get_content_generation_prompt()` templates
    → saves results back to intake JSON)
14. Build wizard Step 5: AI content generation with editable result sections
15. Build wizard Step 6: package generation trigger, progress polling, download links

### Phase 3 — Dashboard and Navigation

16. Build `pages/Dashboard.tsx` with session and package tables and stats cards
17. Build `pages/PackageDetails.tsx` with document list and download buttons
18. Add `GET /api/packages/{id}/status` endpoint for progress polling
    (or update frontend to poll `GET /api/packages/{id}` and check `.status` field)
19. Fix Sidebar navigation: `/packages` and `/templates` routes are referenced but
    `/packages` has no list page and `/templates` has no route in `App.tsx`

### Phase 4 — Remaining Endpoints and Pages

20. Add `GET /api/quotes?intake_id=` and `DELETE /api/quotes/{id}` to backend
21. Add `GET /api/files/{path}` for individual document file streaming
22. Add `POST /api/intake/{id}/validate` with pre-flight field checks
23. Add `intake_id` parameter to `POST /api/quotes/upload` to associate quotes
    with intake sessions
24. Build `pages/Settings.tsx` with health status and provider indicator

### Phase 5 — Production Hardening

25. Redis-backed progress tracking for package generation background tasks
    (Redis is configured but not imported or used anywhere in the code)
26. LibreOffice concurrency fix — per-request `--env:UserInstallation` temp directory
    or Redis-backed task queue to serialize DOCX→PDF conversions
27. Fix Gemini SDK blocking call — wrap `_call()` in `asyncio.to_thread()` or use
    the async `generate_content_async()` method
28. Fix package ZIP path reconstruction — pass `Path` objects through instead of
    reconstructing from download URL strings
29. Move hard-coded contacts in `fill_noaalink()` to intake data fields
    (`task_manager_name/phone/email`, `field_delegate` mapped to NOAALink contacts —
    currently hard-coded as "Jenny Fox", "Simon Lile", "Greg Pratt")
30. Add `.env.example` with all required variables; verify `.env` is gitignored

---

## Data Flow: End to End

```
[1]  Browser loads React SPA from Nginx

[2]  Dashboard → GET /api/intake (list) + GET /api/packages (list)

[3]  Step 1: POST /api/intake
     Body:   { requisition_number, procurement_name, contract_type, requirement_type }
     Creates: /app/output/sessions/intake-{id}.json

[4]  Step 2: POST /api/quotes/upload  (multipart PDF)
     Saves:   /app/uploads/quotes/{uuid}-filename.pdf
     Then:    POST /api/quotes/{id}/analyze
              → LLM reads PDF text, returns ExtractedQuoteData
              → Saves: /app/output/quote-analysis/{id}.json   ← BUG FIX NEEDED
     UI shows extracted vendor, total, dates for user review/correction
     PUT /api/intake/{id}  with quote_id + corrected values

[5]  Steps 3–4: PUT /api/intake/{id}  on each wizard "Next"
     Auto-saves all form field changes

[6]  Step 5: POST /api/content/generate
     Body:   { intake_id, content_types: ["purpose", "background", ...] }
     Loads intake JSON → calls llm.generate_content() per section
     Uses _get_content_generation_prompt() templates (5 types defined in base.py)
     Saves generated content back into intake JSON
     Returns: { generated: { purpose, background, technical_specifications, ... } }
     UI shows results in editable textareas
     PUT /api/intake/{id}  with any user edits

[7]  Step 6: POST /api/packages/generate
     Body:   { intake_id, include_sole_source: bool, convert_to_pdf: bool }
     Returns immediately: { id: "pkg-{id}", status: "generating" }
     Background task:
       NOAAFormFiller.fill_igce()              → IGCE-{id}.xlsx
       NOAAFormFiller.fill_statement_of_need() → SON-{id}.docx + .pdf
       NOAAFormFiller.fill_brand_sole_source() → BSS-{id}.docx + .pdf (conditional)
       NOAAFormFiller.fill_section_508()       → 508-{id}.pdf
       NOAAFormFiller.fill_noaalink()          → NOAALink-{id}.pdf
       NOAAFormFiller.fill_fitara()            → FITARA-{id}.pdf
       NOAAFormFiller.create_package_summary() → PACKAGE_SUMMARY.md
       ZIP all → pkg-{id}.zip
       Write status "completed" to package.json
     Frontend polls GET /api/packages/{id} every 2 seconds checking .status field

[8]  Download:
     Individual: GET /api/files/packages/{pkg-id}/IGCE-{id}.xlsx
     All:        GET /api/packages/{id}/download  → streams ZIP
```

---

## Key Files for Implementation Reference

| File | Purpose |
|---|---|
| `frontend/src/App.tsx` | Route declarations — Layout + all 4 pages must be created to match |
| `frontend/src/types/index.ts` | Align field names to backend before building any forms |
| `frontend/src/api/intake.ts` | `CreateIntakeRequest` needs field name fixes |
| `frontend/src/api/packages.ts` | `GeneratePackageRequest` needs field name fixes |
| `frontend/src/api/quotes.ts` | `AnalyzeQuoteResponse` needs field alignment |
| `frontend/src/components/layout/Sidebar.tsx` | Has `/packages` and `/templates` links with no matching routes |
| `backend/app/api/routes/packages.py` | Pattern for background tasks and status; follow for `content/generate` |
| `backend/app/processors/form_filler.py` | Defines exactly which intake fields map to which form outputs |
| `backend/app/llm/base.py` | `_get_content_generation_prompt()` defines 5 content type templates |
| `backend/app/models/intake.py` | Authoritative field definitions — `IntakeCreate` (4 fields), `IntakeUpdate` (40+ fields) |
| `backend/app/config.py` | All settings and defaults — `LLM_PROVIDER`, file paths, CORS |
| `gov-purchase-packager/scripts/noaa-intake-wizard.py` | Reference for all data fields the wizard must collect |
