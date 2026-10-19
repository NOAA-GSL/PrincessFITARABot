import { http, HttpResponse } from 'msw';

// In the jsdom test environment axios sends requests with the relative
// baseURL (`/api/...`) so MSW intercepts them pre-resolution. Use a wildcard
// host so handlers match regardless of scheme/host prefix. Per-test overrides
// follow the same convention (see tests/pages/Dashboard.test.tsx).
const API = '*/api';

const SAMPLE_DEFAULTS = {
  office: { name: 'NOAA Test', line_office: 'OAR/GSL', fisma_id: 'NOAA0001' },
  contacts: {
    task_manager: { name: 'TM', phone: '303-555-1212', email: 'tm@noaa.gov' },
    requisitioner: { name: 'RQ', phone: '303-555-1213', email: 'rq@noaa.gov' },
    other_poc: { name: 'OP', phone: '303-555-1214', email: 'op@noaa.gov' },
    isso: { name: 'IS', phone: '303-555-1215', email: 'isso@noaa.gov' },
    itso: { name: 'IT', phone: '303-555-1216', email: 'itso@noaa.gov' },
  },
  iaa_attachment_b: {
    poc_name: 'PN',
    poc_email: 'pn@noaa.gov',
    ppa_title: 'PPA',
    fy25_carryover: 'No',
    bil_ira_funds: 'No',
    solicitation_procedures: 'SIMPLIFIED ACQUISITION',
    protech_nmits: 'No',
    statutory_requirement: 'stat',
    maintain_improve_operations: 'mio',
  },
  itia: {
    default_number: 'ITIA-0-26-0001',
    threshold_usd: 150000,
  },
};

const settingsHandlers = [
  http.get(`${API}/defaults`, () => HttpResponse.json(SAMPLE_DEFAULTS)),
  http.put(`${API}/defaults`, async ({ request }) => HttpResponse.json(await request.json())),
  http.get(`${API}/health`, () =>
    HttpResponse.json({
      status: 'healthy',
      version: '1.0.0',
      environment: 'test',
      checks: { api: true },
      llm_provider: 'gemini',
      research_mode: 'manual',
    })
  ),
];

export const handlers = [
  // By default an intake has no sourcing entries. Tests that need some override this.
  http.get(`${API}/intake/:intakeId/sourcing`, ({ params }) =>
    HttpResponse.json({
      intake_id: params.intakeId, entries: [], created_at: '', updated_at: '', revision: 1,
      warnings: [], sam_configured: false, suggestion_pending: false, intake_updated_at: null,
    })
  ),
  // By default an intake has no estimate. Tests that need one override this.
  http.get(`${API}/estimates/:intakeId`, () =>
    HttpResponse.json({ detail: 'Estimate not found' }, { status: 404 })
  ),
  // By default a quote cannot be loaded. Tests that need one override this.
  http.get(`${API}/quotes/:quoteId`, () =>
    HttpResponse.json({ detail: 'Quote not found' }, { status: 404 })
  ),
  http.get(`${API}/intake`, () =>
    HttpResponse.json({ intakes: [], total: 0, page: 1, per_page: 20 })
  ),
  http.get(`${API}/packages`, () =>
    HttpResponse.json({ packages: [], total: 0, page: 1, per_page: 20 })
  ),
  // By default nothing applies yet; tests that render a preview override this.
  http.get(`${API}/intake/:intakeId/checklist`, () => HttpResponse.json({ entries: [] })),
  ...settingsHandlers,
];
