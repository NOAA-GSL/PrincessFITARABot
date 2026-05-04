import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QuickStartForm } from '@/components/quickstart/QuickStartForm';

function makePdf(name = 'sample.pdf', size = 1024): File {
  const f = new File([new Uint8Array(size)], name, { type: 'application/pdf' });
  return f;
}

function makeOversize(): File {
  return new File([new Uint8Array(26 * 1024 * 1024)], 'big.pdf', { type: 'application/pdf' });
}

describe('QuickStartForm', () => {
  it('disables Start until PR, title, and a PDF are provided', async () => {
    render(<QuickStartForm onStart={vi.fn()} isSubmitting={false} />);
    const start = screen.getByRole('button', { name: /^start$/i });
    expect(start).toBeDisabled();

    await userEvent.type(screen.getByLabelText(/requisition/i), 'PR-1');
    await userEvent.type(screen.getByLabelText(/procurement title/i), 'Widgets');
    const fileInput = screen.getByTestId('quickstart-file-input');
    await userEvent.upload(fileInput, makePdf());

    expect(start).toBeEnabled();
  });

  it('rejects non-PDF files', async () => {
    render(<QuickStartForm onStart={vi.fn()} isSubmitting={false} />);
    const fileInput = screen.getByTestId('quickstart-file-input');
    const txt = new File(['hi'], 'note.txt', { type: 'text/plain' });
    await userEvent.upload(fileInput, txt, { applyAccept: false });
    expect(await screen.findByText(/must be a PDF/i)).toBeInTheDocument();
  });

  it('rejects oversized PDFs (>25MB)', async () => {
    render(<QuickStartForm onStart={vi.fn()} isSubmitting={false} />);
    const fileInput = screen.getByTestId('quickstart-file-input');
    await userEvent.upload(fileInput, makeOversize());
    expect(await screen.findByText(/25 ?MB/i)).toBeInTheDocument();
  });

  it('rejects PR with "/" with a clear error', async () => {
    render(<QuickStartForm onStart={vi.fn()} isSubmitting={false} />);
    await userEvent.type(screen.getByLabelText(/requisition/i), 'PR/1');
    await userEvent.type(screen.getByLabelText(/procurement title/i), 'X');
    await userEvent.upload(screen.getByTestId('quickstart-file-input'), makePdf());
    await userEvent.click(screen.getByRole('button', { name: /^start$/i }));
    expect(await screen.findByText(/cannot contain/i)).toBeInTheDocument();
  });

  it('submits with the right payload on valid Start', async () => {
    const onStart = vi.fn();
    render(<QuickStartForm onStart={onStart} isSubmitting={false} />);
    await userEvent.type(screen.getByLabelText(/requisition/i), 'PR-1');
    await userEvent.type(screen.getByLabelText(/IRD/i), 'IRD-3-26-0034');
    await userEvent.type(screen.getByLabelText(/procurement title/i), 'Widgets');
    const file = makePdf();
    await userEvent.upload(screen.getByTestId('quickstart-file-input'), file);
    await userEvent.click(screen.getByRole('button', { name: /^start$/i }));
    expect(onStart).toHaveBeenCalledWith({ pr: 'PR-1', ird: 'IRD-3-26-0034', title: 'Widgets', file });
  });
});
