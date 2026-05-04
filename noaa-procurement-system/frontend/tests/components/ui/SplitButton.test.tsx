import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { SplitButton } from '@/components/ui/SplitButton';

describe('SplitButton', () => {
  it('fires the primary action when the primary button is clicked', async () => {
    const onPrimary = vi.fn();
    render(
      <SplitButton
        primary={{ label: 'Quick start', onClick: onPrimary }}
        items={[{ label: 'Full wizard', onClick: () => {} }]}
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: /quick start/i }));
    expect(onPrimary).toHaveBeenCalledOnce();
  });

  it('opens the dropdown on chevron click and shows items', async () => {
    render(
      <SplitButton
        primary={{ label: 'Quick start', onClick: () => {} }}
        items={[{ label: 'Full wizard', onClick: () => {} }]}
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: /more options/i }));
    expect(screen.getByRole('menuitem', { name: /full wizard/i })).toBeVisible();
  });

  it('fires the item action and closes the dropdown when an item is clicked', async () => {
    const onItem = vi.fn();
    render(
      <SplitButton
        primary={{ label: 'Quick start', onClick: () => {} }}
        items={[{ label: 'Full wizard', onClick: onItem }]}
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: /more options/i }));
    await userEvent.click(screen.getByRole('menuitem', { name: /full wizard/i }));
    expect(onItem).toHaveBeenCalledOnce();
    expect(screen.queryByRole('menuitem', { name: /full wizard/i })).not.toBeInTheDocument();
  });

  it('closes the dropdown on Escape', async () => {
    render(
      <SplitButton
        primary={{ label: 'Quick start', onClick: () => {} }}
        items={[{ label: 'Full wizard', onClick: () => {} }]}
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: /more options/i }));
    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('menuitem')).not.toBeInTheDocument();
  });

  it('arrow keys navigate items inside the dropdown', async () => {
    render(
      <SplitButton
        primary={{ label: 'Quick start', onClick: () => {} }}
        items={[
          { label: 'Full wizard', onClick: () => {} },
          { label: 'Settings', onClick: () => {} },
        ]}
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: /more options/i }));
    // First item gets focus on open
    expect(screen.getByRole('menuitem', { name: /full wizard/i })).toHaveFocus();
    // ArrowDown moves to second
    await userEvent.keyboard('{ArrowDown}');
    expect(screen.getByRole('menuitem', { name: /settings/i })).toHaveFocus();
    // ArrowDown wraps to first
    await userEvent.keyboard('{ArrowDown}');
    expect(screen.getByRole('menuitem', { name: /full wizard/i })).toHaveFocus();
    // ArrowUp wraps to last
    await userEvent.keyboard('{ArrowUp}');
    expect(screen.getByRole('menuitem', { name: /settings/i })).toHaveFocus();
  });

  it('disables both buttons when disabled prop is true', () => {
    render(
      <SplitButton
        primary={{ label: 'Quick start', onClick: () => {} }}
        items={[{ label: 'Full wizard', onClick: () => {} }]}
        disabled
      />,
    );
    expect(screen.getByRole('button', { name: /quick start/i })).toBeDisabled();
    expect(screen.getByRole('button', { name: /more options/i })).toBeDisabled();
  });
});
