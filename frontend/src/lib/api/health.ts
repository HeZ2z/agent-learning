import { getConfiguredApiBaseUrl } from '../env';
import type { ApiResult, HealthResponse } from '../types';
import { joinApiPath } from './request';

type FetchHealthOptions = {
  signal?: AbortSignal;
};

export async function fetchHealthStatus(
  options: FetchHealthOptions = {},
): Promise<ApiResult<HealthResponse>> {
  try {
    const response = await fetch(joinApiPath(getConfiguredApiBaseUrl(), 'health'), {
      method: 'GET',
      headers: {
        Accept: 'application/json',
      },
      signal: options.signal,
    });

    if (!response.ok) {
      return {
        data: null,
        error: {
          message: `健康检查失败，HTTP ${response.status}`,
          status: response.status,
        },
      };
    }

    const data = (await response.json()) as HealthResponse;

    return {
      data,
      error: null,
    };
  } catch (error) {
    return {
      data: null,
      error: {
        message:
          error instanceof Error ? error.message : '健康检查请求失败。',
      },
    };
  }
}
