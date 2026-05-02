import apiClient from './client';
import type {
  QuoteUploadResponse,
  QuoteAnalysisResponse,
  QuoteListResponse,
  ExtractedQuoteData,
} from '@/types';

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

  update: async (quoteId: string, extracted: ExtractedQuoteData): Promise<QuoteAnalysisResponse> => {
    const response = await apiClient.put<QuoteAnalysisResponse>(`/quotes/${quoteId}`, extracted);
    return response.data;
  },

  listByIntake: async (intakeId: string): Promise<QuoteAnalysisResponse[]> => {
    const response = await apiClient.get<QuoteListResponse>('/quotes', {
      params: { intake_id: intakeId },
    });
    return response.data.quotes;
  },
};

export default quotesApi;
