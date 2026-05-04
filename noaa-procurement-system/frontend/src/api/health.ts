import apiClient from './client';
import type { HealthResponse } from '@/types';

export const healthApi = {
  get: async (): Promise<HealthResponse> => {
    const response = await apiClient.get<HealthResponse>('/health');
    return response.data;
  },
};

export default healthApi;
