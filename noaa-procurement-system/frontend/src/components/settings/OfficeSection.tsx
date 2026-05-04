import type { UseFormRegister, FieldErrors } from 'react-hook-form';
import { Card } from '@/components/ui/Card';
import { FormField } from '@/components/ui/FormField';
import { Input } from '@/components/ui/Input';
import type { Defaults } from '@/types';

interface Props {
  register: UseFormRegister<Defaults>;
  errors: FieldErrors<Defaults>;
}

export function OfficeSection({ register, errors }: Props) {
  return (
    <Card className="p-6">
      <h2 className="text-lg font-semibold text-gray-900">Office</h2>
      <p className="mt-1 text-sm text-gray-500">
        Identifies your lab on every generated package.
      </p>
      <div className="mt-4 grid gap-4 sm:grid-cols-2">
        <FormField label="Name" htmlFor="office-name" required error={errors.office?.name?.message}>
          <Input id="office-name" {...register('office.name', { required: 'Required' })} />
        </FormField>
        <FormField label="Line office" htmlFor="office-lo" required error={errors.office?.line_office?.message}>
          <Input id="office-lo" {...register('office.line_office', { required: 'Required' })} />
        </FormField>
        <FormField label="FISMA ID" htmlFor="office-fisma" required error={errors.office?.fisma_id?.message}>
          <Input id="office-fisma" {...register('office.fisma_id', { required: 'Required' })} />
        </FormField>
      </div>
    </Card>
  );
}
