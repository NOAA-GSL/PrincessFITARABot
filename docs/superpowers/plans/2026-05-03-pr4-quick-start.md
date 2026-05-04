# PR 4 — Quick-start Flow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a minimal-input "quick-start" entry path to the NOAA procurement frontend that derives most intake fields from a quote PDF + per-team defaults, landing the user on a dedicated review screen one click from Generate.

**Architecture:** Single new route `/quick-start` rendered by `pages/QuickStart.tsx` with an internal view-state machine (`form | progress | review`). Frontend orchestrates existing `POST /intake` → `POST /quotes/upload` → `POST /quotes/{id}/analyze` → derives intake fields client-side via `lib/deriveIntake.ts` → `PUT /intake/:id`. No backend changes. Header/dashboard CTAs become a `SplitButton` (primary = Quick start, dropdown = Full wizard).

**Tech Stack:** React 18, TypeScript, Vite, Tailwind, react-router-dom v6, react-query v5, react-hook-form, react-hot-toast, lucide-react, Vitest + RTL + MSW, Playwright (E2E).

**Spec:** `docs/superpowers/specs/2026-05-03-pr4-quick-start-design.md`

**Branch convention (from PR 1-3):** Work on a feature branch `pr4-quick-start` off `main`. All commits use Conventional Commit prefixes (`feat:`, `test:`, `chore:`).

---

## Working directory note

All paths are relative to repo root `/root/noaaProcurement`. The frontend lives in `noaa-procurement-system/frontend/`. Run all `npm` commands from that directory.

```bash
cd noaa-procurement-system/frontend
```

Run a single test file with: `npm run test:run -- tests/path/to/file.test.ts`
Run the whole suite with: `npm run test:run`
Type-check with: `npm run build` (or `npx tsc --noEmit` for faster check without bundling).

---

## Setup

### Task 0: Create feature branch

- [ ] **Step 1: Create and switch to branch `pr4-quick-start`**

```bash
cd /root/noaaProcurement
git checkout -b pr4-quick-start
```

Expected: `Switched to a new branch 'pr4-quick-start'`

---

## Layer 1 — Pure logic (no React)

### Task 1: `lib/deriveIntake.ts`

Pure function mapping `{ pr, ird, title, extracted }` → `Partial<IntakeData>` ready to PUT.

**Files:**
- Create: `noaa-procurement-system/frontend/src/lib/deriveIntake.ts`
- Test: `noaa-procurement-system/frontend/tests/lib/deriveIntake.test.ts`

- [ ] **Step 1: Write failing tests**

Create `tests/lib/deriveIntake.test.ts`:

```ts
import { describe, expect, it } from 'vitest';
import { deriveIntake } from '@/lib/deriveIntake';
import type { ExtractedQuoteData } from '@/types';

const fullExtraction: ExtractedQuoteData = {
  vendor_name: 'Acme',
  quote_number: 'Q-1',
  total_amount: 45000,
  currency: 'USD',
  line_items: [],
  period_start: '2026-06-01',
  period_end: '2027-05-31',
  confidence_score: 0.9,
};

describe('deriveIntake — direct mappings', () => {
  it('maps title to procurement_name, ict_item_name, system_name', () => {
    const out = deriveIntake({ pr: 'PR-1', ird: '', title: 'Widget Subscription', extracted: fullExtraction });
    expect(out.procurement_name).toBe('Widget Subscription');
    expect(out.ict_item_name).toBe('Widget Subscription');
    expect(out.system_name).toBe('Widget Subscription');
  });

  it('passes through ird_number (may be empty)', () => {
    const withIrd = deriveIntake({ pr: 'PR-1', ird: 'IRD-3-26-0034', title: 'X', extracted: fullExtraction });
    expect(withIrd.ird_number).toBe('IRD-3-26-0034');

    const noIrd = deriveIntake({ pr: 'PR-1', ird: '', title: 'X', extracted: fullExtraction });
    expect(noIrd.ird_number).toBe('');
  });

  it('always sets current_step to 4', () => {
    const out = deriveIntake({ pr: 'PR-1', ird: '', title: 'X', extracted: fullExtraction });
    expect(out.current_step).toBe(4);
  });
});

describe('deriveIntake — quote-derived fields', () => {
  it('populates period and value when extraction is full', () => {
    const out = deriveIntake({ pr: 'PR-1', ird: '', title: 'X', extracted: fullExtraction });
    expect(out.base_year_start).toBe('2026-06-01');
    expect(out.base_year_end).toBe('2027-05-31');
    expect(out.delivery_schedule).toBe('2026-06-01');
    expect(out.estimated_value).toBe('45000');
  });

  it('omits period fields when extraction lacks dates', () => {
    const out = deriveIntake({
      pr: 'PR-1', ird: '', title: 'X',
      extracted: { ...fullExtraction, period_start: null, period_end: null },
    });
    expect(out.base_year_start).toBeUndefined();
    expect(out.base_year_end).toBeUndefined();
    expect(out.delivery_schedule).toBeUndefined();
  });

  it('omits estimated_value when total_amount is missing', () => {
    const out = deriveIntake({
      pr: 'PR-1', ird: '', title: 'X',
      extracted: { ...fullExtraction, total_amount: null },
    });
    expect(out.estimated_value).toBeUndefined();
  });
});

describe('deriveIntake — defaults', () => {
  it('applies CLI-parity defaults', () => {
    const out = deriveIntake({ pr: 'PR-1', ird: '', title: 'X', extracted: fullExtraction });
    expect(out.contract_type).toBe('FFP');
    expect(out.requirement_type).toBe('IT');
    expect(out.section_508_applicable).toBe(true);
    expect(out.is_renewal).toBe(false);
    expect(out.is_sole_source).toBe(false);
    expect(out.option_years).toBe(0);
  });

  it('does NOT include backend-managed fields (no clobber via PUT)', () => {
    const out = deriveIntake({ pr: 'PR-1', ird: '', title: 'X', extracted: fullExtraction });
    expect(out.fisma_id).toBeUndefined();
    expect(out.contact_name).toBeUndefined();
    expect(out.contact_phone).toBeUndefined();
    expect(out.contact_email).toBeUndefined();
    expect(out.office).toBeUndefined();
  });
});

describe('deriveIntake — ITIA auto-fill', () => {
  it('IT under $250K → ITIA-0-26-0001', () => {
    const out = deriveIntake({
      pr: 'PR-1', ird: '', title: 'X',
      extracted: { ...fullExtraction, total_amount: 45000 },
    });
    expect(out.itia_number).toBe('ITIA-0-26-0001');
  });

  it('IT exactly $250K → empty (≥ threshold)', () => {
    const out = deriveIntake({
      pr: 'PR-1', ird: '', title: 'X',
      extracted: { ...fullExtraction, total_amount: 250000 },
    });
    expect(out.itia_number).toBe('');
  });

  it('IT above $250K → empty', () => {
    const out = deriveIntake({
      pr: 'PR-1', ird: '', title: 'X',
      extracted: { ...fullExtraction, total_amount: 999999 },
    });
    expect(out.itia_number).toBe('');
  });

  it('IT with no estimated_value → empty', () => {
    const out = deriveIntake({
      pr: 'PR-1', ird: '', title: 'X',
      extracted: { ...fullExtraction, total_amount: null },
    });
    expect(out.itia_number).toBe('');
  });

  it('handles non-IT extraction (no ITIA prefill)', () => {
    // Even if requirement_type would be Services, deriveIntake always sets it to IT (per defaults).
    // So this case is covered by "ITIA prefills when requirement_type is IT". Ensure the fn at least
    // sets itia_number (does not omit it).
    const out = deriveIntake({ pr: 'PR-1', ird: '', title: 'X', extracted: fullExtraction });
    expect(out.itia_number).toBeDefined();
  });
});
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd noaa-procurement-system/frontend
npm run test:run -- tests/lib/deriveIntake.test.ts
```

Expected: All tests FAIL with "Cannot find module '@/lib/deriveIntake'".

- [ ] **Step 3: Write the implementation**

Create `src/lib/deriveIntake.ts`:

```ts
// Derivation rules for the quick-start flow.
// Mirrors the CLI wizard's auto-fill logic in
// gov-purchase-packager/scripts/noaa-intake-wizard.py (see :665-672 for the
// ITIA threshold). Keep both in sync if the threshold or default value changes.

import type { ExtractedQuoteData, IntakeData } from '@/types';

export interface DeriveIntakeInput {
  pr: string;
  ird: string;
  title: string;
  extracted: ExtractedQuoteData;
}

const ITIA_DEFAULT_IT_UNDER_250K = 'ITIA-0-26-0001';
const ITIA_THRESHOLD_USD = 250_000;

export function deriveIntake(input: DeriveIntakeInput): Partial<IntakeData> {
  const { ird, title, extracted } = input;

  const out: Partial<IntakeData> = {
    procurement_name: title,
    ird_number: ird,
    ict_item_name: title,
    system_name: title,
    current_step: 4,
    contract_type: 'FFP',
    requirement_type: 'IT',
    section_508_applicable: true,
    is_renewal: false,
    is_sole_source: false,
    option_years: 0,
  };

  if (extracted.period_start) out.base_year_start = extracted.period_start;
  if (extracted.period_end) out.base_year_end = extracted.period_end;
  if (extracted.period_start) out.delivery_schedule = extracted.period_start;
  if (extracted.total_amount != null) out.estimated_value = String(extracted.total_amount);

  // ITIA auto-fill — only IT branch is reachable since requirement_type is hardcoded above.
  if (out.requirement_type === 'IT') {
    if (out.estimated_value) {
      const cleaned = out.estimated_value.replace(/,/g, '');
      const amount = parseFloat(cleaned);
      if (!isNaN(amount) && amount < ITIA_THRESHOLD_USD) {
        out.itia_number = ITIA_DEFAULT_IT_UNDER_250K;
      } else {
        out.itia_number = '';
      }
    } else {
      out.itia_number = '';
    }
  } else {
    out.itia_number = '';
  }

  return out;
}
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
npm run test:run -- tests/lib/deriveIntake.test.ts
```

