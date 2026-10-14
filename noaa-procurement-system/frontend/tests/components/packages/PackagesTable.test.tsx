import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { PackagesTable } from '@/components/packages/PackagesTable';
import type { PackageResponse } from '@/types';

const PKG: PackageResponse = {
  id: 'pkg-PR-001',
  intake_id: 'PR-001',
  requisition_number: 'PR-001',
  procurement_name: 'Cloud storage',
  status: 'completed',
  documents: [],
  validation_issues: [],
  validation_warnings: [],
  created_at: '2026-04-01T00:00:00',
  vendor_name: 'Acme',
  total_amount: 12345.67,
};

function renderTable(packages: PackageResponse[], onDownload = vi.fn()) {
  return render(
    <MemoryRouter>
      <PackagesTable packages={packages} onDownload={onDownload} />
    </MemoryRouter>,
  );
}

describe('PackagesTable', () => {
  it('renders a row per package with vendor and total', () => {
    renderTable([PKG]);
    expect(screen.getByText('PR-001')).toBeInTheDocument();
    expect(screen.getByText('Cloud storage')).toBeInTheDocument();
    expect(screen.getByText('Acme')).toBeInTheDocument();
    expect(screen.getByText('$12,345.67')).toBeInTheDocument();
  });

  it('disables download button when status is not completed/validated', () => {
    renderTable([{ ...PKG, status: 'generating' }]);
    expect(screen.getByRole('button', { name: /download/i })).toBeDisabled();
  });

  it('calls onDownload when the download button is clicked', async () => {
    const user = userEvent.setup();
    const onDownload = vi.fn();
    renderTable([PKG], onDownload);
    await user.click(screen.getByRole('button', { name: /download/i }));
    expect(onDownload).toHaveBeenCalledWith(PKG);
  });

  it('renders View links to the package details route', () => {
    renderTable([PKG]);
    expect(screen.getByRole('link', { name: /view/i })).toHaveAttribute('href', '/packages/pkg-PR-001');
  });

  it('labels a package priced from the vendor quote', () => {
    renderTable([{ ...PKG, price_basis: 'vendor_quote' }]);
    expect(screen.getByText('Priced from vendor quote')).toBeInTheDocument();
  });

  it('labels a package partly priced from the vendor quote', () => {
    renderTable([{ ...PKG, price_basis: 'partly_vendor_quote' }]);
    expect(screen.getByText('Partly priced from vendor quote')).toBeInTheDocument();
    expect(screen.queryByText('Priced from vendor quote')).not.toBeInTheDocument();
  });

  it('shows no basis label otherwise', () => {
    renderTable([PKG, { ...PKG, id: 'pkg-2', price_basis: 'independent_estimate' }]);
    expect(screen.queryByText('Priced from vendor quote')).not.toBeInTheDocument();
    expect(screen.queryByText('Partly priced from vendor quote')).not.toBeInTheDocument();
  });
});
