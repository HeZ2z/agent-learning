import { useCallback, useEffect, useState } from 'react';

import {
  activateMaterial,
  closeMaterialSession,
  getMaterialSession,
} from '../lib/api/learning';
import type { MaterialSessionView } from '../lib/types';
import { MaterialLibraryPanel } from '../components/MaterialLibraryPanel';
import { MaterialWorkspace } from '../components/MaterialWorkspace';

type MaterialStudyPageProps = {
  studentId: string;
  sessionId: string | null;
};

export function MaterialStudyPage({
  studentId,
  sessionId,
}: MaterialStudyPageProps) {
  const [sessionView, setSessionView] = useState<MaterialSessionView | null>(null);
  const [sessionLoading, setSessionLoading] = useState(false);
  const [sessionError, setSessionError] = useState<string | null>(null);

  const fetchSession = useCallback(async () => {
    if (!sessionId) {
      setSessionView(null);
      setSessionLoading(false);
      return;
    }

    setSessionLoading(true);
    setSessionError(null);

    const result = await getMaterialSession(sessionId);
    if (result.data) {
      setSessionView(result.data);
    } else {
      setSessionError(result.error?.message ?? '获取资料研读空间失败');
      setSessionView(null);
    }

    setSessionLoading(false);
  }, [sessionId]);

  useEffect(() => {
    void fetchSession();
  }, [fetchSession]);

  const handleActivate = useCallback(
    (materialId: string) => {
      if (!sessionId) return;

      void (async () => {
        const result = await activateMaterial(sessionId, { materialId });
        if (result.data) {
          setSessionView(result.data);
        }
      })();
    },
    [sessionId],
  );

  const handleClose = useCallback(() => {
    if (!sessionId) return;

    void (async () => {
      const result = await closeMaterialSession(sessionId);
      if (result.data) {
        setSessionView(result.data);
      }
    })();
  }, [sessionId]);

  return (
    <section className="flex flex-col gap-3.5 h-[calc(100vh_-_170px)] min-h-[550px] overflow-hidden relative">
      <div className="p-4 border border-slate-200 rounded-card bg-surface-muted/50 flex flex-col gap-0.5 shrink-0">
        <p className="eyebrow m-0 text-xs text-text-muted">学生材料</p>
        <h2 className="m-0 text-lg font-bold text-text">资料研读</h2>
      </div>

      <div className="grid grid-cols-[1.1fr_1.5fr_1.2fr] gap-3.5 flex-1 overflow-hidden items-stretch relative">
        <MaterialLibraryPanel
          studentId={studentId}
          activeMaterialId={sessionView?.activeMaterial?.materialId ?? null}
          onActivate={handleActivate}
          onMaterialDeleted={() => {
            void fetchSession();
          }}
        />

        <MaterialWorkspace
          sessionView={sessionView}
          loading={sessionLoading}
          error={sessionError}
          sessionId={sessionId}
          onClose={handleClose}
          onRefresh={fetchSession}
        />
      </div>
    </section>
  );
}
