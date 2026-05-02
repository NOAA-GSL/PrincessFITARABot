import { InputHTMLAttributes, forwardRef } from 'react';
import { clsx } from 'clsx';

interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  hasError?: boolean;
}

export const Input = forwardRef<HTMLInputElement, InputProps>(
  ({ className, hasError, ...props }, ref) => (
    <input
      ref={ref}
      className={clsx(
        'block w-full rounded-md border px-3 py-2 text-sm shadow-sm',
        'focus:outline-none focus:ring-2 focus:ring-noaa-lightblue focus:border-noaa-lightblue',
        hasError ? 'border-red-400' : 'border-gray-300',
        className,
      )}
      {...props}
    />
  ),
);
Input.displayName = 'Input';
