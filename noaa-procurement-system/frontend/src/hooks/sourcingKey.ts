// Its own module so useIntake and useEstimate can invalidate it without
// importing useSourcing (which imports them).
export const sourcingKey = (intakeId: string) => ['intake', intakeId, 'sourcing'] as const;
