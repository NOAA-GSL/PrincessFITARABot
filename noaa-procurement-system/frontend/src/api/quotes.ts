import apiClient from './client';
import type {
  QuoteUploadResponse,
  QuoteAnalysisResponse,
  QuoteListResponse,
  ExtractedQuoteData,
} from '@/types';

// Use the bundled API base URL once for the fetch-based upload below.
const API_BASE_URL = import.meta.env.VITE_API_URL || '/api';

export const quotesApi = {
  upload: async (file: File, intakeId?: string): Promise<QuoteUploadResponse> => {
    const formData = new FormData();
    formData.append('file', file);
    if (intakeId) formData.append('intake_id', intakeId);

    // Native fetch handles FormData multipart serialization (with boundary)
    // correctly in both browsers and jsdom. axios's apiClient has a global
    // Content-Type: application/json default that clobbers FormData detection
    // and makes FastAPI reject the body as 422 in real browsers.
    const response = await fetch(`${API_BASE_URL}/quotes/upload`, {
      method: 'POST',
      body: formData,
    });
    if (!response.ok) {
      const text = await response.text().catch(() => '');
      throw new Error(`Upload failed: ${response.status} ${text}`.trim());
    }
    return response.json();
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
