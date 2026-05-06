import type { UseFormRegister, FieldErrors } from 'react-hook-form';
import { Card, CardBody, CardHeader, CardTitle } from '@/components/ui/Card';
import { FormField } from '@/components/ui/FormField';
import { Input } from '@/components/ui/Input';
import type { Defaults } from '@/types';

interface Props {
  register: UseFormRegister<Defaults>;
  errors: FieldErrors<Defaults>;
}

export function ItiaSection({ register, errors }: Props) {
  const e = errors.itia;
  return (
    <Card>
      <CardHeader>
        <CardTitle>ITIA</CardTitle>
        <p className="mt-1 text-sm text-gray-500">
          IT procurements at or below the threshold auto-fill the default ITIA number.
          Above the threshold, the user must supply a unique ITIA number.
        </p>
      </CardHeader>
      <CardBody>
        <div className="grid gap-4 sm:grid-cols-2">
          <FormField label="Default ITIA number" htmlFor="itia-default" required error={e?.default_number?.message}>
            <Input
              id="itia-default"
              hasError={!!e?.default_number}
              {...register('itia.default_number', { required: 'Required' })}
            />
          </FormField>
          <FormField label="Threshold (USD)" htmlFor="itia-threshold" required error={e?.threshold_usd?.message}>
            <Input
              id="itia-threshold"
              type="number"
              min={0}
              step={1}
              hasError={!!e?.threshold_usd}
              {...register('itia.threshold_usd', {
                required: 'Required',
                valueAsNumber: true,
                min: { value: 0, message: 'Must be ≥ 0' },
              })}
            />
          </FormField>
        </div>
      </CardBody>
    </Card>
  );
}
