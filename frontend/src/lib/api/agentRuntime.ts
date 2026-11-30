import { requestJson } from './request';
import type { AgentRunRead } from '../types';

export function getAgentRun(runId: string) {
  return requestJson<AgentRunRead>(
    `agent-runs/${encodeURIComponent(runId)}`,
    { method: 'GET' },
    '获取编排运行状态失败',
  );
}
