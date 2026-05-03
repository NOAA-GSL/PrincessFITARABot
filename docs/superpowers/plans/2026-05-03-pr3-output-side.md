# PR 3 — Output Side Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Land the output side of the app — a real `/packages` list page and a `/packages/:id` details page with status polling, download UX, retry-on-failure, plus a Playwright end-to-end smoke that walks the full wizard with mocked backend and lands on the details page.

**Architecture:** A list page (`Packages.tsx`) backed by the existing `usePackages()` query, with client-side sort (Created date desc default) and a status-chip filter. A details page (`PackageDetails.tsx`) backed by a new `usePackage(id)` query whose `refetchInterval` returns `2000` only while `status === 'pending' | 'generating'` and `false` otherwise — so polling stops automatically. A `useEffect` watches the previous status and fires a `toast.success` when it transitions to `completed`/`validated`. The page composes five small cards: header, intake summary, documents, validation (conditional), and failed/retry (conditional). A new backend route (`GET /api/files/{file_path:path}`) makes the per-document `download_url` field actually resolvable — without it the per-row Download buttons would 404. Playwright stubs the backend at the network layer (`page.route`) so the E2E doesn't need a running FastAPI.

**Tech Stack:** React 18 + Vite + TypeScript + Tailwind + react-router-dom + @tanstack/react-query + Vitest + RTL + MSW (no change). Adds **`@playwright/test ^1.42`** as a dev dep. Backend: FastAPI + Pydantic (no change), one new route added.

**Spec reference:** `docs/superpowers/specs/2026-05-01-frontend-pages-design.md`, PR 3 section.

**Working directory note:** All paths below are relative to the repo root `/root/noaaProcurement`. Branch is `pr3-output-side`.

---

## Background: integration drift to fix

While planning I confirmed two pre-existing gaps. Neither makes PR 1 or PR 2 wrong, but PR 3 has to address them or the page won't function as specced.

1. **`/api/files/{path}` does not exist.** `create_document_record` in `backend/app/api/routes/packages.py` writes `download_url = f"/api/files/{relative_path}"` for every generated document, but no router serves `/files/...` (`StaticFiles` is imported in `app/main.py` but never mounted). The per-row Download buttons in `DocumentsTable` rely on this URL. PR 3 adds a small `files.py` route with explicit path-traversal protection (resolve under `OUTPUT_DIR`, reject `..`, 404 on miss). Mounting `StaticFiles` would also work but a custom route lets us validate the resolved path stays inside `OUTPUT_DIR`.

2. **Generator never sets `validation_passed` / `validation_issues` / `validation_warnings`.** Today these stay at their defaults (`None` and `[]`) on every generated package. The spec calls for a "Validation card if present" — that's what we'll do (only render when `validation_passed !== null` OR either issues/warnings array is non-empty). No backend change in PR 3 — when validation logic eventually lands in the generator, the card lights up automatically.

The `Sidebar` link to `/packages` is already shown today (the spec section 3.6 said it should be gated until PR 3, but no gating was actually implemented in PR 1 — the link has been live the whole time). No sidebar change needed in PR 3.

---

## File Structure

### Backend

**Create:**
- `noaa-procurement-system/backend/app/api/routes/files.py` — `GET /files/{file_path:path}` with traversal protection
- `noaa-procurement-system/backend/tests/test_api/test_files.py` — happy path, traversal attempt, missing file

**Modify:**
- `noaa-procurement-system/backend/app/main.py` — register the new files router

### Frontend

**Modify:**
- `noaa-procurement-system/frontend/package.json` — add `@playwright/test ^1.42` dev dep, add `test:e2e` and `test:e2e:install` scripts
- `noaa-procurement-system/frontend/src/lib/format.ts` — add `formatFileSize(bytes)` helper
- `noaa-procurement-system/frontend/src/components/ui/Badge.tsx` — add `FileTypeBadge` for `xlsx/docx/pdf/md/zip/csv`
- `noaa-procurement-system/frontend/src/api/packages.ts` — add `downloadDocument(url, filename)` helper that fetches via axios and triggers a browser download (mirrors the existing `downloadAndSave`)
- `noaa-procurement-system/frontend/src/hooks/usePackages.ts` — add `packageKey(id)`, `usePackage(id)` (with status-conditional `refetchInterval`), `useGeneratePackage()` mutation (sets cache + invalidates `packagesKey`)
- `noaa-procurement-system/frontend/src/pages/Packages.tsx` — replace stub with real list page
- `noaa-procurement-system/frontend/src/pages/PackageDetails.tsx` — replace stub with real details page

**Create:**
- `noaa-procurement-system/frontend/src/components/packages/StatusFilterChips.tsx`
- `noaa-procurement-system/frontend/src/components/packages/PackagesTable.tsx`
- `noaa-procurement-system/frontend/src/components/packages/PackageHeaderCard.tsx`
- `noaa-procurement-system/frontend/src/components/packages/IntakeSummaryCard.tsx`
- `noaa-procurement-system/frontend/src/components/packages/DocumentsTable.tsx`
- `noaa-procurement-system/frontend/src/components/packages/ValidationCard.tsx`
- `noaa-procurement-system/frontend/src/components/packages/PackageFailedCard.tsx`
- `noaa-procurement-system/frontend/tests/lib/format.test.ts` — extend with `formatFileSize` tests (file already exists)
- `noaa-procurement-system/frontend/tests/components/ui/Badge.test.tsx` — extend with `FileTypeBadge` tests (file already exists)
- `noaa-procurement-system/frontend/tests/components/packages/StatusFilterChips.test.tsx`
- `noaa-procurement-system/frontend/tests/components/packages/PackagesTable.test.tsx`
- `noaa-procurement-system/frontend/tests/pages/Packages.test.tsx`
- `noaa-procurement-system/frontend/tests/pages/PackageDetails.test.tsx`
- `noaa-procurement-system/frontend/playwright.config.ts`
- `noaa-procurement-system/frontend/e2e/wizard-smoke.spec.ts`
- `noaa-procurement-system/frontend/.gitignore` (append `playwright-report/`, `test-results/` if not already ignored — root .gitignore should be checked first)

---

## Tasks

### Task 1 — Backend: `/api/files/{path}` download route with traversal protection

**Files:**
- Create: `noaa-procurement-system/backend/app/api/routes/files.py`
- Create: `noaa-procurement-system/backend/tests/test_api/test_files.py`
- Modify: `noaa-procurement-system/backend/app/main.py`

- [ ] **Step 1: Write the failing tests first**

Create `noaa-procurement-system/backend/tests/test_api/test_files.py`:

```python
"""Tests for the GET /api/files/{path} download route."""
from pathlib import Path

from fastapi.testclient import TestClient


def test_download_file_returns_200_for_existing_file(client: TestClient, temp_output_dir: Path) -> None:
    pkg_dir = temp_output_dir / "packages" / "pkg-PR-1"
    pkg_dir.mkdir(parents=True, exist_ok=True)
    target = pkg_dir / "IGCE.xlsx"
    target.write_bytes(b"fake-xlsx-bytes")

    response = client.get("/api/files/packages/pkg-PR-1/IGCE.xlsx")
    assert response.status_code == 200
    assert response.content == b"fake-xlsx-bytes"


def test_download_file_returns_404_for_missing_file(client: TestClient, temp_output_dir: Path) -> None:
    response = client.get("/api/files/packages/pkg-X/missing.xlsx")
    assert response.status_code == 404


def test_download_file_rejects_path_traversal(client: TestClient, temp_output_dir: Path) -> None:
    # Writing a file outside output_dir to confirm the route would NOT serve it
    secret = temp_output_dir.parent / "secret.txt"
    secret.write_text("nope")

    response = client.get("/api/files/..%2Fsecret.txt")
    assert response.status_code in (400, 404)


def test_download_file_rejects_absolute_path(client: TestClient, temp_output_dir: Path) -> None:
    response = client.get("/api/files//etc/passwd")
    # FastAPI routing treats // as a single / so this resolves to /api/files/etc/passwd,
    # which simply won't exist under OUTPUT_DIR; expect 404.
    assert response.status_code in (400, 404)
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd /root/noaaProcurement/noaa-procurement-system/backend && pytest tests/test_api/test_files.py -v
```

