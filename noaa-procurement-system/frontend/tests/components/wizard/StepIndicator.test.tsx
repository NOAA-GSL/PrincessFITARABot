import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { StepIndicator } from '@/components/wizard/StepIndicator';

describe('StepIndicator', () => {
  it('renders all four step labels', () => {
    render(<StepIndicator currentStep={1} />);
    expect(screen.getByText(/Intake/i)).toBeInTheDocument();
    expect(screen.getByText(/Compliance/i)).toBeInTheDocument();
    expect(screen.getByText(/Quotes/i)).toBeInTheDocument();
    expect(screen.getByText(/Generate/i)).toBeInTheDocument();
  });

  it('marks the current step as active', () => {
    render(<StepIndicator currentStep={2} />);
    const active = screen.getByLabelText('Compliance, current step');
    expect(active).toBeInTheDocument();
  });

  it('marks earlier steps as completed', () => {
    render(<StepIndicator currentStep={3} />);
    expect(screen.getByLabelText('Intake, completed')).toBeInTheDocument();
    expect(screen.getByLabelText('Compliance, completed')).toBeInTheDocument();
  });

  it('marks later steps as locked', () => {
    render(<StepIndicator currentStep={2} />);
    expect(screen.getByLabelText('Quotes, locked')).toBeInTheDocument();
  });
});
