import apiClient from './client';
import type {
  IntakeResponse, SourcingCheckKey, SourcingDecisionRequest, SourcingResponse,
} from '@/types';

const base = (intakeId: string) => `/intake/${intakeId}/sourcing`;

export const sourcingApi = {
  get: async (intakeId: string): Promise<SourcingResponse> =>
    (await apiClient.get<SourcingResponse>(base(intakeId))).data,

  run: async (intakeId: string, body: { entry_ids?: string[]; force?: boolean } = {}): Promise<SourcingResponse> =>
    (await apiClient.post<SourcingResponse>(`${base(intakeId)}/run`, body)).data,

  setDecision: async (
    intakeId: string, entryId: string, check: SourcingCheckKey, body: SourcingDecisionRequest,
  ): Promise<SourcingResponse> =>
    (await apiClient.put<SourcingResponse>(`${base(intakeId)}/${entryId}/${check}/decision`, body)).data,

  clearDecision: async (intakeId: string, entryId: string, check: SourcingCheckKey): Promise<SourcingResponse> =>
    (await apiClient.delete<SourcingResponse>(`${base(intakeId)}/${entryId}/${check}/decision`)).data,

  suggestFields: async (intakeId: string): Promise<IntakeResponse> =>
    (await apiClient.post<IntakeResponse>(`${base(intakeId)}/suggest-fields`)).data,
};
