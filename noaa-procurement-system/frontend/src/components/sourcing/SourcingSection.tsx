import { useState } from 'react';
import { AlertTriangle, CheckCircle2, Loader2, MinusCircle, XCircle } from 'lucide-react';
import { Card, CardBody, CardHeader, CardTitle } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Checkbox } from '@/components/ui/Checkbox';
import { Input } from '@/components/ui/Input';
import { Spinner } from '@/components/ui/Spinner';
import { ClassificationCodes } from './ClassificationCodes';
import { useUpdateIntake } from '@/hooks/useIntake';
import { useSourcing, useSourcingMutations } from '@/hooks/useSourcing';
import { isSourcingRunning, samSummary, type Tone } from '@/lib/sourcing';
import type { IntakeData, SourcingCheck, SourcingCheckKey, SourcingEntry } from '@/types';

const TONE_ICON: Record<Tone, React.ReactNode> = {
  ok: <CheckCircle2 className="h-4 w-4 shrink-0 text-green-700" aria-hidden />,
  warn: <AlertTriangle className="h-4 w-4 shrink-0 text-amber-700" aria-hidden />,
  error: <XCircle className="h-4 w-4 shrink-0 text-red-700" aria-hidden />,
  muted: <MinusCircle className="h-4 w-4 shrink-0 text-gray-400" aria-hidden />,
  busy: <Loader2 className="h-4 w-4 shrink-0 animate-spin text-gray-500" aria-hidden />,
};

type PersonCheck = 'checked_agency_inventory' | 'checked_excess_property';

interface Props {
  intakeId: string;
  intake: IntakeData;
  compact?: boolean;
  disabled?: boolean;
}

export function SourcingSection({ intakeId, intake, compact, disabled }: Props) {
  const query = useSourcing(intakeId);
  const updateIntake = useUpdateIntake(intakeId);
  const mutations = useSourcingMutations(intakeId);
  const [showDetails, setShowDetails] = useState(!compact);
  // Local, so the boxes follow a click even where `intake` is a snapshot.
  const [personChecks, setPersonChecks] = useState<Record<PersonCheck, boolean>>({
    checked_agency_inventory: !!intake.checked_agency_inventory,
    checked_excess_property: !!intake.checked_excess_property,
  });
  const sourcing = query.data;
  const running = isSourcingRunning(sourcing);
  const actionFailed = mutations.run.isError || mutations.setDecision.isError || mutations.clearDecision.isError;

  async function savePersonCheck(field: PersonCheck, value: boolean) {
    setPersonChecks((current) => ({ ...current, [field]: value }));
    try {
      await updateIntake.mutateAsync({ [field]: value });
    } catch {
      // Show what is actually saved; the toast is handled globally.
      setPersonChecks((current) => ({ ...current, [field]: !value }));
    }
  }

  return (
    <Card>
      <CardHeader><CardTitle>Sourcing (FAR Part 8)</CardTitle></CardHeader>
      <CardBody className="space-y-5">
        <div className="space-y-2">
          <div className="flex items-start gap-2">
            <Checkbox id="checked_agency_inventory" className="mt-0.5" disabled={disabled}
              aria-describedby="checked_agency_inventory_help"
              checked={personChecks.checked_agency_inventory}
              onChange={(e) => savePersonCheck('checked_agency_inventory', e.target.checked)} />
            <div className="text-sm text-gray-700">
              <label htmlFor="checked_agency_inventory">I checked agency inventory</label>
              <p id="checked_agency_inventory_help" className="text-xs text-gray-500">
                Ask your property office whether the item is already in stock.
              </p>
            </div>
          </div>
          <div className="flex items-start gap-2">
            <Checkbox id="checked_excess_property" className="mt-0.5" disabled={disabled}
              aria-describedby="checked_excess_property_help"
              checked={personChecks.checked_excess_property}
              onChange={(e) => savePersonCheck('checked_excess_property', e.target.checked)} />
            <div className="text-sm text-gray-700">
              <label htmlFor="checked_excess_property">I checked excess property (GSAXcess)</label>
              <p id="checked_excess_property_help" className="text-xs">
                <a className="text-noaa-blue hover:underline" href="https://gsaxcess.gov"
                  target="_blank" rel="noreferrer">Search GSAXcess</a>
              </p>
            </div>
          </div>
        </div>

        <ClassificationCodes intakeId={intakeId} intake={intake} disabled={disabled} />

        {query.isPending && <Spinner />}
        {query.error && !sourcing && (
          <p className="text-sm text-red-700" role="alert">Couldn't load the sourcing checks.</p>
        )}

        {sourcing && !sourcing.sam_configured && (
          <p className="text-sm text-gray-500">
            SAM lookups are not set up. Check at{' '}
            <a className="text-noaa-blue hover:underline" href="https://sam.gov" target="_blank" rel="noreferrer">sam.gov</a>.
          </p>
        )}

        {sourcing && sourcing.entries.length > 0 && (
          <div className="space-y-2">
            {compact && (
              <Button type="button" variant="secondary" size="sm" aria-expanded={showDetails}
                onClick={() => setShowDetails((v) => !v)}>
                {showDetails ? 'Hide details' : 'Show details'}
              </Button>
            )}
            {showDetails && (
              <ul className="divide-y divide-gray-100">
                {sourcing.entries.map((entry) => (
                  <EntryRow key={entry.id} entry={entry} disabled={disabled} mutations={mutations} />
                ))}
              </ul>
            )}
            <Button type="button" variant="secondary" size="sm" disabled={disabled || running || mutations.run.isPending}
              onClick={() => mutations.run.mutate({ force: true })}>
              Check again
            </Button>
          </div>
        )}

        {actionFailed && (
          <p className="text-sm text-red-700" role="alert">That didn't go through. Try again.</p>
        )}

        {sourcing && sourcing.warnings.length > 0 && (
          <div className="text-sm">
            <div className="flex items-center gap-2 text-amber-700 font-medium mb-1">
              <AlertTriangle className="h-4 w-4" aria-hidden /> Warnings
            </div>
            <ul className="list-disc list-inside text-gray-700 space-y-1">
              {sourcing.warnings.map((w) => <li key={w} className="break-words">{w}</li>)}
            </ul>
          </div>
        )}
      </CardBody>
    </Card>
  );
}

