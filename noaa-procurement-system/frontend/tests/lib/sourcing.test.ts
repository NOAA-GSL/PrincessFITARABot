import { describe, expect, it } from 'vitest';
import { isSourcingRunning, samSummary, smallForNaics, withoutSourcingFields } from '@/lib/sourcing';
import type { SourcingCheck, SourcingResponse } from '@/types';

const response = (status: SourcingCheck['status']): SourcingResponse => ({
  intake_id: 'PR-1', revision: 1, created_at: '', updated_at: '', warnings: [], sam_configured: true,
  suggestion_pending: false, intake_updated_at: null,
  entries: [{ id: 'line-a', subject: 'line', line_id: 'a', item: ['UPS', '', 'APC'],
    checks: { sam_manufacturer: { status } } }],
});

describe('isSourcingRunning', () => {
  it('is true while any check runs', () => {
    expect(isSourcingRunning(response('running'))).toBe(true);
    expect(isSourcingRunning(response('done'))).toBe(false);
    expect(isSourcingRunning(undefined)).toBe(false);
  });
});

describe('samSummary', () => {
  it('describes each state', () => {
    expect(samSummary({ status: 'running' }).text).toBe('Checking SAM…');
    expect(samSummary({ status: 'skipped', note: 'No manufacturer on this line.' }))
      .toEqual({ tone: 'muted', text: 'No manufacturer on this line.' });
    expect(samSummary({ status: 'failed', note: "SAM's daily limit was reached." }).tone).toBe('error');
    const registered: SourcingCheck = { status: 'done', sam: { match: 'registered', candidates: [
      { legal_name: 'APC Inc', uei: 'UEI1', expiration_date: '2027-03-01', small_naics: [] }] } };
    expect(samSummary(registered)).toEqual({ tone: 'ok', text: 'Registered in SAM: APC Inc (UEI UEI1), active until 2027-03-01' });
    expect(samSummary({ status: 'done', sam: { match: 'not_found', candidates: [] } }).tone).toBe('warn');
    expect(samSummary({ status: 'done', sam: { match: 'not_found', candidates: [] },
      decision: { kind: 'noted', decided_at: '' } }).tone).toBe('ok');
  });
});

describe('smallForNaics', () => {
  it('reads the intake NAICS against the entity', () => {
    const entity = { legal_name: 'A', uei: 'U', small_naics: ['335999'] };
    expect(smallForNaics(entity, '335999')).toBe(true);
    expect(smallForNaics(entity, '334111')).toBe(false);
    expect(smallForNaics(entity, null)).toBeNull();
  });
});

describe('isSourcingRunning and suggestions', () => {
  it('looks at the checks only, not a pending suggestion', () => {
    expect(isSourcingRunning({ ...response('done'), suggestion_pending: true })).toBe(false);
  });
});

describe('withoutSourcingFields', () => {
  it('drops the codes, reasons and person-checks and keeps the rest', () => {
    const intake = {
      procurement_name: 'X', current_step: 3,
      psc_code: '7025', psc_code_reason: 'r', naics_code: '334111', naics_code_reason: 'r',
      salient_characteristics: 's', salient_characteristics_reason: 'r',
      checked_agency_inventory: true, checked_excess_property: false,
    };
    expect(withoutSourcingFields(intake)).toEqual({ procurement_name: 'X', current_step: 3 });
    expect(intake.psc_code).toBe('7025');
  });
});
