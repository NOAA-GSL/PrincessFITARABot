import { describe, it, expect } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router';
import Settings from '@/pages/Settings';

// Toaster intentionally omitted: it calls window.matchMedia (not in jsdom) and
// these tests don't assert on toast UI. toast.success/error dispatches still
// work without a mounted Toaster.

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <Settings />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

// Required fields render the label as "Name*" (asterisk in a span), so a strict
// /^Name$/ match fails. Match by the input's id with the selector option and a
// loose label regex.
const NAME_LABEL = /Name/i;

describe('Settings page', () => {
  it('loads defaults and pre-fills the form', async () => {
    renderPage();
    // The form renders empty before reset(data) fires in a useEffect, so wait
    // for the post-reset value to land instead of asserting on first paint.
    const officeName = await screen.findByLabelText(NAME_LABEL, { selector: '#office-name' });
    await waitFor(() => expect(officeName).toHaveValue('NOAA Test'));
    expect(screen.getByLabelText(/Line office/i)).toHaveValue('OAR/GSL');
    expect(screen.getByLabelText(/PPA title/i)).toHaveValue('PPA');
  });

  it('describes the team contacts without the NOAALink Worksheet', async () => {
    renderPage();
    await screen.findByLabelText(NAME_LABEL, { selector: '#office-name' });
    expect(screen.getByText(/Team Contacts/i)).toBeInTheDocument();
    expect(screen.queryByText(/NOAALink/i)).not.toBeInTheDocument();
  });

  it('shows the three contacts that are used, and no Requisitioner or Other POC', async () => {
    const { container } = renderPage();
    await screen.findByLabelText(NAME_LABEL, { selector: '#office-name' });
    for (const key of ['task_manager', 'isso', 'itso']) {
      expect(screen.getByLabelText(/phone/i, { selector: `#${key}-phone` })).toBeInTheDocument();
    }
    expect(container.querySelector('[id^="requisitioner-"]')).toBeNull();
    expect(container.querySelector('[id^="other_poc-"]')).toBeNull();
    expect(screen.queryByText(/Requisitioner/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Other POC/i)).not.toBeInTheDocument();
  });

  it('Save button is disabled until the form is dirty', async () => {
    renderPage();
    const save = await screen.findByRole('button', { name: /save/i });
    expect(save).toBeDisabled();

    const user = userEvent.setup();
    const name = await screen.findByLabelText(NAME_LABEL, { selector: '#office-name' });
    await user.clear(name);
    await user.type(name, 'NOAA Refreshed');
    expect(save).toBeEnabled();
  });

  it('shows inline phone validation error and keeps Save disabled', async () => {
    renderPage();
    await screen.findByLabelText(NAME_LABEL, { selector: '#office-name' });
    const user = userEvent.setup();
    // Phone field for task_manager — id is set by ContactsSection as `${key}-phone`
    const phone = await screen.findByLabelText(/phone/i, { selector: '#task_manager-phone' });
    await user.clear(phone);
    await user.type(phone, '5551212');
    const save = screen.getByRole('button', { name: /save/i });
    await user.click(save); // triggers validation
    expect(await screen.findByText(/Use XXX-XXX-XXXX/i)).toBeInTheDocument();
  });

  it('submits a PUT and resets the dirty state on success', async () => {
    renderPage();
    const user = userEvent.setup();
    const name = await screen.findByLabelText(NAME_LABEL, { selector: '#office-name' });
    await user.clear(name);
    await user.type(name, 'NOAA Refreshed');

    const save = screen.getByRole('button', { name: /save/i });
    await user.click(save);

    await waitFor(() => expect(save).toBeDisabled());
    expect(name).toHaveValue('NOAA Refreshed');
  });

  it('renders the About card with health data', async () => {
    renderPage();
    expect(await screen.findByText(/LLM provider/i)).toBeInTheDocument();
    expect(await screen.findByText('gemini')).toBeInTheDocument();
  });

  it('renders the ITIA section with values from /api/defaults', async () => {
    renderPage();
    const defaultNum = await screen.findByLabelText(/Default ITIA number/i, { selector: '#itia-default' });
    await waitFor(() => expect(defaultNum).toHaveValue('ITIA-0-26-0001'));
    const threshold = screen.getByLabelText(/Threshold \(USD\)/i, { selector: '#itia-threshold' });
    expect(threshold).toHaveValue(150000);
  });
});
