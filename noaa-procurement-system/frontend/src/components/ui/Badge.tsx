import { clsx } from 'clsx';
import type { PackagePriceBasis, PackageStatus } from '@/types';

const PACKAGE_STATUS: Record<PackageStatus, { label: string; classes: string }> = {
  pending: { label: 'Pending', classes: 'bg-blue-100 text-blue-800' },
  generating: { label: 'Generating', classes: 'bg-blue-100 text-blue-800' },
  completed: { label: 'Completed', classes: 'bg-green-100 text-green-800' },
  validated: { label: 'Validated', classes: 'bg-green-100 text-green-800' },
  failed: { label: 'Failed', classes: 'bg-red-100 text-red-800' },
};

const INTAKE_STATUS: Record<string, { label: string; classes: string }> = {
  draft: { label: 'Draft', classes: 'bg-gray-100 text-gray-800' },
  complete: { label: 'Complete', classes: 'bg-blue-100 text-blue-800' },
  generated: { label: 'Generated', classes: 'bg-green-100 text-green-800' },
};

const BASE = 'inline-flex items-center px-2 py-0.5 rounded text-xs font-medium';

export function PackageStatusBadge({ status }: { status: PackageStatus }) {
  const { label, classes } = PACKAGE_STATUS[status];
  return <span className={clsx(BASE, classes)}>{label}</span>;
}

export function IntakeStatusBadge({ status }: { status: string }) {
  const variant = INTAKE_STATUS[status] ?? { label: status, classes: 'bg-gray-100 text-gray-800' };
  return <span className={clsx(BASE, variant.classes)}>{variant.label}</span>;
}

const FILE_TYPE: Record<string, string> = {
  xlsx: 'bg-emerald-100 text-emerald-800',
  docx: 'bg-sky-100 text-sky-800',
  pdf: 'bg-rose-100 text-rose-800',
  md: 'bg-gray-100 text-gray-800',
  csv: 'bg-amber-100 text-amber-800',
  zip: 'bg-violet-100 text-violet-800',
};

export function FileTypeBadge({ fileType }: { fileType: string }) {
  const classes = FILE_TYPE[fileType.toLowerCase()] ?? 'bg-gray-100 text-gray-800';
  return <span className={clsx(BASE, classes)}>{fileType.toUpperCase()}</span>;
}

/** Shown only for a package priced from the vendor quote; the default basis needs no label. */
export function PriceBasisBadge({ basis }: { basis: PackagePriceBasis | null | undefined }) {
  if (basis !== 'vendor_quote') return null;
  return <span className={clsx(BASE, 'whitespace-nowrap bg-amber-100 text-amber-800')}>Priced from vendor quote</span>;
}
