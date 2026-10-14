import { intakeApi } from '@/api/intake';
import { quotesApi } from '@/api/quotes';
import { estimatesApi } from '@/api/estimates';
import { suggestRequirementKind } from '@/lib/classify';
import { isResearching } from '@/lib/estimate';
import type { ExtractedQuoteData, QuoteAnalysisResponse, RequirementKind } from '@/types';

export type Severity = 'ok' | 'sparse' | 'failed';

export type ProgressStep = 'create' | 'upload' | 'analyze' | 'research';

export interface OrchestratorResult {
  intakeId: string;
  quoteId: string;
  extracted: ExtractedQuoteData | null;
  /** The kind as stored on the intake once the quote has been analysed. */
  requirementKind: RequirementKind;
  severity: Severity;
  /** True when seeding the estimate started price research that is still running. */
  researching: boolean;
}

export interface OrchestratorInput {
  pr: string;
  /** Accepted so callers can spread their form values; consumed by deriveIntake later. */
  ird: string;
  title: string;
  file: File;
  onProgress: (step: ProgressStep) => void;
}

export interface ResearchWaitOptions {
  /** How often to check on research. */
  pollMs?: number;
  /** How long to wait before giving up. */
  waitMs?: number;
  /** Ends the wait early, for a caller that no longer wants the answer. */
  signal?: AbortSignal;
}

/** A failure after the intake was created; carries its ID so the UI can recover. */
export class QuickStartError extends Error {
  readonly intakeId: string;

  constructor(message: string, intakeId: string) {
    super(message);
    this.name = 'QuickStartError';
    this.intakeId = intakeId;
  }
}

export function classifySeverity(quoteAnalysis: QuoteAnalysisResponse): Severity {
  if (quoteAnalysis.status === 'failed') return 'failed';
  const extracted = quoteAnalysis.extracted_data;
  if (!extracted) return 'sparse';
  const missingDates = !extracted.period_start && !extracted.period_end;
  if (!extracted.total_amount || !extracted.vendor_name || missingDates) return 'sparse';
  return 'ok';
}

const RESEARCH_POLL_MS = 2000;
// Long enough for most quotes. After this the review screen opens anyway and
// lines still being researched keep filling in there.
const RESEARCH_WAIT_MS = 180_000;

// One failed check can be a blip; this many in a row is not.
const MAX_FAILED_CHECKS = 3;

/**
 * Resolves when no line of the intake's estimate is being researched any more,
 * when the wait limit passes, or when `signal` is aborted. Never rejects.
 */
export async function waitForResearch(
  intakeId: string,
  { pollMs = RESEARCH_POLL_MS, waitMs = RESEARCH_WAIT_MS, signal }: ResearchWaitOptions = {},
): Promise<void> {
  const deadline = Date.now() + waitMs;
  let failedChecks = 0;
  while (!signal?.aborted && Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, pollMs));
    if (signal?.aborted) return;
    try {
      if (!isResearching(await estimatesApi.get(intakeId))) return;
      failedChecks = 0;
    } catch {
      // The review screen loads the estimate itself and reports a lasting error.
      failedChecks += 1;
      if (failedChecks >= MAX_FAILED_CHECKS) return;
    }
  }
}

export async function quickStartOrchestrator(args: OrchestratorInput): Promise<OrchestratorResult> {
  const { pr, title, file, onProgress } = args;

  onProgress('create');
  // Quick-start defaults to FFP. No kind is sent: the backend suggests one from
  // the title, and the suggestion made with the quote replaces it below.
  const intake = await intakeApi.create({
    requisition_number: pr,
    procurement_name: title,
    contract_type: 'FFP',
  });

  onProgress('upload');
  const upload = await quotesApi.upload(file, intake.id);

  onProgress('analyze');
  const analysis = await quotesApi.analyze(upload.id);
  const severity = classifySeverity(analysis);

  // The quote says more about service-or-supply than the title alone, so the
  // suggestion is made again with it. It stays a suggestion (reason kept) until
  // the person confirms.
  let requirementKind = intake.data.requirement_kind;
  if (analysis.extracted_data) {
    const { kind, reason } = suggestRequirementKind(title, analysis.extracted_data);
    try {
      await intakeApi.update(intake.id, { requirement_kind: kind, requirement_kind_reason: reason });
      requirementKind = kind;
    } catch (err) {
      // Not fatal: the intake keeps the suggestion the backend made from the title.
      console.warn('Quick-start could not save the suggested kind:', err);
    }
  }

  // Seed the estimate with the quote's items. Prices are not copied. Where the
  // backend can research prices itself, seeding starts that research; the
  // caller waits for it with waitForResearch once the intake is saved.
  let researching = false;
  if (severity !== 'failed') {
    try {
      const seeded = await estimatesApi.seed(intake.id, { quote_id: upload.id, replace: true });
      researching = isResearching(seeded);
    } catch {
      throw new QuickStartError('Could not prepare the estimate from the quote.', intake.id);
    }
  }

  return {
    intakeId: intake.id,
    quoteId: upload.id,
    extracted: analysis.extracted_data ?? null,
    requirementKind,
    severity,
    researching,
  };
}