Expected: All 11 tests PASS.

- [ ] **Step 5: Commit**

```bash
cd /root/noaaProcurement
git add noaa-procurement-system/frontend/src/lib/deriveIntake.ts \
        noaa-procurement-system/frontend/tests/lib/deriveIntake.test.ts
git commit -m "feat: add deriveIntake pure function with CLI parity"
```

---

### Task 2: `lib/quickStartOrchestrator.ts` — severity classifier (pure)

- [ ] **Step 1: Write failing tests**

Create `tests/lib/quickStartOrchestrator.test.ts`:

```ts
import { describe, expect, it } from 'vitest';
import { classifySeverity } from '@/lib/quickStartOrchestrator';
import type { QuoteAnalysisResponse, ExtractedQuoteData } from '@/types';

const fullExtraction: ExtractedQuoteData = {
  vendor_name: 'Acme',
  total_amount: 1000,
  currency: 'USD',
  line_items: [],
  period_start: '2026-06-01',
  period_end: '2027-05-31',
  confidence_score: 0.9,
};

const ok: QuoteAnalysisResponse = {
  quote_id: 'q1',
  status: 'completed',
  extracted_data: fullExtraction,
};

describe('classifySeverity', () => {
  it("returns 'failed' when status is failed", () => {
    expect(classifySeverity({ ...ok, status: 'failed' })).toBe('failed');
  });

  it("returns 'sparse' when extracted_data is null", () => {
    expect(classifySeverity({ ...ok, extracted_data: null })).toBe('sparse');
  });

  it("returns 'sparse' when total_amount is missing", () => {
    expect(classifySeverity({ ...ok, extracted_data: { ...fullExtraction, total_amount: null } })).toBe('sparse');
  });

  it("returns 'sparse' when vendor_name is missing", () => {
    expect(classifySeverity({ ...ok, extracted_data: { ...fullExtraction, vendor_name: null } })).toBe('sparse');
  });

  it("returns 'sparse' when both period dates are missing", () => {
    expect(classifySeverity({ ...ok, extracted_data: { ...fullExtraction, period_start: null, period_end: null } })).toBe('sparse');
  });

  it("returns 'ok' when only one period date is present", () => {
    expect(classifySeverity({ ...ok, extracted_data: { ...fullExtraction, period_start: null } })).toBe('ok');
    expect(classifySeverity({ ...ok, extracted_data: { ...fullExtraction, period_end: null } })).toBe('ok');
  });

  it("returns 'ok' when all critical fields are present", () => {
    expect(classifySeverity(ok)).toBe('ok');
  });
});
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
npm run test:run -- tests/lib/quickStartOrchestrator.test.ts
```

Expected: All FAIL with "Cannot find module".

- [ ] **Step 3: Write the implementation**

Create `src/lib/quickStartOrchestrator.ts`:

```ts
import { intakeApi } from '@/api/intake';
import { quotesApi } from '@/api/quotes';
import type { ExtractedQuoteData, QuoteAnalysisResponse } from '@/types';

export type Severity = 'ok' | 'sparse' | 'failed';

export type ProgressStep = 'create' | 'upload' | 'analyze';

export interface OrchestratorResult {
  intakeId: string;
  quoteId: string;
  extracted: ExtractedQuoteData | null;
  severity: Severity;
}

export interface OrchestratorInput {
  pr: string;
  ird: string;
  title: string;
  file: File;
  onProgress: (step: ProgressStep) => void;
}

export function classifySeverity(quoteAnalysis: QuoteAnalysisResponse): Severity {
  if (quoteAnalysis.status === 'failed') return 'failed';
  const e = quoteAnalysis.extracted_data;
  if (!e) return 'sparse';
  const missingDates = !e.period_start && !e.period_end;
  if (!e.total_amount || !e.vendor_name || missingDates) return 'sparse';
  return 'ok';
}

export async function quickStartOrchestrator(args: OrchestratorInput): Promise<OrchestratorResult> {
  const { pr, title, file, onProgress } = args;

  onProgress('create');
  const intake = await intakeApi.create({
    requisition_number: pr,
    procurement_name: title,
    contract_type: 'FFP',
    requirement_type: 'IT',
  });

  onProgress('upload');
  const upload = await quotesApi.upload(file, intake.id);

  onProgress('analyze');
  const analysis = await quotesApi.analyze(upload.id);

  return {
    intakeId: intake.id,
    quoteId: upload.id,
    extracted: analysis.extracted_data ?? null,
    severity: classifySeverity(analysis),
  };
}
```

- [ ] **Step 4: Run tests to verify pure-function tests pass**

```bash
npm run test:run -- tests/lib/quickStartOrchestrator.test.ts
```

Expected: All 7 tests PASS.

- [ ] **Step 5: Commit**

```bash
git add noaa-procurement-system/frontend/src/lib/quickStartOrchestrator.ts \
        noaa-procurement-system/frontend/tests/lib/quickStartOrchestrator.test.ts
git commit -m "feat: add quickStartOrchestrator + severity classifier"
```

---

## Layer 2 — Hooks

### Task 3: Add `useQuote(quoteId)` hook

The orchestrator returns a `quoteId` and the review screen needs to read it via react-query so the cache stays consistent. Existing `useQuotes.ts` only has `useQuotesByIntake` (a list call); we need a single-quote read.

**Files:**
- Modify: `noaa-procurement-system/frontend/src/hooks/useQuotes.ts`

- [ ] **Step 1: Add `quoteKey` and `useQuote` to the hooks file**

Edit `src/hooks/useQuotes.ts` — append after the existing `quotesByIntakeKey` declaration and the `useQuotesByIntake` hook. Final file should look like:

```ts
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { quotesApi } from '@/api/quotes';
import type { ExtractedQuoteData } from '@/types';

export const quotesByIntakeKey = (intakeId: string) => ['quotes', intakeId] as const;
export const quoteKey = (quoteId: string) => ['quote', quoteId] as const;

export function useQuotesByIntake(intakeId: string | undefined) {
  return useQuery({
    queryKey: quotesByIntakeKey(intakeId ?? ''),
    queryFn: () => quotesApi.listByIntake(intakeId!),
    enabled: !!intakeId,
  });
}

export function useQuote(quoteId: string | undefined) {
  return useQuery({
    queryKey: quoteKey(quoteId ?? ''),
    queryFn: () => quotesApi.getById(quoteId!),
    enabled: !!quoteId,
  });
}

export function useUploadQuote(intakeId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => quotesApi.upload(file, intakeId),
    onSuccess: () => qc.invalidateQueries({ queryKey: quotesByIntakeKey(intakeId) }),
  });
}

export function useAnalyzeQuote(intakeId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (quoteId: string) => quotesApi.analyze(quoteId),
    onSuccess: () => qc.invalidateQueries({ queryKey: quotesByIntakeKey(intakeId) }),
  });
}

export function useUpdateQuote(intakeId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (params: { quoteId: string; data: ExtractedQuoteData }) =>
      quotesApi.update(params.quoteId, params.data),
    onSuccess: (updated, vars) => {
      qc.invalidateQueries({ queryKey: quotesByIntakeKey(intakeId) });
      qc.setQueryData(quoteKey(vars.quoteId), updated);
    },
  });
}
```

- [ ] **Step 2: Type-check to confirm no errors**

```bash
npx tsc --noEmit
```

Expected: clean (no errors).

- [ ] **Step 3: Run the existing test suite to confirm no regressions**

```bash
npm run test:run
```

Expected: all existing tests still pass.

- [ ] **Step 4: Commit**

```bash
git add noaa-procurement-system/frontend/src/hooks/useQuotes.ts
git commit -m "feat: add useQuote(quoteId) hook for single-quote reads"
```

---

## Layer 3 — UI primitives

### Task 4: `components/ui/SplitButton.tsx`

Reusable split button: a primary action button on the left, a chevron-down dropdown trigger on the right. Used by Header, Dashboard.

**Files:**
- Create: `noaa-procurement-system/frontend/src/components/ui/SplitButton.tsx`
- Test: `noaa-procurement-system/frontend/tests/components/ui/SplitButton.test.tsx`

- [ ] **Step 1: Write failing tests**

Create `tests/components/ui/SplitButton.test.tsx`:

```tsx
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { SplitButton } from '@/components/ui/SplitButton';

describe('SplitButton', () => {
  it('fires the primary action when the primary button is clicked', async () => {
    const onPrimary = vi.fn();
    render(
      <SplitButton
        primary={{ label: 'Quick start', onClick: onPrimary }}
        items={[{ label: 'Full wizard', onClick: () => {} }]}
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: /quick start/i }));
    expect(onPrimary).toHaveBeenCalledOnce();
  });

  it('opens the dropdown on chevron click and shows items', async () => {
    render(
      <SplitButton
        primary={{ label: 'Quick start', onClick: () => {} }}
        items={[{ label: 'Full wizard', onClick: () => {} }]}
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: /more options/i }));
    expect(screen.getByRole('menuitem', { name: /full wizard/i })).toBeVisible();
  });

  it('fires the item action and closes the dropdown when an item is clicked', async () => {
    const onItem = vi.fn();
    render(
      <SplitButton
        primary={{ label: 'Quick start', onClick: () => {} }}
        items={[{ label: 'Full wizard', onClick: onItem }]}
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: /more options/i }));
    await userEvent.click(screen.getByRole('menuitem', { name: /full wizard/i }));
    expect(onItem).toHaveBeenCalledOnce();
    expect(screen.queryByRole('menuitem', { name: /full wizard/i })).not.toBeInTheDocument();
  });

  it('closes the dropdown on Escape', async () => {
    render(
      <SplitButton
        primary={{ label: 'Quick start', onClick: () => {} }}
        items={[{ label: 'Full wizard', onClick: () => {} }]}
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: /more options/i }));
    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('menuitem')).not.toBeInTheDocument();
  });

  it('disables both buttons when disabled prop is true', () => {
    render(
      <SplitButton
        primary={{ label: 'Quick start', onClick: () => {} }}
        items={[{ label: 'Full wizard', onClick: () => {} }]}
        disabled
      />,
    );
    expect(screen.getByRole('button', { name: /quick start/i })).toBeDisabled();
    expect(screen.getByRole('button', { name: /more options/i })).toBeDisabled();
  });
});
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
npm run test:run -- tests/components/ui/SplitButton.test.tsx
```

