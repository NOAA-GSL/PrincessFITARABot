import { test, expect, type Page } from '@playwright/test';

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
    // Every read of the intake gets this one answer, so it stands for the intake
    // as saved once the quote is analysed: a service, with the period a service needs.
    requirement_kind: 'service',
    requirement_kind_reason: 'Suggested from the quote.',
    base_year_start: '2026-06-01',
    base_year_end: '2027-05-31',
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
    requirement_kind: 'service',
    requirement_kind_reason: 'Suggested from the quote.',
    confidence_score: 0.9,
  },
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

const IGCE_URL = `/api/files/packages/${PKG_ID}/IGCE.xlsx`;

const PACKAGE_RESP = {
  id: PKG_ID,
  intake_id: INTAKE_ID,
  requisition_number: INTAKE_ID,
  procurement_name: 'E2E Quickstart',
  status: 'completed',
  documents: [{
    name: 'IGCE', filename: 'IGCE.xlsx', file_type: 'xlsx',
    file_size: 2048, download_url: IGCE_URL, generated_at: '2026-05-03T00:01:00',
  }],
  validation_issues: [],
  validation_warnings: [],
  created_at: '2026-05-03T00:01:00',
  download_url: `/api/packages/${PKG_ID}/download`,
  // The Requirements Package Checklist as it stood at generation. For a service
  // the requirements document is the person's to provide, not a generated one.
  checklist: [
    {
      key: 'requirements_document', title: 'Requirements document', source: 'external', applies: true,
      reason: 'Provide a Performance Work Statement; the Statement of Need is generated as a starting point.',
      status: 'needed',
    },
    {
      key: 'igce', title: 'Independent Government Cost Estimate', source: 'generated', applies: true,
      status: 'generated', document_name: 'IGCE', download_url: IGCE_URL,
    },
  ],
};

// The same items before generation, as GET /intake/{id}/checklist previews them.
const CHECKLIST_PREVIEW = {
  entries: PACKAGE_RESP.checklist.map((e) => (
    e.source === 'generated' ? { ...e, status: 'will_generate', download_url: null } : e
  )),
};

// The backend cannot research prices itself here, so they are entered by hand.
const HEALTH_MANUAL = {
  status: 'healthy', version: '1.0.0', environment: 'test', checks: { api: true },
  llm_provider: 'gemini', research_mode: 'manual',
};

/** What the app sent to the stubs, for the tests to check. */
interface Calls {
  /** Bodies of PUT /intake/{id}, in order. */
  intakeUpdates: Record<string, unknown>[];
  /** How many times the checklist preview was read. */
  checklistReads: number;
  /** Bodies of POST /packages/generate. */
  generateBodies: unknown[];
}

async function stubIntakeQuoteAndPackage(page: Page): Promise<Calls> {
  const calls: Calls = { intakeUpdates: [], checklistReads: 0, generateBodies: [] };
  await page.route('**/api/intake', async (route, req) => {
    if (req.method() === 'POST') return route.fulfill({ status: 200, json: INTAKE_RESP });
    return route.fulfill({ status: 200, json: { intakes: [], total: 0, page: 1, per_page: 20 } });
  });
  // Reads and updates get the same intake. That answers every update quick-start
  // makes: the suggested kind after analysis, the derived fields, each answer the
  // review saves at once, and the whole form before Generate. The review keeps
  // its answers in its own form, so an update that echoes none of them is fine.
  await page.route(`**/api/intake/${INTAKE_ID}`, async (route, req) => {
    if (req.method() === 'PUT') calls.intakeUpdates.push(req.postDataJSON());
    await route.fulfill({ status: 200, json: INTAKE_RESP });
  });
  // The checklist preview on the review. A glob has to match the whole URL, so
  // an intake route (this one above, or a test's own) does not answer this one.
  await page.route(`**/api/intake/${INTAKE_ID}/checklist`, async (route) => {
    calls.checklistReads += 1;
    await route.fulfill({ status: 200, json: CHECKLIST_PREVIEW });
  });
  // The Sourcing section's checks; nothing to look up, and SAM is not set up.
  await page.route(`**/api/intake/${INTAKE_ID}/sourcing`, (route) => route.fulfill({
    status: 200,
    json: { intake_id: INTAKE_ID, entries: [], created_at: '', updated_at: '', revision: 1,
            warnings: [], sam_configured: false, suggestion_pending: false, intake_updated_at: null },
  }));

  await page.route('**/api/quotes/upload', (route) => route.fulfill({ status: 200, json: UPLOAD_RESP }));
  await page.route(`**/api/quotes/${QUOTE_ID}/analyze`, (route) => route.fulfill({ status: 200, json: ANALYSIS_RESP }));
  await page.route(`**/api/quotes/${QUOTE_ID}`, (route) => route.fulfill({ status: 200, json: ANALYSIS_RESP }));
  await page.route('**/api/quotes?*', (route) => route.fulfill({ status: 200, json: { quotes: [ANALYSIS_RESP], total: 1 } }));
  await page.route('**/api/packages/generate', (route, req) => {
    calls.generateBodies.push(req.postDataJSON());
    return route.fulfill({ status: 200, json: PACKAGE_RESP });
  });
  await page.route(`**/api/packages/${PKG_ID}`, (route) => route.fulfill({ status: 200, json: PACKAGE_RESP }));
  await page.route('**/api/packages?*', (route) => route.fulfill({ status: 200, json: { packages: [], total: 0, page: 1, per_page: 20 } }));
  return calls;
}

