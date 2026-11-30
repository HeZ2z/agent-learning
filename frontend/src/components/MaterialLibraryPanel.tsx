import { useState, useEffect, useCallback } from 'react';

import { createMaterial, deleteMaterial, listMaterials } from '../lib/api/learning';
import type { MaterialListItem } from '../lib/types';
import { Dialog } from './Dialog';
import { SkeletonLine } from './Skeleton';
import { Button, Input, StatusMessage, Textarea } from './ui';

type MaterialLibraryPanelProps = {
  studentId: string;
  activeMaterialId?: string | null;
  onActivate: (materialId: string) => void;
  onMaterialDeleted?: (materialId: string) => void;
};

export function MaterialLibraryPanel({
  studentId,
  activeMaterialId = null,
  onActivate,
  onMaterialDeleted,
}: MaterialLibraryPanelProps) {
  const [materials, setMaterials] = useState<MaterialListItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploadTitle, setUploadTitle] = useState('');
  const [uploadContent, setUploadContent] = useState('');
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const [deleteConfirmMaterial, setDeleteConfirmMaterial] =
    useState<MaterialListItem | null>(null);
  const [deleting, setDeleting] = useState(false);

  const loadMaterials = useCallback(async () => {
    setLoading(true);
    setError(null);

    const result = await listMaterials(studentId);
    if (result.data) {
      setMaterials(result.data.materials);
    } else {
      setError(result.error?.message ?? '获取材料列表失败');
    }

    setLoading(false);
  }, [studentId]);

  useEffect(() => {
    void loadMaterials();
  }, [loadMaterials]);

  const handleUploadSubmit = useCallback(async () => {
    if (!uploadTitle.trim() || !uploadContent.trim()) return;

    setUploading(true);
    setUploadError(null);

    const result = await createMaterial(studentId, {
      title: uploadTitle.trim(),
      content: uploadContent,
      inputMode: 'text',
    });

    if (result.data) {
      setUploadOpen(false);
      setUploadTitle('');
      setUploadContent('');
      void loadMaterials();
    } else {
      setUploadError(result.error?.message ?? '上传材料失败');
    }

    setUploading(false);
  }, [studentId, uploadTitle, uploadContent, loadMaterials]);

  const handleDelete = useCallback(async () => {
    if (!deleteConfirmMaterial) return;

    setDeleting(true);
    const result = await deleteMaterial(studentId, deleteConfirmMaterial.materialId);

    if (result.error) {
      setDeleting(false);
      return;
    }

    const deletedId = deleteConfirmMaterial.materialId;
    setDeleteConfirmMaterial(null);
    setDeleting(false);
    void loadMaterials();
    onMaterialDeleted?.(deletedId);
  }, [studentId, deleteConfirmMaterial, loadMaterials, onMaterialDeleted]);

  return (
    <div className="flex flex-col gap-2.5 h-full overflow-hidden">
      <div className="p-3.5 border border-slate-200 rounded-card bg-surface shadow-sm shrink-0 flex justify-between items-center gap-3">
        <h4 className="m-0 text-sm font-bold text-text">材料库</h4>
        <Button
          className="min-h-8 px-3 py-1.5 text-xs"
          size="sm"
          type="button"
          onClick={() => {
            setUploadOpen(true);
          }}
        >
          上传材料
        </Button>
      </div>

      {loading ? (
        <div className="p-3.5 border border-slate-200 rounded-card bg-surface shadow-sm flex flex-col gap-2 shrink-0">
          <SkeletonLine />
          <SkeletonLine />
          <SkeletonLine />
        </div>
      ) : error ? (
        <p aria-live="polite" className="p-4 border border-red-200 bg-red-50 text-red-600 rounded-card text-xs font-medium m-0">
          {error}
        </p>
      ) : materials.length === 0 ? (
        <div className="flex-1 border border-slate-200 border-dashed rounded-card bg-surface/50 flex flex-col items-center justify-center p-6 text-center text-xs text-slate-400 gap-1">
          <p className="font-bold m-0 text-slate-500">暂无材料</p>
          <p className="m-0 text-[11px]">
            点击"上传材料"按钮添加学习资料
          </p>
        </div>
      ) : (
        <div className="flex flex-col gap-2.5 overflow-y-auto pr-1 flex-1 min-h-0">
          {materials.map((material) => {
            const isActive = material.materialId === activeMaterialId;

            return (
              <div
                key={material.materialId}
                className={`p-3.5 border rounded-card bg-surface shadow-sm flex flex-col gap-2.5 hover:shadow-card-hover hover:border-slate-300 transition ${
                  isActive ? 'border-primary bg-primary-soft/10 text-primary' : 'border-slate-200'
                }`}
              >
                <div className="flex justify-between items-start gap-2">
                  <div className="text-xs font-bold text-text leading-snug">{material.title}</div>
                  {isActive ? <span className="text-[9px] font-semibold px-1.5 py-0.5 rounded-pill bg-primary text-white shrink-0">研读中</span> : null}
                </div>
                <div className="text-[10px] text-text-muted">
                  {material.charCount} 字
                  {material.truncated ? '（已截断）' : null}
                  {' · '}
                  {material.segmentCount} 段
                  {' · '}
                  {material.summaryStatus === 'ready' ? '摘要已就绪' : '未生成摘要'}
                </div>
                <div className="flex gap-2">
                  <Button
                    className="min-h-[26px] px-2.5 py-1 text-[10px]"
                    disabled={isActive}
                    size="sm"
                    variant="secondary"
                    type="button"
                    onClick={() => onActivate(material.materialId)}
                  >
                    {isActive ? '已激活' : '激活'}
                  </Button>
                  <Button
                    className="min-h-[26px] px-2.5 py-1 text-[10px]"
                    size="sm"
                    variant="secondary"
                    type="button"
                    onClick={() => {
                      setDeleteConfirmMaterial(material);
                    }}
                  >
                    删除
                  </Button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Upload dialog */}
      <Dialog
        open={uploadOpen}
        onClose={() => {
          setUploadOpen(false);
          setUploadError(null);
        }}
        title="上传材料"
        footer={
          <Button
            className="px-4 py-2 text-xs"
            disabled={uploading || !uploadTitle.trim() || !uploadContent.trim()}
            size="sm"
            type="button"
            onClick={() => {
              void handleUploadSubmit();
            }}
          >
            {uploading ? '上传中...' : '确认上传'}
          </Button>
        }
      >
        <div className="flex flex-col gap-4 p-1">
          <label className="flex flex-col gap-1.5 text-xs font-semibold text-text">
            标题
            <Input
              className="min-h-9 border-slate-200 text-xs placeholder:text-slate-400"
              value={uploadTitle}
              onChange={(e) => setUploadTitle(e.target.value)}
              placeholder="输入材料标题"
            />
          </label>
          <label className="flex flex-col gap-1.5 text-xs font-semibold text-text">
            内容
            <Textarea
              className="border-slate-200 text-xs placeholder:text-slate-400"
              value={uploadContent}
              onChange={(e) => setUploadContent(e.target.value)}
              placeholder="粘贴或输入材料内容（至少 500 字符）"
              rows={8}
            />
          </label>
          {uploadError ? (
            <StatusMessage tone="danger">{uploadError}</StatusMessage>
          ) : null}
        </div>
      </Dialog>

      {/* Delete confirmation dialog */}
      <Dialog
        open={deleteConfirmMaterial !== null}
        onClose={() => {
          setDeleteConfirmMaterial(null);
        }}
        title="确认删除"
        width="sm"
        footer={
          <>
            <Button
              className="px-3 py-1.5 text-xs"
              size="sm"
              variant="secondary"
              type="button"
              onClick={() => {
                setDeleteConfirmMaterial(null);
              }}
            >
              取消
            </Button>
            <Button
              className="px-3 py-1.5 text-xs"
              disabled={deleting}
              size="sm"
              type="button"
              onClick={() => {
                void handleDelete();
              }}
            >
              {deleting ? '删除中...' : '确认删除'}
            </Button>
          </>
        }
      >
        <p className="text-xs text-text m-0 p-1">
          确定删除「{deleteConfirmMaterial?.title}」？此操作不可恢复。
        </p>
      </Dialog>
    </div>
  );
}