Expected: FAIL with "Cannot find module '@/components/ui/SplitButton'".

- [ ] **Step 3: Write the implementation**

Create `src/components/ui/SplitButton.tsx`:

```tsx
import { ReactNode, useEffect, useRef, useState } from 'react';
import { ChevronDown } from 'lucide-react';
import { clsx } from 'clsx';

export interface SplitButtonItem {
  label: string;
  onClick: () => void;
}

export interface SplitButtonProps {
  primary: { label: ReactNode; onClick: () => void };
  items: SplitButtonItem[];
  disabled?: boolean;
  className?: string;
}

export function SplitButton({ primary, items, disabled, className }: SplitButtonProps) {
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    function onKey(e: KeyboardEvent) { if (e.key === 'Escape') setOpen(false); }
    function onDoc(e: MouseEvent) {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    }
    window.addEventListener('keydown', onKey);
    window.addEventListener('mousedown', onDoc);
    return () => {
      window.removeEventListener('keydown', onKey);
      window.removeEventListener('mousedown', onDoc);
    };
  }, [open]);

  return (
    <div ref={wrapRef} className={clsx('relative inline-flex', className)}>
      <button
        type="button"
        disabled={disabled}
        onClick={primary.onClick}
        className="inline-flex items-center px-4 py-2 text-sm font-medium text-white bg-noaa-lightblue hover:bg-noaa-blue rounded-l-md disabled:opacity-50 disabled:cursor-not-allowed focus:outline-none focus:ring-2 focus:ring-noaa-lightblue focus:ring-offset-2"
      >
        {primary.label}
      </button>
      <button
        type="button"
        aria-label="More options"
        aria-haspopup="menu"
        aria-expanded={open}
        disabled={disabled}
        onClick={() => setOpen((v) => !v)}
        className="inline-flex items-center px-2 py-2 text-sm font-medium text-white bg-noaa-lightblue hover:bg-noaa-blue rounded-r-md border-l border-noaa-blue/40 disabled:opacity-50 disabled:cursor-not-allowed focus:outline-none focus:ring-2 focus:ring-noaa-lightblue focus:ring-offset-2"
      >
        <ChevronDown className="h-4 w-4" />
      </button>

      {open && (
        <div
          role="menu"
          className="absolute right-0 top-full mt-1 w-48 bg-white border border-gray-200 rounded-md shadow-lg z-20"
        >
          {items.map((item) => (
            <button
              key={item.label}
              type="button"
              role="menuitem"
              onClick={() => { item.onClick(); setOpen(false); }}
              className="block w-full text-left px-3 py-2 text-sm text-gray-700 hover:bg-gray-50 first:rounded-t-md last:rounded-b-md"
            >
              {item.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
npm run test:run -- tests/components/ui/SplitButton.test.tsx
```

Expected: All 5 tests PASS.

- [ ] **Step 5: Commit**

```bash
git add noaa-procurement-system/frontend/src/components/ui/SplitButton.tsx \
        noaa-procurement-system/frontend/tests/components/ui/SplitButton.test.tsx
git commit -m "feat: add SplitButton primitive for primary+dropdown actions"
```

---

## Layer 4 — Quick-start components

### Task 5: `components/quickstart/QuickStartForm.tsx`

Entry form: PR#, IRD#, procurement title, quote PDF dropzone. Calls `onStart({ pr, ird, title, file })` when submitted.

**Files:**
- Create: `noaa-procurement-system/frontend/src/components/quickstart/QuickStartForm.tsx`
- Test: `noaa-procurement-system/frontend/tests/components/quickstart/QuickStartForm.test.tsx`

- [ ] **Step 1: Create the test directory and write failing tests**

```bash
mkdir -p noaa-procurement-system/frontend/tests/components/quickstart
```

Create `tests/components/quickstart/QuickStartForm.test.tsx`:

```tsx
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QuickStartForm } from '@/components/quickstart/QuickStartForm';

function makePdf(name = 'sample.pdf', size = 1024): File {
  const f = new File([new Uint8Array(size)], name, { type: 'application/pdf' });
  return f;
}

function makeOversize(): File {
  return new File([new Uint8Array(26 * 1024 * 1024)], 'big.pdf', { type: 'application/pdf' });
}

describe('QuickStartForm', () => {
  it('disables Start until PR, title, and a PDF are provided', async () => {
    render(<QuickStartForm onStart={vi.fn()} isSubmitting={false} />);
    const start = screen.getByRole('button', { name: /^start$/i });
    expect(start).toBeDisabled();

    await userEvent.type(screen.getByLabelText(/requisition/i), 'PR-1');
    await userEvent.type(screen.getByLabelText(/procurement title/i), 'Widgets');
    const fileInput = screen.getByTestId('quickstart-file-input');
    await userEvent.upload(fileInput, makePdf());

    expect(start).toBeEnabled();
  });

  it('rejects non-PDF files', async () => {
    render(<QuickStartForm onStart={vi.fn()} isSubmitting={false} />);
    const fileInput = screen.getByTestId('quickstart-file-input');
    const txt = new File(['hi'], 'note.txt', { type: 'text/plain' });
    await userEvent.upload(fileInput, txt);
    expect(await screen.findByText(/must be a PDF/i)).toBeInTheDocument();
  });

  it('rejects oversized PDFs (>25MB)', async () => {
    render(<QuickStartForm onStart={vi.fn()} isSubmitting={false} />);
    const fileInput = screen.getByTestId('quickstart-file-input');
    await userEvent.upload(fileInput, makeOversize());
    expect(await screen.findByText(/25 ?MB/i)).toBeInTheDocument();
  });

  it('rejects PR with "/" with a clear error', async () => {
    render(<QuickStartForm onStart={vi.fn()} isSubmitting={false} />);
    await userEvent.type(screen.getByLabelText(/requisition/i), 'PR/1');
    await userEvent.type(screen.getByLabelText(/procurement title/i), 'X');
    await userEvent.upload(screen.getByTestId('quickstart-file-input'), makePdf());
    await userEvent.click(screen.getByRole('button', { name: /^start$/i }));
    expect(await screen.findByText(/cannot contain/i)).toBeInTheDocument();
  });

  it('submits with the right payload on valid Start', async () => {
    const onStart = vi.fn();
    render(<QuickStartForm onStart={onStart} isSubmitting={false} />);
    await userEvent.type(screen.getByLabelText(/requisition/i), 'PR-1');
    await userEvent.type(screen.getByLabelText(/IRD/i), 'IRD-3-26-0034');
    await userEvent.type(screen.getByLabelText(/procurement title/i), 'Widgets');
    const file = makePdf();
    await userEvent.upload(screen.getByTestId('quickstart-file-input'), file);
    await userEvent.click(screen.getByRole('button', { name: /^start$/i }));
    expect(onStart).toHaveBeenCalledWith({ pr: 'PR-1', ird: 'IRD-3-26-0034', title: 'Widgets', file });
  });
});
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
npm run test:run -- tests/components/quickstart/QuickStartForm.test.tsx
```

Expected: FAIL with "Cannot find module".

- [ ] **Step 3: Write the implementation**

Create `src/components/quickstart/QuickStartForm.tsx`:

```tsx
import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { UploadCloud, FileText } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { FormField } from '@/components/ui/FormField';

const MAX_FILE_BYTES = 25 * 1024 * 1024;

export interface QuickStartFormValues {
  pr: string;
  ird: string;
  title: string;
  file: File;
}

interface FormFields {
  pr: string;
  ird: string;
  title: string;
}

export interface QuickStartFormProps {
  onStart: (values: QuickStartFormValues) => void;
  isSubmitting: boolean;
}

export function QuickStartForm({ onStart, isSubmitting }: QuickStartFormProps) {
  const { register, handleSubmit, formState: { errors }, setError } = useForm<FormFields>({
    mode: 'onChange',
    defaultValues: { pr: '', ird: '', title: '' },
  });

  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);

  function handleFileChange(f: File | null) {
    setFileError(null);
    if (!f) { setFile(null); return; }
    const isPdf = f.type === 'application/pdf' || f.name.toLowerCase().endsWith('.pdf');
    if (!isPdf) { setFileError('File must be a PDF.'); setFile(null); return; }
    if (f.size > MAX_FILE_BYTES) { setFileError('File must be 25 MB or smaller.'); setFile(null); return; }
    setFile(f);
  }

  function onSubmit(values: FormFields) {
    if (values.pr.includes('/') || values.pr.includes('..')) {
      setError('pr', { type: 'manual', message: 'PR number cannot contain "/" or "..".' });
      return;
    }
    if (!file) return;
    onStart({ pr: values.pr.trim(), ird: values.ird.trim(), title: values.title.trim(), file });
  }

  return (
    <form onSubmit={handleSubmit(onSubmit)} className="space-y-4 max-w-2xl">
      <FormField label="Requisition / PR number" htmlFor="qs-pr" error={errors.pr?.message}>
        <Input
          id="qs-pr"
          placeholder="e.g. 1305M325F0073"
          {...register('pr', { required: 'Required' })}
        />
      </FormField>

      <FormField label="IRD number (optional)" htmlFor="qs-ird">
        <Input id="qs-ird" placeholder="IRD-3-26-0034" {...register('ird')} />
      </FormField>

      <FormField label="Procurement title" htmlFor="qs-title" error={errors.title?.message}>
        <Input
          id="qs-title"
          maxLength={200}
          {...register('title', { required: 'Required', maxLength: { value: 200, message: '200 char max' } })}
        />
      </FormField>

      <FormField label="Quote PDF" htmlFor="qs-file" error={fileError ?? undefined}>
        <div
          className="border-2 border-dashed border-gray-300 rounded-lg p-6 text-center bg-gray-50 hover:border-noaa-lightblue transition-colors"
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            const f = e.dataTransfer.files?.[0] ?? null;
            handleFileChange(f);
          }}
        >
          {file ? (
            <div className="flex items-center justify-center gap-2 text-sm text-gray-700">
              <FileText className="h-5 w-5 text-noaa-blue" />
              <span>{file.name}</span>
              <button
                type="button"
                onClick={() => handleFileChange(null)}
                className="ml-2 text-xs text-noaa-blue underline"
              >
                Replace
              </button>
            </div>
          ) : (
            <>
              <UploadCloud className="h-8 w-8 mx-auto text-gray-400" aria-hidden />
              <p className="mt-2 text-sm text-gray-700">Drop a PDF here, or</p>
              <label htmlFor="qs-file" className="inline-block mt-2 text-sm text-noaa-blue underline cursor-pointer">
                choose file
              </label>
            </>
          )}
          <input
            id="qs-file"
            data-testid="quickstart-file-input"
            type="file"
            accept="application/pdf"
            className="sr-only"
            onChange={(e) => handleFileChange(e.target.files?.[0] ?? null)}
          />
        </div>
      </FormField>

      <div className="pt-2">
        <Button type="submit" disabled={isSubmitting || !file || Object.keys(errors).length > 0}>
          {isSubmitting ? 'Starting…' : 'Start'}
        </Button>
      </div>
    </form>
  );
}
```

- [ ] **Step 4: Verify FormField supports `error` prop**

Read `src/components/ui/FormField.tsx`. If it doesn't accept an `error` prop yet, add one (the spec assumes it does — many existing components like `IntakeForm.tsx` use it, so it likely does):

```bash
cat noaa-procurement-system/frontend/src/components/ui/FormField.tsx
```

If `error` is missing, add it. Expected typical implementation:

```tsx
interface FormFieldProps {
  label: string;
  htmlFor: string;
  error?: string;
  children: React.ReactNode;
}

export function FormField({ label, htmlFor, error, children }: FormFieldProps) {
  return (
    <div>
      <label htmlFor={htmlFor} className="block text-sm font-medium text-gray-700 mb-1">{label}</label>
      {children}
      {error && <p className="mt-1 text-xs text-red-600">{error}</p>}
    </div>
  );
}
```

If you need to modify it, do so and make sure existing components still type-check (`npx tsc --noEmit`).

- [ ] **Step 5: Run the new tests to verify they pass**

```bash
npm run test:run -- tests/components/quickstart/QuickStartForm.test.tsx
```

Expected: All 5 tests PASS.

- [ ] **Step 6: Run the whole suite to confirm no regressions**

```bash
npm run test:run
```

Expected: full suite green.

- [ ] **Step 7: Commit**

```bash
git add noaa-procurement-system/frontend/src/components/quickstart/QuickStartForm.tsx \
        noaa-procurement-system/frontend/tests/components/quickstart/QuickStartForm.test.tsx
# Also add FormField if you modified it.
git commit -m "feat: add QuickStartForm with file/PR validation"
```

---

### Task 6: `components/quickstart/QuickStartProgress.tsx`

Three-step indicator. Display-only — no tests per spec section 7.4.

**Files:**
- Create: `noaa-procurement-system/frontend/src/components/quickstart/QuickStartProgress.tsx`

- [ ] **Step 1: Create the component**

Create `src/components/quickstart/QuickStartProgress.tsx`:

```tsx
import { useEffect, useState } from 'react';
import { Check } from 'lucide-react';
import { Spinner } from '@/components/ui/Spinner';
import type { ProgressStep } from '@/lib/quickStartOrchestrator';

const STEPS: { key: ProgressStep; label: string }[] = [
  { key: 'create', label: 'Creating intake' },
  { key: 'upload', label: 'Uploading quote' },
  { key: 'analyze', label: 'Analyzing quote' },
];

interface QuickStartProgressProps {
  current: ProgressStep;
}

export function QuickStartProgress({ current }: QuickStartProgressProps) {
  const currentIndex = STEPS.findIndex((s) => s.key === current);

  // Show "this usually takes 5-15 seconds" hint only after 5s on the analyze step.
  const [showAnalyzeHint, setShowAnalyzeHint] = useState(false);
  useEffect(() => {
    setShowAnalyzeHint(false);
    if (current !== 'analyze') return;
    const t = window.setTimeout(() => setShowAnalyzeHint(true), 5000);
    return () => window.clearTimeout(t);
  }, [current]);

  return (
    <div className="max-w-md mx-auto py-8">
      <ol className="space-y-4">
        {STEPS.map((step, i) => {
          const state = i < currentIndex ? 'done' : i === currentIndex ? 'active' : 'pending';
          return (
            <li key={step.key} className="flex items-start gap-3">
              <div className="flex-shrink-0 w-6 h-6 flex items-center justify-center">
                {state === 'done' && <Check className="h-5 w-5 text-green-600" aria-label="completed" />}
                {state === 'active' && <Spinner className="h-5 w-5" aria-label="in progress" />}
                {state === 'pending' && <span className="block w-2 h-2 bg-gray-300 rounded-full" aria-label="pending" />}
              </div>
              <div className="flex-1">
                <p className={state === 'pending' ? 'text-sm text-gray-400' : 'text-sm text-gray-900'}>{step.label}</p>
                {state === 'active' && step.key === 'analyze' && showAnalyzeHint && (
                  <p className="text-xs text-gray-500 mt-1">This usually takes 5-15 seconds.</p>
                )}
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
```

- [ ] **Step 2: Type-check**

```bash
npx tsc --noEmit
```

Expected: clean.

- [ ] **Step 3: Commit**

```bash
git add noaa-procurement-system/frontend/src/components/quickstart/QuickStartProgress.tsx
git commit -m "feat: add QuickStartProgress three-step indicator"
```

---

### Task 7: `components/quickstart/QuickStartReview.tsx`

Review screen: derived intake card (inline editable) + extracted quote card (reuses `QuoteEditForm`) + sticky footer.

**Files:**
- Create: `noaa-procurement-system/frontend/src/components/quickstart/QuickStartReview.tsx`
- Test: `noaa-procurement-system/frontend/tests/components/quickstart/QuickStartReview.test.tsx`

This component is large but mostly form fields. Tests focus on the contract: gap markers, footer actions, generate flow.

- [ ] **Step 1: Write failing tests**

Create `tests/components/quickstart/QuickStartReview.test.tsx`:

```tsx
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QuickStartReview } from '@/components/quickstart/QuickStartReview';
import type { IntakeData, ExtractedQuoteData } from '@/types';

const intakeFull: IntakeData = {
  requisition_number: 'PR-1',
  procurement_name: 'Widgets',
  contract_type: 'FFP',
  requirement_type: 'IT',
  current_step: 4,
  ird_number: '',
  ict_item_name: 'Widgets',
  system_name: 'Widgets',
  estimated_value: '45000',
  base_year_start: '2026-06-01',
  base_year_end: '2027-05-31',
  delivery_schedule: '2026-06-01',
  itia_number: 'ITIA-0-26-0001',
  fisma_id: 'NOAA3500',
  contact_name: 'Jenny Fox',
  contact_phone: '720-582-3707',
  contact_email: 'jenny.fox@noaa.gov',
  office: 'NOAA Global Systems Laboratory',
  section_508_applicable: true,
  is_renewal: false,
  is_sole_source: false,
  option_years: 0,
};

const quoteFull: ExtractedQuoteData = {
  vendor_name: 'Acme',
  total_amount: 45000,
  currency: 'USD',
  line_items: [],
  period_start: '2026-06-01',
  period_end: '2027-05-31',
  confidence_score: 0.9,
};

function renderReview(props: Partial<React.ComponentProps<typeof QuickStartReview>> = {}) {
  return render(
    <MemoryRouter>
      <QuickStartReview
        intakeId="PR-1"
        quoteId="q1"
        intake={intakeFull}
        quote={quoteFull}
        gaps={[]}
        onGenerate={vi.fn()}
        isGenerating={false}
        {...props}
      />
    </MemoryRouter>,
  );
}

describe('QuickStartReview', () => {
  it('renders both cards with derived values', () => {
    renderReview();
    expect(screen.getByDisplayValue('Widgets')).toBeInTheDocument();
    expect(screen.getByDisplayValue('45000')).toBeInTheDocument();
    expect(screen.getByDisplayValue('Acme')).toBeInTheDocument();
  });

  it('enables Generate when no gaps', () => {
    renderReview();
    expect(screen.getByRole('button', { name: /generate package/i })).toBeEnabled();
  });

  it('disables Generate when gaps are present', () => {
    renderReview({ gaps: ['estimated_value'] });
    expect(screen.getByRole('button', { name: /generate package/i })).toBeDisabled();
  });

  it('shows gap marker text on flagged intake field', () => {
    renderReview({ gaps: ['estimated_value'] });
    expect(screen.getByText(/extraction didn't find this/i)).toBeInTheDocument();
  });

  it('shows gap marker on vendor_name when flagged', () => {
    renderReview({ gaps: ['vendor_name'] });
    expect(screen.getByText(/extraction didn't find this/i)).toBeInTheDocument();
  });

  it('"Edit in full wizard" link navigates to /new/:intakeId', () => {
    renderReview();
    const link = screen.getByRole('link', { name: /edit in full wizard/i });
    expect(link).toHaveAttribute('href', '/new/PR-1');
  });

  it('calls onGenerate with current form values when Generate clicked', async () => {
    const onGenerate = vi.fn();
    renderReview({ onGenerate });
    await userEvent.click(screen.getByRole('button', { name: /generate package/i }));
    expect(onGenerate).toHaveBeenCalledOnce();
    const arg = onGenerate.mock.calls[0][0];
    expect(arg.intake.procurement_name).toBe('Widgets');
    expect(arg.quote.vendor_name).toBe('Acme');
    expect(arg.intakeDirty).toBe(false);
    expect(arg.quoteDirty).toBe(false);
  });

  it('marks intakeDirty when an intake field is edited', async () => {
    const onGenerate = vi.fn();
    renderReview({ onGenerate });
    const titleInput = screen.getByDisplayValue('Widgets');
    await userEvent.clear(titleInput);
    await userEvent.type(titleInput, 'New Title');
    await userEvent.click(screen.getByRole('button', { name: /generate package/i }));
    expect(onGenerate.mock.calls[0][0].intakeDirty).toBe(true);
  });
});
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
npm run test:run -- tests/components/quickstart/QuickStartReview.test.tsx
```