// Which documents to make is the backend's call: the request names the intake
// and nothing else, so no include_sole_source.
function expectGenerateRequest(calls: Calls) {
  expect(calls.generateBodies).toEqual([{ intake_id: INTAKE_ID, convert_to_pdf: true }]);
  expect(calls.generateBodies[0]).not.toHaveProperty('include_sole_source');
}

async function startQuickStart(page: Page) {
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
}

test('quick-start happy path lands on PackageDetails', async ({ page }) => {
  let estimate: typeof ESTIMATE_SEEDED | null = null;
  await page.route('**/api/health', (route) => route.fulfill({ status: 200, json: HEALTH_MANUAL }));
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

  const calls = await stubIntakeQuoteAndPackage(page);

  await startQuickStart(page);

  await expect(page.getByRole('heading', { name: /review and generate/i })).toBeVisible();

  // Before the review opens, the kind suggested with the quote is saved, then
  // the derived fields. A service keeps its period and gets no delivery date.
  expect(calls.intakeUpdates[0]).toEqual({
    requirement_kind: 'service',
    requirement_kind_reason: 'Suggested from the quote.',
  });
  expect(calls.intakeUpdates[1]).toMatchObject({
    quote_id: QUOTE_ID,
    base_year_start: '2026-06-01',
    base_year_end: '2027-05-31',
  });
  expect(calls.intakeUpdates[1]).not.toHaveProperty('delivery_schedule');
  expect(calls.intakeUpdates).toHaveLength(2);
  await expect(page.getByLabel('Requirement kind')).toHaveValue('service');
  await expect(page.getByRole('heading', { name: 'Will be generated' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'You will need to provide' })).toBeVisible();
  await expect(page.getByRole('listitem').filter({ hasText: 'Requirements document' }))
    .toContainText('Provide a Performance Work Statement');

  // Section 508 is always reported as a gap on the review step (computeGaps
  // seeds it unconditionally), and so is the IT question, which a new intake
  // leaves open. Generate stays disabled until both are answered.
  await page.locator('#rev-508-yes').check();
  await expect(page.getByText(/please confirm whether this is an IT purchase/i)).toBeVisible();

  // The IT answer decides which checklist items apply, so it is saved at once
  // and the preview is read again.
  const readsBeforeAnswer = calls.checklistReads;
  await page.locator('#rev-it-yes').check();
  await expect.poll(() => calls.intakeUpdates[2]).toEqual({ is_it_purchase: true });
  await expect.poll(() => calls.checklistReads).toBeGreaterThan(readsBeforeAnswer);

  // The estimate seeded from the quote has no prices, so Generate is still
  // disabled until the line gets an independent source.
  await expect(page.getByRole('button', { name: /generate package/i })).toBeDisabled();
  await page.getByRole('button', { name: /show details for rack server/i }).click();
  await page.getByRole('button', { name: /^add source$/i }).click();
  await page.getByLabel(/source name/i).fill('GSA Advantage');
  await page.getByLabel(/link or reference/i).fill('https://www.gsaadvantage.gov/item/123');
  await page.locator('#new-src-l1-price').fill('6100');
  await page.getByRole('button', { name: /^add source$/i }).last().click();
  await expect(page.getByText(/estimate is ready/i)).toBeVisible();

  await expect(page.getByRole('button', { name: /generate package/i })).toBeEnabled();
  await page.getByRole('button', { name: /generate package/i }).click();

  await expect(page).toHaveURL(new RegExp(`/packages/${PKG_ID}`));
  // Generate saves the whole form first, with the answers given on the review.
  expect(calls.intakeUpdates[calls.intakeUpdates.length - 1]).toMatchObject({
    requirement_kind: 'service',
    is_it_purchase: true,
    section_508_applicable: true,
    quote_id: QUOTE_ID,
  });
  expectGenerateRequest(calls);
  await expect(page.getByRole('heading', { name: /requirements package checklist/i })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Mark provided: Requirements document' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Download IGCE' })).toBeVisible();
});

