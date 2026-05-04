import { ReactNode, useEffect, useRef, useState } from 'react';
import { ChevronDown } from 'lucide-react';
import { clsx } from 'clsx';

export interface SplitButtonItem {
  label: string;
  onClick: () => void;
}

export interface SplitButtonProps {
  primary: { label: ReactNode; onClick: () => void };
  items: SplitButtonItem[];
  disabled?: boolean;
  className?: string;
}

export function SplitButton({ primary, items, disabled, className }: SplitButtonProps) {
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const items = menuRef.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]');
    if (items && items.length > 0) items[0].focus();
  }, [open]);

  useEffect(() => {
    if (disabled) setOpen(false);
  }, [disabled]);

  function handleMenuKeyDown(e: React.KeyboardEvent<HTMLDivElement>) {
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    e.preventDefault();
    const menuItems = Array.from(menuRef.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]') ?? []);
    if (menuItems.length === 0) return;
    const current = document.activeElement as HTMLButtonElement | null;
    const idx = current ? menuItems.indexOf(current) : -1;
    const next = e.key === 'ArrowDown'
      ? menuItems[(idx + 1) % menuItems.length]
      : menuItems[(idx - 1 + menuItems.length) % menuItems.length];
    next?.focus();
  }

  useEffect(() => {
    if (!open) return;
    function onKey(e: KeyboardEvent) { if (e.key === 'Escape') setOpen(false); }
    function onDoc(e: MouseEvent) {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    }
    window.addEventListener('keydown', onKey);
    window.addEventListener('mousedown', onDoc);
    return () => {
      window.removeEventListener('keydown', onKey);
      window.removeEventListener('mousedown', onDoc);
    };
  }, [open]);

  return (
    <div ref={wrapRef} className={clsx('relative inline-flex', className)}>
      <button
        type="button"
        disabled={disabled}
        onClick={primary.onClick}
        className="inline-flex items-center px-4 py-2 text-sm font-medium text-white bg-noaa-lightblue hover:bg-noaa-blue rounded-l-md disabled:opacity-50 disabled:cursor-not-allowed focus:outline-none focus:ring-2 focus:ring-noaa-lightblue focus:ring-offset-2"
      >
        {primary.label}
      </button>
      <button
        type="button"
        aria-label="More options"
        aria-haspopup="menu"
        aria-expanded={open}
        disabled={disabled}
        onClick={() => setOpen((v) => !v)}
        className="inline-flex items-center px-2 py-2 text-sm font-medium text-white bg-noaa-lightblue hover:bg-noaa-blue rounded-r-md border-l border-noaa-blue/40 disabled:opacity-50 disabled:cursor-not-allowed focus:outline-none focus:ring-2 focus:ring-noaa-lightblue focus:ring-offset-2"
      >
        <ChevronDown className="h-4 w-4" />
      </button>

      {open && (
        <div
          ref={menuRef}
          role="menu"
          onKeyDown={handleMenuKeyDown}
          className="absolute right-0 top-full mt-1 w-48 bg-white border border-gray-200 rounded-md shadow-lg z-20"
        >
          {items.map((item) => (
            <button
              key={item.label}
              type="button"
              role="menuitem"
              onClick={() => { item.onClick(); setOpen(false); }}
              className="block w-full text-left px-3 py-2 text-sm text-gray-700 hover:bg-gray-50 first:rounded-t-md last:rounded-b-md"
            >
              {item.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