Expected: FAIL with "Cannot find module".

- [ ] **Step 3: Write the implementation**

Create `src/components/quickstart/QuickStartReview.tsx`:

```tsx
import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { Link } from 'react-router-dom';
import { Card, CardHeader, CardTitle, CardBody } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { FormField } from '@/components/ui/FormField';
import { Checkbox } from '@/components/ui/Checkbox';
import { QuoteEditForm } from '@/components/wizard/QuoteEditForm';
import type { IntakeData, ExtractedQuoteData } from '@/types';

export type ReviewGap = 'estimated_value' | 'base_year_start' | 'base_year_end' | 'vendor_name';

export interface ReviewGenerateArgs {
  intake: IntakeData;
  intakeDirty: boolean;
  quote: ExtractedQuoteData;
  quoteDirty: boolean;
}

export interface QuickStartReviewProps {
  intakeId: string;
  quoteId: string;
  intake: IntakeData;
  quote: ExtractedQuoteData;
  gaps: ReviewGap[];
  isGenerating: boolean;
  onGenerate: (args: ReviewGenerateArgs) => void;
}

const GAP_HELPER = "Required — extraction didn't find this";

export function QuickStartReview({
  intakeId, quoteId, intake, quote, gaps, isGenerating, onGenerate,
}: QuickStartReviewProps) {
  const intakeForm = useForm<IntakeData>({ defaultValues: intake });
  const [quoteState, setQuoteState] = useState<ExtractedQuoteData>(quote);
  const [quoteDirty, setQuoteDirty] = useState(false);

  const intakeGapsRemaining = gaps.some((g) => g !== 'vendor_name'
    ? !intakeForm.watch(g as keyof IntakeData)
    : false);
  const quoteGapsRemaining = gaps.includes('vendor_name') ? !quoteState.vendor_name : false;
  const gapsRemaining = intakeGapsRemaining || quoteGapsRemaining;

  function flagged(field: ReviewGap) {
    return gaps.includes(field) ? GAP_HELPER : undefined;
  }

  function submit() {
    intakeForm.handleSubmit((values) => {
      onGenerate({
        intake: values,
        intakeDirty: intakeForm.formState.isDirty,
        quote: quoteState,
        quoteDirty,
      });
    })();
  }

  return (
    <div className="space-y-6 pb-32">
      <h1 className="text-2xl font-bold text-gray-900">Review and generate</h1>
      <p className="text-sm text-gray-600">
        We pre-filled this from your quote and team defaults. Edit anything that's wrong, then Generate.
      </p>

      {/* Card 1 — Derived intake */}
      <Card>
        <CardHeader><CardTitle>Derived intake</CardTitle></CardHeader>
        <CardBody className="space-y-6">
          <Section title="Basics">
            <FormField label="Requisition #" htmlFor="rev-pr">
              <Input id="rev-pr" value={intake.requisition_number} readOnly disabled />
            </FormField>
            <FormField label="Procurement title" htmlFor="rev-title">
              <Input id="rev-title" {...intakeForm.register('procurement_name')} />
            </FormField>
            <FormField label="IRD number" htmlFor="rev-ird">
              <Input id="rev-ird" {...intakeForm.register('ird_number')} />
            </FormField>
            <FormField label="Contract type" htmlFor="rev-ctype">
              <Select id="rev-ctype" {...intakeForm.register('contract_type')}>
                <option value="FFP">FFP</option>
                <option value="CPFF">CPFF</option>
                <option value="TM">TM</option>
              </Select>
            </FormField>
            <FormField label="Requirement type" htmlFor="rev-rtype">
              <Select id="rev-rtype" {...intakeForm.register('requirement_type')}>
                <option value="IT">IT</option>
                <option value="Services">Services</option>
                <option value="Supplies">Supplies</option>
              </Select>
            </FormField>
          </Section>

          <Section title="Cost & schedule">
            <FormField label="Estimated value" htmlFor="rev-est" error={flagged('estimated_value')}>
              <Input id="rev-est" {...intakeForm.register('estimated_value')} />
            </FormField>
            <FormField label="Base year start" htmlFor="rev-bys" error={flagged('base_year_start')}>
              <Input id="rev-bys" type="date" {...intakeForm.register('base_year_start')} />
            </FormField>
            <FormField label="Base year end" htmlFor="rev-bye" error={flagged('base_year_end')}>
              <Input id="rev-bye" type="date" {...intakeForm.register('base_year_end')} />
            </FormField>
            <FormField label="Delivery schedule" htmlFor="rev-del">
              <Input id="rev-del" type="date" {...intakeForm.register('delivery_schedule')} />
            </FormField>
            <FormField label="Option years" htmlFor="rev-opt">
              <Input id="rev-opt" type="number" min="0" max="4" {...intakeForm.register('option_years', { valueAsNumber: true })} />
            </FormField>
          </Section>

          <Section title="Compliance">
            <FormField label="Section 508 applicable" htmlFor="rev-508">
              <Checkbox id="rev-508" {...intakeForm.register('section_508_applicable')} />
            </FormField>
            <FormField label="ICT item name" htmlFor="rev-ict">
              <Input id="rev-ict" {...intakeForm.register('ict_item_name')} />
            </FormField>
            <FormField label="System name" htmlFor="rev-sys">
              <Input id="rev-sys" {...intakeForm.register('system_name')} />
            </FormField>
            <FormField label="FISMA ID" htmlFor="rev-fisma">
              <Input id="rev-fisma" {...intakeForm.register('fisma_id')} />
            </FormField>
            <FormField label="ITIA number" htmlFor="rev-itia">
              <Input id="rev-itia" {...intakeForm.register('itia_number')} />
            </FormField>
            <FormField label="FAAPS number" htmlFor="rev-faaps">
              <Input id="rev-faaps" {...intakeForm.register('faaps_number')} />
            </FormField>
          </Section>

          <Section title="Contacts">
            <FormField label="Contact name" htmlFor="rev-cname">
              <Input id="rev-cname" {...intakeForm.register('contact_name')} />
            </FormField>
            <FormField label="Contact phone" htmlFor="rev-cphone">
              <Input id="rev-cphone" {...intakeForm.register('contact_phone')} />
            </FormField>
            <FormField label="Contact email" htmlFor="rev-cemail">
              <Input id="rev-cemail" type="email" {...intakeForm.register('contact_email')} />
            </FormField>
            <FormField label="Office" htmlFor="rev-office">
              <Input id="rev-office" {...intakeForm.register('office')} />
            </FormField>
            <FormField label="Field delegate" htmlFor="rev-fd">
              <Input id="rev-fd" {...intakeForm.register('field_delegate')} />
            </FormField>
          </Section>
        </CardBody>
      </Card>

      {/* Card 2 — Extracted quote */}
      <Card>
        <CardHeader><CardTitle>Extracted quote</CardTitle></CardHeader>
        <CardBody>
          {gaps.includes('vendor_name') && (
            <p className="mb-3 text-xs text-red-600">{GAP_HELPER}</p>
          )}
          <QuoteEditForm
            initial={quote}
            onSave={(data) => { setQuoteState(data); setQuoteDirty(true); }}
            onCancel={() => { /* keep latest committed state */ }}
          />
        </CardBody>
      </Card>

      {/* Sticky footer */}
      <div className="fixed bottom-0 inset-x-0 bg-white border-t border-gray-200 px-6 py-3 flex items-center justify-end gap-3 z-10">
        <Link to={`/new/${intakeId}`} className="text-sm text-noaa-blue underline">
          Edit in full wizard
        </Link>
        <Button onClick={submit} disabled={isGenerating || gapsRemaining}>
          {isGenerating ? 'Generating…' : 'Generate package'}
        </Button>
      </div>
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div>
      <h3 className="text-sm font-semibold text-gray-700 mb-2">{title}</h3>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">{children}</div>
    </div>
  );
}
```

- [ ] **Step 4: Verify Checkbox & Select component imports**

These should already exist (per the directory listing). If `Checkbox` doesn't accept `register()` spread, adapt the call to use a controlled pattern with `Controller`. Quick check:

```bash
cat noaa-procurement-system/frontend/src/components/ui/Checkbox.tsx
```

If the existing pattern is `<Checkbox checked={...} onChange={...} />` only (no native props), then in the review form replace the Checkbox usage with a `<Controller>`:

```tsx
import { Controller } from 'react-hook-form';
// ...
<Controller
  control={intakeForm.control}
  name="section_508_applicable"
  render={({ field }) => <Checkbox checked={!!field.value} onChange={(e) => field.onChange(e.target.checked)} />}
/>
```

