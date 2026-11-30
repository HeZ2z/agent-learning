import { requestJson } from './request';
import type {
  ResourceStudioView,
  ResourceStudioItem,
  ResourceStudioVersion,
  ResourceStudioVersionList,
  ResourceStudioResourceType,
  ResourceStudioVersionCreate,
  ResourceStudioAsyncVersionCreateResponse,
  ResourceStudioVersionUpdate,
  ResourceStudioVersionFeedbackCreate,
  ResourceStudioVersionFeedbackRead,
} from '../types';
import { getConfiguredApiBaseUrl } from '../env';
import { joinApiPath } from './request';

export function fetchResourceStudio(
  sessionId: string,
  nodeId: string,
) {
  return requestJson<ResourceStudioView>(
    `learning-sessions/${encodeURIComponent(sessionId)}/path-nodes/${encodeURIComponent(nodeId)}/resource-studio`,
    { method: 'GET' },
    '获取资源工作室失败',
  );
}

export function fetchResourceStudioItem(
  sessionId: string,
  nodeId: string,
  resourceType: ResourceStudioResourceType,
) {
  return requestJson<ResourceStudioItem>(
    `learning-sessions/${encodeURIComponent(sessionId)}/path-nodes/${encodeURIComponent(nodeId)}/resource-studio/items/${resourceType}`,
    { method: 'GET' },
    '获取资源项失败',
  );
}

export function createResourceStudioVersion(
  sessionId: string,
  nodeId: string,
  resourceType: ResourceStudioResourceType,
  body: ResourceStudioVersionCreate = {},
) {
  return requestJson<ResourceStudioVersion | ResourceStudioAsyncVersionCreateResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/path-nodes/${encodeURIComponent(nodeId)}/resource-studio/items/${resourceType}/versions`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    },
    '生成资源失败',
  );
}

export function buildAgentRunEventsUrl(eventsUrl: string) {
  return joinApiPath(getConfiguredApiBaseUrl(), eventsUrl.replace(/^\/api\/v1\/?/, ''));
}

export function isAsyncVersionCreateResponse(
  value: ResourceStudioVersion | ResourceStudioAsyncVersionCreateResponse | null,
): value is ResourceStudioAsyncVersionCreateResponse {
  return Boolean(value && 'agentRunId' in value && 'eventsUrl' in value);
}

export function fetchResourceStudioVersions(
  sessionId: string,
  nodeId: string,
  resourceType: ResourceStudioResourceType,
  limit = 20,
  offset = 0,
) {
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  return requestJson<ResourceStudioVersionList>(
    `learning-sessions/${encodeURIComponent(sessionId)}/path-nodes/${encodeURIComponent(nodeId)}/resource-studio/items/${resourceType}/versions?${params}`,
    { method: 'GET' },
    '获取版本列表失败',
  );
}

export function fetchResourceStudioVersion(
  sessionId: string,
  nodeId: string,
  resourceType: ResourceStudioResourceType,
  versionId: string,
) {
  return requestJson<ResourceStudioVersion>(
    `learning-sessions/${encodeURIComponent(sessionId)}/path-nodes/${encodeURIComponent(nodeId)}/resource-studio/items/${resourceType}/versions/${encodeURIComponent(versionId)}`,
    { method: 'GET' },
    '获取版本详情失败',
  );
}

export function renameResourceStudioVersion(
  sessionId: string,
  nodeId: string,
  resourceType: ResourceStudioResourceType,
  versionId: string,
  body: ResourceStudioVersionUpdate,
) {
  return requestJson<ResourceStudioVersion>(
    `learning-sessions/${encodeURIComponent(sessionId)}/path-nodes/${encodeURIComponent(nodeId)}/resource-studio/items/${resourceType}/versions/${encodeURIComponent(versionId)}`,
    {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    },
    '重命名资源失败',
  );
}

export function deleteResourceStudioVersion(
  sessionId: string,
  nodeId: string,
  resourceType: ResourceStudioResourceType,
  versionId: string,
) {
  return requestJson<void>(
    `learning-sessions/${encodeURIComponent(sessionId)}/path-nodes/${encodeURIComponent(nodeId)}/resource-studio/items/${resourceType}/versions/${encodeURIComponent(versionId)}`,
    { method: 'DELETE' },
    '删除资源失败',
  );
}

export function submitResourceStudioVersionFeedback(
  sessionId: string,
  nodeId: string,
  resourceType: ResourceStudioResourceType,
  versionId: string,
  body: ResourceStudioVersionFeedbackCreate,
) {
  return requestJson<ResourceStudioVersionFeedbackRead>(
    `learning-sessions/${encodeURIComponent(sessionId)}/path-nodes/${encodeURIComponent(nodeId)}/resource-studio/items/${resourceType}/versions/${encodeURIComponent(versionId)}/feedback`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    },
    '提交反馈失败',
  );
}
