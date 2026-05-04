import { intakeApi } from '@/api/intake';
import { quotesApi } from '@/api/quotes';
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
  ird: string;
  title: string;
  file: File;
  onProgress: (step: ProgressStep) => void;
}

export function classifySeverity(quoteAnalysis: QuoteAnalysisResponse): Severity {
  if (quoteAnalysis.status === 'failed') return 'failed';
  const e = quoteAnalysis.extracted_data;
  if (!e) return 'sparse';
  const missingDates = !e.period_start && !e.period_end;
  if (!e.total_amount || !e.vendor_name || missingDates) return 'sparse';
  return 'ok';
}

export async function quickStartOrchestrator(args: OrchestratorInput): Promise<OrchestratorResult> {
  const { pr, title, file, onProgress } = args;

  onProgress('create');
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

  return {
    intakeId: intake.id,
    quoteId: upload.id,
    extracted: analysis.extracted_data ?? null,
    severity: classifySeverity(analysis),
  };
}
