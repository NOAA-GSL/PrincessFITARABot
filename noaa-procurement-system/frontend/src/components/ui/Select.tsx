import { SelectHTMLAttributes, forwardRef } from 'react';
import { clsx } from 'clsx';

interface SelectProps extends SelectHTMLAttributes<HTMLSelectElement> {
  hasError?: boolean;
}

export const Select = forwardRef<HTMLSelectElement, SelectProps>(
  ({ className, hasError, ...props }, ref) => (
    <select
      ref={ref}
      className={clsx(
        'block w-full rounded-md border bg-white px-3 py-2 text-sm shadow-sm',
        'focus:outline-none focus:ring-2 focus:ring-noaa-lightblue focus:border-noaa-lightblue',
        hasError ? 'border-red-400' : 'border-gray-300',
        className,
      )}
      {...props}
    />
  ),
);
Select.displayName = 'Select';
