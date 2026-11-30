import { requestJson } from './request';
import type { ApiResult } from '../types';
import type { IdentityRequest, IdentityResponse } from '../types';

export function postIdentity(input: IdentityRequest): Promise<ApiResult<IdentityResponse>> {
  return requestJson<IdentityResponse>(
    '/identity',
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(input),
    },
    '身份建立或恢复失败',
  );
}

export function getResumeContext(userId: string): Promise<ApiResult<IdentityResponse>> {
  return requestJson<IdentityResponse>(
    `/users/${encodeURIComponent(userId)}/resume-context`,
    {
      method: 'GET',
      headers: {
        'X-Current-User-Id': userId,
      },
    },
    '续学上下文获取失败',
  );
}
