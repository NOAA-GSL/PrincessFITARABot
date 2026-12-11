import type { UseFormRegister, FieldErrors } from 'react-hook-form';
import { Card, CardBody, CardHeader, CardTitle } from '@/components/ui/Card';
import { FormField } from '@/components/ui/FormField';
import { Input } from '@/components/ui/Input';
import type { Defaults } from '@/types';

const PHONE_RE = /^\d{3}-\d{3}-\d{4}$/;
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const KEYS = ['task_manager', 'requisitioner', 'other_poc', 'isso', 'itso'] as const;
const LABELS: Record<typeof KEYS[number], string> = {
  task_manager: 'Task Manager',
  requisitioner: 'Requisitioner',
  other_poc: 'Other POC',
  isso: 'ISSO (Information System Security Officer)',
  itso: 'ITSO (IT Security Officer)',
};

interface Props {
  register: UseFormRegister<Defaults>;
  errors: FieldErrors<Defaults>;
}

export function ContactsSection({ register, errors }: Props) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Team Contacts</CardTitle>
        <p className="mt-1 text-sm text-gray-500">
          The Task Manager is the contact a new intake starts with and the one
          the generated forms name; the Requisitioner and the Other POC are
          kept here but are not placed on any generated form at present. ISSO
          and ITSO sign the IT Compliance in Acquisition
          Checklist; ISSO appears on every checklist, ITSO replaces ISSO in the
          CISO row when the procurement total reaches $250,000.
        </p>
      </CardHeader>
      <CardBody className="space-y-6">
        {KEYS.map((key) => (
          <div key={key}>
            <h3 className="text-sm font-medium text-gray-900">{LABELS[key]}</h3>
            <div className="mt-2 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <FormField label="Name" htmlFor={`${key}-name`} required error={errors.contacts?.[key]?.name?.message}>
                <Input
                  id={`${key}-name`}
                  hasError={!!errors.contacts?.[key]?.name}
                  {...register(`contacts.${key}.name`, { required: 'Required' })}
                />
              </FormField>
              <FormField label="Title" htmlFor={`${key}-title`} error={errors.contacts?.[key]?.title?.message}>
                <Input
                  id={`${key}-title`}
                  hasError={!!errors.contacts?.[key]?.title}
                  {...register(`contacts.${key}.title`)}
                />
              </FormField>
              <FormField label="Phone" htmlFor={`${key}-phone`} required helpText="XXX-XXX-XXXX" error={errors.contacts?.[key]?.phone?.message}>
                <Input
                  id={`${key}-phone`}
                  hasError={!!errors.contacts?.[key]?.phone}
                  {...register(`contacts.${key}.phone`, {
                    required: 'Required',
                    pattern: { value: PHONE_RE, message: 'Use XXX-XXX-XXXX' },
                  })}
                />
              </FormField>
              <FormField label="Email" htmlFor={`${key}-email`} required error={errors.contacts?.[key]?.email?.message}>
                <Input
                  id={`${key}-email`}
                  type="email"
                  hasError={!!errors.contacts?.[key]?.email}
                  {...register(`contacts.${key}.email`, {
                    required: 'Required',
                    pattern: { value: EMAIL_RE, message: 'Invalid email' },
                  })}
                />
              </FormField>
            </div>
          </div>
        ))}
      </CardBody>
    </Card>
  );
}
