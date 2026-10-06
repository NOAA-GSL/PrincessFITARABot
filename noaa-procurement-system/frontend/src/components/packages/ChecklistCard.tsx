// The Requirements Package Checklist for one package: what was generated,
// what does not apply, and the outside items the person has to provide.
import { useState } from 'react';
import { AlertTriangle, CheckCircle2, Circle, MinusCircle } from 'lucide-react';
import { Card, CardBody, CardHeader, CardTitle } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { useSetChecklistProvided } from '@/hooks/useIntake';
import { formatDate } from '@/lib/format';
import { toast } from '@/lib/toast';
import type { ChecklistEntry } from '@/types';

interface Props {
  intakeId: string;
  checklist: ChecklistEntry[] | null | undefined;
}

export function ChecklistCard({ intakeId, checklist }: Props) {
  return (
    <Card>
      <CardHeader><CardTitle>Requirements Package Checklist</CardTitle></CardHeader>
      <CardBody>
        {!checklist ? (
          <p className="text-sm text-gray-500">Checklist was not recorded for this package. It was generated before the checklist existed.</p>
        ) : (
          <ul className="divide-y divide-gray-100">
            {checklist.map((e) => <Row key={e.key} entry={e} intakeId={intakeId} />)}
          </ul>
        )}
      </CardBody>
    </Card>
  );
}

function Row({ entry, intakeId }: { entry: ChecklistEntry; intakeId: string }) {
  const setProvided = useSetChecklistProvided(intakeId);
  const [editing, setEditing] = useState(false);
  const [note, setNote] = useState('');

  // The row shows the status the server sent, so a failed save never looks ticked.
  async function save(provided: boolean) {
    try {
      await setProvided.mutateAsync({ key: entry.key, provided, note: provided ? note.trim() || null : null });
      setEditing(false);
      setNote('');
    } catch {
      toast.error("Couldn't update the checklist");
    }
  }

  return (
    <li className="flex items-start gap-3 py-2 text-sm">
      <StatusIcon status={entry.status} />
      <div className="flex-1 min-w-0">
        <div className="font-medium text-gray-900">{entry.title}</div>
        {entry.status === 'generated' && <div className="text-xs text-gray-500">Generated</div>}
        {/* Left from the preview while generation is running, or when it stopped part-way. */}
        {entry.status === 'will_generate' && <div className="text-xs text-gray-500">Not generated yet</div>}
        {entry.status === 'not_applicable' && <div className="text-xs text-gray-500">Not applicable{entry.reason ? `: ${entry.reason}` : ''}</div>}
        {entry.status === 'missing' && <div className="text-xs text-red-700">Not generated. Retry the package or add the document by hand.</div>}
        {entry.status === 'needed' && <div className="text-xs text-gray-500">Needed{entry.reason ? `: ${entry.reason}` : ''}</div>}
        {entry.status === 'provided' && (
          <div className="text-xs text-gray-500">
            Provided{entry.provided_at ? ` ${formatDate(entry.provided_at)}` : ''}{entry.note ? `: ${entry.note}` : ''}
          </div>
        )}
        {editing && (
          <div className="mt-2 flex items-end gap-2">
            <label className="flex-1 text-xs text-gray-600">
              Note (optional)
              <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Where it is, or who has it" />
            </label>
            <Button size="sm" onClick={() => save(true)} disabled={setProvided.isPending}>Save</Button>
            <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>Cancel</Button>
          </div>
        )}
      </div>
      <div className="shrink-0">
        {entry.status === 'generated' && entry.download_url && (
          <a href={entry.download_url} className="text-noaa-blue hover:underline" aria-label={`Download ${entry.title}`}>Download</a>
        )}
        {entry.status === 'needed' && !editing && (
          <Button size="sm" variant="secondary" onClick={() => setEditing(true)} aria-label={`Mark provided: ${entry.title}`}>Mark provided</Button>
        )}
        {entry.status === 'provided' && (
          <Button size="sm" variant="ghost" onClick={() => save(false)} disabled={setProvided.isPending} aria-label={`Undo provided: ${entry.title}`}>Undo</Button>
        )}
      </div>
    </li>
  );
}

function StatusIcon({ status }: { status: ChecklistEntry['status'] }) {
  const cls = 'h-4 w-4 mt-0.5 shrink-0';
  switch (status) {
    case 'generated':
    case 'provided':
      return <CheckCircle2 className={`${cls} text-green-600`} aria-hidden />;
    case 'missing':
      return <AlertTriangle className={`${cls} text-red-600`} aria-hidden />;
    case 'not_applicable':
      return <MinusCircle className={`${cls} text-gray-400`} aria-hidden />;
    default:
      return <Circle className={`${cls} text-amber-500`} aria-hidden />;
  }
}