// The estimate as seeding returns it in agent mode: the line is being researched.
const ESTIMATE_RESEARCHING = {
  ...ESTIMATE_SEEDED,
  lines: [{
    ...ESTIMATE_SEEDED.lines[0],
    research_status: 'running', research_started_at: '2026-05-03T00:00:00+00:00',
    research_run_id: 'run-1',
  }],
};

// The same estimate once the agent has priced the line.
const ESTIMATE_RESEARCHED = {
  ...ESTIMATE_PRICED,
  lines: [{
    ...ESTIMATE_PRICED.lines[0],
    research_status: 'done',
    sources: [{ ...ESTIMATE_PRICED.lines[0].sources[0], found_by: 'agent' }],
  }],
};

test('quick-start with agent research needs no hand-entered prices', async ({ page }) => {
  let seeded = false;
  await page.route('**/api/health', (route) => route.fulfill({
    status: 200,
    json: { ...HEALTH_MANUAL, research_mode: 'agent' },
  }));
  await page.route(`**/api/estimates/${INTAKE_ID}`, async (route) => {
    // Every read after seeding finds the research finished.
    if (seeded) await route.fulfill({ status: 200, json: ESTIMATE_RESEARCHED });
    else await route.fulfill({ status: 404, json: { detail: 'Estimate not found' } });
  });
  await page.route(`**/api/estimates/${INTAKE_ID}/seed`, async (route) => {
    seeded = true;
    await route.fulfill({ status: 200, json: ESTIMATE_RESEARCHING });
  });
  const calls = await stubIntakeQuoteAndPackage(page);

  await startQuickStart(page);

  // The hint shows only while the research step is the active one.
  await expect(page.getByText('Researching prices')).toBeVisible();
  await expect(page.getByText(/looking up independent prices for each item/i)).toBeVisible();
  await expect(page.getByRole('heading', { name: /review and generate/i })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/estimate is ready/i)).toBeVisible();
  await page.getByRole('button', { name: /show details for rack server/i }).click();
  await expect(page.getByText('Found by agent')).toBeVisible();

  // Section 508 and the IT question are always gaps on the review step; nothing
  // else needs an answer. Generate waits for the IT answer to be saved.
  await page.locator('#rev-508-yes').check();
  await expect(page.getByRole('button', { name: /generate package/i })).toBeDisabled();
  await page.locator('#rev-it-yes').check();
  await expect(page.getByRole('button', { name: /generate package/i })).toBeEnabled();
  await page.getByRole('button', { name: /generate package/i }).click();

  await expect(page).toHaveURL(new RegExp(`/packages/${PKG_ID}`));
  expectGenerateRequest(calls);
});

// Research finished and found nothing for the line; the quote prices the item.
const ESTIMATE_CAME_UP_SHORT = {
  ...ESTIMATE_SEEDED,
  lines: [{
    ...ESTIMATE_SEEDED.lines[0],
    research_status: 'done', research_note: 'No independent pricing found',
    quote_item_index: 0, quote_unit_price: null, quote_price_offer: 22500,
  }],
  revision: 2,
};

// The same estimate once the person has taken the quote's price.
const ESTIMATE_QUOTE_PRICED = {
  ...ESTIMATE_CAME_UP_SHORT,
  lines: [{
    ...ESTIMATE_CAME_UP_SHORT.lines[0],
    quote_unit_price: 22500, quote_price_offer: null,
    selected_unit_price: 22500, extended_price: 45000, price_basis: 'vendor_quote', priced: true,
  }],
  revision: 3,
  base_year_total: 45000,
  ready: true,
};

