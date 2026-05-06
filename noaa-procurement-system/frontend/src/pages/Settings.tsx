import { useEffect } from 'react';
import { useForm } from 'react-hook-form';
import { Button } from '@/components/ui/Button';
import { Card, CardBody, CardHeader, CardTitle } from '@/components/ui/Card';
import { Skeleton } from '@/components/ui/Skeleton';
import { OfficeSection } from '@/components/settings/OfficeSection';
import { ContactsSection } from '@/components/settings/ContactsSection';
import { IaaSection } from '@/components/settings/IaaSection';
import { ItiaSection } from '@/components/settings/ItiaSection';
import { AboutCard } from '@/components/settings/AboutCard';
import { useDefaults, useUpdateDefaults } from '@/hooks/useDefaults';
import type { Defaults } from '@/types';

export default function Settings() {
  const { data, isLoading, isError, refetch } = useDefaults();
  const update = useUpdateDefaults();

  const form = useForm<Defaults>({ mode: 'onTouched' });
  const { register, handleSubmit, reset, formState } = form;
  const { errors, isDirty, isValid } = formState;

  useEffect(() => {
    if (data) reset(data);
  }, [data, reset]);

  if (isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-64 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  if (isError || !data) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>Couldn't load settings</CardTitle>
        </CardHeader>
        <CardBody>
          <p className="text-sm text-gray-500">Try again — the backend may be starting up.</p>
          <Button className="mt-3" onClick={() => refetch()}>Retry</Button>
        </CardBody>
      </Card>
    );
  }

  const onSubmit = (values: Defaults) =>
    update.mutate(values, { onSuccess: (saved) => reset(saved) });

  return (
    <form onSubmit={handleSubmit(onSubmit)} className="pb-24">
      <header className="mb-6">
        <h1 className="text-2xl font-bold text-gray-900">Settings</h1>
        <p className="mt-1 text-sm text-gray-500">
          Team defaults shared by the web app and the CLI wizard. Saved to <code>defaults.json</code>.
        </p>
      </header>

      <div className="space-y-4">
        <OfficeSection register={register} errors={errors} />
        <ContactsSection register={register} errors={errors} />
        <IaaSection register={register} errors={errors} />
        <ItiaSection register={register} errors={errors} />
        <AboutCard />
      </div>

      <div className="fixed inset-x-0 bottom-0 border-t border-gray-200 bg-white py-3 px-6 shadow-md">
        <div className="mx-auto flex max-w-6xl items-center justify-end gap-3">
          {isDirty && <span className="text-sm text-gray-500">Unsaved changes</span>}
          <Button type="submit" disabled={!isDirty || !isValid || update.isPending}>
            {update.isPending ? 'Saving…' : 'Save'}
          </Button>
        </div>
      </div>
    </form>
  );
}
