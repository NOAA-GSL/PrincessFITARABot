// What the Requirements Package Checklist says will happen when this intake
// is generated. Shared by the wizard's Generate step and quick-start's review.
import { CheckCircle2, Circle, MinusCircle } from 'lucide-react';
import type { ChecklistEntry } from '@/types';

interface Props {
  entries: ChecklistEntry[] | undefined;
  isLoading: boolean;
  /** Not read: a failed first load has no entries, and a failed refetch keeps the list. */
  error: unknown;
}

export function ChecklistPreview({ entries, isLoading }: Props) {
  if (isLoading) return <p className="text-sm text-gray-500" role="status">Working out which documents apply…</p>;
  if (!entries?.length) return <p className="text-sm text-red-700" role="alert">Couldn't load the checklist. Generate still works.</p>;

  const generated = entries.filter((e) => e.status === 'will_generate');
  const outside = entries.filter((e) => e.status === 'needed' || e.status === 'provided');
  const notApplicable = entries.filter((e) => e.status === 'not_applicable');

  return (
    <div className="space-y-4 text-sm">
      <Group title="Will be generated" entries={generated} render={(e) => (
        <><CheckCircle2 className="h-4 w-4 text-green-600 shrink-0" aria-hidden /><span>{e.title}</span></>
      )} />
      <Group title="You will need to provide" entries={outside} render={(e) => (
        <>
          {e.status === 'provided'
            ? <CheckCircle2 className="h-4 w-4 text-green-600 shrink-0" aria-hidden />
            : <Circle className="h-4 w-4 text-amber-500 shrink-0" aria-hidden />}
          <span>
            {e.title}
            {e.status === 'provided' && <span className="text-gray-500"> (provided{e.note ? `: ${e.note}` : ''})</span>}
            {e.reason && e.status !== 'provided' && <span className="block text-xs text-gray-500">{e.reason}</span>}
          </span>
        </>
      )} />
      <Group title="Not applicable" entries={notApplicable} muted render={(e) => (
        <><MinusCircle className="h-4 w-4 text-gray-400 shrink-0" aria-hidden /><span>{e.title}{e.reason ? ` — ${e.reason}` : ''}</span></>
      )} />
    </div>
  );
}

function Group({ title, entries, muted, render }: {
  title: string; entries: ChecklistEntry[]; muted?: boolean; render: (e: ChecklistEntry) => React.ReactNode;
}) {
  if (entries.length === 0) return null;
  return (
    <div>
      <h3 className="text-xs font-semibold uppercase mb-1 text-gray-500">{title}</h3>
      <ul className={`space-y-1 ${muted ? 'text-gray-500' : 'text-gray-900'}`}>
        {entries.map((e) => <li key={e.key} className="flex items-start gap-2">{render(e)}</li>)}
      </ul>
    </div>
  );
}
