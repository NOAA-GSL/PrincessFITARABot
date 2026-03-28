import apiClient from './client';
import { Quote, ExtractedQuoteData } from '@/types';

export interface UploadQuoteResponse {
  quote_id: string;
  filename: string;
  message: string;
}

export interface AnalyzeQuoteResponse {
  quote_id: string;
  extracted_data: ExtractedQuoteData;
  confidence_score: number;
}

export const quotesApi = {
  /**
   * Upload a quote PDF
   */
  upload: async (file: File, intakeId?: string): Promise<UploadQuoteResponse> => {
    const formData = new FormData();
    formData.append('file', file);
    if (intakeId) {
      formData.append('intake_id', intakeId);
    }

    const response = await apiClient.post<UploadQuoteResponse>('/quotes/upload', formData, {
      headers: {
        'Content-Type': 'multipart/form-data',
      },
    });
    return response.data;
  },

  /**
   * Analyze a quote using LLM
   */
  analyze: async (quoteId: string): Promise<AnalyzeQuoteResponse> => {
    const response = await apiClient.post<AnalyzeQuoteResponse>(`/quotes/${quoteId}/analyze`);
    return response.data;
  },

  /**
   * Get quote by ID
   */
  getById: async (quoteId: string): Promise<Quote> => {
    const response = await apiClient.get<Quote>(`/quotes/${quoteId}`);
    return response.data;
  },

  /**
   * List quotes for an intake session
   */
  listByIntake: async (intakeId: string): Promise<Quote[]> => {
    const response = await apiClient.get<Quote[]>(`/quotes?intake_id=${intakeId}`);
    return response.data;
  },

  /**
   * Delete a quote
   */
  delete: async (quoteId: string): Promise<void> => {
    await apiClient.delete(`/quotes/${quoteId}`);
  },
};

export default quotesApi;