Expected: all four tests FAIL with 404 because the route doesn't exist yet (FastAPI returns 404 for unknown routes).

- [ ] **Step 3: Implement the route**

Create `noaa-procurement-system/backend/app/api/routes/files.py`:

```python
"""File download route — serves files under OUTPUT_DIR with traversal protection."""
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from app.config import Settings, get_settings

router = APIRouter()


@router.get("/files/{file_path:path}")
async def download_file(
    file_path: str,
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    """Serve a file under OUTPUT_DIR. Rejects any path that resolves outside OUTPUT_DIR."""
    base = Path(settings.OUTPUT_DIR).resolve()
    candidate = (base / file_path).resolve()

    # Defence in depth: candidate.is_relative_to(base) is the canonical check (Python 3.9+).
    try:
        candidate.relative_to(base)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid file path")

    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="File not found")

    return FileResponse(path=candidate, filename=candidate.name)
```

- [ ] **Step 4: Register the router in `main.py`**

In `noaa-procurement-system/backend/app/main.py`, change the imports and `include_router` calls:

Find:
```python
from app.api.routes import health, intake, quotes, packages
```
Replace with:
```python
from app.api.routes import health, intake, quotes, packages, files
```

Find the block of `app.include_router(...)` calls and add after the `packages` router line:
```python
    app.include_router(files.router, prefix=settings.API_V1_PREFIX, tags=["Files"])
```

- [ ] **Step 5: Run tests to verify they pass**

```bash
cd /root/noaaProcurement/noaa-procurement-system/backend && pytest tests/test_api/test_files.py -v
```

Expected: all four tests PASS.

- [ ] **Step 6: Run the full backend test suite to confirm no regressions**

```bash
cd /root/noaaProcurement/noaa-procurement-system/backend && pytest -q
```

Expected: all tests pass.

- [ ] **Step 7: Commit**

```bash
git add noaa-procurement-system/backend/app/api/routes/files.py \
        noaa-procurement-system/backend/tests/test_api/test_files.py \
        noaa-procurement-system/backend/app/main.py
git commit -m "Add /api/files route with traversal protection"
```

---

### Task 2 — Frontend: `formatFileSize` helper

**Files:**
- Modify: `noaa-procurement-system/frontend/src/lib/format.ts`
- Modify: `noaa-procurement-system/frontend/tests/lib/format.test.ts`

- [ ] **Step 1: Write the failing tests**

Append to `noaa-procurement-system/frontend/tests/lib/format.test.ts` (file already exists from PR 1; preserve its existing tests):

```typescript
import { formatFileSize } from '@/lib/format';

describe('formatFileSize', () => {
  it('returns "—" for nullish values', () => {
    expect(formatFileSize(null)).toBe('—');
    expect(formatFileSize(undefined)).toBe('—');
  });

  it('formats bytes under 1 KB', () => {
    expect(formatFileSize(0)).toBe('0 B');
    expect(formatFileSize(512)).toBe('512 B');
  });

  it('formats kilobytes', () => {
    expect(formatFileSize(1024)).toBe('1.0 KB');
    expect(formatFileSize(1536)).toBe('1.5 KB');
  });

  it('formats megabytes', () => {
    expect(formatFileSize(1024 * 1024)).toBe('1.0 MB');
    expect(formatFileSize(1024 * 1024 * 2.5)).toBe('2.5 MB');
  });

  it('formats gigabytes', () => {
    expect(formatFileSize(1024 ** 3)).toBe('1.0 GB');
  });
});
```

If the existing file does not already wrap its tests in a `describe` block for the existing helpers, leave the existing top-level tests as they are and just append the new `describe('formatFileSize', ...)` block.

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx vitest run tests/lib/format.test.ts
```

Expected: the new `formatFileSize` tests FAIL with "formatFileSize is not exported".

- [ ] **Step 3: Implement `formatFileSize`**

Append to `noaa-procurement-system/frontend/src/lib/format.ts`:

```typescript
export function formatFileSize(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined) return '—';
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  const mb = kb / 1024;
  if (mb < 1024) return `${mb.toFixed(1)} MB`;
  const gb = mb / 1024;
  return `${gb.toFixed(1)} GB`;
}
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx vitest run tests/lib/format.test.ts
```

Expected: all tests in the file PASS.

- [ ] **Step 5: Commit**

```bash
git add noaa-procurement-system/frontend/src/lib/format.ts \
        noaa-procurement-system/frontend/tests/lib/format.test.ts
git commit -m "Add formatFileSize helper"
```

---

### Task 3 — Frontend: `FileTypeBadge` component

**Files:**
- Modify: `noaa-procurement-system/frontend/src/components/ui/Badge.tsx`
- Modify: `noaa-procurement-system/frontend/tests/components/ui/Badge.test.tsx`

- [ ] **Step 1: Write the failing tests**

Append to `noaa-procurement-system/frontend/tests/components/ui/Badge.test.tsx`:

```typescript
import { FileTypeBadge } from '@/components/ui/Badge';

describe('FileTypeBadge', () => {
  it('renders the file type uppercased', () => {
    const { getByText } = render(<FileTypeBadge fileType="xlsx" />);
    expect(getByText('XLSX')).toBeInTheDocument();
  });

  it('falls back to a default style for unknown types', () => {
    const { getByText } = render(<FileTypeBadge fileType="weird" />);
    expect(getByText('WEIRD')).toBeInTheDocument();
  });
});
```

If the existing file already imports `render` and `describe`, do not duplicate the imports — just add the new `describe` block. If `render` isn't imported in this file yet, add `import { render } from '@testing-library/react';` at the top with the existing imports.

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx vitest run tests/components/ui/Badge.test.tsx
```

Expected: new tests FAIL with "FileTypeBadge is not exported".

- [ ] **Step 3: Implement `FileTypeBadge`**

In `noaa-procurement-system/frontend/src/components/ui/Badge.tsx`, append after the existing exports:

```typescript
const FILE_TYPE: Record<string, string> = {
  xlsx: 'bg-emerald-100 text-emerald-800',
  docx: 'bg-sky-100 text-sky-800',
  pdf: 'bg-rose-100 text-rose-800',
  md: 'bg-gray-100 text-gray-800',
  csv: 'bg-amber-100 text-amber-800',
  zip: 'bg-violet-100 text-violet-800',
};

export function FileTypeBadge({ fileType }: { fileType: string }) {
  const classes = FILE_TYPE[fileType.toLowerCase()] ?? 'bg-gray-100 text-gray-800';
  return <span className={clsx(BASE, classes)}>{fileType.toUpperCase()}</span>;
}
```

(`BASE` and `clsx` are already imported/defined at the top of the file.)

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx vitest run tests/components/ui/Badge.test.tsx
```

Expected: all tests in the file PASS.

- [ ] **Step 5: Commit**

```bash
git add noaa-procurement-system/frontend/src/components/ui/Badge.tsx \
        noaa-procurement-system/frontend/tests/components/ui/Badge.test.tsx
git commit -m "Add FileTypeBadge for document rows"
```

---

### Task 4 — Frontend: `usePackage(id)` + `useGeneratePackage` hooks

**Files:**
- Modify: `noaa-procurement-system/frontend/src/hooks/usePackages.ts`

- [ ] **Step 1: Replace the file with the expanded hook module**

Overwrite `noaa-procurement-system/frontend/src/hooks/usePackages.ts` with:

```typescript
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { packagesApi } from '@/api/packages';
import type { PackageGenerateRequest, PackageResponse } from '@/types';

export const packagesKey = ['packages'] as const;
export const packageKey = (id: string) => ['package', id] as const;

export function usePackages() {
  return useQuery({
    queryKey: packagesKey,
    queryFn: () => packagesApi.list(),
  });
}

export function usePackage(id: string | undefined) {
  return useQuery({
    queryKey: packageKey(id ?? ''),
    queryFn: () => packagesApi.getById(id!),
    enabled: !!id,
    refetchInterval: (q) => {
      const status = (q.state.data as PackageResponse | undefined)?.status;
      return status === 'pending' || status === 'generating' ? 2000 : false;
    },
  });
}

