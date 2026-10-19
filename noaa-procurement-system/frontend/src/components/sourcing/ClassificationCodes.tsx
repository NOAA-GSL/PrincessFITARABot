import { useRef, useState } from 'react';
import { isAxiosError } from 'axios';
import { X } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { FormField } from '@/components/ui/FormField';
import { useUpdateIntake } from '@/hooks/useIntake';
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
}

export function ClassificationCodes({ intakeId, intake, disabled }: Props) {
  const updateIntake = useUpdateIntake(intakeId);
  const { suggestFields } = useSourcingMutations(intakeId);
  const [psc, setPsc] = useState(intake.psc_code ?? '');
  const [naics, setNaics] = useState(intake.naics_code ?? '');
  const [draft, setDraft] = useState('');
  const [errors, setErrors] = useState<{ psc?: string; naics?: string; salient?: string }>({});
  const [suggestError, setSuggestError] = useState<string | null>(null);
  // Local, so an add followed by a remove works from the list just saved.
  const [salient, setSalient] = useState<string[]>(intake.salient_characteristics ?? []);
  // What the backend holds as far as this component knows. `intake` can be a
  // snapshot, so comparing against it would skip a change back to an older value.
  const saved = useRef({ psc_code: intake.psc_code ?? '', naics_code: intake.naics_code ?? '' });

  async function save(update: Partial<IntakeData>) {
    try {
      await updateIntake.mutateAsync(update);
    } catch {
      /* toast handled globally */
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
    (field === 'psc_code' ? setPsc : setNaics)(normalised);
    // Sending an unchanged code would clear its suggestion reason on the backend.
    if (normalised === saved.current[field]) return;
    saved.current[field] = normalised;
    save({ [field]: normalised || null, [`${field}_reason`]: null });
  }

  function saveSalient(next: string[]) {
    setSalient(next);
    save({ salient_characteristics: next.length ? next : null, salient_characteristics_reason: null });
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
    try {
      const updated = await suggestFields.mutateAsync();
      const nextPsc = updated.data.psc_code ?? '';
      const nextNaics = updated.data.naics_code ?? '';
      saved.current = { psc_code: nextPsc, naics_code: nextNaics };
      setPsc(nextPsc);
      setNaics(nextNaics);
      setSalient(updated.data.salient_characteristics ?? []);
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
            onChange={(e) => setPsc(e.target.value)} onBlur={() => saveCode('psc_code', psc)} />
          {pscReason && <p id="psc_code_reason" className="text-xs text-gray-500">{pscReason}</p>}
        </FormField>
        <FormField label="NAICS" htmlFor="naics_code" error={errors.naics}>
          <Input id="naics_code" value={naics} disabled={disabled} hasError={!!errors.naics}
            aria-invalid={!!errors.naics}
            aria-describedby={naicsReason ? 'naics_code_reason' : undefined}
            onChange={(e) => setNaics(e.target.value)} onBlur={() => saveCode('naics_code', naics)} />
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

      {allEmpty && (
        <div className="flex items-center gap-3">
          <Button type="button" variant="secondary" size="sm" disabled={disabled || suggestFields.isPending}
            onClick={suggest}>
            Suggest codes
          </Button>
          {suggestError && <p className="text-sm text-red-700" role="alert">{suggestError}</p>}
        </div>
      )}
    </div>
  );
}
