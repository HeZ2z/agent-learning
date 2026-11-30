import { getConfiguredApiBaseUrl } from '../env';
import type { ApiError, ApiResult } from '../types';

type ApiErrorBody = {
  error?: string;
  message?: string;
  details?: Record<string, unknown>;
};

export function joinApiPath(baseUrl: string, path: string) {
  const normalizedBase = baseUrl.replace(/\/+$/, '');
  const normalizedPath = path.replace(/^\/+/, '');

  return `${normalizedBase}/${normalizedPath}`;
}

export async function requestJson<T>(
  path: string,
  init: RequestInit,
  failureMessage: string,
): Promise<ApiResult<T>> {
  try {
    const response = await fetch(joinApiPath(getConfiguredApiBaseUrl(), path), {
      ...init,
      headers: {
        Accept: 'application/json',
        ...init.headers,
      },
    });

    if (response.status === 204) {
      return { data: null as unknown as T, error: null };
    }

    if (!response.ok) {
      const errorBody = await readErrorBody(response);
      return {
        data: null,
        error: buildApiError(failureMessage, response.status, errorBody),
      };
    }

    const data = (await response.json()) as T;

    return {
      data,
      error: null,
    };
  } catch (error) {
    return {
      data: null,
      error: {
        message: error instanceof Error ? error.message : failureMessage,
      },
    };
  }
}

async function readErrorBody(response: Response): Promise<ApiErrorBody | null> {
  try {
    return (await response.json()) as ApiErrorBody;
  } catch {
    return null;
  }
}

function buildApiError(
  failureMessage: string,
  status: number,
  body: ApiErrorBody | null,
): ApiError {
  if (body?.error === 'CODE_LAB_SUBMISSION_VALIDATION_FAILED') {
    const violations = body.details?.violations;
    const violationList = Array.isArray(violations) ? violations : [];
    const violationText = violationList
      .map((v: Record<string, unknown>) => {
        const msg = typeof v.message === 'string' ? v.message : '';
        const line = typeof v.line === 'number' ? `（第 ${v.line} 行）` : '';
        return `${msg}${line}`;
      })
      .join('；');

    return {
      message: violationText
        ? `${body.message ?? failureMessage} ${violationText}`
        : (body.message ?? failureMessage),
      status,
      error: body.error,
      details: body.details,
    };
  }

  return {
    message:
      typeof body?.message === 'string'
        ? `${failureMessage}，${body.message}`
        : `${failureMessage}，HTTP ${status}`,
    status,
    error: body?.error,
    details: body?.details,
  };
}