export function useGeneratePackage() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (req: PackageGenerateRequest) => packagesApi.generate(req),
    onSuccess: (pkg) => {
      qc.setQueryData(packageKey(pkg.id), pkg);
      qc.invalidateQueries({ queryKey: packagesKey });
    },
  });
}
```

- [ ] **Step 2: Verify the existing Dashboard still type-checks**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx tsc --noEmit
```

Expected: no type errors. (Dashboard imports `usePackages` and `packagesKey` — both still exported.)

- [ ] **Step 3: Run existing test suite to confirm no regressions**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx vitest run
```

Expected: all existing tests PASS.

- [ ] **Step 4: Commit**

```bash
git add noaa-procurement-system/frontend/src/hooks/usePackages.ts
git commit -m "Add usePackage with conditional polling and useGeneratePackage"
```

---

### Task 5 — Frontend: `downloadDocument` helper on `packagesApi`

**Files:**
- Modify: `noaa-procurement-system/frontend/src/api/packages.ts`

- [ ] **Step 1: Add the helper**

Append to the `packagesApi` object in `noaa-procurement-system/frontend/src/api/packages.ts` (immediately after `downloadAndSave`, before the closing `};`):

```typescript
  downloadDocument: async (downloadUrl: string, filename: string): Promise<void> => {
    // download_url is server-relative like "/api/files/packages/pkg-x/IGCE.xlsx".
    // Strip the "/api" prefix because apiClient already has baseURL = "/api".
    const path = downloadUrl.startsWith('/api') ? downloadUrl.slice(4) : downloadUrl;
    const response = await apiClient.get(path, { responseType: 'blob' });
    const url = window.URL.createObjectURL(response.data);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.URL.revokeObjectURL(url);
  },
```

- [ ] **Step 2: Type-check**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx tsc --noEmit
```

Expected: no errors.

- [ ] **Step 3: Commit**

```bash
git add noaa-procurement-system/frontend/src/api/packages.ts
git commit -m "Add downloadDocument helper for per-document downloads"
```

---

### Task 6 — Frontend: `StatusFilterChips` component

**Files:**
- Create: `noaa-procurement-system/frontend/src/components/packages/StatusFilterChips.tsx`
- Create: `noaa-procurement-system/frontend/tests/components/packages/StatusFilterChips.test.tsx`

- [ ] **Step 1: Write the failing test**

```typescript
// tests/components/packages/StatusFilterChips.test.tsx
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { StatusFilterChips } from '@/components/packages/StatusFilterChips';
import type { PackageStatus } from '@/types';

describe('StatusFilterChips', () => {
  it('renders a chip per status with active styling', () => {
    render(<StatusFilterChips selected={new Set(['completed'])} onChange={() => {}} />);
    const completed = screen.getByRole('button', { name: /completed/i });
    expect(completed).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: /failed/i })).toHaveAttribute('aria-pressed', 'false');
  });

  it('toggles a status on click', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const initial = new Set<PackageStatus>(['completed']);
    render(<StatusFilterChips selected={initial} onChange={onChange} />);

    await user.click(screen.getByRole('button', { name: /failed/i }));
    expect(onChange).toHaveBeenCalledTimes(1);
    const next = onChange.mock.calls[0][0] as Set<PackageStatus>;
    expect(next.has('failed')).toBe(true);
    expect(next.has('completed')).toBe(true);
  });

  it('removes a selected status when clicked again', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<StatusFilterChips selected={new Set(['completed'])} onChange={onChange} />);
    await user.click(screen.getByRole('button', { name: /completed/i }));
    const next = onChange.mock.calls[0][0] as Set<PackageStatus>;
    expect(next.has('completed')).toBe(false);
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx vitest run tests/components/packages/StatusFilterChips.test.tsx
```

Expected: FAIL with module-not-found.

- [ ] **Step 3: Implement the component**

Create `noaa-procurement-system/frontend/src/components/packages/StatusFilterChips.tsx`:

```typescript
import { clsx } from 'clsx';
import type { PackageStatus } from '@/types';

const ALL: { value: PackageStatus; label: string }[] = [
  { value: 'pending', label: 'Pending' },
  { value: 'generating', label: 'Generating' },
  { value: 'completed', label: 'Completed' },
  { value: 'validated', label: 'Validated' },
  { value: 'failed', label: 'Failed' },
];

interface Props {
  selected: Set<PackageStatus>;
  onChange: (next: Set<PackageStatus>) => void;
}

export function StatusFilterChips({ selected, onChange }: Props) {
  function toggle(value: PackageStatus) {
    const next = new Set(selected);
    if (next.has(value)) next.delete(value);
    else next.add(value);
    onChange(next);
  }

  return (
    <div className="flex flex-wrap gap-2" role="group" aria-label="Filter by status">
      {ALL.map((s) => {
        const active = selected.has(s.value);
        return (
          <button
            key={s.value}
            type="button"
            aria-pressed={active}
            onClick={() => toggle(s.value)}
            className={clsx(
              'px-3 py-1 text-xs font-medium rounded-full border transition-colors',
              active
                ? 'bg-noaa-blue text-white border-noaa-blue'
                : 'bg-white text-gray-700 border-gray-300 hover:bg-gray-50',
            )}
          >
            {s.label}
          </button>
        );
      })}
    </div>
  );
}
```

- [ ] **Step 4: Run tests to verify pass**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx vitest run tests/components/packages/StatusFilterChips.test.tsx
```

Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add noaa-procurement-system/frontend/src/components/packages/StatusFilterChips.tsx \
        noaa-procurement-system/frontend/tests/components/packages/StatusFilterChips.test.tsx
git commit -m "Add StatusFilterChips for Packages page filter"
```

---

### Task 7 — Frontend: `PackagesTable` component

**Files:**
- Create: `noaa-procurement-system/frontend/src/components/packages/PackagesTable.tsx`
- Create: `noaa-procurement-system/frontend/tests/components/packages/PackagesTable.test.tsx`

- [ ] **Step 1: Write the failing test**

```typescript
// tests/components/packages/PackagesTable.test.tsx
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { PackagesTable } from '@/components/packages/PackagesTable';
import type { PackageResponse } from '@/types';

const PKG: PackageResponse = {
  id: 'pkg-PR-001',
  intake_id: 'PR-001',
  requisition_number: 'PR-001',
  procurement_name: 'Cloud storage',
  status: 'completed',
  documents: [],
  validation_issues: [],
  validation_warnings: [],
  created_at: '2026-04-01T00:00:00',
  vendor_name: 'Acme',
  total_amount: 12345.67,
};

function renderTable(packages: PackageResponse[], onDownload = vi.fn()) {
  return render(
    <MemoryRouter>
      <PackagesTable packages={packages} onDownload={onDownload} />
    </MemoryRouter>,
  );
}

describe('PackagesTable', () => {
  it('renders a row per package with vendor and total', () => {
    renderTable([PKG]);
    expect(screen.getByText('PR-001')).toBeInTheDocument();
    expect(screen.getByText('Cloud storage')).toBeInTheDocument();
    expect(screen.getByText('Acme')).toBeInTheDocument();
    expect(screen.getByText('$12,345.67')).toBeInTheDocument();
  });

  it('disables download button when status is not completed/validated', () => {
    renderTable([{ ...PKG, status: 'generating' }]);
    expect(screen.getByRole('button', { name: /download/i })).toBeDisabled();
  });

  it('calls onDownload when the download button is clicked', async () => {
    const user = userEvent.setup();
    const onDownload = vi.fn();
    renderTable([PKG], onDownload);
    await user.click(screen.getByRole('button', { name: /download/i }));
    expect(onDownload).toHaveBeenCalledWith(PKG);
  });

  it('renders View links to the package details route', () => {
    renderTable([PKG]);
    expect(screen.getByRole('link', { name: /view/i })).toHaveAttribute('href', '/packages/pkg-PR-001');
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx vitest run tests/components/packages/PackagesTable.test.tsx
```

Expected: FAIL with module-not-found.

- [ ] **Step 3: Implement the component**

