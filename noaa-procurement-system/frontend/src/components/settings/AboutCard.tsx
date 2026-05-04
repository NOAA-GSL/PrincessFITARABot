import { Card } from '@/components/ui/Card';
import { useHealth } from '@/hooks/useHealth';

const APP_VERSION = (typeof __APP_VERSION__ !== 'undefined' ? __APP_VERSION__ : 'dev') as string;

export function AboutCard() {
  const { data: health, isLoading } = useHealth();

  return (
    <Card className="p-6">
      <h2 className="text-lg font-semibold text-gray-900">About</h2>
      <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
        <dt className="text-gray-500">App version</dt>
        <dd className="text-gray-900">{APP_VERSION}</dd>

        <dt className="text-gray-500">Backend status</dt>
        <dd className="text-gray-900">{isLoading ? '…' : health?.status ?? 'unknown'}</dd>

        <dt className="text-gray-500">LLM provider</dt>
        <dd className="text-gray-900">{isLoading ? '…' : health?.llm_provider ?? 'unknown'}</dd>

        <dt className="text-gray-500">Environment</dt>
        <dd className="text-gray-900">{isLoading ? '…' : health?.environment ?? 'unknown'}</dd>
      </dl>
    </Card>
  );
}
