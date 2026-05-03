import { clsx } from 'clsx';
import type { PackageStatus } from '@/types';

const ALL: { value: PackageStatus; label: string }[] = [
  { value: 'pending', label: 'Pending' },
  { value: 'generating', label: 'Generating' },
  { value: 'completed', label: 'Completed' },
  { value: 'validated', label: 'Validated' },
  { value: 'failed', label: 'Failed' },
];

interface Props {
  selected: Set<PackageStatus>;
  onChange: (next: Set<PackageStatus>) => void;
}

export function StatusFilterChips({ selected, onChange }: Props) {
  function toggle(value: PackageStatus) {
    const next = new Set(selected);
    if (next.has(value)) next.delete(value);
    else next.add(value);
    onChange(next);
  }

  return (
    <div className="flex flex-wrap gap-2" role="group" aria-label="Filter by status">
      {ALL.map((s) => {
        const active = selected.has(s.value);
        return (
          <button
            key={s.value}
            type="button"
            aria-pressed={active}
            onClick={() => toggle(s.value)}
            className={clsx(
              'px-3 py-1 text-xs font-medium rounded-full border transition-colors',
              active
                ? 'bg-noaa-blue text-white border-noaa-blue'
                : 'bg-white text-gray-700 border-gray-300 hover:bg-gray-50',
            )}
          >
            {s.label}
          </button>
        );
      })}
    </div>
  );
}
