export function currentStepToUrl(intakeId: string, step: number | null | undefined): string {
  const s = Math.max(1, Math.min(4, step ?? 1));
  switch (s) {
    case 1: return `/new/${intakeId}`;
    case 2: return `/new/${intakeId}/compliance`;
    case 3: return `/new/${intakeId}/quotes`;
    case 4: return `/new/${intakeId}/generate`;
    default: return `/new/${intakeId}`;
  }
}
