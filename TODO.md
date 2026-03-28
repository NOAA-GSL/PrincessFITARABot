# NOAA Procurement Web App — Implementation Checklist

Track progress by marking items: `- [x]` when complete.

---

## Phase 1 — Make It Run

_Goal: `docker compose up` starts cleanly and the SPA loads without crashing._

- [ ] Create `frontend/Dockerfile` (multi-stage: `node:20` build → `nginx:alpine` serve)
- [ ] Create `frontend/nginx.conf` (serve SPA, proxy `/api` → `backend:8000`)
- [ ] Create `components/layout/Layout.tsx` (Header + Sidebar + `<Outlet>`)
- [ ] Create stub `pages/Dashboard.tsx` (placeholder)
- [ ] Create stub `pages/NewProcurement.tsx` (placeholder)
- [ ] Create stub `pages/PackageDetails.tsx` (placeholder)
- [ ] Create stub `pages/Settings.tsx` (placeholder)
- [ ] Add `GET /api/intake` list endpoint in `backend/app/api/routes/intake.py`
- [ ] Fix quote analysis persistence — write result JSON to `output/quote-analysis/{id}.json` in `analyze_quote()`
- [ ] Uncomment credentials volume mount in `docker-compose.yml` for Vertex AI
- [ ] Smoke test: `docker compose up --build` loads the SPA with no console errors

---

## Phase 2 — Type Alignment

_Goal: Frontend types and API clients match the actual backend request/response shapes._

