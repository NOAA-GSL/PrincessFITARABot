# NOAA Procurement Frontend — Quick-start Flow (PR 4)

**Status:** Approved
**Date:** 2026-05-03
**Scope:** Add a minimal-input "quick-start" entry path to `noaa-procurement-system/frontend` that derives most intake fields from a quote PDF + per-team defaults, skipping the 4-step wizard for the common case.

---

## 1. Context

The 4-step `NewProcurement` wizard built in PR 2 is data-collection-heavy by design — step 1 alone has 15+ fields. For the routine case (IT procurement under $250K, off-the-shelf vendor quote, all the team defaults already correct), the user is mostly transcribing information that's either in the quote PDF or in `defaults.json`.

The CLI (`gov-purchase-packager/scripts/noaa-intake-wizard.py`) handles this gracefully today: it accepts PR#, IRD#, and a quote file, then derives period of performance, estimated value, ITIA number, FISMA ID, ICT name, and most other fields automatically — only prompting for items it can't infer. Quick-start brings that same "minimal-input productivity escape hatch" to the web UI.

Existing infrastructure this PR leans on:

- `POST /intake` already pre-fills `contact_*`, `office`, and `fisma_id` from `defaults.json` server-side (see `backend/app/api/routes/intake.py` and `backend/app/defaults.py`).
- `POST /quotes/upload` already accepts an `intake_id` form field — no chicken-and-egg with intake creation order.
- `POST /quotes/{id}/analyze` already runs the LLM extraction synchronously and persists the result.
- `PUT /intake/:id` already accepts every field we need to derive (added in PR 2 for the wizard's step transitions).
- The `current_step` field on intake (added in PR 2) lets us land the user directly on Generate.
- `GenerateStep` (`components/wizard/GenerateStep.tsx`) already does summary-then-generate.

**No backend changes required.** All derivation is client-side TypeScript.

---

## 2. Goals & non-goals

**Goals**
- Single-screen entry: PR# + IRD# (optional) + procurement title + quote PDF → review screen with everything pre-filled → Generate.
- Match the CLI's derivation rules exactly (estimated value, period of performance, ITIA auto-fill, FISMA default, ICT name = title, etc.).
- Inline editability on the review screen so a wrong derivation doesn't force the user back to the wizard.
- Two-tier failure recovery: failed analysis bounces to wizard step 3; sparse extraction stays on the review screen with gap markers.
- Discoverable entry: split button in the header (primary = Quick start, dropdown = Full wizard) and matching dashboard CTAs.

**Non-goals**
- Backend changes (no new endpoints, no model changes).
- Multi-quote support (single quote only — multi-quote scenarios go to the wizard).
- Sole-source procurements (`is_sole_source` is hardcoded to `false`; sole source goes to the wizard).
- Generated content fields (`purpose`, `background`, `technical_specifications`, etc. — out of scope for derivation).
- Aborting mid-flow / "save quick-start as draft" (the intake exists as a regular draft from the moment "Start" is clicked; if the user closes the tab, the dashboard shows it like any other in-progress intake).
- Editable LLM toggle, progress polling, snapshot tests, visual regression.

---

## 3. Architecture

### 3.1 Routes & state

A single new route `/quick-start` rendered by `pages/QuickStart.tsx`. The page owns three sub-views via internal state — no nested routes, since a partial quick-start isn't bookmarkable or resumable by design:

```
view: 'form' | 'progress' | 'review'
```

`'sparse-extraction'` is not a separate view — it's the `'review'` view with gap markers and a disabled Generate button. `'failed-analysis'` is also not a view — it's a `navigate('/new/:intakeId/quotes')` call, which leaves quick-start entirely.

State strategy:
- Entry-form values: react-hook-form (local).
- Once orchestration starts, `intakeId` and `quoteId` go into component state.
- Review screen reads intake via `useIntake(intakeId)` and quote via `useQuote(quoteId)` — same react-query hooks the wizard uses, no parallel client store.
- Inline edits on the review screen are react-hook-form-managed; saved via `PUT /intake/:id` and `PUT /quotes/{id}` immediately before `POST /packages/generate` fires.

### 3.2 Header & dashboard entry points

- `Header.tsx` — replace the "+ New procurement" `<Button>` with a `<SplitButton>`. Primary action: "+ Quick start" → `/quick-start`. Dropdown item: "Full wizard" → `/new`.
- `Dashboard.tsx` — empty-state CTA and the "in progress" section header CTA both use the same `<SplitButton>`.
- `Sidebar.tsx` — add a "Quick start" link above "New procurement".

### 3.3 Folder additions (under `frontend/src/`)

```
pages/
  QuickStart.tsx                    ← view-state machine, owns intakeId/quoteId

components/quickstart/
  QuickStartForm.tsx                ← entry form (PR#, IRD#, title, dropzone)
  QuickStartProgress.tsx            ← three-step indicator (Creating → Uploading → Analyzing)
  QuickStartReview.tsx              ← derived intake + extracted quote, inline editable

components/ui/
  SplitButton.tsx                   ← reusable split button (primary + dropdown)

lib/
  deriveIntake.ts                   ← pure function: derivation rules from CLI
  quickStartOrchestrator.ts         ← async orchestrator with progress callbacks +
                                       severity classifier (no React)
```

### 3.4 Reused (not rewritten)

- `QuoteUploadZone` (`components/wizard/QuoteUploadZone.tsx`) — dropzone for the entry form.
- `QuoteEditForm` (`components/wizard/QuoteEditForm.tsx`) — extracted-quote editor on the review screen.
- `Card`, `Button`, `Badge`, `Spinner`, `Skeleton`, `Input` UI primitives.
- `useIntake`, `useUpdateIntake`, `useUpdateQuote` hooks.
- `toast` helper.
- `PackageStatusBadge` not needed (no package state until after Generate fires).

**One small hook addition:** `useQuote(quoteId)` doesn't exist yet (only `useQuotesByIntake`). Add it to `hooks/useQuotes.ts` as a thin wrapper around `quotesApi.getById`. Used by the review screen to read the single quote it just orchestrated.

### 3.5 Dependencies

No new npm dependencies. `SplitButton` built from existing primitives + `lucide-react` chevron icon.

---

## 4. The flow in detail

### 4.1 Entry form (`view === 'form'`)

`QuickStartForm.tsx`. React-hook-form with four inputs:

| Field | Validation |
|---|---|
| `pr_number` | Required, single-line. Reject `/` and `..` client-side with a clear error so the user sees that the intake id is derived from this field. (Backend silently sanitizes by replacing `/` and spaces with `-`, but a silent transform on the id surprises the user — better to reject up front.) |
| `ird_number` | Optional, placeholder `IRD-3-26-0034`, no strict format validation (CLI doesn't validate either) |
| `procurement_name` | Required, max 200 chars |
| Quote PDF | Required, exactly one file, `.pdf`, max 25 MB (matches `QuoteUploadZone` default) |

Submit button: "Start". Disabled until form is valid. On click:

1. Set `view = 'progress'`.
2. Call `quickStartOrchestrator({ pr, ird, title, file, onProgress })`.
3. Branch on result (see 4.4).

### 4.2 Progress view (`view === 'progress'`)

`QuickStartProgress.tsx` shows three steps:

```
✓ Creating intake          (POST /intake)
⟳ Uploading quote          (POST /quotes/upload)
○ Analyzing quote          (POST /quotes/{id}/analyze)
```

States: `✓` complete, `⟳` active spinner, `○` pending. After 5s on the "Analyzing" step, show subtle helper text under it: *"This usually takes 5-15 seconds."*

The fourth step (client-side derivation) is sub-100ms — no separate indicator, jumps straight to the review view.

### 4.3 Orchestrator

`lib/quickStartOrchestrator.ts` exports:

```ts
type Severity = 'ok' | 'sparse' | 'failed';

type OrchestratorResult = {
  intakeId: string;
  quoteId: string;
  extracted: ExtractedQuoteData | null;   // null when severity === 'failed'
  severity: Severity;
};

type ProgressStep = 'create' | 'upload' | 'analyze';

async function quickStartOrchestrator(args: {
  pr: string;
  ird: string;
  title: string;
  file: File;
  onProgress: (step: ProgressStep) => void;
}): Promise<OrchestratorResult>;
```

Sequence:

1. `onProgress('create')` → `POST /intake` with `{ requisition_number, procurement_name }` (defaults to `contract_type: FFP`, `requirement_type: IT`).
2. `onProgress('upload')` → `POST /quotes/upload` with the file and `intake_id`.
3. `onProgress('analyze')` → `POST /quotes/{quoteId}/analyze` (server defaults `use_llm` to true; existing `quotesApi.analyze` doesn't pass a body, which is fine).
4. Classify severity (see 4.5) → return.

Errors thrown by the underlying API calls bubble up; the page catches them and routes per 4.6.

### 4.4 Page state machine

```
form  ─Start─>  progress  ─severity 'ok'─────>  review (Generate enabled)
                            ─severity 'sparse'─>  review (gap markers, Generate disabled)
                            ─severity 'failed'─>  navigate('/new/:intakeId/quotes')
                            ─orchestration error (network/5xx)─> see 4.6
```

### 4.5 Severity classifier (pure function in `quickStartOrchestrator.ts`)

```
function severity(quoteAnalysis: QuoteAnalysisResponse): Severity {
  if (quoteAnalysis.status === 'failed') return 'failed';
  const e = quoteAnalysis.extracted_data;
  if (!e) return 'sparse';
  const missingDates = !e.period_start && !e.period_end;
  if (!e.total_amount || !e.vendor_name || missingDates) return 'sparse';
  return 'ok';
}
```

### 4.6 Mid-flow orchestration failures

| Failure point | Recovery |
|---|---|
| `POST /intake` fails | Toast server error, stay on entry form, preserve form values. Nothing was created. |
| `POST /quotes/upload` fails | Toast, navigate to `/new/:intakeId/quotes`. Intake exists as a draft (acceptable orphan). |
| `POST /quotes/{id}/analyze` 5xx | Same as `severity === 'failed'` — toast + navigate to `/new/:intakeId/quotes`. |
| `POST /quotes/{id}/analyze` 200 with `status: 'failed'` | Same — toast + navigate to `/new/:intakeId/quotes`. |
| Network drop / tab close | No cleanup. Whatever finished stays. Dashboard shows the intake as a draft. |

The wizard's quote step (`/new/:intakeId/quotes`) already supports re-analyzing and uploading additional quotes, so it's the right landing pad for failed-analysis recovery.

### 4.7 Review view (`view === 'review'`)

`QuickStartReview.tsx`. Two stacked `<Card>`s:

**Card 1 — Derived intake.** Renders every field `deriveIntake` filled, plus the few un-filled-but-relevant fields, all inline-editable via react-hook-form. Sections within the card:

- Basics: `requisition_number` (read-only — it's also the intake id), `procurement_name`, `ird_number`, `contract_type`, `requirement_type`.
- Cost & schedule: `estimated_value`, `base_year_start`, `base_year_end`, `delivery_schedule`, `option_years`.
- Compliance: `section_508_applicable`, `ict_item_name`, `system_name`, `fisma_id`, `itia_number`, `faaps_number`.
- Contacts: `contact_name`, `contact_phone`, `contact_email`, `office`, `field_delegate`.

Sparse-extraction gap markers (intake card): a missing required field renders with a red border + helper text *"Required — extraction didn't find this"*. The two intake-side gaps that can trigger this are `estimated_value` (when `extracted.total_amount` was missing) and `base_year_start`/`base_year_end` (when both period dates were missing). Generate is disabled until all gap-markered fields across both cards are filled.

**Card 2 — Extracted quote.** Renders `QuoteEditForm` (reused from the wizard) bound to the analyzed quote, inline-editable. Saving propagates to `PUT /quotes/{id}`. Sparse-extraction gap marker on this card: `vendor_name` if missing.

**Sticky footer:**
- Secondary link "Edit in full wizard" → `navigate('/new/:intakeId')`.
- Primary button "Generate package" → see 4.8.

### 4.8 Generate

On click:

1. If the intake form is dirty, `PUT /intake/:id` with the edited fields.
2. If the quote form is dirty, `PUT /quotes/{quoteId}` with the edited extracted data.
3. Also `PUT /intake/:id` with `quote_id: quoteId` (so the intake records which quote it used).
4. `POST /packages/generate` with `{ intake_id, include_sole_source: false, convert_to_pdf: true }`.
5. `navigate('/packages/:id')`.

No checkboxes on the review screen — `include_sole_source` and `convert_to_pdf` are hardcoded since quick-start is for the standard case.

---

## 5. Derivation rules (`lib/deriveIntake.ts`)

Pure function. Lifted directly from `noaa-intake-wizard.py` — comment in the file references it for sync.

```ts
type DeriveInput = {
  pr: string;
  ird: string;
  title: string;
  extracted: ExtractedQuoteData | null;   // null when severity === 'failed' (won't be called in that path)
};

function deriveIntake(input: DeriveInput): Partial<IntakeUpdate>;
```

### 5.1 Direct mappings (always apply)

| Field | Source |
|---|---|
| `procurement_name` | `title` |
| `ird_number` | `ird` (may be empty string) |
| `ict_item_name` | `title` |
| `system_name` | `title` |
| `current_step` | `4` |

(`requisition_number` is set by `POST /intake`; `deriveIntake` doesn't touch it.)

### 5.2 Quote-derived (apply when present)

| Field | Source |
|---|---|
| `base_year_start` | `extracted.period_start` |
| `base_year_end` | `extracted.period_end` |
| `delivery_schedule` | `extracted.period_start` (CLI uses `delivery_date` if separately extracted; our `ExtractedQuoteData` carries only `period_start`/`period_end`, so we use `period_start`) |
| `estimated_value` | `String(extracted.total_amount)` (intake stores it as a string per Pydantic model) |

### 5.3 Defaults (CLI parity, only apply if not already set by backend)

| Field | Value |
|---|---|
| `contract_type` | `"FFP"` (passed explicitly to `IntakeCreate` — the model default) |
| `requirement_type` | `"IT"` (passed explicitly to `IntakeCreate` — the model default) |
| `fisma_id` | (left alone — backend sets `"NOAA3500"` from `defaults.json` already) |
| `section_508_applicable` | `true` |
| `is_renewal` | `false` |
| `is_sole_source` | `false` |
| `option_years` | `0` |

`contact_name`, `contact_phone`, `contact_email`, `office` come from `POST /intake` server-side defaults. `deriveIntake` does not override them.

### 5.4 ITIA auto-fill

Applied after `estimated_value` is set:

```ts
if (requirement_type === 'IT') {
  const cleaned = estimated_value.replace(/,/g, '');
  const amount = parseFloat(cleaned);
  if (!isNaN(amount) && amount < 250_000) {
    itia_number = "ITIA-0-26-0001";
  } else {
    itia_number = "";  // user must fill in on review screen
  }
} else {
  itia_number = "";  // optional
}
```

The hardcoded `"ITIA-0-26-0001"` and `< 250_000` threshold mirror `noaa-intake-wizard.py:670-672`. A code comment in `deriveIntake.ts` notes this for sync. Both the CLI and quick-start would update together if these change.

### 5.5 Deliberately not derived

Left blank, surfaced as empty editable inputs on the review screen if the user wants to fill them; otherwise omitted from the PUT:

- Generated content fields (`purpose`, `background`, `technical_specifications`, `special_requirements`, `basis_of_estimate`).
- `faaps_number`, `time_constraint`.
- `sole_source_rationale_type`, `sole_source_rationale` (irrelevant — `is_sole_source = false`).
- All FITARA-specific fields (`existing_itia_number`, `itia_expiration_date`, `mission_purpose`, etc.) — these are wizard territory.

---

## 6. SplitButton (`components/ui/SplitButton.tsx`)

Reusable primitive. Props:

```ts
type SplitButtonProps = {
  primary: { label: ReactNode; onClick: () => void };
  items: Array<{ label: string; onClick: () => void }>;
  disabled?: boolean;
};
```

- Two adjacent visual segments: left segment is a styled button with the primary label; right segment is a chevron-down button that opens a dropdown menu.
- Dropdown closes on item click, on outside click, and on Escape.
- Keyboard: Enter/Space on the primary fires its action; Enter/Space on the chevron toggles the dropdown; arrow keys navigate items inside the dropdown.
- Visual style matches existing `Button` (NOAA blue, same padding/border-radius).

Used in three places: `Header.tsx`, `Dashboard.tsx` empty-state, `Dashboard.tsx` "in progress" section header.

---

## 7. Testing

Mirrors PR 1-3 patterns: Vitest + React Testing Library + MSW for unit/component tests; Playwright for one E2E smoke.

### 7.1 Unit tests (highest leverage)

`deriveIntake.test.ts`:
- Direct mappings present (title → `procurement_name`/`ict_item_name`/`system_name`, `current_step: 4`).
- Quote-derived fields populated when extracted data is full.
- Quote-derived fields omitted (not set to `null`/`undefined`) when extracted data is partial.
- ITIA: IT < $250K → `"ITIA-0-26-0001"`; IT ≥ $250K → `""`; non-IT → `""`; non-numeric `estimated_value` → `""`; comma-formatted (`"45,000"`) parsed correctly.
- Defaults applied (`section_508_applicable: true`, `is_renewal: false`, `is_sole_source: false`, `option_years: 0`).
- `fisma_id`, `contact_*`, `office` not present in output (so they don't clobber backend defaults via PUT).

`quickStartOrchestrator.test.ts` (severity classifier — pure):
- `status: 'failed'` → `'failed'`.
- Missing `total_amount` → `'sparse'`.
- Missing `vendor_name` → `'sparse'`.
- Both period dates missing → `'sparse'`.
- Only one period date present → `'ok'`.
- All critical fields present → `'ok'`.
- `extracted_data: null` → `'sparse'`.

### 7.2 Component tests (MSW-stubbed)

- `QuickStartForm` — required-field validation; non-PDF rejected; oversized PDF rejected; valid submit calls the orchestrator with the right shape.
- `QuickStart` happy path (page-level integration): given MSW responses for create → upload → analyze (full extraction), user lands on the review screen with all fields populated and Generate enabled.
- `QuickStart` failed-analysis: `analyze` returns `status: 'failed'` → navigates to `/new/:intakeId/quotes` and toasts.
- `QuickStart` sparse-extraction: `analyze` returns success but missing `total_amount` → review screen renders with that field flagged + Generate disabled. Filling the field enables Generate.
- `QuickStartReview` — sticky footer; "Edit in full wizard" navigates to `/new/:intakeId`; Generate fires `PUT /intake/:id` (with edits) → `PUT /quotes/{id}` (if dirty) → `POST /packages/generate` → navigates to `/packages/:id`.
- `SplitButton` — primary action fires on main click; dropdown opens on chevron; dropdown closes on item click / outside click / Escape; arrow keys navigate items.

### 7.3 E2E smoke (Playwright)

One new test in `frontend/e2e/`:
- Navigate to `/` → click split-button primary "Quick start" → fill PR/title → drop fixture PDF → click Start → wait for review screen → click Generate → assert URL matches `/packages/:id`. Backend mocked via Playwright route interception (matches PR 3's wizard E2E pattern).

### 7.4 Skipped intentionally

- `QuickStartProgress` (trivial display logic).
- Header/Sidebar JSX changes (covered by E2E smoke).
- Snapshot tests, visual regression, coverage targets.
- Backend tests (no backend changes).

---

## 8. Out of scope (explicit)

- Multi-quote quick-start.
- Sole-source procurements via quick-start.
- Aborting orchestration mid-flow.
- Quick-start "draft" state distinct from regular intake drafts.
- Backend changes of any kind.
- A separate "quick-start" status value on the intake (it remains `"draft"` until Generate fires, same as wizard intakes).
- Editable LLM toggle / provider selector.
- Auto-generating purpose/background/technical_specifications content (those remain wizard-territory).