Create `noaa-procurement-system/frontend/src/components/packages/PackagesTable.tsx`:

```typescript
import { Link } from 'react-router-dom';
import { Download } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { PackageStatusBadge } from '@/components/ui/Badge';
import { formatCurrency, formatDate } from '@/lib/format';
import type { PackageResponse } from '@/types';

interface Props {
  packages: PackageResponse[];
  onDownload: (pkg: PackageResponse) => void;
}

function isDownloadable(status: PackageResponse['status']): boolean {
  return status === 'completed' || status === 'validated';
}

export function PackagesTable({ packages, onDownload }: Props) {
  return (
    <table className="min-w-full divide-y divide-gray-200">
      <thead>
        <tr>
          <Th>Requisition #</Th>
          <Th>Procurement</Th>
          <Th>Vendor</Th>
          <Th>Total</Th>
          <Th>Status</Th>
          <Th>Created</Th>
          <Th className="text-right">Actions</Th>
        </tr>
      </thead>
      <tbody className="divide-y divide-gray-100">
        {packages.map((p) => (
          <tr key={p.id} className="hover:bg-gray-50">
            <Td className="font-medium text-noaa-blue">{p.requisition_number}</Td>
            <Td>{p.procurement_name}</Td>
            <Td className="text-gray-600">{p.vendor_name ?? '—'}</Td>
            <Td className="text-gray-600">{formatCurrency(p.total_amount)}</Td>
            <Td><PackageStatusBadge status={p.status} /></Td>
            <Td className="text-gray-500">{formatDate(p.created_at)}</Td>
            <Td className="text-right whitespace-nowrap">
              <Link to={`/packages/${p.id}`} className="text-sm text-noaa-blue hover:underline mr-3">View</Link>
              <Button
                size="sm"
                variant="secondary"
                disabled={!isDownloadable(p.status)}
                onClick={() => onDownload(p)}
              >
                <Download className="h-3 w-3 mr-1" />
                Download
              </Button>
            </Td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Th({ children, className = '' }: { children: React.ReactNode; className?: string }) {
  return (
    <th className={`px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase ${className}`}>
      {children}
    </th>
  );
}

function Td({ children, className = '' }: { children: React.ReactNode; className?: string }) {
  return <td className={`px-3 py-2 text-sm text-gray-900 ${className}`}>{children}</td>;
}
```

- [ ] **Step 4: Run tests to verify pass**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx vitest run tests/components/packages/PackagesTable.test.tsx
```

Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add noaa-procurement-system/frontend/src/components/packages/PackagesTable.tsx \
        noaa-procurement-system/frontend/tests/components/packages/PackagesTable.test.tsx
git commit -m "Add PackagesTable with View/Download actions"
```

---

### Task 8 — Frontend: `Packages` page (list + filter + empty state)

**Files:**
- Modify: `noaa-procurement-system/frontend/src/pages/Packages.tsx`
- Create: `noaa-procurement-system/frontend/tests/pages/Packages.test.tsx`

- [ ] **Step 1: Write the failing tests**

```typescript
// tests/pages/Packages.test.tsx
import { describe, expect, it } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { server } from '../mocks/server';
import Packages from '@/pages/Packages';

const API = '*/api';

function renderWithProviders(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

const PKG_COMPLETE = {
  id: 'pkg-PR-1', intake_id: 'PR-1',
  requisition_number: 'PR-1', procurement_name: 'Done',
  status: 'completed', documents: [],
  validation_issues: [], validation_warnings: [],
  created_at: '2026-04-02T00:00:00',
  vendor_name: 'Acme', total_amount: 100,
};

const PKG_FAILED = {
  id: 'pkg-PR-2', intake_id: 'PR-2',
  requisition_number: 'PR-2', procurement_name: 'Broken',
  status: 'failed', documents: [],
  validation_issues: [], validation_warnings: [],
  created_at: '2026-04-03T00:00:00',
  vendor_name: null, total_amount: null,
};

describe('Packages page', () => {
  it('shows the empty state when there are no packages', async () => {
    server.use(http.get(`${API}/packages`, () =>
      HttpResponse.json({ packages: [], total: 0, page: 1, per_page: 20 }),
    ));
    renderWithProviders(<Packages />);
    await waitFor(() => expect(screen.getByText(/No packages generated yet/i)).toBeInTheDocument());
  });

  it('renders the table with both packages by default', async () => {
    server.use(http.get(`${API}/packages`, () =>
      HttpResponse.json({ packages: [PKG_COMPLETE, PKG_FAILED], total: 2, page: 1, per_page: 20 }),
    ));
    renderWithProviders(<Packages />);
    await waitFor(() => expect(screen.getByText('Done')).toBeInTheDocument());
    expect(screen.getByText('Broken')).toBeInTheDocument();
  });

  it('filters by status when chips are toggled', async () => {
    const user = userEvent.setup();
    server.use(http.get(`${API}/packages`, () =>
      HttpResponse.json({ packages: [PKG_COMPLETE, PKG_FAILED], total: 2, page: 1, per_page: 20 }),
    ));
    renderWithProviders(<Packages />);
    await waitFor(() => expect(screen.getByText('Done')).toBeInTheDocument());

    await user.click(screen.getByRole('button', { name: /^Failed$/ }));
    // Only the Failed package should remain visible in the table
    expect(screen.queryByText('Done')).not.toBeInTheDocument();
    expect(screen.getByText('Broken')).toBeInTheDocument();
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx vitest run tests/pages/Packages.test.tsx
```

Expected: FAIL — page is still a stub.

- [ ] **Step 3: Implement the page**

Replace `noaa-procurement-system/frontend/src/pages/Packages.tsx` with:

```typescript
import { useState, useMemo } from 'react';
import { Link } from 'react-router-dom';
import { FilePlus, Package as PackageIcon } from 'lucide-react';
import { usePackages } from '@/hooks/usePackages';
import { packagesApi } from '@/api/packages';
import { Button } from '@/components/ui/Button';
import { Card, CardBody } from '@/components/ui/Card';
import { Skeleton } from '@/components/ui/Skeleton';
import { EmptyState } from '@/components/ui/EmptyState';
import { StatusFilterChips } from '@/components/packages/StatusFilterChips';
import { PackagesTable } from '@/components/packages/PackagesTable';
import { toast } from '@/lib/toast';
import type { PackageResponse, PackageStatus } from '@/types';

function ErrorCard({ message }: { message: string }) {
  return <Card><CardBody><p className="text-sm text-red-700">{message}</p></CardBody></Card>;
}

function TableSkeleton() {
  return (
    <div className="space-y-2">
      {[0, 1, 2].map((i) => <Skeleton key={i} className="h-12 w-full" />)}
    </div>
  );
}

export default function Packages() {
  const { data, isLoading, error } = usePackages();
  const [filter, setFilter] = useState<Set<PackageStatus>>(new Set());

  const packages: PackageResponse[] = data ?? [];
  const visible = useMemo(() => {
    const filtered = filter.size === 0 ? packages : packages.filter((p) => filter.has(p.status));
    return [...filtered].sort((a, b) => b.created_at.localeCompare(a.created_at));
  }, [packages, filter]);

  async function handleDownload(pkg: PackageResponse) {
    try {
      await packagesApi.downloadAndSave(pkg.id, `${pkg.requisition_number}.zip`);
    } catch (e) {
      toast.error('Download failed');
    }
  }

  if (error) return <ErrorCard message="Couldn't load packages. Refresh to retry." />;

  if (!isLoading && packages.length === 0) {
    return (
      <EmptyState
        icon={<PackageIcon className="h-10 w-10" />}
        title="No packages generated yet"
        description="Start a procurement to generate your first package."
        action={
          <Link to="/new">
            <Button><FilePlus className="h-4 w-4 mr-2" />New procurement</Button>
          </Link>
        }
      />
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold text-gray-900">Packages</h1>
        <Link to="/new">
          <Button><FilePlus className="h-4 w-4 mr-2" />New procurement</Button>
        </Link>
      </div>

      <StatusFilterChips selected={filter} onChange={setFilter} />

      <Card>
        <CardBody>
          {isLoading ? <TableSkeleton /> : <PackagesTable packages={visible} onDownload={handleDownload} />}
        </CardBody>
      </Card>
    </div>
  );
}
```