- [ ] Rename `IntakeData.pr_number` → `requisition_number` in `types/index.ts`
- [ ] Rename `IntakeData.pr_title` → `procurement_name` in `types/index.ts`
- [ ] Rename `IntakeData.procurement_type` → `requirement_type` (update enum values: `IT`, `Services`, `Supplies`)
- [ ] Rename `IntakeData.is_508_compliant` → `section_508_applicable`
- [ ] Add all `IntakeUpdate` fields from backend model to frontend `IntakeData` type (40+ fields: contact info, FITARA, compliance, generated content, etc.)
- [ ] Fix `CreateIntakeRequest` in `api/intake.ts` to 4 fields: `requisition_number`, `procurement_name`, `contract_type`, `requirement_type`
- [ ] Fix `GeneratePackageRequest` in `api/packages.ts`: `intake_id`, `include_sole_source`, `convert_to_pdf`
- [ ] Fix `packagesApi.getStatus()` — use `GET /packages/{id}` and read `.status` field (dedicated status endpoint doesn't exist)
- [ ] Fix `AnalyzeQuoteResponse` in `api/quotes.ts` to match backend `QuoteAnalysisResponse` shape
- [ ] Fix `GeneratedDocument` type: replace `.type` + `.path` with `.filename`, `.file_type`, `.file_size`, `.download_url`
- [ ] Fix `PaginatedResponse` field names: `.items` → `.packages`, `.page_size` → `.per_page`, remove `.total_pages`
- [ ] Verify all types compile: `npx tsc --noEmit`

---

## Phase 3 — Core Wizard (NewProcurement page)

_Goal: Complete 6-step procurement wizard with working backend integration._

### Step 1 — Basic Info
- [ ] Build basic info form: requisition number, procurement name, contract type, requirement type
- [ ] Wire form submit to `POST /api/intake`
- [ ] Store returned `intake_id` in wizard state (Zustand store or local state)

### Step 2 — Quote Upload
- [ ] Build drag-and-drop PDF upload component
- [ ] Wire upload to `POST /api/quotes/upload`
- [ ] Wire auto-analyze to `POST /api/quotes/{id}/analyze`
- [ ] Build extracted data review table (vendor, total, dates, line items)
- [ ] Allow user corrections to extracted values
- [ ] Save corrected values via `PUT /api/intake/{id}`

### Step 3 — Procurement Details
- [ ] Build form: period of performance (base year start/end, option years)
- [ ] Build form: estimated value, delivery schedule
- [ ] Build form: contact info (name, phone, email, office, field delegate)
- [ ] Build form: FITARA fields (ITIA number, FAAPS number, FISMA ID)
- [ ] Pre-populate fields from quote extraction data where available
- [ ] Auto-save on "Next" via `PUT /api/intake/{id}`

### Step 4 — Compliance Flags
- [ ] Build toggle: Section 508 applicable (show/hide ICT item name, system name fields)
- [ ] Build toggle: Sole source (show/hide rationale type selector)
- [ ] Build toggle: Renewal (show/hide prior contract fields)
- [ ] Auto-save on "Next" via `PUT /api/intake/{id}`

### Step 5 — AI Content Generation
- [ ] Add `POST /api/content/generate` backend endpoint (new route file `content.py`)
  - [ ] Accept `{ intake_id, content_types[] }`
  - [ ] Load intake JSON from disk
  - [ ] Call `llm.generate_content()` per content type using `_get_content_generation_prompt()` templates
  - [ ] Save generated text back into intake JSON
  - [ ] Return generated content in response
- [ ] Register content router in `main.py`
- [ ] Build "Generate" button that calls the endpoint
- [ ] Display generated sections: Purpose, Background, Technical Specs, Special Requirements, Basis of Estimate, Sole Source Rationale
- [ ] Make all sections editable (textarea per section)
- [ ] Save edits via `PUT /api/intake/{id}`

### Step 6 — Generate Package
- [ ] Build pre-flight validation checklist UI
- [ ] Wire "Generate Package" button to `POST /api/packages/generate`
- [ ] Build progress bar that polls `GET /api/packages/{id}` every 2 seconds
- [ ] Display document list on completion
- [ ] Wire individual document download links
- [ ] Wire "Download All (ZIP)" button via `GET /api/packages/{id}/download`

### Wizard Infrastructure
- [ ] Build step indicator / progress bar component
- [ ] Build "Back" / "Next" navigation between steps
- [ ] Persist wizard state across page refreshes (reload intake from API on mount)

---

## Phase 4 — Dashboard and Navigation

- [ ] Build `pages/Dashboard.tsx`
  - [ ] Intake sessions table (from `GET /api/intake`)
  - [ ] Recent packages table (from `GET /api/packages`)
  - [ ] Stats cards (total sessions, packages generated, pending)
  - [ ] "New Procurement" action button
  - [ ] Click session row → navigate to wizard with loaded data
  - [ ] Click package row → navigate to PackageDetails
- [ ] Build `pages/PackageDetails.tsx`
  - [ ] Package metadata header (requisition number, name, status, created date)
  - [ ] Document list with individual download buttons
  - [ ] "Download All (ZIP)" button
  - [ ] Link back to source intake session
- [ ] Fix Sidebar navigation
  - [ ] Either add `/packages` list route or point "Packages" link to Dashboard
  - [ ] Either add `/templates` route or remove "Templates" from Sidebar

---

## Phase 5 — Remaining Backend Endpoints

- [ ] Add `GET /api/quotes?intake_id=X` — list quotes for a session
- [ ] Add `DELETE /api/quotes/{id}` — remove uploaded quote + PDF file
- [ ] Add `intake_id` parameter to `POST /api/quotes/upload` — persist quote-to-session link
- [ ] Add `GET /api/files/{path}` — stream individual generated documents from output dir
- [ ] Add `POST /api/intake/{id}/validate` — pre-flight field completeness checks
- [ ] Build `pages/Settings.tsx`
  - [ ] Display `GET /api/health` status
  - [ ] Show active LLM provider
  - [ ] Show readiness check results

---

## Phase 6 — Production Hardening

- [ ] Redis-backed progress tracking for background package generation
  - [ ] Import and connect to Redis in package generation task
  - [ ] Write progress updates (per-document) to Redis
  - [ ] Add `GET /api/packages/{id}/status` endpoint reading from Redis
  - [ ] Update frontend polling to use granular progress
- [ ] LibreOffice concurrency fix
  - [ ] Add per-request `--env:UserInstallation=file:///tmp/{uuid}` to `_convert_to_pdf()`
  - [ ] OR serialize conversions behind an asyncio queue
- [ ] Fix Gemini SDK blocking call
  - [ ] Wrap `GeminiProvider._call()` in `asyncio.to_thread()`
  - [ ] OR switch to `generate_content_async()` if available in SDK
- [ ] Fix package ZIP path reconstruction
  - [ ] Pass actual `Path` objects through `create_document_record()` instead of reconstructing from URL strings
  - [ ] Store paths in a separate list during generation for ZIP assembly
- [ ] Move hard-coded NOAALink contacts to intake data fields
  - [ ] Add `task_manager_name`, `task_manager_phone`, `task_manager_email` to `IntakeUpdate`
  - [ ] Add `approving_official_name/phone/email` fields
  - [ ] Update `fill_noaalink()` to read from intake data instead of hard-coded values
- [ ] Create `.env.example` with all required environment variables
- [ ] Verify `.env` is in `.gitignore`
- [ ] Review CORS settings for production deployment
- [ ] Add rate limiting to LLM endpoints
- [ ] Add request size limits to quote upload endpoint

---

## Reference

- Implementation plan: `webapp-implementation-plan.md`
- Backend models (authoritative field names): `backend/app/models/intake.py`
- LLM content templates: `backend/app/llm/base.py` → `_get_content_generation_prompt()`
- Form field mappings: `backend/app/processors/form_filler.py`
- CLI wizard (all data fields): `gov-purchase-packager/scripts/noaa-intake-wizard.py`
