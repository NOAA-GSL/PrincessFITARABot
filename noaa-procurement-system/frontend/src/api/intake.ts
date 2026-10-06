import apiClient from './client';
import type { IntakeData, IntakeResponse, IntakeListResponse, ContractType, RequirementKind, ChecklistPreviewResponse, ChecklistProvidedRequest } from '@/types';

export interface CreateIntakeRequest {
  requisition_number: string;
  procurement_name: string;
  contract_type?: ContractType;
  requirement_kind?: RequirementKind;
}

export type UpdateIntakeRequest = Partial<IntakeData>;

export const intakeApi = {
  create: async (data: CreateIntakeRequest): Promise<IntakeResponse> => {
    const response = await apiClient.post<IntakeResponse>('/intake', data);
    return response.data;
  },

  getById: async (id: string): Promise<IntakeResponse> => {
    const response = await apiClient.get<IntakeResponse>(`/intake/${id}`);
    return response.data;
  },

  update: async (id: string, data: UpdateIntakeRequest): Promise<IntakeResponse> => {
    const response = await apiClient.put<IntakeResponse>(`/intake/${id}`, data);
    return response.data;
  },

  getChecklistPreview: async (id: string): Promise<ChecklistPreviewResponse> => {
    const response = await apiClient.get<ChecklistPreviewResponse>(`/intake/${id}/checklist`);
    return response.data;
  },

  setChecklistProvided: async (
    id: string, key: string, body: ChecklistProvidedRequest,
  ): Promise<IntakeResponse> => {
    const response = await apiClient.patch<IntakeResponse>(`/intake/${id}/checklist/${key}`, body);
    return response.data;
  },

  delete: async (id: string): Promise<void> => {
    await apiClient.delete(`/intake/${id}`);
  },

  list: async (page = 1, perPage = 50): Promise<IntakeResponse[]> => {
    const response = await apiClient.get<IntakeListResponse>('/intake', {
      params: { page, per_page: perPage },
    });
    return response.data.intakes;
  },
};

export default intakeApi;