(Add `Controller` to the existing `react-hook-form` import.)

- [ ] **Step 5: Run tests to verify they pass**

```bash
npm run test:run -- tests/components/quickstart/QuickStartReview.test.tsx
```

Expected: All 8 tests PASS.

- [ ] **Step 6: Run the full suite**

```bash
npm run test:run
```

Expected: full suite green.

- [ ] **Step 7: Commit**

```bash
git add noaa-procurement-system/frontend/src/components/quickstart/QuickStartReview.tsx \
        noaa-procurement-system/frontend/tests/components/quickstart/QuickStartReview.test.tsx
git commit -m "feat: add QuickStartReview screen with gap markers"
```

---

## Layer 5 — Page

### Task 8: `pages/QuickStart.tsx`

The page-level state machine. Owns view transitions (`form → progress → review`), holds intakeId/quoteId, calls the orchestrator, routes failures.

**Files:**
- Create: `noaa-procurement-system/frontend/src/pages/QuickStart.tsx`
- Test: `noaa-procurement-system/frontend/tests/pages/QuickStart.test.tsx`

- [ ] **Step 1: Add MSW handlers used by the new page test**

Edit `tests/mocks/handlers.ts` to ensure it has the base entries (don't strip existing ones):

```ts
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

(If it already matches, no change.)

- [ ] **Step 2: Write failing tests**

Create `tests/pages/QuickStart.test.tsx`:

```tsx
import { describe, expect, it } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { server } from '../mocks/server';
import QuickStart from '@/pages/QuickStart';

const API = 'http://localhost/api';

const intakeResp = {
  id: 'PR-QS-1',
  requisition_number: 'PR-QS-1',
  procurement_name: 'Widgets',
  status: 'draft',
  data: {
    requisition_number: 'PR-QS-1',
    procurement_name: 'Widgets',
    contract_type: 'FFP',
    requirement_type: 'IT',
    fisma_id: 'NOAA3500',
    contact_name: 'Jenny Fox',
    contact_phone: '720-582-3707',
    contact_email: 'jenny.fox@noaa.gov',
    office: 'NOAA Global Systems Laboratory',
    is_sole_source: false,
  },
  created_at: '2026-05-03T00:00:00',
  updated_at: '2026-05-03T00:00:00',
};

const uploadResp = {
  id: 'q-qs-1',
  filename: 'sample.pdf',
  file_size: 1024,
  mime_type: 'application/pdf',
  upload_path: '/tmp/x',
  status: 'uploaded',
};

const fullExtraction = {
  vendor_name: 'Acme',
  total_amount: 45000,
  currency: 'USD',
  line_items: [],
  period_start: '2026-06-01',
  period_end: '2027-05-31',
  confidence_score: 0.9,
};

function withProviders(initialPath = '/quick-start') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialPath]}>
        <Routes>
          <Route path="/quick-start" element={<QuickStart />} />
          <Route path="/new/:intakeId/quotes" element={<div>WIZARD QUOTES</div>} />
          <Route path="/packages/:id" element={<div>PACKAGE DETAILS</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function pdfFile() {
  return new File([new Uint8Array(1024)], 'sample.pdf', { type: 'application/pdf' });
}

describe('QuickStart page — happy path', () => {
  it('orchestrates create → upload → analyze → review (severity ok)', async () => {
    server.use(
      http.post(`${API}/intake`, () => HttpResponse.json(intakeResp)),
      http.post(`${API}/quotes/upload`, () => HttpResponse.json(uploadResp)),
      http.post(`${API}/quotes/q-qs-1/analyze`, () => HttpResponse.json({
        quote_id: 'q-qs-1', status: 'completed', extracted_data: fullExtraction,
      })),
      http.get(`${API}/intake/PR-QS-1`, () => HttpResponse.json(intakeResp)),
      http.get(`${API}/quotes/q-qs-1`, () => HttpResponse.json({
        quote_id: 'q-qs-1', status: 'completed', extracted_data: fullExtraction,
      })),
    );

    withProviders();
    await userEvent.type(screen.getByLabelText(/requisition/i), 'PR-QS-1');
    await userEvent.type(screen.getByLabelText(/procurement title/i), 'Widgets');
    await userEvent.upload(screen.getByTestId('quickstart-file-input'), pdfFile());
    await userEvent.click(screen.getByRole('button', { name: /^start$/i }));

    expect(await screen.findByRole('heading', { name: /review and generate/i })).toBeVisible();
    expect(screen.getByRole('button', { name: /generate package/i })).toBeEnabled();
  });
});

describe('QuickStart page — failed analysis', () => {
  it("redirects to /new/:intakeId/quotes when analyze returns status 'failed'", async () => {
    server.use(
      http.post(`${API}/intake`, () => HttpResponse.json(intakeResp)),
      http.post(`${API}/quotes/upload`, () => HttpResponse.json(uploadResp)),
      http.post(`${API}/quotes/q-qs-1/analyze`, () => HttpResponse.json({
        quote_id: 'q-qs-1', status: 'failed', error_message: 'pdf unreadable',
      })),
    );

    withProviders();
    await userEvent.type(screen.getByLabelText(/requisition/i), 'PR-QS-1');
    await userEvent.type(screen.getByLabelText(/procurement title/i), 'Widgets');
    await userEvent.upload(screen.getByTestId('quickstart-file-input'), pdfFile());
    await userEvent.click(screen.getByRole('button', { name: /^start$/i }));

    expect(await screen.findByText(/wizard quotes/i)).toBeVisible();
  });
});

describe('QuickStart page — sparse extraction', () => {
  it('lands on review with gap markers and Generate disabled', async () => {
    server.use(
      http.post(`${API}/intake`, () => HttpResponse.json(intakeResp)),
      http.post(`${API}/quotes/upload`, () => HttpResponse.json(uploadResp)),
      http.post(`${API}/quotes/q-qs-1/analyze`, () => HttpResponse.json({
        quote_id: 'q-qs-1', status: 'completed',
        extracted_data: { ...fullExtraction, total_amount: null },
      })),
      http.get(`${API}/intake/PR-QS-1`, () => HttpResponse.json(intakeResp)),
      http.get(`${API}/quotes/q-qs-1`, () => HttpResponse.json({
        quote_id: 'q-qs-1', status: 'completed',
        extracted_data: { ...fullExtraction, total_amount: null },
      })),
    );

    withProviders();
    await userEvent.type(screen.getByLabelText(/requisition/i), 'PR-QS-1');
    await userEvent.type(screen.getByLabelText(/procurement title/i), 'Widgets');
    await userEvent.upload(screen.getByTestId('quickstart-file-input'), pdfFile());
    await userEvent.click(screen.getByRole('button', { name: /^start$/i }));

    expect(await screen.findByRole('heading', { name: /review and generate/i })).toBeVisible();
    expect(screen.getByRole('button', { name: /generate package/i })).toBeDisabled();
    expect(screen.getByText(/extraction didn't find this/i)).toBeVisible();
  });
});

describe('QuickStart page — generate', () => {
  it('PUTs intake (with derived fields) → POSTs /packages/generate → navigates', async () => {
    let putIntakeBody: any = null;
    let postedGenerate = false;

    server.use(
      http.post(`${API}/intake`, () => HttpResponse.json(intakeResp)),
      http.post(`${API}/quotes/upload`, () => HttpResponse.json(uploadResp)),
      http.post(`${API}/quotes/q-qs-1/analyze`, () => HttpResponse.json({
        quote_id: 'q-qs-1', status: 'completed', extracted_data: fullExtraction,
      })),
      http.get(`${API}/intake/PR-QS-1`, () => HttpResponse.json(intakeResp)),
      http.get(`${API}/quotes/q-qs-1`, () => HttpResponse.json({
        quote_id: 'q-qs-1', status: 'completed', extracted_data: fullExtraction,
      })),
      http.put(`${API}/intake/PR-QS-1`, async ({ request }) => {
        putIntakeBody = await request.json();
        return HttpResponse.json(intakeResp);
      }),
      http.post(`${API}/packages/generate`, () => {
        postedGenerate = true;
        return HttpResponse.json({
          id: 'pkg-1',
          intake_id: 'PR-QS-1',
          requisition_number: 'PR-QS-1',
          procurement_name: 'Widgets',
          status: 'completed',
          documents: [],
          validation_issues: [],
          validation_warnings: [],
          created_at: '2026-05-03T00:00:00',
        });
      }),
    );

    withProviders();
    await userEvent.type(screen.getByLabelText(/requisition/i), 'PR-QS-1');
    await userEvent.type(screen.getByLabelText(/procurement title/i), 'Widgets');
    await userEvent.upload(screen.getByTestId('quickstart-file-input'), pdfFile());
    await userEvent.click(screen.getByRole('button', { name: /^start$/i }));

    await screen.findByRole('heading', { name: /review and generate/i });
    await userEvent.click(screen.getByRole('button', { name: /generate package/i }));

    await waitFor(() => expect(postedGenerate).toBe(true));
    expect(putIntakeBody).toMatchObject({
      itia_number: 'ITIA-0-26-0001',
      estimated_value: '45000',
      current_step: 4,
      quote_id: 'q-qs-1',
    });
    expect(await screen.findByText(/package details/i)).toBeVisible();
  });
});
```

- [ ] **Step 3: Run tests to verify they fail**

```bash
npm run test:run -- tests/pages/QuickStart.test.tsx
```

Expected: FAIL with "Cannot find module '@/pages/QuickStart'".

- [ ] **Step 4: Write the page implementation**

Create `src/pages/QuickStart.tsx`:

```tsx
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { QuickStartForm, QuickStartFormValues } from '@/components/quickstart/QuickStartForm';
import { QuickStartProgress } from '@/components/quickstart/QuickStartProgress';
import { QuickStartReview, ReviewGap, ReviewGenerateArgs } from '@/components/quickstart/QuickStartReview';
import {
  quickStartOrchestrator, classifySeverity,
  ProgressStep, OrchestratorResult,
} from '@/lib/quickStartOrchestrator';
import { deriveIntake } from '@/lib/deriveIntake';
import { useIntake } from '@/hooks/useIntake';
import { useQuote, useUpdateQuote } from '@/hooks/useQuotes';
import { intakeApi } from '@/api/intake';
import { packagesApi } from '@/api/packages';
import { Spinner } from '@/components/ui/Spinner';
import { toast } from '@/lib/toast';
import type { ExtractedQuoteData } from '@/types';

type View = 'form' | 'progress' | 'review';

export default function QuickStart() {
  const navigate = useNavigate();
  const [view, setView] = useState<View>('form');
  const [progress, setProgress] = useState<ProgressStep>('create');
  const [result, setResult] = useState<OrchestratorResult | null>(null);
  const [isStarting, setIsStarting] = useState(false);
  const [isGenerating, setIsGenerating] = useState(false);

  const intakeQuery = useIntake(result?.intakeId);
  const quoteQuery = useQuote(result?.quoteId);
  const updateQuote = useUpdateQuote(result?.intakeId ?? '');

  async function handleStart(values: QuickStartFormValues) {
    setIsStarting(true);
    setView('progress');
    try {
      const r = await quickStartOrchestrator({
        ...values,
        onProgress: setProgress,
      });

      if (r.severity === 'failed') {
        toast.error("Couldn't analyze the quote. You can retry or upload a different file.");
        navigate(`/new/${r.intakeId}/quotes`);
        return;
      }

      // Apply derivation, then PUT intake so the review screen reads the merged state.
      const derived = deriveIntake({ ...values, extracted: r.extracted! });
      await intakeApi.update(r.intakeId, derived);

      setResult(r);
      setView('review');
    } catch (err) {
      // Decide where the failure happened. Best-effort heuristic: if we got past
      // `create`, treat as upload/analyze failure → land at wizard quotes step.
      const intakeIdFromError = (err as any)?.intakeId;
      if (progress === 'create') {
        toast.error('Failed to create the intake. Please try again.');
        setView('form');
      } else {
        toast.error('Something went wrong. Continuing in the full wizard.');
        if (intakeIdFromError) navigate(`/new/${intakeIdFromError}/quotes`);
        else setView('form');
      }
    } finally {
      setIsStarting(false);
    }
  }

  async function handleGenerate(args: ReviewGenerateArgs) {
    if (!result) return;
    setIsGenerating(true);
    try {
      if (args.quoteDirty) {
        await updateQuote.mutateAsync({ quoteId: result.quoteId, data: args.quote });
      }
      // Always update intake before generate (carries any inline edits + sets quote_id).
      await intakeApi.update(result.intakeId, { ...args.intake, quote_id: result.quoteId });

      const pkg = await packagesApi.generate({
        intake_id: result.intakeId,
        include_sole_source: false,
        convert_to_pdf: true,
      });
      toast.success('Generation started');
      navigate(`/packages/${pkg.id}`);
    } catch {
      toast.error('Generation failed. Try again, or use the full wizard.');
    } finally {
      setIsGenerating(false);
    }
  }

  if (view === 'form') {
    return (
      <div className="space-y-6">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">Quick start</h1>
          <p className="text-sm text-gray-600 mt-1">
            Drop a quote PDF and we'll fill in the rest from your team defaults.
          </p>
        </div>
        <QuickStartForm onStart={handleStart} isSubmitting={isStarting} />
      </div>
    );
  }

  if (view === 'progress') {
    return <QuickStartProgress current={progress} />;
  }

  // view === 'review'
  if (!result) return <div className="flex justify-center py-12"><Spinner /></div>;
  if (intakeQuery.isLoading || quoteQuery.isLoading) {
    return <div className="flex justify-center py-12"><Spinner /></div>;
  }
  if (!intakeQuery.data || !quoteQuery.data) {
    return <div className="text-sm text-red-700">Couldn't load review data. Refresh to retry.</div>;
  }

  const extracted = quoteQuery.data.extracted_data;
  const gaps = computeGaps(extracted);

  return (
    <QuickStartReview
      intakeId={result.intakeId}
      quoteId={result.quoteId}
      intake={intakeQuery.data.data}
      quote={extracted ?? emptyExtracted()}
      gaps={gaps}
      isGenerating={isGenerating}
      onGenerate={handleGenerate}
    />
  );
}

function computeGaps(extracted: ExtractedQuoteData | null | undefined): ReviewGap[] {
  if (!extracted) return ['estimated_value', 'base_year_start', 'base_year_end', 'vendor_name'];
  const gaps: ReviewGap[] = [];
  if (!extracted.total_amount) gaps.push('estimated_value');
  if (!extracted.period_start && !extracted.period_end) {
    gaps.push('base_year_start', 'base_year_end');
  }
  if (!extracted.vendor_name) gaps.push('vendor_name');
  return gaps;
}

function emptyExtracted(): ExtractedQuoteData {
  return {
    vendor_name: null,
    total_amount: null,
    currency: 'USD',
    line_items: [],
    period_start: null,
    period_end: null,
    confidence_score: 0,
  };
}
```

- [ ] **Step 5: Run tests to verify they pass**

```bash
npm run test:run -- tests/pages/QuickStart.test.tsx
```

Expected: All 4 tests PASS.

- [ ] **Step 6: Run the full suite**

```bash
npm run test:run
```

Expected: full suite green.

- [ ] **Step 7: Commit**

```bash
git add noaa-procurement-system/frontend/src/pages/QuickStart.tsx \
        noaa-procurement-system/frontend/tests/pages/QuickStart.test.tsx \
        noaa-procurement-system/frontend/tests/mocks/handlers.ts
git commit -m "feat: add QuickStart page state machine + page-level tests"
```

---

## Layer 6 — Wiring

### Task 9: Add `/quick-start` route to `App.tsx`

**Files:**
- Modify: `noaa-procurement-system/frontend/src/App.tsx`

- [ ] **Step 1: Add the route**

Edit `src/App.tsx` to add the import and the new route inside the `Layout`:

```tsx
import { Routes, Route } from 'react-router-dom';
import Layout from './components/layout/Layout';
import Dashboard from './pages/Dashboard';
import NewProcurement from './pages/NewProcurement';
import PackageDetails from './pages/PackageDetails';
import Packages from './pages/Packages';
import QuickStart from './pages/QuickStart';
import Settings from './pages/Settings';

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Layout />}>
        <Route index element={<Dashboard />} />
        <Route path="quick-start" element={<QuickStart />} />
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

- [ ] **Step 2: Build to confirm route resolves**

```bash
npm run build
```

Expected: build succeeds.

- [ ] **Step 3: Commit**

```bash
git add noaa-procurement-system/frontend/src/App.tsx
git commit -m "feat: register /quick-start route"
```

---

### Task 10: Swap Header to use `SplitButton`

**Files:**
- Modify: `noaa-procurement-system/frontend/src/components/layout/Header.tsx`

- [ ] **Step 1: Edit the header**

Replace `Header.tsx` with:

```tsx
import { useNavigate } from 'react-router-dom';
import { Link } from 'react-router-dom';
import { CloudCog } from 'lucide-react';
import { SplitButton } from '@/components/ui/SplitButton';

export default function Header() {
  const navigate = useNavigate();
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

          <SplitButton
            primary={{ label: '+ Quick start', onClick: () => navigate('/quick-start') }}
            items={[{ label: 'Full wizard', onClick: () => navigate('/new') }]}
          />
        </div>
      </div>
    </header>
  );
}
```

- [ ] **Step 2: Type-check + run the test suite**

```bash
npx tsc --noEmit && npm run test:run
```

Expected: clean type-check, suite green.

- [ ] **Step 3: Commit**

```bash
git add noaa-procurement-system/frontend/src/components/layout/Header.tsx
git commit -m "feat: header uses SplitButton (Quick start primary, Full wizard dropdown)"
```

---

### Task 11: Swap Dashboard CTAs to use `SplitButton`

**Files:**
- Modify: `noaa-procurement-system/frontend/src/pages/Dashboard.tsx`

- [ ] **Step 1: Edit the dashboard**

Replace the two CTA usages (empty-state and "in progress" header) with `SplitButton`. Edit `src/pages/Dashboard.tsx`:

Change the import line:
```tsx
import { Link, useNavigate } from 'react-router-dom';
import { Inbox } from 'lucide-react';     // remove FilePlus
```

Add `SplitButton` to imports:
```tsx
import { SplitButton } from '@/components/ui/SplitButton';
```

Replace the empty-state action JSX (currently `<Link to="/new"><Button>...</Button></Link>`) with:
```tsx
action={
  <SplitButton
    primary={{ label: '+ Quick start', onClick: () => navigate('/quick-start') }}
    items={[{ label: 'Full wizard', onClick: () => navigate('/new') }]}
  />
}
```

Replace the section-header CTA (currently `<Link to="/new"><Button>...</Button></Link>`) with:
```tsx
<SplitButton
  primary={{ label: '+ Quick start', onClick: () => navigate('/quick-start') }}
  items={[{ label: 'Full wizard', onClick: () => navigate('/new') }]}
/>
```

Remove the now-unused `Button` import if nothing else in the file uses it. Quick check:
```bash
grep -n '<Button' noaa-procurement-system/frontend/src/pages/Dashboard.tsx
```
If no other matches, drop the `Button` import.

- [ ] **Step 2: Update `tests/pages/Dashboard.test.tsx` if it asserts on `+ New procurement` text**

Quick scan:
```bash
grep -n 'New procurement\|FilePlus' noaa-procurement-system/frontend/tests/pages/Dashboard.test.tsx
```

If any test asserts the old button text, update those assertions to look for `Quick start` instead. (Examples: `getByRole('button', { name: /quick start/i })`.)

- [ ] **Step 3: Run the full test suite**

```bash
npm run test:run
```

Expected: green.

- [ ] **Step 4: Commit**

```bash
git add noaa-procurement-system/frontend/src/pages/Dashboard.tsx \
        noaa-procurement-system/frontend/tests/pages/Dashboard.test.tsx
git commit -m "feat: dashboard CTAs use SplitButton"
```

---

### Task 12: Add "Quick start" link to Sidebar

**Files:**
- Modify: `noaa-procurement-system/frontend/src/components/layout/Sidebar.tsx`

- [ ] **Step 1: Edit the navigation array**

Edit `src/components/layout/Sidebar.tsx` and import `Zap` from `lucide-react`:

```tsx
import { LayoutDashboard, FilePlus, Package, Settings, HelpCircle, Zap } from 'lucide-react';

const navigation = [
  { name: 'Dashboard', href: '/', icon: LayoutDashboard },
  { name: 'Quick start', href: '/quick-start', icon: Zap },
  { name: 'New Procurement', href: '/new', icon: FilePlus },
  { name: 'Packages', href: '/packages', icon: Package },
  { name: 'Settings', href: '/settings', icon: Settings },
];
```

(Leave the rest of the file unchanged.)

- [ ] **Step 2: Type-check + run tests**

```bash
npx tsc --noEmit && npm run test:run
```

Expected: green.

- [ ] **Step 3: Commit**

```bash
git add noaa-procurement-system/frontend/src/components/layout/Sidebar.tsx
git commit -m "feat: add Quick start link to sidebar"
```

---

## Layer 7 — E2E smoke

### Task 13: Playwright E2E smoke test

**Files:**
- Create: `noaa-procurement-system/frontend/e2e/quick-start-smoke.spec.ts`

- [ ] **Step 1: Write the spec**

Create `e2e/quick-start-smoke.spec.ts`:

```ts
import { test, expect } from '@playwright/test';
import path from 'node:path';

const INTAKE_ID = 'PR-QSE2E';
const QUOTE_ID = 'q-qse2e';
const PKG_ID = 'pkg-PR-QSE2E';

const INTAKE_RESP = {
  id: INTAKE_ID,
  requisition_number: INTAKE_ID,
  procurement_name: 'E2E Quickstart',
  status: 'draft',
  data: {
    requisition_number: INTAKE_ID,
    procurement_name: 'E2E Quickstart',
    contract_type: 'FFP',
    requirement_type: 'IT',
    fisma_id: 'NOAA3500',
    contact_name: 'Jenny Fox',
    is_sole_source: false,
  },
  created_at: '2026-05-03T00:00:00',
  updated_at: '2026-05-03T00:00:00',
};

const UPLOAD_RESP = {
  id: QUOTE_ID,
  filename: 'sample.pdf',
  file_size: 1024,
  mime_type: 'application/pdf',
  upload_path: '/tmp/x',
  status: 'uploaded',
};

const ANALYSIS_RESP = {
  quote_id: QUOTE_ID,
  status: 'completed',
  extracted_data: {
    vendor_name: 'Acme',
    total_amount: 45000,
    currency: 'USD',
    line_items: [],
    period_start: '2026-06-01',
    period_end: '2027-05-31',
    confidence_score: 0.9,
  },
};

const PACKAGE_RESP = {
  id: PKG_ID,
  intake_id: INTAKE_ID,
  requisition_number: INTAKE_ID,
  procurement_name: 'E2E Quickstart',
  status: 'completed',
  documents: [],
  validation_issues: [],
  validation_warnings: [],
  created_at: '2026-05-03T00:01:00',
  download_url: `/api/packages/${PKG_ID}/download`,
};

test('quick-start happy path lands on PackageDetails', async ({ page }) => {
  await page.route('**/api/intake', async (route, req) => {
    if (req.method() === 'POST') return route.fulfill({ status: 200, json: INTAKE_RESP });
    return route.fulfill({ status: 200, json: { intakes: [], total: 0, page: 1, per_page: 20 } });
  });
  await page.route(`**/api/intake/${INTAKE_ID}`, async (route) => {
    await route.fulfill({ status: 200, json: INTAKE_RESP });
  });
  await page.route('**/api/quotes/upload', (route) => route.fulfill({ status: 200, json: UPLOAD_RESP }));
  await page.route(`**/api/quotes/${QUOTE_ID}/analyze`, (route) => route.fulfill({ status: 200, json: ANALYSIS_RESP }));
  await page.route(`**/api/quotes/${QUOTE_ID}`, (route) => route.fulfill({ status: 200, json: ANALYSIS_RESP }));
  await page.route('**/api/quotes?*', (route) => route.fulfill({ status: 200, json: { quotes: [ANALYSIS_RESP], total: 1 } }));
  await page.route('**/api/packages/generate', (route) => route.fulfill({ status: 200, json: PACKAGE_RESP }));
  await page.route(`**/api/packages/${PKG_ID}`, (route) => route.fulfill({ status: 200, json: PACKAGE_RESP }));
  await page.route('**/api/packages?*', (route) => route.fulfill({ status: 200, json: { packages: [], total: 0, page: 1, per_page: 20 } }));

  await page.goto('/');
  await page.getByRole('button', { name: /quick start/i }).first().click();

  await page.getByLabel(/requisition/i).fill(INTAKE_ID);
  await page.getByLabel(/procurement title/i).fill('E2E Quickstart');

  // Use a small fixture PDF — write a tiny file on the fly via setInputFiles with a buffer
  await page.locator('input[type="file"]').setInputFiles({
    name: 'sample.pdf',
    mimeType: 'application/pdf',
    buffer: Buffer.from('%PDF-1.4\n% E2E test fixture\n'),
  });

  await page.getByRole('button', { name: /^start$/i }).click();

  await expect(page.getByRole('heading', { name: /review and generate/i })).toBeVisible();
  await page.getByRole('button', { name: /generate package/i }).click();

  await expect(page).toHaveURL(new RegExp(`/packages/${PKG_ID}`));
});
```

- [ ] **Step 2: Run the E2E suite**

This requires the dev server. Two routes:

(a) If a dev server isn't running, the existing Playwright config likely starts one. Run:
```bash
npm run test:e2e -- e2e/quick-start-smoke.spec.ts
```

(b) If docker compose is occupying port 3000 (per memory note in PR 3), stop it first:
```bash
cd /root/noaaProcurement && docker compose down
cd noaa-procurement-system/frontend && npm run test:e2e -- e2e/quick-start-smoke.spec.ts
```

Expected: 1 test PASS.

If Playwright reports "browsers not installed":
```bash
npm run test:e2e:install
```
Then retry the test.

- [ ] **Step 3: Run the full E2E suite to confirm wizard smoke still passes**

```bash
npm run test:e2e
```

Expected: both tests pass (wizard smoke + quick-start smoke).

- [ ] **Step 4: Commit**

```bash
git add noaa-procurement-system/frontend/e2e/quick-start-smoke.spec.ts
git commit -m "test: e2e smoke for quick-start happy path"
```

---

## Final verification

### Task 14: Manual smoke + checklist

- [ ] **Step 1: Restart docker stack and verify in browser**

Per the user's collaboration style (memory: "Always restart the docker containers before claiming work is done"):

```bash
cd /root/noaaProcurement
docker compose --env-file ../.env up -d
```

Wait for services to be healthy (~10s). Then in a browser:

- Visit `http://localhost:3000/` → confirm split button shows in header.
- Click "+ Quick start" → confirm `/quick-start` loads with the form.
- Click the chevron → confirm dropdown shows "Full wizard".
- Fill PR + title, drop a real PDF (e.g. `input/quotes/*.pdf`), click Start.
- Confirm progress indicator advances.
- Confirm review screen renders with the extracted data + derived fields.
- Click Generate → confirm redirect to `/packages/:id`.
- Visit dashboard → confirm split-button is in both empty-state and "in progress" CTA spots.
- Visit sidebar → confirm "Quick start" link is present.

- [ ] **Step 2: Run all checks one last time**

```bash
cd noaa-procurement-system/frontend
npx tsc --noEmit
npm run lint
npm run test:run
```

All three should be clean.

- [ ] **Step 3: Push the branch and open a PR (when ready)**

```bash
cd /root/noaaProcurement
git push -u origin pr4-quick-start
```

Open a PR via `gh pr create` (or in the GitHub UI) targeting `main`.

---

## Spec coverage check

| Spec section | Implemented in |
|---|---|
| §1 Context | (background only — no task) |
| §2 Goals & non-goals | implicit in scope of all tasks |
| §3.1 Routes & state | Task 8 (page state machine), Task 9 (route) |
| §3.2 Header & dashboard entry points | Tasks 10, 11, 12 |
| §3.3 Folder additions | Tasks 1, 2, 4, 5, 6, 7, 8 |
| §3.4 Reused (not rewritten) | Tasks 7 (`QuoteEditForm`), 8 (`useIntake`) |
| §3.5 Dependencies (no new) | (no task) |
| §4.1 Entry form | Task 5 |
| §4.2 Progress view | Task 6 |
| §4.3 Orchestrator | Task 2 |
| §4.4 Page state machine | Task 8 |
| §4.5 Severity classifier | Task 2 |
| §4.6 Mid-flow orchestration failures | Task 8 (catch block + routing) |
| §4.7 Review view | Task 7 |
| §4.8 Generate | Task 7 (UI) + Task 8 (handler) |
| §5 Derivation rules | Task 1 |
| §6 SplitButton | Task 4 |
| §7.1 Unit tests | Tasks 1, 2 |
| §7.2 Component tests | Tasks 4, 5, 7, 8 |
| §7.3 E2E smoke | Task 13 |
| §7.4 Skipped intentionally | (intentional non-coverage) |
| §8 Out of scope | (no implementation) |
