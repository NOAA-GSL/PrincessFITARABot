import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { StepIndicator } from '@/components/wizard/StepIndicator';

describe('StepIndicator', () => {
  it('renders all five step labels in order', () => {
    render(<StepIndicator currentStep={1} />);
    const labels = screen.getAllByRole('listitem').map((li) => li.textContent?.replace(/^\d/, ''));
    expect(labels).toEqual(['Intake', 'Items', 'Estimate', 'Compliance', 'Generate']);
  });

  it('marks the current step as active', () => {
    render(<StepIndicator currentStep={2} />);
    expect(screen.getByLabelText('Items, current step')).toBeInTheDocument();
  });

  it('marks earlier steps as completed', () => {
    render(<StepIndicator currentStep={3} />);
    expect(screen.getByLabelText('Intake, completed')).toBeInTheDocument();
    expect(screen.getByLabelText('Items, completed')).toBeInTheDocument();
  });

  it('marks later steps as locked', () => {
    render(<StepIndicator currentStep={2} />);
    expect(screen.getByLabelText('Estimate, locked')).toBeInTheDocument();
    expect(screen.getByLabelText('Compliance, locked')).toBeInTheDocument();
    expect(screen.getByLabelText('Generate, locked')).toBeInTheDocument();
  });
});
