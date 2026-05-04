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
