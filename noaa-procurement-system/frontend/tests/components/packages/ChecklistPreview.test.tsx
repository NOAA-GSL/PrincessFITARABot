import { describe, expect, it } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { ChecklistPreview } from '@/components/packages/ChecklistPreview';
import type { ChecklistEntry } from '@/types';

const entry = (over: Partial<ChecklistEntry>): ChecklistEntry => ({
  key: 'igce', title: 'IGCE', source: 'generated', applies: true, status: 'will_generate', ...over,
});

const entries = [
  entry({}),
  entry({ key: 'sole_source', title: 'Sole source justification', applies: false, status: 'not_applicable', reason: 'Not a sole-source procurement' }),
  entry({ key: 'eo_14222', title: 'EO 14222 approval information', source: 'external', status: 'needed', reason: 'Required above the threshold' }),
  entry({ key: 'other', title: 'Other Procurement Information', source: 'external', status: 'provided', note: 'Sent', reason: 'Always required' }),
];

// A group is its title and the list under it.
const group = (title: string) => within(screen.getByRole('heading', { level: 3, name: title }).parentElement!);

describe('ChecklistPreview', () => {
  it('groups entries by what happens to them', () => {
    render(<ChecklistPreview entries={entries} isLoading={false} error={null} />);

    const generated = group('Will be generated').getAllByRole('listitem');
    expect(generated).toHaveLength(1);
    expect(generated[0]).toHaveTextContent(/^IGCE$/);

    const outside = group('You will need to provide').getAllByRole('listitem');
    expect(outside).toHaveLength(2);
    // A needed item says why it is needed; a provided one shows its note instead.
    expect(outside[0]).toHaveTextContent(/^EO 14222 approval informationRequired above the threshold$/);
    expect(outside[1]).toHaveTextContent(/^Other Procurement Information \(provided: Sent\)$/);

    const notApplicable = group('Not applicable').getAllByRole('listitem');
    expect(notApplicable).toHaveLength(1);
    expect(notApplicable[0]).toHaveTextContent(/^Sole source justification — Not a sole-source procurement$/);
  });

  it('shows loading and error states', () => {
    const { rerender } = render(<ChecklistPreview entries={undefined} isLoading error={null} />);
    expect(screen.getByRole('status')).toHaveTextContent(/working out which documents apply/i);
    rerender(<ChecklistPreview entries={undefined} isLoading={false} error={new Error('x')} />);
    expect(screen.getByRole('alert')).toHaveTextContent(/couldn't load the checklist/i);
  });

  it('says the checklist is unavailable when there are no entries', () => {
    render(<ChecklistPreview entries={[]} isLoading={false} error={null} />);
    expect(screen.getByRole('alert')).toHaveTextContent(/couldn't load the checklist/i);
  });

  it('keeps a loaded list when a later refetch fails', () => {
    render(<ChecklistPreview entries={entries} isLoading={false} error={new Error('x')} />);
    expect(group('Will be generated').getByText('IGCE')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
