// src/components/packages/PackageFailedCard.tsx
import { RefreshCw, XCircle } from 'lucide-react';
import { Card, CardBody, CardHeader, CardTitle } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Spinner } from '@/components/ui/Spinner';

interface Props {
  errorMessage?: string | null;
  onRetry: () => void;
  isRetrying: boolean;
}

export function PackageFailedCard({ errorMessage, onRetry, isRetrying }: Props) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-red-700 flex items-center gap-2">
          <XCircle className="h-5 w-5" />
          Generation failed
        </CardTitle>
      </CardHeader>
      <CardBody className="space-y-3">
        <p className="text-sm text-gray-700">
          {errorMessage ?? 'Package generation did not finish. You can retry with the same intake.'}
        </p>
        <Button variant="secondary" onClick={onRetry} disabled={isRetrying}>
          {isRetrying ? <Spinner className="h-4 w-4 mr-2" /> : <RefreshCw className="h-4 w-4 mr-2" />}
          Retry generation
        </Button>
      </CardBody>
    </Card>
  );
}
