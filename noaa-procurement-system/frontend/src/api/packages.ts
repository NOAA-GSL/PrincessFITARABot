import apiClient from './client';
import { Package } from '@/types';

export interface GeneratePackageRequest {
  intake_id: string;
  include_documents?: string[];
}

export interface GeneratePackageResponse {
  package_id: string;
  status: string;
  message: string;
}

export const packagesApi = {
  /**
   * Generate a procurement package
   */
  generate: async (request: GeneratePackageRequest): Promise<GeneratePackageResponse> => {
    const response = await apiClient.post<GeneratePackageResponse>('/packages/generate', request);
    return response.data;
  },

  /**
   * Get package by ID
   */
  getById: async (packageId: string): Promise<Package> => {
    const response = await apiClient.get<Package>(`/packages/${packageId}`);
    return response.data;
  },

  /**
   * List all packages
   */
  list: async (): Promise<Package[]> => {
    const response = await apiClient.get<Package[]>('/packages');
    return response.data;
  },

  /**
   * Get package status
   */
  getStatus: async (packageId: string): Promise<{ status: string; progress: number }> => {
    const response = await apiClient.get(`/packages/${packageId}/status`);
    return response.data;
  },

  /**
   * Download package ZIP
   */
  download: async (packageId: string): Promise<Blob> => {
    const response = await apiClient.get(`/packages/${packageId}/download`, {
      responseType: 'blob',
    });
    return response.data;
  },

  /**
   * Helper to trigger download in browser
   */
  downloadAndSave: async (packageId: string, filename?: string): Promise<void> => {
    const blob = await packagesApi.download(packageId);
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename || `procurement-package-${packageId}.zip`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.URL.revokeObjectURL(url);
  },
};

export default packagesApi;
