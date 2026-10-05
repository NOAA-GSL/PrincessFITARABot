import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QuickStartProgress } from '@/components/quickstart/QuickStartProgress';

describe('QuickStartProgress — research step', () => {
  it('lists the research step only when research will run', () => {
    const { rerender } = render(<QuickStartProgress current="analyze" />);
    expect(screen.queryByText('Researching prices')).not.toBeInTheDocument();
    rerender(<QuickStartProgress current="analyze" showResearch />);
    expect(screen.getByText('Researching prices')).toBeInTheDocument();
  });

  it('explains the wait while researching, in a live region', () => {
    render(<QuickStartProgress current="research" showResearch />);
    expect(screen.getByRole('status')).toHaveTextContent(/looking up independent prices for each item/i);
  });
});
