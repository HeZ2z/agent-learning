const defaultApiBaseUrl = '/api/v1';

export function getConfiguredApiBaseUrl() {
  const configuredApiBaseUrl = import.meta.env.VITE_API_BASE_URL?.trim();

  if (!configuredApiBaseUrl) {
    return defaultApiBaseUrl;
  }

  return configuredApiBaseUrl.replace(/\/+$/, '');
}