- [ ] **Step 4: Run tests to verify pass**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx vitest run tests/pages/Packages.test.tsx
```

Expected: all PASS.

- [ ] **Step 5: Type-check + lint the frontend**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx tsc --noEmit
```

Expected: no errors.

- [ ] **Step 6: Commit**

```bash
git add noaa-procurement-system/frontend/src/pages/Packages.tsx \
        noaa-procurement-system/frontend/tests/pages/Packages.test.tsx
git commit -m "Replace Packages stub with real list page"
```

---

### Task 9 — Frontend: `PackageHeaderCard`

**Files:**
- Create: `noaa-procurement-system/frontend/src/components/packages/PackageHeaderCard.tsx`

- [ ] **Step 1: Implement the card**

```typescript
// src/components/packages/PackageHeaderCard.tsx
import { Download } from 'lucide-react';
import { Card, CardBody } from '@/components/ui/Card';
import { PackageStatusBadge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import type { PackageResponse } from '@/types';

interface Props {
  pkg: PackageResponse;
  onDownloadAll: () => void;
}

export function PackageHeaderCard({ pkg, onDownloadAll }: Props) {
  const downloadable = pkg.status === 'completed' || pkg.status === 'validated';
  return (
    <Card>
      <CardBody className="flex items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-2xl font-bold text-gray-900">{pkg.procurement_name}</h1>
            <PackageStatusBadge status={pkg.status} />
          </div>
          <p className="mt-1 text-sm text-gray-500">Requisition #{pkg.requisition_number}</p>
        </div>
        <Button onClick={onDownloadAll} disabled={!downloadable}>
          <Download className="h-4 w-4 mr-2" />
          Download all (zip)
        </Button>
      </CardBody>
    </Card>
  );
}
```

- [ ] **Step 2: Type-check**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx tsc --noEmit
```

Expected: no errors.

- [ ] **Step 3: Commit**

```bash
git add noaa-procurement-system/frontend/src/components/packages/PackageHeaderCard.tsx
git commit -m "Add PackageHeaderCard with status badge and Download all"
```

---

### Task 10 — Frontend: `IntakeSummaryCard`

**Files:**
- Create: `noaa-procurement-system/frontend/src/components/packages/IntakeSummaryCard.tsx`

- [ ] **Step 1: Implement the card**

```typescript
// src/components/packages/IntakeSummaryCard.tsx
import { Link } from 'react-router-dom';
import { Card, CardBody, CardHeader, CardTitle } from '@/components/ui/Card';
import { Skeleton } from '@/components/ui/Skeleton';
import { formatCurrency } from '@/lib/format';
import type { IntakeData, PackageResponse } from '@/types';

interface Props {
  intakeId: string;
  intake: IntakeData | undefined;
  isLoading: boolean;
  pkg: PackageResponse;
}

function YesNo({ value }: { value: boolean | null | undefined }) {
  if (value === true) return <span className="text-gray-900">Yes</span>;
  if (value === false) return <span className="text-gray-500">No</span>;
  return <span className="text-gray-400">—</span>;
}

export function IntakeSummaryCard({ intakeId, intake, isLoading, pkg }: Props) {
  return (
    <Card>
      <CardHeader className="flex items-center justify-between">
        <CardTitle>Intake summary</CardTitle>
        <Link to={`/new/${intakeId}/generate`} className="text-sm text-noaa-blue hover:underline">
          View full intake
        </Link>
      </CardHeader>
      <CardBody>
        {isLoading || !intake ? (
          <Skeleton className="h-24 w-full" />
        ) : (
          <dl className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm">
            <dt className="text-gray-500">Requisition #</dt>
            <dd className="text-gray-900 font-medium">{intake.requisition_number}</dd>

            <dt className="text-gray-500">Contract / Requirement</dt>
            <dd className="text-gray-900">{intake.contract_type} / {intake.requirement_type}</dd>

            <dt className="text-gray-500">Estimated value</dt>
            <dd className="text-gray-900">{intake.estimated_value ? `$${intake.estimated_value}` : '—'}</dd>

            <dt className="text-gray-500">Vendor</dt>
            <dd className="text-gray-900">{pkg.vendor_name ?? '—'}</dd>

            <dt className="text-gray-500">Quote total</dt>
            <dd className="text-gray-900">{formatCurrency(pkg.total_amount)}</dd>

            <dt className="text-gray-500">Section 508</dt>
            <dd><YesNo value={intake.section_508_applicable} /></dd>

            <dt className="text-gray-500">Sole source</dt>
            <dd><YesNo value={intake.is_sole_source} /></dd>

            <dt className="text-gray-500">FISMA ID</dt>
            <dd className="text-gray-900">{intake.fisma_id || '—'}</dd>
          </dl>
        )}
      </CardBody>
    </Card>
  );
}
```

- [ ] **Step 2: Type-check**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx tsc --noEmit
```

Expected: no errors.

- [ ] **Step 3: Commit**

```bash
git add noaa-procurement-system/frontend/src/components/packages/IntakeSummaryCard.tsx
git commit -m "Add IntakeSummaryCard with View full intake link"
```

---

### Task 11 — Frontend: `DocumentsTable` and `ValidationCard`

**Files:**
- Create: `noaa-procurement-system/frontend/src/components/packages/DocumentsTable.tsx`
- Create: `noaa-procurement-system/frontend/src/components/packages/ValidationCard.tsx`

- [ ] **Step 1: Implement `DocumentsTable`**

```typescript
// src/components/packages/DocumentsTable.tsx
import { Download } from 'lucide-react';
import { Card, CardBody, CardHeader, CardTitle } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { FileTypeBadge } from '@/components/ui/Badge';
import { Skeleton } from '@/components/ui/Skeleton';
import { formatDate, formatFileSize } from '@/lib/format';
import type { GeneratedDocument } from '@/types';

interface Props {
  documents: GeneratedDocument[];
  isGenerating: boolean;
  onDownload: (doc: GeneratedDocument) => void;
}

export function DocumentsTable({ documents, isGenerating, onDownload }: Props) {
  return (
    <Card>
      <CardHeader><CardTitle>Documents</CardTitle></CardHeader>
      <CardBody>
        {isGenerating && documents.length === 0 ? (
          <div className="space-y-2">
            {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-10 w-full" />)}
          </div>
        ) : documents.length === 0 ? (
          <p className="text-sm text-gray-500">No documents generated.</p>
        ) : (
          <table className="min-w-full divide-y divide-gray-200">
            <thead>
              <tr>
                <Th>Name</Th>
                <Th>Type</Th>
                <Th>Size</Th>
                <Th>Generated</Th>
                <Th className="text-right">Action</Th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {documents.map((doc) => (
                <tr key={doc.filename} className="hover:bg-gray-50">
                  <Td className="font-medium">{doc.name}</Td>
                  <Td><FileTypeBadge fileType={doc.file_type} /></Td>
                  <Td className="text-gray-600">{formatFileSize(doc.file_size)}</Td>
                  <Td className="text-gray-500">{formatDate(doc.generated_at)}</Td>
                  <Td className="text-right">
                    <Button size="sm" variant="ghost" onClick={() => onDownload(doc)}>
                      <Download className="h-3 w-3 mr-1" />
                      Download
                    </Button>
                  </Td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </CardBody>
    </Card>
  );
}

function Th({ children, className = '' }: { children: React.ReactNode; className?: string }) {
  return (
    <th className={`px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase ${className}`}>
      {children}
    </th>
  );
}

function Td({ children, className = '' }: { children: React.ReactNode; className?: string }) {
  return <td className={`px-3 py-2 text-sm text-gray-900 ${className}`}>{children}</td>;
}
```

- [ ] **Step 2: Implement `ValidationCard`**

