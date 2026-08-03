import { test, expect } from '@playwright/test';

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

  await page.locator('input[type="file"]').setInputFiles({
    name: 'sample.pdf',
    mimeType: 'application/pdf',
    buffer: Buffer.from('%PDF-1.4\n% E2E test fixture\n'),
  });

  await page.getByRole('button', { name: /^start$/i }).click();

  await expect(page.getByRole('heading', { name: /review and generate/i })).toBeVisible();

  // Section 508 is always reported as a gap on the review step (computeGaps
  // seeds it unconditionally), and Generate stays disabled until it's answered.
  await page.locator('#rev-508-yes').check();

  await page.getByRole('button', { name: /generate package/i }).click();

  await expect(page).toHaveURL(new RegExp(`/packages/${PKG_ID}`));
});
