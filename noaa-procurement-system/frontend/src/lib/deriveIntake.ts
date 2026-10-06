// Derivation rules for the quick-start flow.
// The quote supplies dates and descriptive fields only. The estimated value
// comes from the independent estimate, so it is not derived here.

import type { ExtractedQuoteData, IntakeData, RequirementKind } from '@/types';
import { strictIsoDate, toIsoDate } from '@/lib/dates';

export interface DeriveIntakeInput {
  pr: string;
  ird: string;
  title: string;
  extracted: ExtractedQuoteData | null;
  /** The kind stored on the intake. Read here, never set. */
  kind: RequirementKind;
}

export function deriveIntake(input: DeriveIntakeInput): Partial<IntakeData> {
  const { ird, title, extracted, kind } = input;

  const out: Partial<IntakeData> = {
    procurement_name: title,
    ird_number: ird,
    ict_item_name: title,
    system_name: title,
    // Resume on Estimate: the lines seeded from the quote still need pricing.
    current_step: 3,
    // Filled on the review screen once the estimate has a total (see deriveItiaNumber).
    itia_number: '',
    // section_508_applicable and is_sole_source intentionally left unset —
    // both are compliance determinations the user must confirm explicitly on
    // the review screen. The review screen blocks Generate until they pick.
    is_renewal: false,
    option_years: 0,
  };

  if (extracted !== null) {
    // Normalize to YYYY-MM-DD: the LLM returns MM/DD/YYYY or a month name
    // ("June 1, 2026") but HTML date inputs require ISO format. A date that
    // cannot be read, or does not exist, is not derived at all: a date input
    // would show it as blank while it still counted as filled in.
    const isoStart = strictIsoDate(toIsoDate(extracted.period_start));
    const isoEnd = strictIsoDate(toIsoDate(extracted.period_end));
    if (isoStart) out.base_year_start = isoStart;
    if (isoEnd) out.base_year_end = isoEnd;
    // A supply's delivery date defaults to the quote's start date. A service
    // keeps its period instead.
    if (isoStart && kind === 'supply') out.delivery_schedule = isoStart;
  }

  // Smart-default the NOAALink categories so the review screen's multi-select
  // comes pre-checked from the quote. The user can correct it. Mirrors the
  // backend keyword inference in form_filler._infer_noaalink_categories.
  const inferred = inferNoaalinkCategories(extracted, title);
  if (inferred.length > 0) out.noaalink_categories = inferred;

  return out;
}

/**
 * ITIA auto-fill for IT procurements. Mirrors the CLI wizard's rule in
 * gov-purchase-packager/scripts/noaa-intake-wizard.py: an estimated value at or
 * below the threshold gets the office's default ITIA number; above it (or with
 * no value yet) the field is left empty so the user must supply a unique one.
 * Threshold and default number come from defaults.json (`itia` section).
 */
export function deriveItiaNumber(
  estimatedValue: number | null,
  defaultItiaNumber: string,
  itiaThresholdUsd: number,
): string {
  if (estimatedValue == null || Number.isNaN(estimatedValue)) return '';
  return estimatedValue <= itiaThresholdUsd ? defaultItiaNumber : '';
}

/** NOAALink "type of requirement" categories shown in the intake forms. */
export const NOAALINK_CATEGORIES = [
  { value: 'Software', label: 'Software' },
  { value: 'Hardware', label: 'Hardware' },
  { value: 'Services', label: 'Services' },
  { value: 'SMS', label: 'Strategic Mgmt Services' },
] as const;

/** Keyword inference for NOAALink Software/Hardware/Services categories.
 *  Mirrors app/processors/form_filler.py::_infer_noaalink_categories. */
export function inferNoaalinkCategories(
  extracted: ExtractedQuoteData | null,
  title: string,
): string[] {
  const parts = [title, extracted?.product_name ?? '', extracted?.product_description ?? ''];
  for (const li of extracted?.line_items ?? []) parts.push(li?.description ?? '');
  const text = parts.join(' ').toLowerCase();
  const has = (kws: string[]) => kws.some((k) => text.includes(k));

  const cats: string[] = [];
  if (has(['software', 'subscription', 'license', 'licence', 'saas', 'cloud', 'application'])) {
    cats.push('Software');
  }
  if (has(['hardware', 'equipment', 'appliance', 'device', 'server', 'storage', 'ups', 'battery',
    'workstation', 'laptop', 'desktop', 'monitor', 'switch', 'router', 'cable', 'rack', 'drive',
    'chassis', 'printer', 'scanner'])) {
    cats.push('Hardware');
  }
  if (has(['service', 'installation', 'install', 'maintenance', 'support', 'labor', 'labour',
    'warranty', 'training', 'integration'])) {
    cats.push('Services');
  }
  return cats;
}