```typescript
// src/components/packages/ValidationCard.tsx
import { CheckCircle2, AlertTriangle, XCircle } from 'lucide-react';
import { Card, CardBody, CardHeader, CardTitle } from '@/components/ui/Card';
import type { PackageResponse } from '@/types';

interface Props {
  pkg: Pick<PackageResponse, 'validation_passed' | 'validation_issues' | 'validation_warnings'>;
}

export function ValidationCard({ pkg }: Props) {
  const hasIssues = pkg.validation_issues.length > 0;
  const hasWarnings = pkg.validation_warnings.length > 0;
  const hasPassed = pkg.validation_passed === true && !hasIssues && !hasWarnings;
  const hasAnything = pkg.validation_passed !== null && pkg.validation_passed !== undefined || hasIssues || hasWarnings;

  if (!hasAnything) return null;

  return (
    <Card>
      <CardHeader><CardTitle>Validation</CardTitle></CardHeader>
      <CardBody className="space-y-3">
        {hasPassed && (
          <div className="flex items-center gap-2 text-sm text-green-700">
            <CheckCircle2 className="h-4 w-4" />
            All validation checks passed.
          </div>
        )}
        {hasIssues && (
          <div className="text-sm">
            <div className="flex items-center gap-2 text-red-700 font-medium mb-1">
              <XCircle className="h-4 w-4" />
              Issues
            </div>
            <ul className="list-disc list-inside text-gray-700 space-y-1">
              {pkg.validation_issues.map((m, i) => <li key={i}>{m}</li>)}
            </ul>
          </div>
        )}
        {hasWarnings && (
          <div className="text-sm">
            <div className="flex items-center gap-2 text-amber-700 font-medium mb-1">
              <AlertTriangle className="h-4 w-4" />
              Warnings
            </div>
            <ul className="list-disc list-inside text-gray-700 space-y-1">
              {pkg.validation_warnings.map((m, i) => <li key={i}>{m}</li>)}
            </ul>
          </div>
        )}
      </CardBody>
    </Card>
  );
}
```

- [ ] **Step 3: Type-check**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx tsc --noEmit
```

Expected: no errors.

- [ ] **Step 4: Commit**

```bash
git add noaa-procurement-system/frontend/src/components/packages/DocumentsTable.tsx \
        noaa-procurement-system/frontend/src/components/packages/ValidationCard.tsx
git commit -m "Add DocumentsTable and ValidationCard"
```

---

### Task 12 — Frontend: `PackageFailedCard` with retry

**Files:**
- Create: `noaa-procurement-system/frontend/src/components/packages/PackageFailedCard.tsx`

- [ ] **Step 1: Implement the card**

```typescript
// src/components/packages/PackageFailedCard.tsx
import { RefreshCw, XCircle } from 'lucide-react';
import { Card, CardBody, CardHeader, CardTitle } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Spinner } from '@/components/ui/Spinner';

interface Props {
  errorMessage?: string | null;
  onRetry: () => void;
  isRetrying: boolean;
}

export function PackageFailedCard({ errorMessage, onRetry, isRetrying }: Props) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-red-700 flex items-center gap-2">
          <XCircle className="h-5 w-5" />
          Generation failed
        </CardTitle>
      </CardHeader>
      <CardBody className="space-y-3">
        <p className="text-sm text-gray-700">
          {errorMessage ?? 'Package generation did not finish. You can retry with the same intake.'}
        </p>
        <Button variant="secondary" onClick={onRetry} disabled={isRetrying}>
          {isRetrying ? <Spinner className="h-4 w-4 mr-2" /> : <RefreshCw className="h-4 w-4 mr-2" />}
          Retry generation
        </Button>
      </CardBody>
    </Card>
  );
}
```

- [ ] **Step 2: Type-check**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx tsc --noEmit
```

Expected: no errors.

- [ ] **Step 3: Commit**

```bash
git add noaa-procurement-system/frontend/src/components/packages/PackageFailedCard.tsx
git commit -m "Add PackageFailedCard with retry button"
```

---

### Task 13 — Frontend: `PackageDetails` page wiring (polling, toast, retry)

**Files:**
- Modify: `noaa-procurement-system/frontend/src/pages/PackageDetails.tsx`
- Create: `noaa-procurement-system/frontend/tests/pages/PackageDetails.test.tsx`

- [ ] **Step 1: Write the failing tests**

```typescript
// tests/pages/PackageDetails.test.tsx
import { describe, expect, it } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { server } from '../mocks/server';
import PackageDetails from '@/pages/PackageDetails';

const API = '*/api';

const INTAKE = {
  id: 'PR-1', requisition_number: 'PR-1', procurement_name: 'Cloud',
  status: 'generated',
  data: {
    requisition_number: 'PR-1', procurement_name: 'Cloud',
    contract_type: 'FFP', requirement_type: 'IT',
    estimated_value: '5000', is_sole_source: false,
  },
  created_at: '2026-04-01T00:00:00', updated_at: '2026-04-01T00:00:00',
};

const COMPLETED_PKG = {
  id: 'pkg-PR-1', intake_id: 'PR-1',
  requisition_number: 'PR-1', procurement_name: 'Cloud',
  status: 'completed',
  documents: [
    { name: 'IGCE', filename: 'IGCE.xlsx', file_type: 'xlsx', file_size: 2048,
      download_url: '/api/files/packages/pkg-PR-1/IGCE.xlsx', generated_at: '2026-04-02T00:00:00' },
  ],
  validation_issues: [], validation_warnings: [],
  created_at: '2026-04-02T00:00:00',
  download_url: '/api/packages/pkg-PR-1/download',
};

const FAILED_PKG = { ...COMPLETED_PKG, status: 'failed', documents: [] };

function renderAt(id: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/packages/${id}`]}>
        <Routes>
          <Route path="/packages/:id" element={<PackageDetails />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('PackageDetails page', () => {
  it('renders header, intake summary, and documents for a completed package', async () => {
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => HttpResponse.json(COMPLETED_PKG)),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
    );
    renderAt('pkg-PR-1');
    await waitFor(() => expect(screen.getByText('Cloud')).toBeInTheDocument());
    expect(screen.getByText('Requisition #PR-1')).toBeInTheDocument();
    expect(screen.getByText('IGCE')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /view full intake/i })).toHaveAttribute('href', '/new/PR-1/generate');
  });

  it('shows the failed card when status is failed', async () => {
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => HttpResponse.json(FAILED_PKG)),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
    );
    renderAt('pkg-PR-1');
    await waitFor(() => expect(screen.getByText(/generation failed/i)).toBeInTheDocument());
    expect(screen.getByRole('button', { name: /retry/i })).toBeInTheDocument();
  });

  it('shows skeleton documents while generating', async () => {
    const generating = { ...COMPLETED_PKG, status: 'generating', documents: [] };
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => HttpResponse.json(generating)),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
    );
    renderAt('pkg-PR-1');
    await waitFor(() => expect(screen.getByText('Documents')).toBeInTheDocument());
    expect(screen.getAllByLabelText('Loading').length).toBeGreaterThan(0);
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx vitest run tests/pages/PackageDetails.test.tsx
```

Expected: FAIL — page is still a stub.

- [ ] **Step 3: Implement the page**

Replace `noaa-procurement-system/frontend/src/pages/PackageDetails.tsx` with:

```typescript
import { useEffect, useRef } from 'react';
import { useParams, Link } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { usePackage, useGeneratePackage } from '@/hooks/usePackages';
import { useIntake } from '@/hooks/useIntake';
import { packagesApi } from '@/api/packages';
import { Card, CardBody } from '@/components/ui/Card';
import { Spinner } from '@/components/ui/Spinner';
import { Button } from '@/components/ui/Button';
import { PackageHeaderCard } from '@/components/packages/PackageHeaderCard';
import { IntakeSummaryCard } from '@/components/packages/IntakeSummaryCard';
import { DocumentsTable } from '@/components/packages/DocumentsTable';
import { ValidationCard } from '@/components/packages/ValidationCard';
import { PackageFailedCard } from '@/components/packages/PackageFailedCard';
import { toast } from '@/lib/toast';
import type { GeneratedDocument, PackageResponse } from '@/types';

function isTerminal(status: PackageResponse['status']): boolean {
  return status === 'completed' || status === 'validated' || status === 'failed';
}

