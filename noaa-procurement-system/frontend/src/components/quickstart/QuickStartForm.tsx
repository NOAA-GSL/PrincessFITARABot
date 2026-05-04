import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { UploadCloud, FileText } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { FormField } from '@/components/ui/FormField';

const MAX_FILE_BYTES = 25 * 1024 * 1024;

export interface QuickStartFormValues {
  pr: string;
  ird: string;
  title: string;
  file: File;
}

interface FormFields {
  pr: string;
  ird: string;
  title: string;
}

export interface QuickStartFormProps {
  onStart: (values: QuickStartFormValues) => void;
  isSubmitting: boolean;
}

export function QuickStartForm({ onStart, isSubmitting }: QuickStartFormProps) {
  const { register, handleSubmit, formState: { errors }, setError } = useForm<FormFields>({
    mode: 'onChange',
    defaultValues: { pr: '', ird: '', title: '' },
  });

  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);

  function handleFileChange(f: File | null) {
    setFileError(null);
    if (!f) { setFile(null); return; }
    const isPdf = f.type === 'application/pdf' || f.name.toLowerCase().endsWith('.pdf');
    if (!isPdf) { setFileError('File must be a PDF.'); setFile(null); return; }
    if (f.size > MAX_FILE_BYTES) { setFileError('File must be 25 MB or smaller.'); setFile(null); return; }
    setFile(f);
  }

  function onSubmit(values: FormFields) {
    if (values.pr.includes('/') || values.pr.includes('..')) {
      setError('pr', { type: 'manual', message: 'PR number cannot contain "/" or "..".' });
      return;
    }
    if (!file) return;
    onStart({ pr: values.pr.trim(), ird: values.ird.trim(), title: values.title.trim(), file });
  }

  return (
    <form onSubmit={handleSubmit(onSubmit)} className="space-y-4 max-w-2xl">
      <FormField label="Requisition / PR number" htmlFor="qs-pr" error={errors.pr?.message}>
        <Input
          id="qs-pr"
          placeholder="e.g. 1305M325F0073"
          {...register('pr', { required: 'Required' })}
        />
      </FormField>

      <FormField label="IRD number (optional)" htmlFor="qs-ird">
        <Input id="qs-ird" placeholder="IRD-3-26-0034" {...register('ird')} />
      </FormField>

      <FormField label="Procurement title" htmlFor="qs-title" error={errors.title?.message}>
        <Input
          id="qs-title"
          maxLength={200}
          {...register('title', { required: 'Required', maxLength: { value: 200, message: '200 char max' } })}
        />
      </FormField>

      <FormField label="Quote PDF" htmlFor="qs-file" error={fileError ?? undefined}>
        <div
          className="border-2 border-dashed border-gray-300 rounded-lg p-6 text-center bg-gray-50 hover:border-noaa-lightblue transition-colors"
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            const f = e.dataTransfer.files?.[0] ?? null;
            handleFileChange(f);
          }}
        >
          {file ? (
            <div className="flex items-center justify-center gap-2 text-sm text-gray-700">
              <FileText className="h-5 w-5 text-noaa-blue" />
              <span>{file.name}</span>
              <button
                type="button"
                onClick={() => handleFileChange(null)}
                className="ml-2 text-xs text-noaa-blue underline"
              >
                Replace
              </button>
            </div>
          ) : (
            <>
              <UploadCloud className="h-8 w-8 mx-auto text-gray-400" aria-hidden />
              <p className="mt-2 text-sm text-gray-700">Drop a PDF here, or</p>
              <label htmlFor="qs-file" className="inline-block mt-2 text-sm text-noaa-blue underline cursor-pointer">
                choose file
              </label>
            </>
          )}
          <input
            id="qs-file"
            data-testid="quickstart-file-input"
            type="file"
            accept="application/pdf"
            className="sr-only"
            onChange={(e) => handleFileChange(e.target.files?.[0] ?? null)}
          />
        </div>
      </FormField>

      <div className="pt-2">
        <Button type="submit" disabled={isSubmitting || !file || Object.keys(errors).length > 0}>
          {isSubmitting ? 'Starting…' : 'Start'}
        </Button>
      </div>
    </form>
  );
}
