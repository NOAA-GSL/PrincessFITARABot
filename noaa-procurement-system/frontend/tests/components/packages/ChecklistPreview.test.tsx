import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { ChecklistPreview } from '@/components/packages/ChecklistPreview';
import type { ChecklistEntry } from '@/types';

const entry = (over: Partial<ChecklistEntry>): ChecklistEntry => ({
  key: 'igce', title: 'IGCE', source: 'generated', applies: true, status: 'will_generate', ...over,
});

describe('ChecklistPreview', () => {
  it('groups entries by what happens to them', () => {
    render(<ChecklistPreview entries={[
      entry({}),
      entry({ key: 'sole_source', title: 'Sole source justification', applies: false, status: 'not_applicable', reason: 'Not a sole-source procurement' }),
      entry({ key: 'eo_14222', title: 'EO 14222 approval information', source: 'external', status: 'needed' }),
      entry({ key: 'other', title: 'Other Procurement Information', source: 'external', status: 'provided', note: 'Sent' }),
    ]} isLoading={false} error={null} />);
    expect(screen.getByText('Will be generated').nextElementSibling).toHaveTextContent('IGCE');
    expect(screen.getByText('You will need to provide').nextElementSibling).toHaveTextContent('EO 14222 approval information');
    expect(screen.getByText('Other Procurement Information')).toHaveTextContent(/provided/i);
    expect(screen.getByText(/Not a sole-source procurement/)).toBeInTheDocument();
  });

  it('shows loading and error states', () => {
    const { rerender } = render(<ChecklistPreview entries={undefined} isLoading error={null} />);
    expect(screen.getByText(/working out which documents apply/i)).toBeInTheDocument();
    rerender(<ChecklistPreview entries={undefined} isLoading={false} error={new Error('x')} />);
    expect(screen.getByText(/couldn't load the checklist/i)).toBeInTheDocument();
  });
});
