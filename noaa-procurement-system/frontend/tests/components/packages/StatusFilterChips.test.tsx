import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { StatusFilterChips } from '@/components/packages/StatusFilterChips';
import type { PackageStatus } from '@/types';

describe('StatusFilterChips', () => {
  it('renders a chip per status with active styling', () => {
    render(<StatusFilterChips selected={new Set(['completed'])} onChange={() => {}} />);
    const completed = screen.getByRole('button', { name: /completed/i });
    expect(completed).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: /failed/i })).toHaveAttribute('aria-pressed', 'false');
  });

  it('toggles a status on click', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const initial = new Set<PackageStatus>(['completed']);
    render(<StatusFilterChips selected={initial} onChange={onChange} />);

    await user.click(screen.getByRole('button', { name: /failed/i }));
    expect(onChange).toHaveBeenCalledTimes(1);
    const next = onChange.mock.calls[0][0] as Set<PackageStatus>;
    expect(next.has('failed')).toBe(true);
    expect(next.has('completed')).toBe(true);
  });

  it('removes a selected status when clicked again', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<StatusFilterChips selected={new Set(['completed'])} onChange={onChange} />);
    await user.click(screen.getByRole('button', { name: /completed/i }));
    const next = onChange.mock.calls[0][0] as Set<PackageStatus>;
    expect(next.has('completed')).toBe(false);
  });
});