test('quick-start can take the quote price for a line research could not price', async ({ page }) => {
  let estimate: Record<string, unknown> | null = null;
  let applied: unknown = null;
  await page.route('**/api/health', (route) => route.fulfill({
    status: 200,
    json: { ...HEALTH_MANUAL, research_mode: 'agent' },
  }));
  await page.route(`**/api/estimates/${INTAKE_ID}`, async (route) => {
    if (estimate) await route.fulfill({ status: 200, json: estimate });
    else await route.fulfill({ status: 404, json: { detail: 'Estimate not found' } });
  });
  await page.route(`**/api/estimates/${INTAKE_ID}/seed`, async (route) => {
    // Every read after seeding finds the research finished, with nothing found.
    estimate = ESTIMATE_CAME_UP_SHORT;
    await route.fulfill({ status: 200, json: ESTIMATE_RESEARCHING });
  });
  await page.route(`**/api/estimates/${INTAKE_ID}/quote-prices`, async (route, req) => {
    applied = req.postDataJSON();
    estimate = ESTIMATE_QUOTE_PRICED;
    await route.fulfill({ status: 200, json: ESTIMATE_QUOTE_PRICED });
  });
  await stubIntakeQuoteAndPackage(page);

  await startQuickStart(page);

  await expect(page.getByRole('heading', { name: /review and generate/i })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText('Not priced')).toBeVisible();
  await page.getByRole('button', { name: /use the quote price \(\$22,500\.00\) for rack server/i }).click();

  await expect.poll(() => applied).toEqual({ line_ids: ['l1'] });
  await expect(page.getByText('From vendor quote', { exact: true })).toBeVisible();
  await expect(page.getByText(/1 line is priced from the vendor quote\. the igce will say so\./i)).toBeVisible();
  await expect(page.getByText(/estimate is ready/i)).toBeVisible();

  await page.locator('#rev-508-yes').check();
  await page.locator('#rev-it-yes').check();
  await expect(page.getByRole('button', { name: /generate package/i })).toBeEnabled();
});

// The intake once the user has opted out of the independent estimate.
const INTAKE_OPTED_OUT = {
  ...INTAKE_RESP,
  data: { ...INTAKE_RESP.data, quote_id: QUOTE_ID, price_basis: 'vendor_quote' },
};

test('quick-start can be priced from the vendor quote where research is manual', async ({ page }) => {
  let intake: typeof INTAKE_RESP = INTAKE_RESP;
  let estimate: typeof ESTIMATE_SEEDED | null = null;
  await page.route('**/api/health', (route) => route.fulfill({ status: 200, json: HEALTH_MANUAL }));
  await page.route(`**/api/estimates/${INTAKE_ID}`, async (route) => {
    if (estimate) await route.fulfill({ status: 200, json: estimate });
    else await route.fulfill({ status: 404, json: { detail: 'Estimate not found' } });
  });
  await page.route(`**/api/estimates/${INTAKE_ID}/seed`, async (route) => {
    estimate = ESTIMATE_SEEDED;
    await route.fulfill({ status: 200, json: estimate });
  });

  const calls = await stubIntakeQuoteAndPackage(page);
  // Registered after the shared stub so it takes precedence: the update
  // records the opt-out and later reads return it. Every other update (the
  // suggested kind, the derived fields, the IT answer) gets the intake as it is.
  await page.route(`**/api/intake/${INTAKE_ID}`, async (route, req) => {
    if (req.method() === 'PUT') {
      const body = req.postDataJSON() as { price_basis?: string };
      if (body.price_basis === 'vendor_quote') intake = INTAKE_OPTED_OUT;
      return route.fulfill({ status: 200, json: intake });
    }
    return route.fulfill({ status: 200, json: intake });
  });

  page.on('dialog', (dialog) => dialog.accept());
  await startQuickStart(page);

  await expect(page.getByRole('heading', { name: /review and generate/i })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Will be generated' })).toBeVisible();
  await page.locator('#rev-508-yes').check();
  await page.locator('#rev-it-yes').check();
  // Both questions are answered; what is missing now is a price.
  await expect(page.getByText(/please confirm whether this is an IT purchase/i)).toBeHidden();
  await expect(page.getByRole('button', { name: /generate package/i })).toBeDisabled();

  await page.getByRole('button', { name: /skip the independent estimate/i }).click();

  await expect(page.getByRole('region', { name: /priced from the vendor quote/i })).toBeVisible();
  await expect(page.getByText(/based on vendor quote from Acme/i)).toBeVisible();
  await expect(page.getByRole('button', { name: /generate package/i })).toBeEnabled();

  await page.getByRole('button', { name: /generate package/i }).click();
  await expect(page).toHaveURL(new RegExp(`/packages/${PKG_ID}`));
  expectGenerateRequest(calls);
});
