import apiClient from './client';
import { IntakeData } from '@/types';

export interface CreateIntakeRequest {
  pr_number: string;
  pr_title: string;
  procurement_type: string;
  estimated_value: number;
  description: string;
}

export interface UpdateIntakeRequest extends Partial<IntakeData> {}

export const intakeApi = {
  /**
   * Create a new intake session
   */
  create: async (data: CreateIntakeRequest): Promise<IntakeData> => {
    const response = await apiClient.post<IntakeData>('/intake', data);
    return response.data;
  },

  /**
   * Get intake by ID
   */
  getById: async (id: string): Promise<IntakeData> => {
    const response = await apiClient.get<IntakeData>(`/intake/${id}`);
    return response.data;
  },

  /**
   * Update intake data
   */
  update: async (id: string, data: UpdateIntakeRequest): Promise<IntakeData> => {
    const response = await apiClient.put<IntakeData>(`/intake/${id}`, data);
    return response.data;
  },

  /**
   * Delete intake session
   */
  delete: async (id: string): Promise<void> => {
    await apiClient.delete(`/intake/${id}`);
  },

  /**
   * List all intake sessions
   */
  list: async (): Promise<IntakeData[]> => {
    const response = await apiClient.get<IntakeData[]>('/intake');
    return response.data;
  },
};

export default intakeApi;
