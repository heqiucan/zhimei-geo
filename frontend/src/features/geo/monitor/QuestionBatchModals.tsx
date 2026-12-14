import { FolderKanban, GitMerge } from 'lucide-react';
import type { GeoQuestionRowItem } from '../../../api/types';
import { ModalDialog } from '../../../shared/geoComponents';

export function QuestionBatchCategoryModal({
  selectedCount,
  serviceLines,
  catServiceLine,
  setCatServiceLine,
  catIntent,
  setCatIntent,
  catPriority,
  setCatPriority,
  catBatch,
  setCatBatch,
  busyAction,
  onConfirm,
  onClose,
}: {
  selectedCount: number;
  serviceLines: { name: string; count: number }[];
  catServiceLine: string;
  setCatServiceLine: (v: string) => void;
  catIntent: string;
  setCatIntent: (v: string) => void;
  catPriority: '' | 'high' | 'medium' | 'low';
  setCatPriority: (v: '' | 'high' | 'medium' | 'low') => void;
  catBatch: string;
  setCatBatch: (v: string) => void;
  busyAction: boolean;
  onConfirm: () => void;
  onClose: () => void;
}) {
  return (
    <ModalDialog
      title={`批量调整分类、优先级与专题（已选 ${selectedCount} 题）`}
      subtitle="留空的字段将保持原值不变；支持输入新业务线名称自动扩展分类"
      onClose={onClose}
    >
      <div className="stack">
        <div className="field">
          <label>业务线</label>
          <input
            list="batch-cat-sl"
            value={catServiceLine}
            onChange={(e) => setCatServiceLine(e.target.value)}
            placeholder="留空不修改，或输入新业务线如：口腔美容"
          />
          <datalist id="batch-cat-sl">
            {serviceLines.map((sl) => (
              <option key={sl.name} value={sl.name} />
            ))}
          </datalist>
        </div>
        <div className="grid-2">
          <div className="field">
            <label>意图分类</label>
            <input
              value={catIntent}
              onChange={(e) => setCatIntent(e.target.value)}
              placeholder="留空不修改，如：价格与费用构成"
            />
          </div>
          <div className="field">
            <label>优先级</label>
            <select
              value={catPriority}
              onChange={(e) => setCatPriority(e.target.value as '' | 'high' | 'medium' | 'low')}
            >
              <option value="">不修改优先级</option>
              <option value="high">高优先级</option>
              <option value="medium">中优先级</option>
              <option value="low">低优先级</option>
            </select>
          </div>
        </div>
        <div className="field">
          <label>专题 / 批次标签</label>
          <input
            value={catBatch}
            onChange={(e) => setCatBatch(e.target.value)}
            placeholder="留空不修改，如：双12热玛吉专项"
          />
        </div>
        <div className="form-actions" style={{ justifyContent: 'flex-end' }}>
          <button type="button" className="btn" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn primary"
            disabled={busyAction}
            onClick={onConfirm}
          >
            <FolderKanban size={14} />
            确认批量更新
          </button>
        </div>
      </div>
    </ModalDialog>
  );
}

export function QuestionMergeClusterModal({
  selectedRows,
  mergeCanonicalId,
  setMergeCanonicalId,
  mergeClusterName,
  setMergeClusterName,
  busyAction,
  onConfirm,
  onClose,
}: {
  selectedRows: GeoQuestionRowItem[];
  mergeCanonicalId: string;
  setMergeCanonicalId: (v: string) => void;
  mergeClusterName: string;
  setMergeClusterName: (v: string) => void;
  busyAction: boolean;
  onConfirm: () => void;
  onClose: () => void;
}) {
  return (
    <ModalDialog
      title={`合并为同一话题簇（已选 ${selectedRows.length} 题）`}
      subtitle="选择 1 条作为标准代表问法（负责发给 AI 探测），其余自动折叠为同义变体语料，不重复花钱测"
      onClose={onClose}
    >
      <div className="stack">
        <div className="field">
          <label>选择主代表问法</label>
          <select
            value={mergeCanonicalId}
            onChange={(e) => setMergeCanonicalId(e.target.value)}
          >
            {selectedRows.map((r) => (
              <option key={r.id} value={r.id}>
                {r.text}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label>话题簇名称（可选）</label>
          <input
            value={mergeClusterName}
            onChange={(e) => setMergeClusterName(e.target.value)}
            placeholder="例如：眼部整形 · 双眼皮价格咨询"
          />
        </div>
        <div className="form-actions" style={{ justifyContent: 'flex-end' }}>
          <button type="button" className="btn" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn primary"
            disabled={busyAction}
            onClick={onConfirm}
          >
            <GitMerge size={14} />
            确认合并归簇
          </button>
        </div>
      </div>
    </ModalDialog>
  );
}
