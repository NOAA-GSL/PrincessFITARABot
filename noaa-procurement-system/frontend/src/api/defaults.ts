import apiClient from './client';
import type { Defaults } from '@/types';

export const defaultsApi = {
  get: async (): Promise<Defaults> => {
    const response = await apiClient.get<Defaults>('/defaults');
    return response.data;
  },
  update: async (data: Defaults): Promise<Defaults> => {
    const response = await apiClient.put<Defaults>('/defaults', data);
    return response.data;
  },
};

export default defaultsApi;
