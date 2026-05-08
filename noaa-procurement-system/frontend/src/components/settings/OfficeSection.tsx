import type { UseFormRegister, FieldErrors } from 'react-hook-form';
import { Card, CardBody, CardHeader, CardTitle } from '@/components/ui/Card';
import { FormField } from '@/components/ui/FormField';
import { Input } from '@/components/ui/Input';
import type { Defaults } from '@/types';

interface Props {
  register: UseFormRegister<Defaults>;
  errors: FieldErrors<Defaults>;
}

export function OfficeSection({ register, errors }: Props) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Office</CardTitle>
        <p className="mt-1 text-sm text-gray-500">
          Identifies your lab on every generated package.
        </p>
      </CardHeader>
      <CardBody>
        <div className="grid gap-4 sm:grid-cols-2">
          <FormField label="Name" htmlFor="office-name" required error={errors.office?.name?.message}>
            <Input id="office-name" hasError={!!errors.office?.name} {...register('office.name', { required: 'Required' })} />
          </FormField>
          <FormField
            label="Abbreviation"
            htmlFor="office-abbr"
            helpText="Short acronym used in templates (e.g. GSL, AOML, PMEL)."
            error={errors.office?.abbreviation?.message}
          >
            <Input id="office-abbr" hasError={!!errors.office?.abbreviation} {...register('office.abbreviation')} />
          </FormField>
          <FormField label="Line office" htmlFor="office-lo" required error={errors.office?.line_office?.message}>
            <Input id="office-lo" hasError={!!errors.office?.line_office} {...register('office.line_office', { required: 'Required' })} />
          </FormField>
          <FormField label="FISMA ID" htmlFor="office-fisma" required error={errors.office?.fisma_id?.message}>
            <Input id="office-fisma" hasError={!!errors.office?.fisma_id} {...register('office.fisma_id', { required: 'Required' })} />
          </FormField>
        </div>
      </CardBody>
    </Card>
  );
}