export default function PackageDetails() {
  const { id } = useParams<{ id: string }>();
  const pkgQuery = usePackage(id);
  const intakeQuery = useIntake(pkgQuery.data?.intake_id);
  const generate = useGeneratePackage();

  // Toast on transition into a successful terminal state.
  const previousStatusRef = useRef<PackageResponse['status'] | null>(null);
  useEffect(() => {
    const current = pkgQuery.data?.status ?? null;
    const prev = previousStatusRef.current;
    if (prev && prev !== current && (current === 'completed' || current === 'validated')) {
      toast.success('Package generation complete');
    }
    previousStatusRef.current = current;
  }, [pkgQuery.data?.status]);

  if (pkgQuery.isLoading) {
    return <div className="flex justify-center py-12"><Spinner /></div>;
  }
  if (pkgQuery.error || !pkgQuery.data) {
    return (
      <Card><CardBody>
        <p className="text-sm text-red-700">Couldn't load package.</p>
        <Link to="/packages" className="mt-2 inline-flex items-center text-sm text-noaa-blue">
          <ArrowLeft className="h-4 w-4 mr-1" /> Back to packages
        </Link>
      </CardBody></Card>
    );
  }

  const pkg = pkgQuery.data;

  async function handleDownloadAll() {
    try {
      await packagesApi.downloadAndSave(pkg.id, `${pkg.requisition_number}.zip`);
    } catch {
      toast.error('Download failed');
    }
  }

  async function handleDownloadDoc(doc: GeneratedDocument) {
    try {
      await packagesApi.downloadDocument(doc.download_url, doc.filename);
    } catch {
      toast.error('Download failed');
    }
  }

  async function handleRetry() {
    if (!pkg) return;
    await generate.mutateAsync({ intake_id: pkg.intake_id });
  }

  const isGenerating = pkg.status === 'pending' || pkg.status === 'generating';

  return (
    <div className="space-y-4">
      <Link to="/packages" className="inline-flex items-center text-sm text-noaa-blue hover:underline">
        <ArrowLeft className="h-4 w-4 mr-1" /> All packages
      </Link>

      <PackageHeaderCard pkg={pkg} onDownloadAll={handleDownloadAll} />

      <IntakeSummaryCard
        intakeId={pkg.intake_id}
        intake={intakeQuery.data?.data}
        isLoading={intakeQuery.isLoading}
        pkg={pkg}
      />

      {pkg.status === 'failed' && (
        <PackageFailedCard
          errorMessage={null}
          onRetry={handleRetry}
          isRetrying={generate.isPending}
        />
      )}

      {pkg.status !== 'failed' && (
        <DocumentsTable
          documents={pkg.documents}
          isGenerating={isGenerating}
          onDownload={handleDownloadDoc}
        />
      )}

      <ValidationCard pkg={pkg} />
    </div>
  );
}
```

- [ ] **Step 4: Run tests to verify pass**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx vitest run tests/pages/PackageDetails.test.tsx
```

Expected: all PASS.

- [ ] **Step 5: Run the full frontend test suite**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx vitest run
```

Expected: all tests PASS, no regressions.

- [ ] **Step 6: Type-check**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx tsc --noEmit
```

Expected: no errors.

- [ ] **Step 7: Commit**

```bash
git add noaa-procurement-system/frontend/src/pages/PackageDetails.tsx \
        noaa-procurement-system/frontend/tests/pages/PackageDetails.test.tsx
git commit -m "Replace PackageDetails stub with real page (polling + retry)"
```

---

### Task 14 — Playwright config + wizard E2E smoke

**Files:**
- Modify: `noaa-procurement-system/frontend/package.json`
- Create: `noaa-procurement-system/frontend/playwright.config.ts`
- Create: `noaa-procurement-system/frontend/e2e/wizard-smoke.spec.ts`
- Modify: `noaa-procurement-system/frontend/.gitignore` (or root `.gitignore`) if `playwright-report/` and `test-results/` aren't already ignored

- [ ] **Step 1: Add `@playwright/test` and scripts**

In `noaa-procurement-system/frontend/package.json`:

In the `devDependencies` block, add:
```json
    "@playwright/test": "^1.42.0",
```
(Place it alphabetically — between `@testing-library/user-event` and `@types/node`.)

In the `scripts` block, add:
```json
    "test:e2e": "playwright test",
    "test:e2e:install": "playwright install chromium"
```
(Place after the existing `test:run` script.)

Then install:
```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npm install
```

- [ ] **Step 2: Install the Chromium browser binary**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npm run test:e2e:install
```

Expected: Chromium downloads and installs (silent except progress). If the machine cannot reach the Playwright CDN, note this as a deferred step and continue — the spec only requires the test to exist and be runnable in CI.

- [ ] **Step 3: Create `playwright.config.ts`**

```typescript
// playwright.config.ts
import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: './e2e',
  timeout: 30_000,
  fullyParallel: false,
  reporter: [['list']],
  use: {
    baseURL: 'http://localhost:3000',
    trace: 'retain-on-failure',
  },
  projects: [
    { name: 'chromium', use: { ...devices['Desktop Chrome'] } },
  ],
  webServer: {
    command: 'npm run dev',
    url: 'http://localhost:3000',
    reuseExistingServer: !process.env.CI,
    timeout: 60_000,
  },
});
```

- [ ] **Step 4: Create the E2E smoke test**

```typescript
// e2e/wizard-smoke.spec.ts
import { test, expect } from '@playwright/test';

const INTAKE_ID = 'PR-E2E-1';
const QUOTE_ID = 'q-e2e-1';
const PKG_ID = 'pkg-PR-E2E-1';

const QUOTE_UPLOADED = {
  quote_id: QUOTE_ID,
  status: 'uploaded',
  intake_id: INTAKE_ID,
  filename: 'sample.pdf',
  file_size: 1024,
  uploaded_at: '2026-05-03T00:00:00',
};

const QUOTE_ANALYZED = {
  quote_id: QUOTE_ID,
  status: 'completed',
  intake_id: INTAKE_ID,
  filename: 'sample.pdf',
  extracted_data: {
    vendor_name: 'Acme',
    quote_number: 'Q-1',
    total_amount: 1000,
    currency: 'USD',
    line_items: [],
    confidence_score: 0.9,
  },
};

const INTAKE_RESPONSE = {
  id: INTAKE_ID,
  requisition_number: INTAKE_ID,
  procurement_name: 'E2E Procurement',
  status: 'draft',
  data: {
    requisition_number: INTAKE_ID,
    procurement_name: 'E2E Procurement',
    contract_type: 'FFP',
    requirement_type: 'IT',
    quote_id: QUOTE_ID,
    is_sole_source: false,
  },
  created_at: '2026-05-03T00:00:00',
  updated_at: '2026-05-03T00:00:00',
};

const PACKAGE_RESPONSE = {
  id: PKG_ID,
  intake_id: INTAKE_ID,
  requisition_number: INTAKE_ID,
  procurement_name: 'E2E Procurement',
  status: 'completed',
  documents: [],
  validation_issues: [],
  validation_warnings: [],
  created_at: '2026-05-03T00:01:00',
  download_url: `/api/packages/${PKG_ID}/download`,
};

