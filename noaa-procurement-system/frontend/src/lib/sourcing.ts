import type { SamEntity, SourcingCheck, SourcingResponse } from '@/types';

export const SOURCING_INTAKE_FIELDS = [
  'psc_code', 'psc_code_reason', 'naics_code', 'naics_code_reason',
  'salient_characteristics', 'salient_characteristics_reason',
  'checked_agency_inventory', 'checked_excess_property',
] as const;

/** An intake without the fields the Sourcing section saves itself, for saves from a stale snapshot. */
export function withoutSourcingFields<T extends object>(intake: T): Partial<T> {
  const copy = { ...intake } as Record<string, unknown>;
  for (const field of SOURCING_INTAKE_FIELDS) delete copy[field];
  return copy as Partial<T>;
}

export type Tone = 'ok' | 'warn' | 'error' | 'muted' | 'busy';

export function isSourcingRunning(sourcing: SourcingResponse | null | undefined): boolean {
  return !!sourcing?.entries.some((e) =>
    Object.values(e.checks).some((c) => c?.status === 'running' || c?.status === 'idle'));
}

export function smallForNaics(entity: SamEntity, naics: string | null | undefined): boolean | null {
  if (!naics) return null;
  return entity.small_naics.includes(naics);
}

function describe(entity: SamEntity): string {
  const until = entity.expiration_date ? `, active until ${entity.expiration_date}` : '';
  const dba = entity.dba_name ? ` (DBA ${entity.dba_name})` : '';
  return `${entity.legal_name}${dba} (UEI ${entity.uei})${until}`;
}

/** One line saying where a SAM check stands. */
export function samSummary(check: SourcingCheck): { tone: Tone; text: string } {
  switch (check.status) {
    case 'idle':
    case 'running':
      return { tone: 'busy', text: 'Checking SAM…' };
    case 'skipped':
      return { tone: 'muted', text: check.note ?? 'Not checked.' };
    case 'failed':
      return { tone: 'error', text: check.note ?? 'The SAM check failed.' };
  }
  const sam = check.sam;
  if (!sam) return { tone: 'error', text: 'The SAM check failed.' };
  if (sam.match === 'registered') return { tone: 'ok', text: `Registered in SAM: ${describe(sam.candidates[0])}` };
  if (sam.match === 'ambiguous') {
    const pick = check.decision?.kind === 'sam_pick' ? check.decision : null;
    if (pick) {
      const chosen = sam.candidates.find((c) => c.uei === pick.uei);
      return chosen
        ? { tone: 'ok', text: `Registered in SAM: ${describe(chosen)}` }
        : { tone: 'ok', text: 'None of the SAM registrations is this company (noted).' };
    }
    return { tone: 'warn', text: 'Several SAM registrations could be this company.' };
  }
  return check.decision
    ? { tone: 'ok', text: 'Not found in SAM (noted).' }
    : { tone: 'warn', text: "Not found in SAM. It may be registered under a parent company's name." };
}
