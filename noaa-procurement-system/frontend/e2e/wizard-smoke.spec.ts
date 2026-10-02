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

// Intake without quote_id — used before quote is selected
const INTAKE_NO_QUOTE = {
  id: INTAKE_ID,
  requisition_number: INTAKE_ID,
  procurement_name: 'E2E Procurement',
  status: 'draft',
  data: {
    requisition_number: INTAKE_ID,
    procurement_name: 'E2E Procurement',
    contract_type: 'FFP',
    requirement_type: 'IT',
    is_sole_source: false,
  },
  created_at: '2026-05-03T00:00:00',
  updated_at: '2026-05-03T00:00:00',
};

// Intake with quote_id — used after quote is selected
const INTAKE_WITH_QUOTE = {
  ...INTAKE_NO_QUOTE,
  data: { ...INTAKE_NO_QUOTE.data, quote_id: QUOTE_ID },
};

// Estimate seeded from the quote: one unpriced line.
const ESTIMATE_SEEDED = {
  intake_id: INTAKE_ID,
  lines: [{
    id: 'l1', description: 'Rack server', part_number: 'RS-900', manufacturer: null, quantity: 2,
    sources: [], manual_unit_price: null, manual_note: null,
    research_status: 'idle', research_started_at: null, research_run_id: null,
    research_note: null, research_search_suggestions: null,
    suggested_unit_price: null, selected_unit_price: null, price_basis: null,
    extended_price: null, priced: false, sources_disagree: false,
  }],
  seeded_from_quote_id: QUOTE_ID,
  created_at: '2026-05-03T00:00:00',
  updated_at: '2026-05-03T00:00:00',
  revision: 1,
  base_year_total: 0,
  ready: false,
};

// The same estimate after the user adds one independent source.
const ESTIMATE_PRICED = {
  ...ESTIMATE_SEEDED,
  lines: [{
    ...ESTIMATE_SEEDED.lines[0],
    sources: [{
      id: 's1', source_type: 'gsa_advantage', name: 'GSA Advantage',
      reference: 'https://www.gsaadvantage.gov/item/123', unit_price: 6100,
      as_of_date: '2026-05-01', note: null, found_by: 'user',
    }],
    suggested_unit_price: 6100, selected_unit_price: 6100, price_basis: 'median',
    extended_price: 12200, priced: true,
  }],
  revision: 2,
  base_year_total: 12200,
  ready: true,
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

// The backend cannot research prices itself here, so they are entered by hand.
const HEALTH_MANUAL = {
  status: 'healthy', version: '1.0.0', environment: 'test', checks: { api: true },
  llm_provider: 'gemini', research_mode: 'manual',
};

test('full wizard flow lands on PackageDetails', async ({ page }) => {
  // Track whether the quote has been selected so GET /intake/:id returns the right state
  let quoteSelected = false;
  // null until seeded; then the seeded estimate; then the priced one
  let estimate: typeof ESTIMATE_SEEDED | null = null;

  // ----- Mock backend -----
  await page.route('**/api/health', (route) => route.fulfill({ status: 200, json: HEALTH_MANUAL }));

  await page.route('**/api/intake', async (route, req) => {
    if (req.method() === 'POST') {
      await route.fulfill({ status: 200, json: INTAKE_NO_QUOTE });
      return;
    }
    await route.fulfill({ status: 200, json: { intakes: [], total: 0, page: 1, per_page: 20 } });
  });

  await page.route(`**/api/intake/${INTAKE_ID}`, async (route, req) => {
    if (req.method() === 'PUT' || req.method() === 'PATCH') {
      const body = JSON.parse(req.postData() ?? '{}');
      if (body.quote_id) quoteSelected = true;
      await route.fulfill({ status: 200, json: quoteSelected ? INTAKE_WITH_QUOTE : INTAKE_NO_QUOTE });
      return;
    }
    await route.fulfill({ status: 200, json: quoteSelected ? INTAKE_WITH_QUOTE : INTAKE_NO_QUOTE });
  });

  await page.route(`**/api/estimates/${INTAKE_ID}`, async (route) => {
    if (estimate) await route.fulfill({ status: 200, json: estimate });
    else await route.fulfill({ status: 404, json: { detail: 'Estimate not found' } });
  });
  await page.route(`**/api/estimates/${INTAKE_ID}/seed`, async (route) => {
    estimate = ESTIMATE_SEEDED;
    await route.fulfill({ status: 200, json: estimate });
  });
  await page.route(`**/api/estimates/${INTAKE_ID}/lines/l1/sources`, async (route) => {
    estimate = ESTIMATE_PRICED;
    await route.fulfill({ status: 200, json: estimate });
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

  // Step 2 (Items) — quotes are stubbed via the API; "Use this quote" seeds the estimate.
  await expect(page).toHaveURL(new RegExp(`/new/${INTAKE_ID}/items`));
  await page.getByRole('button', { name: /use this quote/i }).click();

  // Step 3 (Estimate) — Next is blocked until the line has an independent source.
  await expect(page).toHaveURL(new RegExp(`/new/${INTAKE_ID}/estimate`));
  await expect(page.getByRole('button', { name: /^next$/i })).toBeDisabled();
  await page.getByRole('button', { name: /show details for rack server/i }).click();
  await page.getByRole('button', { name: /^add source$/i }).click();
  await page.getByLabel(/source name/i).fill('GSA Advantage');
  await page.getByLabel(/link or reference/i).fill('https://www.gsaadvantage.gov/item/123');
  await page.locator('#new-src-l1-price').fill('6100');
  await page.getByRole('button', { name: /^add source$/i }).last().click();
  await expect(page.getByText(/estimate is ready/i)).toBeVisible();
  await page.getByRole('button', { name: /^next$/i }).click();

  // Step 4 (Compliance) — defaults are valid; just continue.
  await expect(page).toHaveURL(new RegExp(`/new/${INTAKE_ID}/compliance`));
  await page.getByRole('button', { name: /^next$/i }).click();

  // Step 5 (Generate)
  await expect(page).toHaveURL(new RegExp(`/new/${INTAKE_ID}/generate`));
  await page.getByRole('button', { name: /^generate$/i }).click();

  // Land on PackageDetails
  await expect(page).toHaveURL(new RegExp(`/packages/${PKG_ID}`));
  await expect(page.getByText('E2E Procurement').first()).toBeVisible();
  await expect(page.getByText(`Requisition #${INTAKE_ID}`).first()).toBeVisible();
});
