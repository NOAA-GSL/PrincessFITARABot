// Wizard steps: 1 Intake, 2 Items, 3 Estimate, 4 Compliance, 5 Generate.
export const LAST_WIZARD_STEP = 5;

export function currentStepToUrl(intakeId: string, step: number | null | undefined): string {
  const s = Math.max(1, Math.min(LAST_WIZARD_STEP, step ?? 1));
  switch (s) {
    case 1: return `/new/${intakeId}`;
    case 2: return `/new/${intakeId}/items`;
    case 3: return `/new/${intakeId}/estimate`;
    case 4: return `/new/${intakeId}/compliance`;
    case 5: return `/new/${intakeId}/generate`;
    default: return `/new/${intakeId}`;
  }
}
