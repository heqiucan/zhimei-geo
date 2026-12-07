import { useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  FileSpreadsheet,
  FileText,
  FileUp,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import { api } from '../../../api/client';
import type { GeoProject, KnowledgeImportFileResponse } from '../../../api/types';
import { useGeoStore } from '../../../shared/geoStore';

interface KnowledgeBatchImportPanelProps {
  project: GeoProject;
  canCreate: boolean;
  onImported: () => Promise<void>;
  onBack: () => void;
}

const SAMPLE_PASTE_TEMPLATE = `机构执业许可证公示
本院持有卫健委核准《医疗机构执业许可证》，登记号：PDY-2026-8801，核准诊疗科目包含美容外科、美容皮肤科、麻醉科，有效期至 2029-12-31。

热玛吉五代官方正品授权
本院已获索塔热玛吉官方机构认证，到院支持四维验真（机身码、治疗头封条、官方小程序机构核验与操作医师备案），有效期至 2028-06-30。`;

export default function KnowledgeBatchImportPanel({
  project,
  canCreate,
  onImported,
  onBack,
}: KnowledgeBatchImportPanelProps) {
  const { notify } = useGeoStore();
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [rawText, setRawText] = useState('');
  const [preview, setPreview] = useState<KnowledgeImportFileResponse | null>(null);
  const [selectedIndices, setSelectedIndices] = useState<Set<number>>(new Set());
  const [scanning, setScanning] = useState(false);
  const [committing, setCommitting] = useState(false);
  const [error, setError] = useState('');

  const handleFileChange = (file: File | null) => {
    setSelectedFile(file);
    setPreview(null);
    setSelectedIndices(new Set());
    setError('');
  };

  const handleDryRun = async () => {
    if (!selectedFile && !rawText.trim()) {
      setError('请先选择本地 CSV / XLSX / DOCX / PDF 文件，或粘贴机构事实资料文本。');
      return;
    }
    setScanning(true);
    setError('');
    try {
      const res = await api.importKnowledgeFile(project.id, {
        file: selectedFile,
        rawText: selectedFile ? undefined : rawText,
        dryRun: true,
      });
      setPreview(res);
      const nextSelected = new Set<number>();
      for (const item of res.items) {
        if (item.selected && !item.privacy_blocked) {
          nextSelected.add(item.index);
        }
      }
      setSelectedIndices(nextSelected);
      if (res.privacy_blocked_count > 0) {
        notify(
          `预检完成：识别 ${res.raw_chunk_count} 条，其中 ${res.privacy_blocked_count} 条命中隐私硬拦截已自动屏蔽。`
        );
      } else {
        notify(`预检完成：识别 ${res.raw_chunk_count} 条，可勾选确认后批量入库为「待审」草稿。`);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '文档解析与隐私预检失败');
    } finally {
      setScanning(false);
    }
  };

  const toggleIndex = (idx: number, blocked: boolean) => {
    if (blocked) return;
    setSelectedIndices((prev) => {
      const next = new Set(prev);
      if (next.has(idx)) next.delete(idx);
      else next.add(idx);
      return next;
    });
  };

  const selectAllClean = () => {
    if (!preview) return;
    const next = new Set<number>();
    for (const item of preview.items) {
      if (!item.privacy_blocked && !item.duplicate_existing) {
        next.add(item.index);
      }
    }
    setSelectedIndices(next);
  };

  const handleCommit = async () => {
    if (!preview || selectedIndices.size === 0) return;
    setCommitting(true);
    setError('');
    try {
      const res = await api.importKnowledgeFile(project.id, {
        file: selectedFile,
        rawText: selectedFile ? undefined : rawText,
        dryRun: false,
        selectedIndices: Array.from(selectedIndices).sort((a, b) => a - b),
      });
      notify(
        `批量导入完成：成功入库 ${res.created_count} 条至「待合规审核」草稿` +
          (res.privacy_blocked_count > 0 ? `（已拦截 ${res.privacy_blocked_count} 条含隐私条目）` : '') +
          '。'
      );
      setSelectedFile(null);
      setRawText('');
      setPreview(null);
      setSelectedIndices(new Set());
      if (fileInputRef.current) fileInputRef.current.value = '';
      await onImported();
    } catch (err) {
      setError(err instanceof Error ? err.message : '批量入库失败');
    } finally {
      setCommitting(false);
    }
  };

  const resetAll = () => {
    setSelectedFile(null);
    setRawText('');
    setPreview(null);
    setSelectedIndices(new Set());
    setError('');
    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      <div
        className="alert"
        style={{
          display: 'flex',
          alignItems: 'flex-start',
          justifyContent: 'space-between',
          gap: 12,
          flexWrap: 'wrap',
        }}
      >
        <div style={{ display: 'flex', gap: 10, alignItems: 'flex-start' }}>
          <ShieldCheck size={18} color="var(--accent)" style={{ marginTop: 2, flexShrink: 0 }} />
          <div>
            <strong>机构资料批量导入 · 强制预检 + 隐私硬拦截门禁</strong>
            <div className="muted" style={{ marginTop: 4, lineHeight: 1.6 }}>
              支持 <strong>CSV / XLSX / DOCX / PDF</strong> 与纯文本批量拆分为结构化事实草稿（自动识别分类、广审/登记号与有效期）。
              入库前强制调用合规护栏执行隐私硬拦截（挡住手机号、身份证号、患者病历号/姓名），确认后统一进入「待合规审核」状态，不会绕过法务签发。
            </div>
          </div>
        </div>
        <button type="button" className="btn" onClick={onBack}>
          返回事实台账
        </button>
      </div>

      {!canCreate && (
        <div className="alert error" role="alert">
          当前账号角色为只读访客（viewer），仅可查看已有事实，不可批量导入资料。
        </div>
      )}

      {error && (
        <div className="alert error" role="alert">
          {error}
        </div>
      )}

      <div className="grid-2" style={{ alignItems: 'stretch' }}>
        <div
          className="card"
          style={{
            background: 'var(--surface-elevated)',
            border: '1.5px dashed var(--border-strong)',
            display: 'flex',
            flexDirection: 'column',
            justifyContent: 'space-between',
            gap: 12,
          }}
        >
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <FileUp size={20} color="var(--accent)" />
              <strong>方式一：上传机构文档 / 表格</strong>
            </div>
            <p className="muted" style={{ margin: 0, lineHeight: 1.6 }}>
              支持医院《执业许可证》说明、医生简介 DOCX、授权清单 CSV/XLSX、可复制文本 PDF（单文件上限 8MB）。表格支持列头：标题 / 分类 / 凭证号 / 有效期 / 正文。
            </p>
            <input
              ref={fileInputRef}
              type="file"
              accept=".csv,.tsv,.txt,.xlsx,.docx,.pdf"
              disabled={!canCreate}
              aria-label="选择批量导入文件"
              onChange={(e) => handleFileChange(e.target.files?.[0] || null)}
              style={{ marginTop: 4 }}
            />
            {selectedFile && (
              <div
                className="badge good"
                style={{ alignSelf: 'flex-start', display: 'inline-flex', alignItems: 'center', gap: 6 }}
              >
                <FileSpreadsheet size={13} />
                已选文件：{selectedFile.name}（{(selectedFile.size / 1024).toFixed(1)} KB）
              </div>
            )}
          </div>
          <div className="muted" style={{ fontSize: 12 }}>
            提示：选择本地文件后将优先解析上传文件；如需改用右侧粘贴文本，点击「清空重置」即可。
          </div>
        </div>

        <div
          className="card"
          style={{
            background: 'var(--surface-elevated)',
            display: 'flex',
            flexDirection: 'column',
            gap: 8,
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <FileText size={18} color="var(--accent)" />
              <strong>方式二：直接粘贴多段资料或 CSV</strong>
            </div>
            <button
              type="button"
              className="btn"
              disabled={!canCreate}
              onClick={() => {
                setSelectedFile(null);
                if (fileInputRef.current) fileInputRef.current.value = '';
                setRawText(SAMPLE_PASTE_TEMPLATE);
                setPreview(null);
                setError('');
              }}
            >
              填入示例资料
            </button>
          </div>
          <textarea
            aria-label="粘贴机构事实资料文本"
            rows={7}
            disabled={!canCreate}
            value={rawText}
            onChange={(e) => {
              setRawText(e.target.value);
              if (selectedFile) {
                setSelectedFile(null);
                if (fileInputRef.current) fileInputRef.current.value = '';
              }
              setPreview(null);
            }}
            placeholder="按空行分隔多条事实（首行为标题，次行为正文），或直接粘贴带表头的 CSV / TSV..."
          />
        </div>
      </div>

      <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
        <button
          type="button"
          className="btn primary"
          disabled={!canCreate || scanning || (!selectedFile && !rawText.trim())}
          onClick={handleDryRun}
        >
          <ShieldCheck size={15} />
          {scanning ? '正在解析并执行隐私扫描...' : '第一步：执行 dry_run 预览与隐私扫描'}
        </button>
        {(selectedFile || rawText || preview) && (
          <button type="button" className="btn" onClick={resetAll} disabled={scanning || committing}>
            <RotateCcw size={14} />
            清空重置
          </button>
        )}
      </div>

      {preview && (
        <div
          className="card"
          style={{
            background: 'var(--surface-elevated)',
            display: 'flex',
            flexDirection: 'column',
            gap: 14,
          }}
        >
          <div className="section-head">
            <div>
              <h3 style={{ margin: 0 }}>第二步：预检分拣结果 · {preview.filename}</h3>
              <p className="muted" style={{ margin: '4px 0 0' }}>
                当前为 dry_run 预览，尚未写入数据库。命中隐私硬拦截的条目已永久锁定禁止勾选。
              </p>
            </div>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <span className="badge">共拆分 {preview.raw_chunk_count} 条</span>
              <span className="badge good">可入库待审 {preview.ready_count} 条</span>
              {preview.privacy_blocked_count > 0 && (
                <span className="badge danger">隐私硬拦截 {preview.privacy_blocked_count} 条</span>
              )}
              {preview.expired_count > 0 && (
                <span className="badge warn">已过期提醒 {preview.expired_count} 条</span>
              )}
              {preview.duplicate_count > 0 && (
                <span className="badge warn">疑似重名 {preview.duplicate_count} 条</span>
              )}
            </div>
          </div>

          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <div style={{ display: 'flex', gap: 8 }}>
              <button type="button" className="btn" onClick={selectAllClean}>
                全选干净条目 ({preview.ready_count})
              </button>
              <button type="button" className="btn" onClick={() => setSelectedIndices(new Set())}>
                清空勾选
              </button>
            </div>
            <button
              type="button"
              className="btn primary"
              disabled={!canCreate || committing || selectedIndices.size === 0}
              onClick={handleCommit}
            >
              <CheckCircle2 size={15} />
              {committing
                ? '正在写入待审草稿...'
                : `确认入库 ${selectedIndices.size} 条至「待合规审核」`}
            </button>
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {preview.items.map((item) => {
              const checked = selectedIndices.has(item.index);
              return (
                <div
                  key={item.index}
                  className="card"
                  style={{
                    padding: 12,
                    borderColor: item.privacy_blocked
                      ? 'var(--danger, #dc2626)'
                      : checked
                        ? 'var(--accent)'
                        : undefined,
                    opacity: item.privacy_blocked ? 0.85 : 1,
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'flex-start', gap: 10 }}>
                    <input
                      type="checkbox"
                      aria-label={`选择导入条目 ${item.title}`}
                      disabled={item.privacy_blocked}
                      checked={checked}
                      onChange={() => toggleIndex(item.index, item.privacy_blocked)}
                      style={{ marginTop: 4 }}
                    />
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          gap: 8,
                          flexWrap: 'wrap',
                        }}
                      >
                        <strong>{item.title}</strong>
                        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                          <span className="badge">{item.category}</span>
                          {item.approval_number && (
                            <span className="badge">凭证号：{item.approval_number}</span>
                          )}
                          {item.expires_at && (
                            <span
                              className={`badge ${
                                item.expiry_status === 'expired'
                                  ? 'danger'
                                  : item.expiry_status === 'expiring_soon'
                                    ? 'warn'
                                    : 'good'
                              }`}
                            >
                              {item.expiry_status === 'expired'
                                ? `已过期 ${item.expires_at.slice(0, 10)}`
                                : item.expiry_status === 'expiring_soon'
                                  ? `临期 ${item.expires_at.slice(0, 10)}`
                                  : `有效至 ${item.expires_at.slice(0, 10)}`}
                            </span>
                          )}
                          {item.duplicate_existing && <span className="badge warn">疑似重名</span>}
                          {item.privacy_blocked && (
                            <span className="badge danger">
                              <ShieldAlert size={12} />
                              隐私硬拦截 · 禁止入库
                            </span>
                          )}
                        </div>
                      </div>

                      <p
                        style={{
                          margin: '6px 0 0',
                          fontSize: 13,
                          lineHeight: 1.6,
                          whiteSpace: 'pre-wrap',
                          color: 'var(--text-secondary)',
                        }}
                      >
                        {item.content_text}
                      </p>

                      {item.privacy_reasons.length > 0 && (
                        <div className="alert error" style={{ marginTop: 8, padding: '8px 10px' }}>
                          {item.privacy_reasons.map((reason, idx) => (
                            <div key={idx} style={{ fontSize: 12 }}>
                              • {reason}
                            </div>
                          ))}
                        </div>
                      )}

                      {item.guardrail_warnings.length > 0 && (
                        <div
                          className="muted"
                          style={{
                            marginTop: 6,
                            fontSize: 12,
                            display: 'flex',
                            alignItems: 'center',
                            gap: 6,
                            flexWrap: 'wrap',
                          }}
                        >
                          <AlertTriangle size={13} color="var(--warn, #d97706)" />
                          <span>合规审校提示：{item.guardrail_warnings.slice(0, 2).join('；')}</span>
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
