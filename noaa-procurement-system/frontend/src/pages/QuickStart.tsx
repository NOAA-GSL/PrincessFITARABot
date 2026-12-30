import { useEffect, useRef, useState } from 'react';
import { isAxiosError } from 'axios';
import { useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate } from 'react-router';
import { ArrowLeft } from 'lucide-react';
import { QuickStartForm } from '@/components/quickstart/QuickStartForm';
import type { QuickStartFormValues } from '@/components/quickstart/QuickStartForm';
import { QuickStartProgress } from '@/components/quickstart/QuickStartProgress';
import { QuickStartReview } from '@/components/quickstart/QuickStartReview';
import type { ReviewGap, ReviewGenerateArgs } from '@/components/quickstart/QuickStartReview';
import { quickStartOrchestrator, QuickStartError, waitForResearch } from '@/lib/quickStartOrchestrator';
import type { ProgressStep, OrchestratorResult, ResearchWaitOptions } from '@/lib/quickStartOrchestrator';
import { deriveIntake } from '@/lib/deriveIntake';
import { withoutSourcingFields } from '@/lib/sourcing';
import { intakeKey, useIntake } from '@/hooks/useIntake';
import { estimateKey } from '@/hooks/useEstimate';
import { useHealth } from '@/hooks/useHealth';
import { useQuote, useUpdateQuote } from '@/hooks/useQuotes';
import { intakeApi } from '@/api/intake';
import { packagesApi } from '@/api/packages';
import { Spinner } from '@/components/ui/Spinner';
import { toast } from '@/lib/toast';
import type { ExtractedQuoteData } from '@/types';

type View = 'form' | 'progress' | 'review';

interface QuickStartProps {
  /** How often to check on price research and how long to wait for it. For tests. */
  researchWait?: Pick<ResearchWaitOptions, 'pollMs' | 'waitMs'>;
}

