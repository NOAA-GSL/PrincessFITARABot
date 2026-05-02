import apiClient from './client';
import type { QuoteUploadResponse, QuoteAnalysisResponse } from '@/types';

export const quotesApi = {
  upload: async (file: File, intakeId?: string): Promise<QuoteUploadResponse> => {
    const formData = new FormData();
    formData.append('file', file);
    if (intakeId) formData.append('intake_id', intakeId);

    const response = await apiClient.post<QuoteUploadResponse>('/quotes/upload', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
    return response.data;
  },

  analyze: async (quoteId: string): Promise<QuoteAnalysisResponse> => {
    const response = await apiClient.post<QuoteAnalysisResponse>(`/quotes/${quoteId}/analyze`);
    return response.data;
  },

  getById: async (quoteId: string): Promise<QuoteAnalysisResponse> => {
    const response = await apiClient.get<QuoteAnalysisResponse>(`/quotes/${quoteId}`);
    return response.data;
  },
};

export default quotesApi;
