// src/components/packages/DocumentsTable.tsx
import { Download } from 'lucide-react';
import { Card, CardBody, CardHeader, CardTitle } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { FileTypeBadge } from '@/components/ui/Badge';
import { Skeleton } from '@/components/ui/Skeleton';
import { formatDate, formatFileSize } from '@/lib/format';
import type { GeneratedDocument } from '@/types';

interface Props {
  documents: GeneratedDocument[];
  isGenerating: boolean;
  onDownload: (doc: GeneratedDocument) => void;
}

export function DocumentsTable({ documents, isGenerating, onDownload }: Props) {
  return (
    <Card>
      <CardHeader><CardTitle>Documents</CardTitle></CardHeader>
      <CardBody>
        {isGenerating && documents.length === 0 ? (
          <div className="space-y-2">
            {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-10 w-full" />)}
          </div>
        ) : documents.length === 0 ? (
          <p className="text-sm text-gray-500">No documents generated.</p>
        ) : (
          <table className="min-w-full divide-y divide-gray-200">
            <thead>
              <tr>
                <Th>Name</Th>
                <Th>Type</Th>
                <Th>Size</Th>
                <Th>Generated</Th>
                <Th className="text-right">Action</Th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {documents.map((doc) => (
                <tr key={doc.filename} className="hover:bg-gray-50">
                  <Td className="font-medium">{doc.name}</Td>
                  <Td><FileTypeBadge fileType={doc.file_type} /></Td>
                  <Td className="text-gray-600">{formatFileSize(doc.file_size)}</Td>
                  <Td className="text-gray-500">{formatDate(doc.generated_at)}</Td>
                  <Td className="text-right">
                    <Button size="sm" variant="ghost" onClick={() => onDownload(doc)}>
                      <Download className="h-3 w-3 mr-1" />
                      Download
                    </Button>
                  </Td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </CardBody>
    </Card>
  );
}

function Th({ children, className = '' }: { children: React.ReactNode; className?: string }) {
  return (
    <th className={`px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase ${className}`}>
      {children}
    </th>
  );
}

function Td({ children, className = '' }: { children: React.ReactNode; className?: string }) {
  return <td className={`px-3 py-2 text-sm text-gray-900 ${className}`}>{children}</td>;
}