export default function QuickStart({ researchWait }: QuickStartProps = {}) {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [view, setView] = useState<View>('form');
  const [progress, setProgress] = useState<ProgressStep>('create');
  const [result, setResult] = useState<OrchestratorResult | null>(null);
  const [isStarting, setIsStarting] = useState(false);
  const [isGenerating, setIsGenerating] = useState(false);

  const intakeQuery = useIntake(result?.intakeId);
  const quoteQuery = useQuote(result?.quoteId);
  const updateQuote = useUpdateQuote(result?.intakeId ?? '');
  const researchAvailable = useHealth().data?.research_mode === 'agent';

  // Ends the wait for price research when the user leaves the page.
  const leftPage = useRef<AbortController | null>(null);
  useEffect(() => () => leftPage.current?.abort(), []);

  async function handleStart(values: QuickStartFormValues) {
    setIsStarting(true);
    setView('progress');
    let r: OrchestratorResult | null = null;
    try {
      r = await quickStartOrchestrator({
        ...values,
        onProgress: setProgress,
      });
      // The intake is new, so anything cached under its id belongs to an
      // earlier intake that used the same id.
      qc.removeQueries({ queryKey: estimateKey(r.intakeId) });
      qc.removeQueries({ queryKey: intakeKey(r.intakeId) });

      if (r.severity === 'failed') {
        toast.error("Couldn't analyze the quote. You can retry or upload a different file.");
        navigate(`/new/${r.intakeId}/items`);
        return;
      }

      const derived = deriveIntake({
        pr: values.pr,
        ird: values.ird,
        title: values.title,
        extracted: r.extracted,
        kind: r.requirementKind,
      });
      // Link the quote now, not only at Generate, so the wizard and "Reset from
      // quote" know about it if the user leaves the review screen.
      await intakeApi.update(r.intakeId, { ...derived, quote_id: r.quoteId });

      // The draft is complete and saved, so a reload or a change of page during
      // this wait loses nothing: research carries on in the backend.
      if (r.researching) {
        const left = new AbortController();
        leftPage.current = left;
        setProgress('research');
        await waitForResearch(r.intakeId, { ...researchWait, signal: left.signal });
        if (left.signal.aborted) return;
      }

      setResult(r);
      setView('review');
    } catch (err) {
      console.error('Quick-start failed:', err);
      const createdIntakeId = r?.intakeId ?? (err instanceof QuickStartError ? err.intakeId : undefined);
      if (createdIntakeId) {
        qc.removeQueries({ queryKey: estimateKey(createdIntakeId) });
        qc.removeQueries({ queryKey: intakeKey(createdIntakeId) });
        // Intake was created; recover via the wizard's Items step rather than dropping the user on a fresh form.
        toast.error('Something went wrong after creating the intake. Continuing in the full wizard.');
        navigate(`/new/${createdIntakeId}/items`);
      } else {
        // POST /intake failed before anything was created.
        toast.error('Failed to create the intake. Please try again.');
        setView('form');
      }
    } finally {
      setIsStarting(false);
    }
  }

  async function handleGenerate(args: ReviewGenerateArgs) {
    if (!result) return;
    setIsGenerating(true);
    try {
      if (args.quoteDirty) {
        await updateQuote.mutateAsync({ quoteId: result.quoteId, data: args.quote });
      }
      // Always update intake before generate (carries any inline edits + sets quote_id).
      // The Sourcing section saves its codes and ticks itself as they change, and the
      // review's values are a snapshot from mount, so they must not overwrite them.
      await intakeApi.update(result.intakeId, { ...withoutSourcingFields(args.intake), quote_id: result.quoteId });

      const pkg = await packagesApi.generate({ intake_id: result.intakeId, convert_to_pdf: true });
      toast.success('Generation started');
      navigate(`/packages/${pkg.id}`);
    } catch (err) {
      console.error('Quick-start generate failed:', err);
      // 409 means the estimate is missing or not ready; say so instead of a generic failure.
      if (isAxiosError(err) && err.response?.status === 409) {
        toast.error(err.response.data?.detail ?? 'The cost estimate is not ready.');
        // What we have cached said otherwise, so reload it.
        qc.invalidateQueries({ queryKey: estimateKey(result.intakeId) });
      } else {
        toast.error('Generation failed. Try again, or use the full wizard.');
      }
    } finally {
      setIsGenerating(false);
    }
  }

  if (view === 'form') {
    return (
      <div className="space-y-6">
        <Link to="/" className="inline-flex items-center text-sm text-noaa-blue hover:underline">
          <ArrowLeft className="h-4 w-4 mr-1" /> Back to dashboard
        </Link>
        <div>
          <h1 className="text-2xl font-bold text-gray-900">Quick start</h1>
          <p className="text-sm text-gray-600 mt-1">
            Drop a quote PDF and we'll fill in the rest from your team defaults.
          </p>
        </div>
        <QuickStartForm onStart={handleStart} isSubmitting={isStarting} />
      </div>
    );
  }

  if (view === 'progress') {
    return <QuickStartProgress current={progress} showResearch={researchAvailable || progress === 'research'} />;
  }

  // view === 'review'
  if (!result) return <div className="flex justify-center py-12"><Spinner /></div>;
  if (intakeQuery.isLoading || quoteQuery.isLoading) {
    return <div className="flex justify-center py-12"><Spinner /></div>;
  }
  if (!intakeQuery.data || !quoteQuery.data) {
    return <div className="text-sm text-red-700">Couldn't load review data. Refresh to retry.</div>;
  }

  const extracted = quoteQuery.data.extracted_data;
  if (!extracted) {
    return <div className="text-sm text-red-700">Couldn't load review data. Refresh to retry.</div>;
  }
  const gaps = computeGaps(extracted);

  return (
    <QuickStartReview
      intakeId={result.intakeId}
      quoteId={result.quoteId}
      intake={intakeQuery.data.data}
      quote={extracted}
      gaps={gaps}
      isGenerating={isGenerating}
      onGenerate={handleGenerate}
    />
  );
}

function computeGaps(extracted: ExtractedQuoteData | null | undefined): ReviewGap[] {
  // Section 508 applicability is always a required user decision in quick-start —
  // we never default it because the call depends on what's being procured.
  const gaps: ReviewGap[] = ['section_508_applicable'];
  if (!extracted || !extracted.vendor_name) gaps.push('vendor_name');
  return gaps;
}
