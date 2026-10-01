import { intakeApi } from '@/api/intake';
import { quotesApi } from '@/api/quotes';
import { estimatesApi } from '@/api/estimates';
import type { ExtractedQuoteData, QuoteAnalysisResponse } from '@/types';

export type Severity = 'ok' | 'sparse' | 'failed';

export type ProgressStep = 'create' | 'upload' | 'analyze';

export interface OrchestratorResult {
  intakeId: string;
  quoteId: string;
  extracted: ExtractedQuoteData | null;
  severity: Severity;
}

export interface OrchestratorInput {
  pr: string;
  /** Accepted so callers can spread their form values; consumed by deriveIntake later. */
  ird: string;
  title: string;
  file: File;
  onProgress: (step: ProgressStep) => void;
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

export async function quickStartOrchestrator(args: OrchestratorInput): Promise<OrchestratorResult> {
  const { pr, title, file, onProgress } = args;

  onProgress('create');
  // Quick-start defaults to FFP/IT; if the quote is for something else, the user edits on the review screen.
  const intake = await intakeApi.create({
    requisition_number: pr,
    procurement_name: title,
    contract_type: 'FFP',
    requirement_type: 'IT',
  });

  onProgress('upload');
  const upload = await quotesApi.upload(file, intake.id);

  onProgress('analyze');
  const analysis = await quotesApi.analyze(upload.id);
  const severity = classifySeverity(analysis);

  // Seed the estimate with the quote's items. Prices are not copied; the user
  // prices each line from independent sources on the review screen.
  if (severity !== 'failed') {
    try {
      await estimatesApi.seed(intake.id, { quote_id: upload.id, replace: true });
    } catch {
      throw new QuickStartError('Could not prepare the estimate from the quote.', intake.id);
    }
  }

  return {
    intakeId: intake.id,
    quoteId: upload.id,
    extracted: analysis.extracted_data ?? null,
    severity,
  };
}