type Mutations = ReturnType<typeof useSourcingMutations>;

function EntryRow({ entry, disabled, mutations }: {
  entry: SourcingEntry; disabled?: boolean; mutations: Mutations;
}) {
  const key: SourcingCheckKey = entry.subject === 'vendor' ? 'sam_vendor' : 'sam_manufacturer';
  const check = entry.checks[key];
  if (!check) return null;
  const summary = samSummary(check);
  const title = entry.subject === 'vendor' ? `Vendor: ${entry.vendor_name}` : entry.item[0];
  return (
    <li className="py-2 space-y-1" data-entry={entry.id}>
      <div className="text-sm font-medium text-gray-900 break-words">{title}</div>
      {entry.subject === 'line' && entry.item[2] && (
        <div className="text-xs text-gray-500 break-words">Manufacturer: {entry.item[2]}</div>
      )}
      <div className="flex items-start gap-2 text-sm text-gray-700">
        <span className="mt-0.5">{TONE_ICON[summary.tone]}</span>
        <span className="break-words min-w-0">{summary.text}</span>
      </div>
      <DecisionControls entryId={entry.id} check={check} checkKey={key} disabled={disabled} mutations={mutations} />
    </li>
  );
}

function DecisionControls({ entryId, check, checkKey, disabled, mutations }: {
  entryId: string; check: SourcingCheck; checkKey: SourcingCheckKey; disabled?: boolean; mutations: Mutations;
}) {
  const [choice, setChoice] = useState<string>('');
  const [comment, setComment] = useState('');
  const busy = disabled || mutations.setDecision.isPending || mutations.clearDecision.isPending;
  if (check.status !== 'done' || !check.sam) return null;

  if (check.decision) {
    return (
      <Button type="button" variant="secondary" size="sm" disabled={busy}
        onClick={() => mutations.clearDecision.mutate({ entryId, check: checkKey })}>
        Change
      </Button>
    );
  }
  if (check.sam.match === 'ambiguous') {
    const name = `pick-${entryId}-${checkKey}`;
    return (
      <fieldset className="space-y-1">
        <legend className="text-xs text-gray-500">Which registration is it?</legend>
        {check.sam.candidates.map((c) => (
          <label key={c.uei} className="flex items-start gap-2 text-sm break-words">
            <input type="radio" name={name} value={c.uei} checked={choice === c.uei}
              className="mt-1" disabled={busy} onChange={() => setChoice(c.uei)} />
            <span className="min-w-0 break-words">{c.legal_name} (UEI {c.uei})</span>
          </label>
        ))}
        <label className="flex items-start gap-2 text-sm">
          <input type="radio" name={name} value="none" checked={choice === 'none'}
            className="mt-1" disabled={busy} onChange={() => setChoice('none')} />
          None of these
        </label>
        <Button type="button" size="sm" disabled={busy || !choice}
          onClick={() => mutations.setDecision.mutate({
            entryId, check: checkKey, body: { kind: 'sam_pick', uei: choice === 'none' ? null : choice },
          })}>
          Save choice
        </Button>
      </fieldset>
    );
  }
  if (check.sam.match === 'not_found') {
    return (
      <div className="flex items-center gap-2">
        <Input aria-label="Comment (optional)" placeholder="Comment (optional)" value={comment}
          disabled={busy} onChange={(e) => setComment(e.target.value)} />
        <Button type="button" variant="secondary" size="sm" disabled={busy}
          onClick={() => mutations.setDecision.mutate({
            entryId, check: checkKey, body: { kind: 'noted', comment: comment.trim() || null },
          })}>
          Noted
        </Button>
      </div>
    );
  }
  return null;
}
