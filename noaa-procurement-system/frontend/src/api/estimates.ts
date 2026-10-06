import { isAxiosError } from 'axios';
import apiClient from './client';
import type {
  EstimateResponse,
  EstimateSeedRequest,
  EstimateLineInput,
  EstimateLineUpdate,
  PriceSourceInput,
  ResearchRequest,
} from '@/types';

export const estimatesApi = {
  /** Resolves to null when the intake has no estimate yet. */
  get: async (intakeId: string): Promise<EstimateResponse | null> => {
    try {
      const response = await apiClient.get<EstimateResponse>(`/estimates/${intakeId}`);
      return response.data;
    } catch (err) {
      if (isAxiosError(err) && err.response?.status === 404) return null;
      throw err;
    }
  },

  seed: async (intakeId: string, request: EstimateSeedRequest): Promise<EstimateResponse> => {
    const response = await apiClient.post<EstimateResponse>(`/estimates/${intakeId}/seed`, request);
    return response.data;
  },

  research: async (intakeId: string, request: ResearchRequest = {}): Promise<EstimateResponse> => {
    const response = await apiClient.post<EstimateResponse>(`/estimates/${intakeId}/research`, request);
    return response.data;
  },

  addLine: async (intakeId: string, line: EstimateLineInput): Promise<EstimateResponse> => {
    const response = await apiClient.post<EstimateResponse>(`/estimates/${intakeId}/lines`, line);
    return response.data;
  },

  updateLine: async (
    intakeId: string, lineId: string, data: EstimateLineUpdate,
  ): Promise<EstimateResponse> => {
    const response = await apiClient.patch<EstimateResponse>(
      `/estimates/${intakeId}/lines/${lineId}`, data,
    );
    return response.data;
  },

  deleteLine: async (intakeId: string, lineId: string): Promise<EstimateResponse> => {
    const response = await apiClient.delete<EstimateResponse>(
      `/estimates/${intakeId}/lines/${lineId}`,
    );
    return response.data;
  },

  addSource: async (
    intakeId: string, lineId: string, source: PriceSourceInput,
  ): Promise<EstimateResponse> => {
    const response = await apiClient.post<EstimateResponse>(
      `/estimates/${intakeId}/lines/${lineId}/sources`, source,
    );
    return response.data;
  },

  updateSource: async (
    intakeId: string, lineId: string, sourceId: string, data: Partial<PriceSourceInput>,
  ): Promise<EstimateResponse> => {
    const response = await apiClient.patch<EstimateResponse>(
      `/estimates/${intakeId}/lines/${lineId}/sources/${sourceId}`, data,
    );
    return response.data;
  },

  deleteSource: async (
    intakeId: string, lineId: string, sourceId: string,
  ): Promise<EstimateResponse> => {
    const response = await apiClient.delete<EstimateResponse>(
      `/estimates/${intakeId}/lines/${lineId}/sources/${sourceId}`,
    );
    return response.data;
  },

  /** Price lines from the vendor quote. `null` means every line with a price on offer. */
  applyQuotePrices: async (intakeId: string, lineIds: string[] | null): Promise<EstimateResponse> => {
    const response = await apiClient.post<EstimateResponse>(
      `/estimates/${intakeId}/quote-prices`, { line_ids: lineIds },
    );
    return response.data;
  },

  removeQuotePrice: async (intakeId: string, lineId: string): Promise<EstimateResponse> => {
    const response = await apiClient.delete<EstimateResponse>(
      `/estimates/${intakeId}/lines/${lineId}/quote-price`,
    );
    return response.data;
  },
};

export default estimatesApi;
