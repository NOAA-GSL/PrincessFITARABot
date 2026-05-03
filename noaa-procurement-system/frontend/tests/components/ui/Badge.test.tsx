import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { PackageStatusBadge, IntakeStatusBadge, FileTypeBadge } from '@/components/ui/Badge';

describe('PackageStatusBadge', () => {
  it('renders the status text', () => {
    render(<PackageStatusBadge status="completed" />);
    expect(screen.getByText('Completed')).toBeInTheDocument();
  });
  it('uses green styling for completed', () => {
    const { container } = render(<PackageStatusBadge status="completed" />);
    expect(container.firstChild).toHaveClass('bg-green-100');
  });
  it('uses blue styling for generating', () => {
    const { container } = render(<PackageStatusBadge status="generating" />);
    expect(container.firstChild).toHaveClass('bg-blue-100');
  });
  it('uses red styling for failed', () => {
    const { container } = render(<PackageStatusBadge status="failed" />);
    expect(container.firstChild).toHaveClass('bg-red-100');
  });
});

describe('IntakeStatusBadge', () => {
  it('renders Draft for draft', () => {
    render(<IntakeStatusBadge status="draft" />);
    expect(screen.getByText('Draft')).toBeInTheDocument();
  });
  it('renders Generated for generated', () => {
    render(<IntakeStatusBadge status="generated" />);
    expect(screen.getByText('Generated')).toBeInTheDocument();
  });
});

describe('FileTypeBadge', () => {
  it('renders the file type uppercased', () => {
    const { getByText } = render(<FileTypeBadge fileType="xlsx" />);
    expect(getByText('XLSX')).toBeInTheDocument();
  });

  it('falls back to a default style for unknown types', () => {
    const { getByText } = render(<FileTypeBadge fileType="weird" />);
    expect(getByText('WEIRD')).toBeInTheDocument();
  });
});
