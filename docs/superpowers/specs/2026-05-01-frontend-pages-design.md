# NOAA Procurement Frontend — Pages Design

**Status:** Approved
**Date:** 2026-05-01
**Scope:** Build the missing React pages and supporting backend endpoints to take the `noaa-procurement-system/frontend` from a non-building skeleton (with `App.tsx` referencing modules that don't exist) to a polished, end-to-end usable MVP.

---

## 1. Context

`noaa-procurement-system/frontend` exists with:
- React 18 + Vite + TypeScript + Tailwind, with NOAA brand tokens (`noaa-blue`, `noaa-navy`, `noaa-lightblue`).
- Working `Header.tsx`, `Sidebar.tsx`, `main.tsx`, `App.tsx`.
- API clients for `intake`, `quotes`, `packages` (`src/api/*.ts`).
- An aspirational `IntakeData` / `Quote` / `Package` type model in `src/types/index.ts` that **does not match the backend Pydantic models** — the backend uses `requisition_number`/`procurement_name` (not `pr_number`/`pr_title`), `contract_type`+`requirement_type` (not `procurement_type`), `section_508_applicable`+`is_it_purchase` (not `is_508_compliant`), `fisma_id` string (not `requires_fisma`+`fisma_level`), flat `contact_*` fields (not requester block), `total_amount` (not `total`), etc.
- Dependencies installed but unused: `@tanstack/react-query`, `zustand`.

The build is broken: `App.tsx` imports five modules that have never been committed (`components/layout/Layout`, `pages/Dashboard`, `pages/NewProcurement`, `pages/PackageDetails`, `pages/Settings`). `tsconfig.json` is also missing the `vite/client` types so `import.meta.env` fails type-check.

The backend (`noaa-procurement-system/backend`) exposes routes for intake CRUD, quote upload/analyze/get, and package generate/get/list/download/status. Notable gaps: there is **no `GET /intake` (list)** endpoint despite the frontend client calling one, **no `PUT /quotes/{id}`** to persist edited extraction, **no `GET /quotes?intake_id=…` (list)**, and **no `GET`/`PUT /defaults`**. Backend also never updates `IntakeResponse.status` after creation — it's always `"draft"`. It reads team defaults from `defaults.json` (office info, three NOAALink contacts, IAA boilerplate) but does not expose them via API.

**Decision: backend Pydantic models are canonical.** The frontend `src/types/index.ts` will be rewritten in PR 1 to mirror the backend. Wizard form fields and all spec references below use the backend names.

---

## 2. Goals & non-goals

**Goals**
- Polished MVP frontend (proper loading, error toasts, validation, react-query, empty states) — not bare functional, not production-grade.
- Five user-facing pages: `Dashboard`, `/packages` list, `PackageDetails`, `NewProcurement` (4-step wizard), `Settings`.
- A `Layout` shell wrapping Header + Sidebar + `<Outlet />`.
- Editable LLM-extracted quote data so wrong extractions don't propagate into generated documents.
- Editable team defaults so non-engineers can keep them current without SSH.
- Minimum backend additions to support the above.

**Non-goals**
- Multi-user auth / RBAC / audit trails.
- Switching LLM provider or model from the UI (deploy-time decision tied to `.env`).
- A `/templates` browsing page.
- Read-only "view full intake" page distinct from the wizard.
- 100% test coverage, snapshot tests, visual regression, load testing.

---

## 3. Architecture

### 3.1 State strategy (no Zustand)

| Layer | Owner | Examples |
|---|---|---|
| URL | react-router | wizard step (`/new/:intakeId/quotes`), package id (`/packages/:id`) |
| Server state | react-query | `intakes`, `quotes`, `packages`, `defaults` queries; mutations invalidate relevant keys |
| Local UI state | component state | modal open/closed, in-flight form values via React Hook Form |

Rationale: the backend persists intake data from step 1 onward, so a parallel client store would just race the server. URL-driven state makes refresh, back-button, and bookmarks work for free.

### 3.2 Folder additions (under `frontend/src/`)

```
components/
  layout/Layout.tsx                  ← new
  ui/                                ← new (Button, Input, Card, Badge, Spinner, Modal, Toast)
  wizard/                            ← new (StepIndicator, WizardNav, IntakeForm,
                                            ComplianceForm, QuotesStep, GenerateStep)
pages/
  Dashboard.tsx
  Packages.tsx
  PackageDetails.tsx
  NewProcurement.tsx
  Settings.tsx
hooks/
  useIntake.ts useQuotes.ts usePackages.ts useDefaults.ts   ← react-query wrappers
lib/
  queryClient.ts                     ← QueryClient + global error mapping
  toast.ts                           ← thin toast helper
```

### 3.3 Dependencies

Add **`react-hook-form`** (~9KB gz) for form state + validation. Everything else uses what is already in `package.json`.

Dev-deps for testing (added in PR 2): **`vitest`**, **`@testing-library/react`**, **`@testing-library/jest-dom`**, **`msw`**. **`@playwright/test`** added in PR 3 for the single E2E smoke.

### 3.4 Shared UI patterns

- **Loading**: skeletons for page-level loads; inline spinners inside buttons during mutations; subtle pulse for background polling. Never a full-page overlay.
- **Errors**: react-query global `onError` → mutations show a toast; queries render an inline error card with a retry button (so we don't auto-retry-loop).
- **Empty states**: friendly card with the page's primary CTA.
- **Validation**: React Hook Form with inline messages next to fields; "Next"/"Save" disabled until valid.
- **Status badges**: `Badge` component maps `IntakeStatus` and `PackageStatus` to color variants and includes text (not color-only) for accessibility.

### 3.5 Router

```tsx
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
```

`NewProcurement.tsx` reads `intakeId` and the trailing path segment to decide which step component to render.

### 3.6 Header vs Sidebar

Header trimmed to logo + a single primary "+ New procurement" CTA. Sidebar owns all navigation. The `/templates` Sidebar link is removed. The `/packages` link is gated until PR 3 ships.

---

## 4. Delivery plan (4 PRs, vertical slices)

Each PR leaves the app in a runnable state.

### PR 1 — Skeleton

Goal: build is green, app boots, every routed page resolves, Dashboard shows real data.

- `Layout.tsx` (Header + Sidebar + `<Outlet />`).
- **Frontend type rewrite** — replace `src/types/index.ts` with types that mirror the backend Pydantic models (`IntakeData`, `IntakeResponse`, `Quote`, `ExtractedQuoteData`, `LineItem`, `PackageResponse`, `PackageListResponse`, `GeneratedDocument`, enums for `ContractType`, `RequirementType`, `PackageStatus`).
- **API client fix** — `packagesApi.list` currently returns `Package[]` but the real response is `PackageListResponse` ({ packages, total, page, per_page }). Fix the client to unwrap `.packages`. Same shape for the new `intakesApi.list`.
- `Dashboard.tsx` with two sections derived from package existence (since backend never sets richer intake statuses): "In progress" = intakes whose `quote_id` doesn't link to a `completed` package; "Completed" = intakes that do. Row click on an in-progress intake routes to `/new/:intakeId` (step 1 — `current_step` lands in PR 2).
- Sidebar cleanup (remove `/templates`, gate `/packages`).
- Header trimmed to logo + "+ New" CTA.
- `lib/queryClient.ts` with `staleTime: 30_000`, `refetchOnWindowFocus: true`, global `onError` mapping.
- `tsconfig.json` fix — add `"types": ["vite/client"]` so `import.meta.env` type-checks.
- Stub pages for `NewProcurement`, `PackageDetails`, `Packages`, `Settings` that render only a heading, so all routes resolve and the build is green for PR 1.

**Backend additions (PR 1):**
1. `GET /intake` — paginated list endpoint returning `IntakeListResponse` ({ intakes: List[IntakeResponse], total, page, per_page }) sorted by `updated_at desc`. The frontend client calls this but it doesn't exist.
2. Extend `GET /packages` so each `PackageResponse` carries `vendor_name` and `total_amount` summary fields read from the linked intake's `quote_id` → quote's `extracted_data` (avoids N+1 from the Dashboard).

### PR 2 — Wizard (NewProcurement)

Largest PR. Implements the full 4-step wizard with editable quote review.

**Routing**
- `/new` → step 1, fresh (no intake yet — `POST /intake` on submit)
- `/new/:intakeId` → step 1, editing an existing draft (intake form pre-filled; `PUT /intake/:id` on submit)
- `/new/:intakeId/compliance` → step 2
- `/new/:intakeId/quotes` → step 3
- `/new/:intakeId/generate` → step 4

`<StepIndicator>` shows all 4 steps; completed steps are clickable, future steps locked until prerequisites pass. Save-and-exit on every step (just navigates away — backend has the draft).

**Step 1 — `IntakeForm`**
Required fields (`IntakeCreate` shape): `requisition_number`, `procurement_name`, `contract_type` (FFP/CPFF/TM select, default FFP), `requirement_type` (IT/Services/Supplies select, default IT).
Optional fields collected on this step (all from `IntakeUpdate`): `estimated_value` (string per backend), `contact_name`/`contact_phone`/`contact_email` (defaults pre-filled from `defaults.json` task_manager), `office`, `field_delegate`, `base_year_start` / `base_year_end` (date pickers), `option_years` (0–4), `delivery_schedule`, `time_constraint`, `purpose`, `background`.
Submit: `POST /intake` (with the create-only fields) immediately followed by `PUT /intake/:id` (with the optional fields) → redirect to `/new/:newId/compliance`. Sets `current_step: 2`.

**Step 2 — `ComplianceForm`**
Toggles & fields (from `IntakeUpdate`): `is_it_purchase` (bool), `section_508_applicable` (bool, conditional `ict_item_name` text when true), `system_name`, `faaps_number`, `itia_number`, `fisma_id`, `is_renewal` (bool), `is_sole_source` (bool, with conditional `sole_source_rationale_type` select + `sole_source_rationale` textarea when true).
Submit: `PUT /intake/:id` with these fields + `current_step: 3` → next.

**Step 3 — `QuotesStep`**
- Upload zone: drag-drop or click-to-pick; PDF only; multiple files allowed; per-file progress; `POST /quotes/upload` per file (passes `intake_id`).
- Quote list: cards showing filename + status (`uploaded` / `analyzing` / `analyzed`); "Analyze" button → `POST /quotes/{id}/analyze`.
- Editable review: clicking an analyzed card expands an editable form covering: vendor block (`vendor_name`, `quote_number`, `quote_date`, `valid_until`), product (`product_name`, `product_description`), period (`period_start`, `period_end`), `total_amount`, `currency`, line items table (`description`, `part_number`, `quantity`, `unit_price`, `total`; add/remove rows), `terms_and_conditions`. Save → **`PUT /quotes/{id}`** (new endpoint).
- "Use this quote" button on a card → `PUT /intake/:id` setting `quote_id` and `current_step: 4`.

**Step 4 — `GenerateStep`**
Summary card with intake snapshot + selected quote. Two checkboxes mapping to `PackageGenerateRequest` fields: `include_sole_source` (default = the intake's `is_sole_source`) and `convert_to_pdf` (default true). "Generate" → `POST /packages/generate` → redirect to `/packages/:id`.

**Resume mapping** (used by Dashboard row click and by direct URL hits) — based on `current_step`:
- `current_step ≤ 1` → `/new/:intakeId` (step 1 with form pre-filled)
- `current_step == 2` → `/new/:intakeId/compliance`
- `current_step == 3` → `/new/:intakeId/quotes`
- `current_step ≥ 4` → `/new/:intakeId/generate`

**Backend additions (PR 2):**
1. `PUT /quotes/{quote_id}` — accepts `ExtractedQuoteData`, persists into the saved quote record, returns updated quote analysis.
2. `GET /quotes?intake_id=…` — list endpoint returning quotes (with `extracted_data` if analyzed) for an intake.
3. Add `current_step: int = 1` field to `IntakeData`. Existing intake JSON files without this field default to 1 on read.

### PR 3 — Output side (`Packages` + `PackageDetails`)

**`Packages.tsx`** — table of every package returned by `GET /packages` (unwrapping `PackageListResponse.packages`).
Columns: Requisition # · Procurement name · Vendor (`vendor_name` summary from PR 1 extension) · Total (`total_amount` summary) · Status badge · Created date · Actions (View · Download).
- Status badge maps `PackageStatus` (`pending`/`generating` → blue, `completed`/`validated` → green, `failed` → red).
- Download enabled only for `completed`/`validated`.
- Sortable by Created date (default desc); filterable by status (chip toggles).
- Empty state: "No packages generated yet → Start a procurement."

**`PackageDetails.tsx`** — `/packages/:id`. Three sections stacked:
1. Header card: status badge, `requisition_number`, `procurement_name`, "Download all (zip)" button using `download_url` from the response.
2. Intake summary: read-only mini-view of the source intake (requisition info, contract/requirement type, estimated value, vendor + total from linked quote, key compliance flags). "View full intake" link routes back into the wizard at step 4 (which is already mostly read-only) — no separate read-only view component.
3. Documents list: table of `GeneratedDocument`s with `name` · `file_type` badge · `file_size` (formatted) · `generated_at` · per-row Download button using `download_url`. Skeleton rows while `generating`. Also surface `validation_passed` / `validation_issues` / `validation_warnings` in a dedicated card if present.

**Polling pattern:** when `status === 'generating'`, react-query `refetchInterval: 2000` until status changes. Toast on completion. On `failed`, show inline error card with the failure message + a "Retry" button (calls `POST /packages/generate` again with the same intake).

**No new backend endpoints in PR 3** (the `GET /packages` summary extension and type rewrite both landed in PR 1).

### PR 4 — Settings (defaults editor)

**`Settings.tsx`** — single screen, three sections matching `defaults.json`:
1. Office: `name`, `line_office`, `fisma_id`.
2. Contacts: three blocks (`task_manager`, `requisitioner`, `other_poc`), each `name`/`phone`/`email`. Phone validated as `XXX-XXX-XXXX`, email as standard.
3. IAA Attachment B boilerplate: `poc_name`, `poc_email`, `ppa_title`, three Yes/No selects (`fy25_carryover`, `bil_ira_funds`, `protech_nmits`), `solicitation_procedures` select, two long textareas (`statutory_requirement`, `maintain_improve_operations`).

Sticky "Save" button; disabled until form is dirty and valid. Toast on success; react-query invalidates `defaults` query.

About footer card: read-only `LLM_PROVIDER`, app version (from `package.json`), backend health (from `GET /api/health`).

**Backend additions (PR 4):**
1. `GET /defaults` — returns parsed `defaults.json` without `_comment` keys.
2. `PUT /defaults` — accepts the same shape, validates against a basic schema, writes back atomically (write to temp file → `os.replace` → invalidate `lru_cache` on `load_defaults()`). The atomic write is non-negotiable because `defaults.json` is also read by the CLI wizard (`gov-purchase-packager/scripts/setup-credentials.py`); a half-written file would break both.

---

## 5. Cross-cutting concerns

### 5.1 Error envelope

`lib/queryClient.ts` global `onError`:
- 404 → "Not found" toast (mutations) or inline card (queries).
- 422 → render field-level errors next to inputs (use the form library's `setError`).
- 5xx → "Server error, please retry" with retry button.
- Original error logged to console.

### 5.2 Type alignment audit

The frontend `src/types/index.ts` is rewritten in PR 1 to mirror backend Pydantic models (this is the bulk of the alignment work). Subsequent PRs verify per-endpoint:
- PR 1: full type rewrite + `packagesApi.list` and `intakesApi.list` unwrap `PackageListResponse.packages` / `IntakeListResponse.intakes` envelopes.
- PR 2: `Quote` and `ExtractedQuoteData` shape re-verified once `PUT /quotes/{id}` lands; `current_step` added to `IntakeData`.
- PR 4: brand-new `Defaults` TS type matches backend's `defaults.json` schema.

### 5.3 Accessibility minimum

- All interactive elements keyboard-reachable.
- Form fields have `<label htmlFor>`.
- Status badges include text, not just color.

### 5.4 Browser support

Modern Chromium / Firefox / Safari. No IE / legacy Edge polyfills.

---

## 6. Testing

### 6.1 Frontend

Add **Vitest** + **React Testing Library** + **MSW** in PR 2 (first PR that needs them).

**Unit tests** — pure logic only:
- `Badge` status-mapping.
- Currency parse/format helpers.
- `IntakeStatus → wizard step` resume mapping.
- Defaults form validation.

**Component tests** — high-leverage components only:
- `IntakeForm` — required-field validation, submit calls correct mutation.
- `QuotesStep` — upload → analyze → edit → save flow with MSW stubs.
- `GenerateStep` — checkbox defaults react correctly to compliance flags (sole-source check appears only if `is_sole_source`).
- `PackageDetails` — polling stops when status flips to `completed`/`failed`.

Skipping component tests for trivial display components (Header, Sidebar, Badge JSX).

**E2E smoke** — one Playwright test (PR 3): walk the full wizard with mocked backend responses (intake creation → upload mock PDF → analyze stubbed → review/save → generate → land on `PackageDetails`).

### 6.2 Backend

Pytest, in `backend/tests/`. New endpoint coverage:
- `PUT /quotes/{id}` — happy path, 404, invalid payload.
- `GET /quotes?intake_id=…` — returns only matching quotes.
- `GET /defaults` — returns parsed JSON without `_comment` keys.
- `PUT /defaults` — happy path, invalid schema rejected, **atomic-write does not corrupt existing file on failure** (load-mid-write test).
- `GET /packages` extension — embedded `vendor_name` / `total` summary fields present.

### 6.3 Explicitly NOT doing

100% coverage targets, JSX snapshot tests, visual regression, load testing.

---

## 7. Open follow-ups (not in scope)

- Multi-user auth (deferred; only worth doing if NOAA staff beyond the current operator use the system).
- A true read-only intake view (deferred; wizard step 4 covers it).
- `/templates` browsing page (deferred; templates live on disk, low value to surface).
- LLM provider switcher in UI (deferred; deploy-time concern).
