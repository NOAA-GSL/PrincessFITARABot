import { TextareaHTMLAttributes, forwardRef } from 'react';
import { clsx } from 'clsx';

interface TextareaProps extends TextareaHTMLAttributes<HTMLTextAreaElement> {
  hasError?: boolean;
}

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaProps>(
  ({ className, hasError, rows = 3, ...props }, ref) => (
    <textarea
      ref={ref}
      rows={rows}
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
Textarea.displayName = 'Textarea';
