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
    // A supply (nothing in the title says service), so it needs a delivery date.
    requirement_kind: 'supply',
    requirement_kind_reason: 'No service period or service terms found.',
    is_it_purchase: true,
    delivery_schedule: '2026-07-01',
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

const SON_URL = `/api/files/packages/${PKG_ID}/Statement_Of_Need.pdf`;

const PACKAGE_RESPONSE = {
  id: PKG_ID,
  intake_id: INTAKE_ID,
  requisition_number: INTAKE_ID,
  procurement_name: 'E2E Procurement',
  status: 'completed',
  documents: [{
    name: 'Statement of Need', filename: 'Statement_Of_Need.pdf', file_type: 'pdf',
    file_size: 2048, download_url: SON_URL, generated_at: '2026-05-03T00:01:00',
  }],
  validation_issues: [],
  validation_warnings: [],
  created_at: '2026-05-03T00:01:00',
  download_url: `/api/packages/${PKG_ID}/download`,
  // The Requirements Package Checklist as it stood at generation.
  checklist: [
    {
      key: 'requirements_document', title: 'Requirements document', source: 'generated', applies: true,
      status: 'generated', document_name: 'Statement of Need', download_url: SON_URL,
    },
    {
      key: 'eo_14222', title: 'EO 14222 approval information', source: 'external', applies: true,
      status: 'needed',
    },
  ],
};

// The same items before generation, as GET /intake/{id}/checklist previews them.
const CHECKLIST_PREVIEW = {
  entries: PACKAGE_RESPONSE.checklist.map((e) => (
    e.source === 'generated' ? { ...e, status: 'will_generate', download_url: null } : e
  )),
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
  // What the app sent, to check the kind fields and the generate request.
  let createBody: Record<string, unknown> | null = null;
  const intakeUpdates: Record<string, unknown>[] = [];
  const generateBodies: unknown[] = [];

  // ----- Mock backend -----
  await page.route('**/api/health', (route) => route.fulfill({ status: 200, json: HEALTH_MANUAL }));

  await page.route('**/api/intake', async (route, req) => {
    if (req.method() === 'POST') {
      createBody = req.postDataJSON();
      await route.fulfill({ status: 200, json: INTAKE_NO_QUOTE });
      return;
    }
    await route.fulfill({ status: 200, json: { intakes: [], total: 0, page: 1, per_page: 20 } });
  });

  await page.route(`**/api/intake/${INTAKE_ID}`, async (route, req) => {
    if (req.method() === 'PUT' || req.method() === 'PATCH') {
      const body = JSON.parse(req.postData() ?? '{}');
      intakeUpdates.push(body);
      if (body.quote_id) quoteSelected = true;
      await route.fulfill({ status: 200, json: quoteSelected ? INTAKE_WITH_QUOTE : INTAKE_NO_QUOTE });
      return;
    }
    await route.fulfill({ status: 200, json: quoteSelected ? INTAKE_WITH_QUOTE : INTAKE_NO_QUOTE });
  });
  // The checklist preview for the Generate step. A glob has to match the whole
  // URL, so the intake route above does not answer this one; and of two routes
  // that match, the one registered last wins.
  await page.route(`**/api/intake/${INTAKE_ID}/checklist`, async (route) => {
    await route.fulfill({ status: 200, json: CHECKLIST_PREVIEW });
  });

  // The Sourcing section's checks. SAM is not set up; the page shows that only
  // through the backend's warning, as it does when the SAM checks were skipped.
  await page.route(`**/api/intake/${INTAKE_ID}/sourcing`, (route) => route.fulfill({
    status: 200,
    json: { intake_id: INTAKE_ID, entries: [], created_at: '', updated_at: '', revision: 1,
            warnings: ['Agency inventory has not been confirmed as checked (FAR 8.002).',
                       'SAM lookups are not set up; check manufacturers and vendors at sam.gov.'],
            sam_configured: false, suggestion_pending: false, intake_updated_at: null },
  }));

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
  await page.route('**/api/packages/generate', async (route, req) => {
    generateBodies.push(req.postDataJSON());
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
  // Nothing in the title says service, so the kind is suggested as a supply,
  // and a supply cannot leave the step without a delivery date.
  await expect(page.getByLabel(/requirement kind/i)).toHaveValue('supply');
  await page.getByRole('button', { name: /next/i }).click();
  await expect(page.getByText('Delivery date is required for a supply')).toBeVisible();
  await page.getByLabel(/delivery date/i).fill('2026-07-01');
  await page.getByRole('button', { name: /next/i }).click();

  // Step 2 (Items) — quotes are stubbed via the API; "Use this quote" seeds the estimate.
  await expect(page).toHaveURL(new RegExp(`/new/${INTAKE_ID}/items`));
  // The kind is still only the suggestion, so the create leaves it to the
  // backend and the update that follows carries it with its reason.
  expect(createBody).toMatchObject({ requisition_number: INTAKE_ID });
  expect(createBody).not.toHaveProperty('requirement_kind');
  expect(intakeUpdates[0]).toMatchObject({
    requirement_kind: 'supply',
    requirement_kind_reason: 'No service period or service terms found.',
    delivery_schedule: '2026-07-01',
  });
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
  await expect(page.getByText('Sourcing (FAR Part 8)')).toBeVisible();
  await expect(page.getByText(/SAM lookups are not set up/)).toBeVisible();
  await page.getByRole('button', { name: /^next$/i }).click();

  // Step 5 (Generate) — the checklist preview says what the package will hold.
  await expect(page).toHaveURL(new RegExp(`/new/${INTAKE_ID}/generate`));
  await expect(page.getByRole('heading', { name: 'This package will include' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Will be generated' })).toBeVisible();
  await expect(page.getByText('Requirements document')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'You will need to provide' })).toBeVisible();
  await expect(page.getByText('EO 14222 approval information')).toBeVisible();
  await page.getByRole('button', { name: /^generate$/i }).click();

  // Land on PackageDetails
  await expect(page).toHaveURL(new RegExp(`/packages/${PKG_ID}`));
  await expect(page.getByText('E2E Procurement').first()).toBeVisible();
  await expect(page.getByText(`Requisition #${INTAKE_ID}`).first()).toBeVisible();
  // Which documents to make is the backend's call: the request names the intake only.
  expect(generateBodies).toEqual([{ intake_id: INTAKE_ID, convert_to_pdf: true }]);

  // The Checklist card: a generated row can be downloaded, an outside row marked.
  await expect(page.getByRole('heading', { name: /requirements package checklist/i })).toBeVisible();
  await expect(page.getByText('Requirements document')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Download Statement of Need' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Mark provided: EO 14222 approval information' })).toBeVisible();
});
