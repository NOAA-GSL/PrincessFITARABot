import apiClient from './client';
import type { PackageResponse, PackageListResponse, PackageGenerateRequest } from '@/types';

export const packagesApi = {
  generate: async (request: PackageGenerateRequest): Promise<PackageResponse> => {
    const response = await apiClient.post<PackageResponse>('/packages/generate', request);
    return response.data;
  },

  getById: async (packageId: string): Promise<PackageResponse> => {
    const response = await apiClient.get<PackageResponse>(`/packages/${packageId}`);
    return response.data;
  },

  list: async (page = 1, perPage = 50): Promise<PackageResponse[]> => {
    const response = await apiClient.get<PackageListResponse>('/packages', {
      params: { page, per_page: perPage },
    });
    return response.data.packages;
  },

  delete: async (id: string): Promise<void> => {
    await apiClient.delete(`/packages/${id}`);
  },

  download: async (packageId: string): Promise<Blob> => {
    const response = await apiClient.get(`/packages/${packageId}/download`, {
      responseType: 'blob',
    });
    return response.data;
  },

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

  downloadDocument: async (downloadUrl: string, filename: string): Promise<void> => {
    // download_url is server-relative like "/api/files/packages/pkg-x/IGCE.xlsx".
    // Strip the "/api" prefix because apiClient already has baseURL = "/api".
    const path = downloadUrl.startsWith('/api') ? downloadUrl.slice(4) : downloadUrl;
    const response = await apiClient.get(path, { responseType: 'blob' });
    const url = window.URL.createObjectURL(response.data);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.URL.revokeObjectURL(url);
  },
};

export default packagesApi;
