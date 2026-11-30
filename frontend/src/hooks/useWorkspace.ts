import { useCallback, useEffect, useRef, useState } from 'react';

import { fetchWorkspace } from '../lib/api/learning';
import type { WorkspaceResponse } from '../lib/types';

type WorkspaceLoadResult = {
  data: WorkspaceResponse | null;
  errorText: string | null;
};

// Module-level cache keyed by sessionId — deduplicates concurrent requests
const workspaceCache = new Map<string, WorkspaceResponse>();
const pendingRequests = new Map<string, Promise<WorkspaceLoadResult>>();

/** Clear module-level workspace cache — for test cleanup only. */
export function clearWorkspaceCache(): void {
  workspaceCache.clear();
  pendingRequests.clear();
}

export interface UseWorkspaceReturn {
  workspace: WorkspaceResponse | null;
  isLoading: boolean;
  loadError: string | null;
  refresh: () => Promise<void>;
}

export function useWorkspace(
  sessionId: string | null | undefined,
  scopeKey?: string | null,
): UseWorkspaceReturn {
  const cacheKey = sessionId ? `${sessionId}:${scopeKey ?? 'default'}` : null;
  const requestSeqRef = useRef(0);
  const [workspace, setWorkspace] = useState<WorkspaceResponse | null>(
    () => (cacheKey ? workspaceCache.get(cacheKey) ?? null : null),
  );
  const [isLoading, setIsLoading] = useState(
    Boolean(cacheKey && !workspaceCache.has(cacheKey)),
  );
  const [loadError, setLoadError] = useState<string | null>(null);

  const load = useCallback(async (forceRefresh: boolean) => {
    if (!sessionId || !cacheKey) {
      requestSeqRef.current += 1;
      setWorkspace(null);
      setIsLoading(false);
      setLoadError(null);
      return;
    }

    if (!forceRefresh && workspaceCache.has(cacheKey)) {
      const cached = workspaceCache.get(cacheKey)!;
      setWorkspace(cached);
      setIsLoading(false);
      setLoadError(null);
      return;
    }

    // Deduplicate concurrent requests for the same sessionId
    const pending = pendingRequests.get(cacheKey);
    if (pending && !forceRefresh) {
      const pendingSeq = requestSeqRef.current + 1;
      requestSeqRef.current = pendingSeq;
      const result = await pending;
      if (pendingSeq !== requestSeqRef.current) {
        return;
      }
      setWorkspace(result.data);
      setLoadError(result.errorText);
      setIsLoading(false);
      return;
    }

    const requestSeq = requestSeqRef.current + 1;
    requestSeqRef.current = requestSeq;

    if (!forceRefresh) {
      setWorkspace(null);
      setIsLoading(true);
    }
    setLoadError(null);

    const request = fetchWorkspace(sessionId).then((result) => {
      pendingRequests.delete(cacheKey);
      if (result.error) {
        return { data: null, errorText: result.error.message };
      }
      workspaceCache.set(cacheKey, result.data);
      return { data: result.data, errorText: null };
    });

    if (!forceRefresh) {
      pendingRequests.set(cacheKey, request);
    }

    const result = await request;

    if (requestSeq !== requestSeqRef.current) {
      return;
    }

    setWorkspace(result.data);
    setLoadError(result.errorText);
    setIsLoading(false);
  }, [cacheKey, sessionId]);

  useEffect(() => {
    void load(false);
  }, [load]);

  const refresh = useCallback(async () => {
    if (!cacheKey) {
      return;
    }
    workspaceCache.delete(cacheKey);
    await load(true);
  }, [cacheKey, load]);

  return { workspace, isLoading, loadError, refresh };
}
