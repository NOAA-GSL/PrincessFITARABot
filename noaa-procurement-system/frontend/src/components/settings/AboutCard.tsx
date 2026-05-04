import { Card, CardBody, CardHeader, CardTitle } from '@/components/ui/Card';
import { useHealth } from '@/hooks/useHealth';

const APP_VERSION = typeof __APP_VERSION__ !== 'undefined' ? __APP_VERSION__ : 'dev';

export function AboutCard() {
  const { data: health, isLoading } = useHealth();

  return (
    <Card>
      <CardHeader>
        <CardTitle>About</CardTitle>
      </CardHeader>
      <CardBody>
        <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
          <dt className="text-gray-500">App version</dt>
          <dd className="text-gray-900">{APP_VERSION}</dd>

          <dt className="text-gray-500">Backend status</dt>
          <dd className="text-gray-900">{isLoading ? '…' : health?.status ?? 'unknown'}</dd>

          <dt className="text-gray-500">LLM provider</dt>
          <dd className="text-gray-900">{isLoading ? '…' : health?.llm_provider ?? 'unknown'}</dd>

          <dt className="text-gray-500">Environment</dt>
          <dd className="text-gray-900">{isLoading ? '…' : health?.environment ?? 'unknown'}</dd>
        </dl>
      </CardBody>
    </Card>
  );
}