test('full wizard flow lands on PackageDetails', async ({ page }) => {
  // ----- Mock backend -----
  await page.route('**/api/intake', async (route, req) => {
    if (req.method() === 'POST') {
      await route.fulfill({ status: 200, json: INTAKE_RESPONSE });
      return;
    }
    await route.fulfill({ status: 200, json: { intakes: [], total: 0, page: 1, per_page: 20 } });
  });
  await page.route(`**/api/intake/${INTAKE_ID}`, async (route) => {
    await route.fulfill({ status: 200, json: INTAKE_RESPONSE });
  });
  await page.route(`**/api/quotes?intake_id=${INTAKE_ID}`, async (route) => {
    await route.fulfill({ status: 200, json: { quotes: [QUOTE_ANALYZED], total: 1 } });
  });
  await page.route('**/api/quotes/upload', async (route) => {
    await route.fulfill({ status: 200, json: QUOTE_UPLOADED });
  });
  await page.route(`**/api/quotes/${QUOTE_ID}/analyze`, async (route) => {
    await route.fulfill({ status: 200, json: QUOTE_ANALYZED });
  });
  await page.route('**/api/packages/generate', async (route) => {
    await route.fulfill({ status: 200, json: PACKAGE_RESPONSE });
  });
  await page.route(`**/api/packages/${PKG_ID}`, async (route) => {
    await route.fulfill({ status: 200, json: PACKAGE_RESPONSE });
  });
  await page.route('**/api/packages?*', async (route) => {
    await route.fulfill({ status: 200, json: { packages: [], total: 0, page: 1, per_page: 20 } });
  });

  // ----- Walk the wizard -----
  await page.goto('/new');

  await page.getByLabel(/requisition/i).fill(INTAKE_ID);
  await page.getByLabel(/procurement name/i).fill('E2E Procurement');
  await page.getByRole('button', { name: /next/i }).click();

  // Step 2 (Compliance) — defaults are valid; just continue.
  await expect(page).toHaveURL(new RegExp(`/new/${INTAKE_ID}/compliance`));
  await page.getByRole('button', { name: /next/i }).click();

  // Step 3 (Quotes) — quotes are stubbed via the API; click "Use this quote".
  await expect(page).toHaveURL(new RegExp(`/new/${INTAKE_ID}/quotes`));
  await page.getByRole('button', { name: /use this quote/i }).click();

  // Step 4 (Generate)
  await expect(page).toHaveURL(new RegExp(`/new/${INTAKE_ID}/generate`));
  await page.getByRole('button', { name: /^generate$/i }).click();

  // Land on PackageDetails
  await expect(page).toHaveURL(new RegExp(`/packages/${PKG_ID}`));
  await expect(page.getByText('E2E Procurement')).toBeVisible();
  await expect(page.getByText(`Requisition #${INTAKE_ID}`)).toBeVisible();
});
```

- [ ] **Step 5: Append Playwright artifacts to `.gitignore`**

Check the repo root `.gitignore` first:
```bash
grep -E '^(playwright-report|test-results)' /root/noaaProcurement/.gitignore || echo "NEED TO ADD"
```

If the output is `NEED TO ADD`, append to `noaa-procurement-system/frontend/.gitignore` (create if missing):
```
playwright-report/
test-results/
```

- [ ] **Step 6: Run the E2E test**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npm run test:e2e
```

Expected: 1 test PASSES (Chromium opens to localhost:3000, walks the wizard, ends on `/packages/pkg-PR-E2E-1`). If the dev server is already running on :3000 the config reuses it; if not, Playwright auto-starts `npm run dev`.

If the install in Step 2 was deferred (no network), skip running the test in this step — note the deferral in the commit message and let CI handle it.

- [ ] **Step 7: Commit**

```bash
git add noaa-procurement-system/frontend/package.json \
        noaa-procurement-system/frontend/package-lock.json \
        noaa-procurement-system/frontend/playwright.config.ts \
        noaa-procurement-system/frontend/e2e/wizard-smoke.spec.ts \
        noaa-procurement-system/frontend/.gitignore 2>/dev/null
git commit -m "Add Playwright wizard E2E smoke"
```

(Add `.gitignore` only if it was created/changed in Step 5.)

---

### Task 15 — Final verification + manual smoke

**Files:** None (verification only).

- [ ] **Step 1: Full backend test suite**

```bash
cd /root/noaaProcurement/noaa-procurement-system/backend && pytest -q
```

Expected: all tests PASS.

- [ ] **Step 2: Full frontend test suite**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npx vitest run
```

Expected: all tests PASS.

- [ ] **Step 3: Frontend type-check + production build**

```bash
cd /root/noaaProcurement/noaa-procurement-system/frontend && npm run build
```

Expected: build succeeds, `dist/` populated, no TypeScript errors.

- [ ] **Step 4: Restart Docker containers and manually exercise**

```bash
cd /root/noaaProcurement/noaa-procurement-system && docker compose --env-file ../.env up -d --build
```

Wait ~10s, then in a browser:
- [ ] Visit `http://localhost:3000/packages` — see the table (or empty state if no packages exist).
- [ ] Toggle a status chip — verify the table filters.
- [ ] Click "View" on a row — land on `/packages/<id>`. Header card, intake summary, documents, validation card render correctly.
- [ ] Click "Download all (zip)" — browser downloads `<requisition>.zip`.
- [ ] Click a per-document Download — browser downloads that document.
- [ ] Click "View full intake" — routes to `/new/<intake_id>/generate`.
- [ ] Trigger a fresh generation from the wizard — watch the package details page poll until it flips to `completed`. Verify a success toast appears.
- [ ] (Optional, if you can force a failure) Manually mark a `package.json` as `failed` on disk → reload `/packages/<id>` → verify the failed card shows with a Retry button.

- [ ] **Step 5: Push branch + open PR**

```bash
git push -u origin pr3-output-side
gh pr create --title "PR 3: Output side — Packages list + PackageDetails with polling" --body "$(cat <<'EOF'
## Summary

- Real `/packages` list page: status-chip filter, sort by created (desc), per-row View/Download, empty state.
- Real `/packages/:id` page: header with Download all, intake summary with "View full intake" deep link, documents table with per-row download, conditional validation card, conditional failed/retry card.
- Status polling: react-query `refetchInterval: 2000` while pending/generating, stops automatically on terminal status. Toast on completion.
- Backend: new `GET /api/files/{path}` route (with traversal protection) so per-document `download_url` actually resolves.
- Playwright E2E: single smoke test walks the full wizard with mocked backend and lands on PackageDetails.

## Out of scope (intentional)

- Settings / defaults editor — PR 4.
- Read-only intake view — wizard step 4 covers it.
- Validation logic in the generator — stays an empty default; the card lights up when validation lands.

## Test plan

- [ ] `pytest -q` in backend passes.
- [ ] `npx vitest run` in frontend passes.
- [ ] `npm run build` in frontend succeeds.
- [ ] `npm run test:e2e` (with browsers installed) passes.
- [ ] Manual: open `/packages`, generate a package end-to-end, download the zip, download an individual document, retry a failed package.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
EOF
)"
```

- [ ] **Step 6: Final commit only if anything was touched in Step 4**

If the manual smoke surfaced any small fixes, commit them on this branch and push again. Otherwise nothing to do.

---

## Self-Review Checklist (do not skip)

After all tasks are written, walk the spec section by section:

- [x] PR 3 §1 (Packages.tsx — table, columns, badge, sort, filter, empty state) — Tasks 6–8.
- [x] PR 3 §2 (PackageDetails.tsx — header, intake summary, documents, validation, failed/retry, "View full intake" deep link) — Tasks 9–13.
- [x] PR 3 §3 (Polling pattern — refetchInterval 2000 while generating, toast on completion, retry button on failed) — Tasks 4 (hook) + 12 (failed card) + 13 (page wiring).
- [x] PR 3 §4 ("No new backend endpoints in PR 3") — overridden because spec was wrong: per-doc downloads need a `/api/files/{path}` route. Surfaced and addressed in Task 1, called out in the PR description.
- [x] Spec §6 (E2E smoke in PR 3) — Task 14.

Type-and-name consistency check:
- `usePackage`/`useGeneratePackage`/`packageKey` defined in Task 4, referenced consistently in Task 13.
- `formatFileSize` defined in Task 2, used in Task 11 (`DocumentsTable`).
- `FileTypeBadge` defined in Task 3, used in Task 11.
- `StatusFilterChips` defined in Task 6, used in Task 8.
- `PackagesTable` defined in Task 7, used in Task 8.
- `PackageHeaderCard`/`IntakeSummaryCard`/`DocumentsTable`/`ValidationCard`/`PackageFailedCard` defined in Tasks 9–12, used in Task 13.
- `downloadDocument` defined in Task 5, used in Task 13.
- `/api/files/{path}` defined in Task 1, used by per-doc download URL written by `create_document_record` (existing) → consumed by `downloadDocument` (Task 5) → invoked in Task 13.

No placeholder steps. No "similar to Task N" — code is repeated where reused. Every code step contains the actual code.
