import { requestJson } from './request';
import type { ApiResult } from '../types';
import type { UserProfileView } from '../types';

export function getUserProfile(userId: string): Promise<ApiResult<UserProfileView>> {
  return requestJson<UserProfileView>(
    `/users/${encodeURIComponent(userId)}`,
    {
      method: 'GET',
      headers: {
        'X-Current-User-Id': userId,
      },
    },
    '用户资料获取失败',
  );
}

export function setUserPin(userId: string, newPin: string): Promise<ApiResult<UserProfileView>> {
  return requestJson<UserProfileView>(
    `/users/${encodeURIComponent(userId)}/pin`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Current-User-Id': userId,
      },
      body: JSON.stringify({ newPin }),
    },
    'PIN 设置失败',
  );
}

export function changeUserPin(
  userId: string,
  currentPin: string,
  newPin: string,
): Promise<ApiResult<UserProfileView>> {
  return requestJson<UserProfileView>(
    `/users/${encodeURIComponent(userId)}/pin`,
    {
      method: 'PUT',
      headers: {
        'Content-Type': 'application/json',
        'X-Current-User-Id': userId,
      },
      body: JSON.stringify({ currentPin, newPin }),
    },
    'PIN 修改失败',
  );
}

export function clearUserPin(
  userId: string,
  currentPin: string,
): Promise<ApiResult<UserProfileView>> {
  return requestJson<UserProfileView>(
    `/users/${encodeURIComponent(userId)}/pin`,
    {
      method: 'DELETE',
      headers: {
        'Content-Type': 'application/json',
        'X-Current-User-Id': userId,
      },
      body: JSON.stringify({ currentPin }),
    },
    'PIN 清除失败',
  );
}
