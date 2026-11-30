import { useCallback, useEffect, useRef, useState } from 'react';

import { fetchNodeConversation } from '../lib/api/learning';
import type { NodeConversationResponse } from '../lib/types';

type NodeConversationLoadResult = {
  data: NodeConversationResponse | null;
  errorText: string | null;
};

const conversationCache = new Map<string, NodeConversationResponse>();
const pendingRequests = new Map<string, Promise<NodeConversationLoadResult>>();

export function clearNodeConversationCache(): void {
  conversationCache.clear();
  pendingRequests.clear();
}

export function useNodeConversation(
  sessionId: string | null | undefined,
  nodeId: string | null | undefined,
) {
  const cacheKey = sessionId && nodeId ? `${sessionId}:${nodeId}` : null;
  const requestSeqRef = useRef(0);
  const [conversation, setConversation] = useState<NodeConversationResponse | null>(
    () => (cacheKey ? conversationCache.get(cacheKey) ?? null : null),
  );
  const [isLoading, setIsLoading] = useState(Boolean(cacheKey && !conversationCache.has(cacheKey)));
  const [loadError, setLoadError] = useState<string | null>(null);

  const load = useCallback(async (forceRefresh: boolean) => {
    if (!sessionId || !nodeId || !cacheKey) {
      requestSeqRef.current += 1;
      setConversation(null);
      setIsLoading(false);
      setLoadError(null);
      return;
    }

    if (!forceRefresh && conversationCache.has(cacheKey)) {
      setConversation(conversationCache.get(cacheKey)!);
      setIsLoading(false);
      setLoadError(null);
      return;
    }

    const pending = pendingRequests.get(cacheKey);
    if (pending && !forceRefresh) {
      const pendingSeq = requestSeqRef.current + 1;
      requestSeqRef.current = pendingSeq;
      const result = await pending;
      if (pendingSeq !== requestSeqRef.current) return;
      setConversation(result.data);
      setLoadError(result.errorText);
      setIsLoading(false);
      return;
    }

    const requestSeq = requestSeqRef.current + 1;
    requestSeqRef.current = requestSeq;
    if (!forceRefresh) {
      setConversation(null);
      setIsLoading(true);
    }
    setLoadError(null);

    const request = fetchNodeConversation(sessionId, nodeId).then((result) => {
      pendingRequests.delete(cacheKey);
      if (result.error) {
        return { data: null, errorText: result.error.message };
      }
      conversationCache.set(cacheKey, result.data);
      return { data: result.data, errorText: null };
    });

    if (!forceRefresh) {
      pendingRequests.set(cacheKey, request);
    }

    const result = await request;
    if (requestSeq !== requestSeqRef.current) return;
    setConversation(result.data);
    setLoadError(result.errorText);
    setIsLoading(false);
  }, [cacheKey, nodeId, sessionId]);

  useEffect(() => {
    void load(false);
  }, [load]);

  const refresh = useCallback(async () => {
    if (!cacheKey) return;
    conversationCache.delete(cacheKey);
    await load(true);
  }, [cacheKey, load]);

  return { conversation, isLoading, loadError, refresh };
}
