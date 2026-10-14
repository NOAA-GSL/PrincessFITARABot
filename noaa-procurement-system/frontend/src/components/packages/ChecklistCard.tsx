// The Requirements Package Checklist for one package: what was generated,
// what does not apply, and the outside items the person has to provide.
import { useEffect, useRef, useState } from 'react';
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
  /** False once the intake is gone: ticks are saved on the intake. */
  canTick: boolean;
  onDownload: (url: string) => void;
}

export function ChecklistCard({ intakeId, checklist, canTick, onDownload }: Props) {
  return (
    <Card>
      <CardHeader><CardTitle>Requirements Package Checklist</CardTitle></CardHeader>
      <CardBody>
        {!checklist ? (
          <p className="text-sm text-gray-500">Checklist was not recorded for this package. It was generated before the checklist existed.</p>
        ) : (
          <>
            {!canTick && <p className="mb-2 text-sm text-gray-500">The intake for this package was deleted, so items can no longer be marked.</p>}
            <ul className="divide-y divide-gray-100">
              {checklist.map((e) => <Row key={e.key} entry={e} intakeId={intakeId} canTick={canTick} onDownload={onDownload} />)}
            </ul>
          </>
        )}
      </CardBody>
    </Card>
  );
}

interface RowProps extends Pick<Props, 'intakeId' | 'canTick' | 'onDownload'> {
  entry: ChecklistEntry;
}

function Row({ entry, intakeId, canTick, onDownload }: RowProps) {
  const setProvided = useSetChecklistProvided(intakeId);
  const [editing, setEditing] = useState(false);
  const [note, setNote] = useState('');
  const showEditor = entry.status === 'needed' && editing;
  const noteRef = useRef<HTMLInputElement>(null);
  const actionRef = useRef<HTMLButtonElement>(null);
  const editorWasOpen = useRef(false);

  // Focus goes into the note when the editor opens and, when it closes, back
  // to the row's button unless the person has already moved somewhere else.
  useEffect(() => {
    if (showEditor) noteRef.current?.focus();
    else if (editorWasOpen.current && document.activeElement === document.body) actionRef.current?.focus();
    editorWasOpen.current = showEditor;
  }, [showEditor]);

  // The row shows the status the server sent, so a failed save never looks ticked.
  async function save(provided: boolean) {
    try {
      await setProvided.mutateAsync({ key: entry.key, provided, note: provided ? note.trim() || null : null });
      closeEditor();
      toast.success(provided ? 'Marked provided' : 'Mark removed');
    } catch {
      /* toast handled globally; the editor stays open with the note */
    }
  }

  function closeEditor() {
    setEditing(false);
    setNote('');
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
        {entry.status === 'missing' && <div className="text-xs text-red-700">Not generated. Open the intake and generate the package again.</div>}
        {entry.status === 'needed' && <div className="text-xs text-gray-500">Needed{entry.reason ? `: ${entry.reason}` : ''}</div>}
        {entry.status === 'provided' && (
          <div className="text-xs text-gray-500 break-words">
            Provided{entry.provided_at ? ` ${formatDate(entry.provided_at)}` : ''}{entry.note ? `: ${entry.note}` : ''}
          </div>
        )}
        {showEditor && (
          <form className="mt-2 flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); save(true); }}>
            <label className="flex-1 text-xs text-gray-600">
              Note (optional)
              <Input
                ref={noteRef}
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="Where it is, or who has it"
                aria-label={`Note for ${entry.title} (optional)`}
              />
            </label>
            <Button type="submit" size="sm" disabled={setProvided.isPending} aria-label={`Save: ${entry.title}`}>Save</Button>
            <Button type="button" size="sm" variant="ghost" onClick={closeEditor} disabled={setProvided.isPending} aria-label={`Cancel: ${entry.title}`}>Cancel</Button>
          </form>
        )}
      </div>
      <div className="shrink-0">
        {entry.status === 'generated' && entry.download_url && (
          <Button size="sm" variant="ghost" onClick={() => onDownload(entry.download_url!)} aria-label={`Download ${entry.document_name || entry.title}`}>Download</Button>
        )}
        {/* Both buttons share one slot, so the element keeps focus when the status changes under it. */}
        {canTick && !showEditor && (entry.status === 'needed' || entry.status === 'provided') && (
          entry.status === 'needed' ? (
            <Button ref={actionRef} size="sm" variant="secondary" onClick={() => setEditing(true)} aria-label={`Mark provided: ${entry.title}`}>Mark provided</Button>
          ) : (
            <Button ref={actionRef} size="sm" variant="ghost" onClick={() => save(false)} disabled={setProvided.isPending} aria-label={`Undo provided: ${entry.title}`}>Undo</Button>
          )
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
