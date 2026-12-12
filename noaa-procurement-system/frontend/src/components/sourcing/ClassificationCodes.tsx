import { useEffect, useRef, useState } from 'react';
import { useIsMutating } from '@tanstack/react-query';
import { isAxiosError } from 'axios';
import { X } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { Spinner } from '@/components/ui/Spinner';
import { Input } from '@/components/ui/Input';
import { FormField } from '@/components/ui/FormField';
import { intakeUpdateKey, useUpdateIntake } from '@/hooks/useIntake';
import { useSourcingMutations } from '@/hooks/useSourcing';
import type { IntakeData } from '@/types';

const PSC = /^[A-Za-z0-9]{4}$/;
const NAICS = /^\d{6}$/;
const MAX_SALIENT = 10;
const MAX_SALIENT_LENGTH = 200;
const PSC_ERROR = 'A PSC code is 4 letters or digits, for example 7110 or D302.';
const NAICS_ERROR = 'A NAICS code is 6 digits, for example 334111.';
const NO_LLM = 'No language model is available to suggest codes.';

interface Props {
  intakeId: string;
  intake: IntakeData;
  disabled?: boolean;
  /** A suggestion is being computed in the background. */
  suggestionPending?: boolean;
}

// Enter leaves the field, which saves it; it must not submit an enclosing form.
function blurOnEnter(e: React.KeyboardEvent<HTMLInputElement>) {
  if (e.key === 'Enter') {
    e.preventDefault();
    e.currentTarget.blur();
  }
}

