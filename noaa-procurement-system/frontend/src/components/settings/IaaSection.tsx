import type { UseFormRegister, FieldErrors } from 'react-hook-form';
import { Card, CardBody, CardHeader, CardTitle } from '@/components/ui/Card';
import { FormField } from '@/components/ui/FormField';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { Textarea } from '@/components/ui/Textarea';
import type { Defaults } from '@/types';

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

interface Props {
  register: UseFormRegister<Defaults>;
  errors: FieldErrors<Defaults>;
}

export function IaaSection({ register, errors }: Props) {
  const e = errors.iaa_attachment_b;
  return (
    <Card>
      <CardHeader>
        <CardTitle>IAA Attachment B Boilerplate</CardTitle>
        <p className="mt-1 text-sm text-gray-500">
          Appears on every IAA Attachment B your team generates.
        </p>
      </CardHeader>
      <CardBody className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <FormField label="POC name" htmlFor="iaa-poc-name" required error={e?.poc_name?.message}>
            <Input id="iaa-poc-name" hasError={!!e?.poc_name} {...register('iaa_attachment_b.poc_name', { required: 'Required' })} />
          </FormField>
          <FormField label="POC email" htmlFor="iaa-poc-email" required error={e?.poc_email?.message}>
            <Input
              id="iaa-poc-email"
              type="email"
              hasError={!!e?.poc_email}
              {...register('iaa_attachment_b.poc_email', {
                required: 'Required',
                pattern: { value: EMAIL_RE, message: 'Invalid email' },
              })}
            />
          </FormField>
          <FormField label="PPA title" htmlFor="iaa-ppa" required error={e?.ppa_title?.message}>
            <Input id="iaa-ppa" hasError={!!e?.ppa_title} {...register('iaa_attachment_b.ppa_title', { required: 'Required' })} />
          </FormField>
          <FormField label="FY25 carryover" htmlFor="iaa-fy25" required error={e?.fy25_carryover?.message}>
            <Select id="iaa-fy25" {...register('iaa_attachment_b.fy25_carryover', { required: 'Required' })}>
              <option value="No">No</option>
              <option value="Yes">Yes</option>
            </Select>
          </FormField>
          <FormField label="BIL/IRA funds" htmlFor="iaa-bil" required error={e?.bil_ira_funds?.message}>
            <Select id="iaa-bil" {...register('iaa_attachment_b.bil_ira_funds', { required: 'Required' })}>
              <option value="No">No</option>
              <option value="Yes">Yes</option>
            </Select>
          </FormField>
          <FormField label="ProTech NMITS" htmlFor="iaa-protech" required error={e?.protech_nmits?.message}>
            <Select id="iaa-protech" {...register('iaa_attachment_b.protech_nmits', { required: 'Required' })}>
              <option value="No">No</option>
              <option value="Yes">Yes</option>
            </Select>
          </FormField>
          <FormField label="Solicitation procedures" htmlFor="iaa-sol" required error={e?.solicitation_procedures?.message}>
            <Select id="iaa-sol" {...register('iaa_attachment_b.solicitation_procedures', { required: 'Required' })}>
              <option value="SIMPLIFIED ACQUISITION">Simplified acquisition</option>
              <option value="FAR PART 12">FAR Part 12</option>
              <option value="FAR PART 15">FAR Part 15</option>
            </Select>
          </FormField>
        </div>
        <div className="grid gap-4">
          <FormField label="Statutory requirement" htmlFor="iaa-stat" required error={e?.statutory_requirement?.message}>
            <Textarea id="iaa-stat" rows={3} {...register('iaa_attachment_b.statutory_requirement', { required: 'Required' })} />
          </FormField>
          <FormField label="Maintain/improve operations" htmlFor="iaa-mio" required error={e?.maintain_improve_operations?.message}>
            <Textarea id="iaa-mio" rows={3} {...register('iaa_attachment_b.maintain_improve_operations', { required: 'Required' })} />
          </FormField>
        </div>
      </CardBody>
    </Card>
  );
}
