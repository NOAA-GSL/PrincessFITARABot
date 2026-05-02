import { useRef } from 'react';
import { UploadCloud } from 'lucide-react';
import { Button } from '@/components/ui/Button';

interface QuoteUploadZoneProps {
  onFiles: (files: File[]) => void;
  disabled?: boolean;
}

export function QuoteUploadZone({ onFiles, disabled }: QuoteUploadZoneProps) {
  const inputRef = useRef<HTMLInputElement>(null);

  function handleFiles(fileList: FileList | null) {
    if (!fileList) return;
    const pdfs = Array.from(fileList).filter((f) => f.type === 'application/pdf' || f.name.toLowerCase().endsWith('.pdf'));
    if (pdfs.length > 0) onFiles(pdfs);
  }

  return (
    <div
      className="border-2 border-dashed border-gray-300 rounded-lg p-8 text-center bg-gray-50 hover:border-noaa-lightblue transition-colors"
      onDragOver={(e) => { e.preventDefault(); }}
      onDrop={(e) => { e.preventDefault(); handleFiles(e.dataTransfer.files); }}
    >
      <UploadCloud className="h-10 w-10 mx-auto text-gray-400" aria-hidden />
      <p className="mt-2 text-sm text-gray-700">Drag and drop PDF quotes here</p>
      <p className="text-xs text-gray-500">or</p>
      <Button
        variant="secondary"
        size="sm"
        className="mt-3"
        disabled={disabled}
        onClick={() => inputRef.current?.click()}
      >
        Choose files
      </Button>
      <input
        ref={inputRef}
        type="file"
        accept="application/pdf"
        multiple
        className="hidden"
        onChange={(e) => handleFiles(e.target.files)}
      />
    </div>
  );
}
