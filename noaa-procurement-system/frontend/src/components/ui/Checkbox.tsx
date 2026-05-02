import { InputHTMLAttributes, forwardRef } from 'react';
import { clsx } from 'clsx';

type CheckboxProps = Omit<InputHTMLAttributes<HTMLInputElement>, 'type'>;

export const Checkbox = forwardRef<HTMLInputElement, CheckboxProps>(
  ({ className, ...props }, ref) => (
    <input
      ref={ref}
      type="checkbox"
      className={clsx(
        'h-4 w-4 rounded border-gray-300 text-noaa-blue focus:ring-noaa-lightblue',
        className,
      )}
      {...props}
    />
  ),
);
Checkbox.displayName = 'Checkbox';
