import { describe, expect, it } from 'vitest';
import { currentStepToUrl } from '@/lib/resume';

describe('currentStepToUrl', () => {
  it('returns step 1 URL when current_step is undefined', () => {
    expect(currentStepToUrl('PR-1', undefined)).toBe('/new/PR-1');
  });
  it('returns step 1 URL when current_step is 1', () => {
    expect(currentStepToUrl('PR-1', 1)).toBe('/new/PR-1');
  });
  it('returns items URL when current_step is 2', () => {
    expect(currentStepToUrl('PR-2', 2)).toBe('/new/PR-2/items');
  });
  it('returns estimate URL when current_step is 3', () => {
    expect(currentStepToUrl('PR-3', 3)).toBe('/new/PR-3/estimate');
  });
  it('returns compliance URL when current_step is 4', () => {
    expect(currentStepToUrl('PR-4', 4)).toBe('/new/PR-4/compliance');
  });
  it('returns generate URL when current_step is 5', () => {
    expect(currentStepToUrl('PR-5', 5)).toBe('/new/PR-5/generate');
  });
  it('clamps values above 5 to step 5', () => {
    expect(currentStepToUrl('PR-6', 99)).toBe('/new/PR-6/generate');
  });
  it('clamps values below 1 to step 1', () => {
    expect(currentStepToUrl('PR-7', 0)).toBe('/new/PR-7');
  });
});