export function ClassificationCodes({ intakeId, intake, disabled, suggestionPending }: Props) {
  const updateIntake = useUpdateIntake(intakeId);
  const { suggestFields } = useSourcingMutations(intakeId);
  const [psc, setPsc] = useState(intake.psc_code ?? '');
  const [naics, setNaics] = useState(intake.naics_code ?? '');
  const [draft, setDraft] = useState('');
  const [errors, setErrors] = useState<{ psc?: string; naics?: string; salient?: string }>({});
  const [suggestError, setSuggestError] = useState<string | null>(null);
  const [nothingSuggested, setNothingSuggested] = useState(false);
  // Local, so an add followed by a remove works from the list just saved.
  const [salient, setSalient] = useState<string[]>(intake.salient_characteristics ?? []);
  // What the backend holds as far as this component knows. `intake` can be a
  // snapshot, so comparing against it would skip a change back to an older value.
  const saved = useRef({ psc_code: intake.psc_code ?? '', naics_code: intake.naics_code ?? '' });
  const savedSalient = useRef<string[]>(intake.salient_characteristics ?? []);
  // The last intake values seen, so only a change in the intake is adopted.
  const seen = useRef({ ...saved.current, salient: savedSalient.current });
  // State, so leaving a field re-runs the adopt effect.
  const [focused, setFocused] = useState<'psc' | 'naics' | null>(null);
  const updating = useIsMutating({ mutationKey: intakeUpdateKey(intakeId) }) > 0;

  // Codes can arrive from the server (suggested in the background). Adopt them
  // unless the person has unsaved edits, an update is in flight, or they are typing.
  useEffect(() => {
    if (updating) return;
    const nextPsc = intake.psc_code ?? '';
    if (nextPsc !== seen.current.psc_code && focused !== 'psc') {
      seen.current.psc_code = nextPsc;
      if (psc === saved.current.psc_code) {
        saved.current.psc_code = nextPsc;
        setPsc(nextPsc);
      }
    }
    const nextNaics = intake.naics_code ?? '';
    if (nextNaics !== seen.current.naics_code && focused !== 'naics') {
      seen.current.naics_code = nextNaics;
      if (naics === saved.current.naics_code) {
        saved.current.naics_code = nextNaics;
        setNaics(nextNaics);
      }
    }
    const nextSalient = intake.salient_characteristics ?? [];
    if (JSON.stringify(nextSalient) !== JSON.stringify(seen.current.salient)) {
      seen.current.salient = nextSalient;
      if (JSON.stringify(salient) === JSON.stringify(savedSalient.current)) {
        savedSalient.current = nextSalient;
        setSalient(nextSalient);
      }
    }
  }, [updating, focused, intake.psc_code, intake.naics_code, intake.salient_characteristics, psc, naics, salient]);

  /** Whether the update was saved. A failure is reported by the global toast. */
  async function save(update: Partial<IntakeData>): Promise<boolean> {
    try {
      await updateIntake.mutateAsync(update);
      return true;
    } catch {
      return false;
    }
  }

  function saveCode(field: 'psc_code' | 'naics_code', raw: string) {
    const value = raw.trim();
    const pattern = field === 'psc_code' ? PSC : NAICS;
    const key = field === 'psc_code' ? 'psc' : 'naics';
    if (value && !pattern.test(value)) {
      setErrors((e) => ({ ...e, [key]: field === 'psc_code' ? PSC_ERROR : NAICS_ERROR }));
      return;
    }
    setErrors((e) => ({ ...e, [key]: undefined }));
    const normalised = field === 'psc_code' ? value.toUpperCase() : value;
    const setLocal = field === 'psc_code' ? setPsc : setNaics;
    setLocal(normalised);
    // Sending an unchanged code would clear its suggestion reason on the backend.
    const previous = saved.current[field];
    if (normalised === previous) return;
    saved.current[field] = normalised;
    void save({ [field]: normalised || null, [`${field}_reason`]: null }).then((ok) => {
      if (ok) return;
      saved.current[field] = previous;
      setLocal(previous);
    });
  }

  function saveSalient(next: string[]) {
    const previous = savedSalient.current;
    savedSalient.current = next;
    setSalient(next);
    void save({ salient_characteristics: next.length ? next : null, salient_characteristics_reason: null })
      .then((ok) => {
        if (ok) return;
        savedSalient.current = previous;
        setSalient(previous);
      });
  }

  function addSalient() {
    const value = draft.trim();
    if (!value) return;
    if (value.length > MAX_SALIENT_LENGTH) {
      setErrors((e) => ({ ...e, salient: `Each one is at most ${MAX_SALIENT_LENGTH} characters.` }));
      return;
    }
    if (salient.length >= MAX_SALIENT) {
      setErrors((e) => ({ ...e, salient: `At most ${MAX_SALIENT} salient characteristics.` }));
      return;
    }
    setErrors((e) => ({ ...e, salient: undefined }));
    setDraft('');
    saveSalient([...salient, value]);
  }

  async function suggest() {
    setSuggestError(null);
    setNothingSuggested(false);
    try {
      const updated = await suggestFields.mutateAsync();
      const nextPsc = updated.data.psc_code ?? '';
      const nextNaics = updated.data.naics_code ?? '';
      const nextSalient = updated.data.salient_characteristics ?? [];
      saved.current = { psc_code: nextPsc, naics_code: nextNaics };
      savedSalient.current = nextSalient;
      seen.current = { ...saved.current, salient: nextSalient };
      setPsc(nextPsc);
      setNaics(nextNaics);
      setSalient(nextSalient);
      setNothingSuggested(!nextPsc && !nextNaics && nextSalient.length === 0);
    } catch (err) {
      setSuggestError(isAxiosError(err) && err.response?.status === 503 ? NO_LLM : 'Could not suggest codes.');
    }
  }

  // A reason belongs to the value it was given for; once the person edits, it no longer applies.
  const pscReason = intake.psc_code_reason && psc.trim().toUpperCase() === (intake.psc_code ?? '')
    ? intake.psc_code_reason : null;
  const naicsReason = intake.naics_code_reason && naics.trim() === (intake.naics_code ?? '')
    ? intake.naics_code_reason : null;
  const salientReason = intake.salient_characteristics_reason
    && JSON.stringify(salient) === JSON.stringify(intake.salient_characteristics ?? [])
    ? intake.salient_characteristics_reason : null;

  const allEmpty = !psc.trim() && !naics.trim() && salient.length === 0;

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-4">
        <FormField label="PSC" htmlFor="psc_code" error={errors.psc}>
          <Input id="psc_code" value={psc} disabled={disabled} hasError={!!errors.psc}
            aria-invalid={!!errors.psc}
            aria-describedby={pscReason ? 'psc_code_reason' : undefined}
            onChange={(e) => setPsc(e.target.value)} onKeyDown={blurOnEnter} onFocus={() => setFocused('psc')}
            onBlur={() => { setFocused(null); saveCode('psc_code', psc); }} />
          {pscReason && <p id="psc_code_reason" className="text-xs text-gray-500">{pscReason}</p>}
        </FormField>
        <FormField label="NAICS" htmlFor="naics_code" error={errors.naics}>
          <Input id="naics_code" value={naics} disabled={disabled} hasError={!!errors.naics}
            aria-invalid={!!errors.naics}
            aria-describedby={naicsReason ? 'naics_code_reason' : undefined}
            onChange={(e) => setNaics(e.target.value)} onKeyDown={blurOnEnter} onFocus={() => setFocused('naics')}
            onBlur={() => { setFocused(null); saveCode('naics_code', naics); }} />
          {naicsReason && <p id="naics_code_reason" className="text-xs text-gray-500">{naicsReason}</p>}
        </FormField>
      </div>

      <FormField label="Salient characteristics" htmlFor="salient_draft" error={errors.salient}>
        {salient.length > 0 && (
          <ul className="flex flex-wrap gap-2 mb-2" aria-label="Salient characteristics">
            {salient.map((item, index) => (
              <li key={`${item}-${index}`}
                className="inline-flex items-center gap-1 rounded bg-gray-100 px-2 py-0.5 text-sm break-words">
                {item}
                <button type="button" disabled={disabled} aria-label={`Remove ${item}`}
                  onClick={() => saveSalient(salient.filter((_, i) => i !== index))}>
                  <X className="h-3 w-3" aria-hidden />
                </button>
              </li>
            ))}
          </ul>
        )}
        <div className="flex gap-2">
          <Input id="salient_draft" aria-label="Add a salient characteristic" value={draft} disabled={disabled}
            aria-invalid={!!errors.salient}
            aria-describedby={salientReason ? 'salient_reason' : undefined}
            placeholder="e.g. 1500 VA capacity"
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addSalient(); } }} />
          <Button type="button" variant="secondary" size="sm" disabled={disabled} onClick={addSalient}>Add</Button>
        </div>
        {salientReason && <p id="salient_reason" className="text-xs text-gray-500">{salientReason}</p>}
      </FormField>

      {allEmpty && suggestionPending && (
        <p className="flex items-center gap-2 text-sm text-gray-500" role="status">
          <Spinner className="h-4 w-4" /> Suggesting codes…
        </p>
      )}
      {allEmpty && !suggestionPending && (
        <div className="flex items-center gap-3">
          <Button type="button" variant="secondary" size="sm" disabled={disabled || suggestFields.isPending}
            onClick={suggest}>
            Suggest codes
          </Button>
          {nothingSuggested && !suggestError && (
            <p className="text-sm text-gray-500" role="status">No codes could be suggested. Enter them by hand.</p>
          )}
          {suggestError && <p className="text-sm text-red-700" role="alert">{suggestError}</p>}
        </div>
      )}
    </div>
  );
}
