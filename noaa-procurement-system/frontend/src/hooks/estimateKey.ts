// Kept apart from useEstimate so useIntake can use it without an import cycle.
export const estimateKey = (intakeId: string) => ['estimate', intakeId] as const;
