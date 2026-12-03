import { useRef, useState } from 'react';
import { CheckCircle2, FileSpreadsheet, FileUp, Sparkles, Upload } from 'lucide-react';
import { api } from '../../../api/client';
import type { GeoProject, QuestionImportFileResponse } from '../../../api/types';
import { ModalDialog } from '../../../shared/geoComponents';
import { useGeoStore } from '../../../shared/geoStore';

export default function QuestionImportModal({
  project,
  onClose,
  onImported,
}: {
  project: GeoProject;
  onClose: () => void;
  onImported: () => Promise<void> | void;
}) {
  const { notify } = useGeoStore();
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [mode, setMode] = useState<'file' | 'paste'>('file');
  const [pickedFile, setPickedFile] = useState<File | null>(null);
  const [pasteText, setPasteText] = useState('');
  const [rewriteToGeo, setRewriteToGeo] = useState(false);
  const [selectedLines, setSelectedLines] = useState<string[]>([]);

  const [preview, setPreview] = useState<QuestionImportFileResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const handlePickFile = (file: File | null) => {
    setPickedFile(file);
    setPreview(null);
    setSelectedLines([]);
    setError('');
  };

  const runPreview = async (nextRewrite = rewriteToGeo, nextFile = pickedFile) => {
    if (mode === 'file' && !nextFile) {
      setError('请先选择桌面或本地的 .csv / .xlsx 文件。');
      return;
    }
    if (mode === 'paste' && !pasteText.trim()) {
      setError('请先粘贴问题文本（支持直接从 Excel 多列复制粘贴）。');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const res = await api.importQuestionsFile(project.id, {
        file: mode === 'file' ? nextFile : null,
        rawText: mode === 'paste' ? pasteText : undefined,
        rewriteToGeo: nextRewrite,
        dryRun: true,
      });
      setPreview(res);
      setSelectedLines([]);
    } catch (err) {
      setError(err instanceof Error ? err.message : '解析文件失败');
    } finally {
      setBusy(false);
    }
  };

  const toggleServiceLine = (line: string) => {
    setSelectedLines((prev) =>
      prev.includes(line) ? prev.filter((item) => item !== line) : [...prev, line]
    );
  };

  const effectiveReadyCount = preview
    ? selectedLines.length === 0
      ? preview.ready_count
      : Object.entries(preview.service_breakdown)
          .filter(([k]) => selectedLines.includes(k))
          .reduce((sum, [, v]) => sum + v, 0)
    : 0;

  const visiblePreviewRows = preview
    ? selectedLines.length === 0
      ? preview.preview_items
      : preview.preview_items.filter((item) => selectedLines.includes(item.service_line))
    : [];

  const handleCommit = async () => {
    if (mode === 'file' && !pickedFile) {
      setError('请先选择要上传的 .csv / .xlsx 文件。');
      return;
    }
    if (mode === 'paste' && !pasteText.trim()) {
      setError('请先粘贴问题文本。');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const res = await api.importQuestionsFile(project.id, {
        file: mode === 'file' ? pickedFile : null,
        rawText: mode === 'paste' ? pasteText : undefined,
        rewriteToGeo,
        dryRun: false,
        serviceLines: selectedLines.length > 0 ? selectedLines : undefined,
      });
      notify(
        `成功导入 ${res.created_count} 个医美目标问题到 PostgreSQL（自动去重 ${res.skipped_duplicate_in_file + res.skipped_existing} 条）。`
      );
      await onImported();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : '导入失败');
    } finally {
      setBusy(false);
    }
  };

  return (
    <ModalDialog
      title="批量导入医美目标问题（支持桌面 CSV / Excel 上传）"
      subtitle="自动识别 UTF-8 / GBK 编码、多列关键词平铺、去重、城市与医美品项分类（单次最高 2,000 题）"
      onClose={onClose}
    >
      {/* Mode Switcher */}
      <div className="chip-row">
        <button
          type="button"
          className={`chip ${mode === 'file' ? 'active' : ''}`}
          onClick={() => {
            setMode('file');
            setPreview(null);
            setError('');
          }}
        >
          <FileUp size={13} />
          从桌面选择 CSV / Excel 文件
        </button>
        <button
          type="button"
          className={`chip ${mode === 'paste' ? 'active' : ''}`}
          onClick={() => {
            setMode('paste');
            setPreview(null);
            setError('');
          }}
        >
          <FileSpreadsheet size={13} />
          直接粘贴文本（兼容 Excel 多列复制）
        </button>
      </div>

      {mode === 'file' ? (
        <div
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            const f = e.dataTransfer.files?.[0] || null;
            if (f) {
              handlePickFile(f);
              void runPreview(rewriteToGeo, f);
            }
          }}
          style={{
            padding: 20,
            borderRadius: 10,
            border: '1.5px dashed var(--border-strong)',
            background: 'var(--surface-elevated)',
            textAlign: 'center',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            gap: 8,
          }}
        >
          <input
            ref={fileInputRef}
            type="file"
            accept=".csv,.xlsx,.txt,.tsv"
            style={{ display: 'none' }}
            onChange={(e) => {
              const f = e.target.files?.[0] || null;
              handlePickFile(f);
              if (f) void runPreview(rewriteToGeo, f);
            }}
          />
          <Upload size={22} color="var(--accent)" />
          {pickedFile ? (
            <>
              <strong>
                已选择：{pickedFile.name}（{(pickedFile.size / 1024).toFixed(1)} KB）
              </strong>
              <span className="muted">可直接下方确认入库，或重新选择其他桌面文件</span>
            </>
          ) : (
            <>
              <strong>点击选择桌面文件，或将 .csv / .xlsx 拖到这里</strong>
              <span className="muted">
                完美兼容 Windows Excel 导出的 GBK/UTF-8 CSV 与多列无表头问题表
              </span>
            </>
          )}
          <button
            type="button"
            className="btn"
            onClick={() => fileInputRef.current?.click()}
          >
            <FileUp size={14} />
            {pickedFile ? '更换文件' : '浏览桌面 / 本地文件'}
          </button>
        </div>
      ) : (
        <div className="field">
          <label>粘贴问题文本（支持逐行、逗号分隔，或直接从 Excel 框选多列 Ctrl+C / Ctrl+V）</label>
          <textarea
            rows={6}
            value={pasteText}
            onChange={(e) => {
              setPasteText(e.target.value);
              setPreview(null);
            }}
            placeholder={`示例：\n双眼皮手术\t打玻尿酸一针大概多少钱\n武汉皮秒激光正规的祛斑医院\t400元一针的除皱针`}
          />
        </div>
      )}

      <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, cursor: 'pointer' }}>
        <input
          type="checkbox"
          checked={rewriteToGeo}
          onChange={(e) => {
            const next = e.target.checked;
            setRewriteToGeo(next);
            if (preview) {
              void runPreview(next, pickedFile);
            }
          }}
        />
        <span>
          <Sparkles size={13} color="var(--accent)" style={{ verticalAlign: '-2px', marginRight: 4 }} />
          自动将“割双眼皮 / 打除皱针”等短搜索词补全为 AI 对话式高意向问句
        </span>
      </label>

      {error && (
        <div className="alert error" role="alert">
          {error}
        </div>
      )}

      {preview && (
        <div
          style={{
            padding: 12,
            borderRadius: 10,
            border: '1px solid var(--border)',
            background: 'var(--bg)',
            display: 'flex',
            flexDirection: 'column',
            gap: 10,
          }}
        >
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
            <span className="badge good">
              <CheckCircle2 size={12} />
              可新增 {effectiveReadyCount} 题
            </span>
            <span className="badge">共扫描 {preview.raw_cell_count} 单元格</span>
            {preview.skipped_duplicate_in_file > 0 && (
              <span className="badge warn">文件内自动去重 {preview.skipped_duplicate_in_file} 条</span>
            )}
            {preview.skipped_existing > 0 && (
              <span className="badge">题库已存在跳过 {preview.skipped_existing} 条</span>
            )}
          </div>

          {Object.keys(preview.service_breakdown).length > 0 && (
            <div>
              <div className="muted" style={{ marginBottom: 6, fontSize: 12 }}>
                按识别到的医美品项筛选入库（不勾选默认全部导入）：
              </div>
              <div className="chip-row">
                {Object.entries(preview.service_breakdown).map(([line, cnt]) => (
                  <button
                    key={line}
                    type="button"
                    className={`chip ${selectedLines.includes(line) ? 'active' : ''}`}
                    onClick={() => toggleServiceLine(line)}
                  >
                    {line} ({cnt})
                  </button>
                ))}
              </div>
            </div>
          )}

          {visiblePreviewRows.length > 0 && (
            <div style={{ maxHeight: 190, overflowY: 'auto', borderTop: '1px solid var(--border)', paddingTop: 8 }}>
              <table className="table">
                <thead>
                  <tr>
                    <th>解析后问题（预览前 {Math.min(10, visiblePreviewRows.length)} 条）</th>
                    <th>城市</th>
                    <th>品项</th>
                    <th>自动意图</th>
                  </tr>
                </thead>
                <tbody>
                  {visiblePreviewRows.slice(0, 10).map((item, idx) => (
                    <tr key={idx}>
                      <td>{item.text}</td>
                      <td className="muted">{item.city || '—'}</td>
                      <td><span className="badge">{item.service_line}</span></td>
                      <td><span className="badge accent">{item.intent}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, flexWrap: 'wrap' }}>
        <button type="button" className="btn" onClick={onClose}>
          取消
        </button>
        <button
          type="button"
          className="btn"
          disabled={busy}
          onClick={() => void runPreview()}
        >
          {busy ? '解析中...' : '解析并预览分类'}
        </button>
        <button
          type="button"
          className="btn primary"
          disabled={busy || (preview !== null && effectiveReadyCount === 0)}
          onClick={handleCommit}
        >
          {busy
            ? '写入中...'
            : preview
              ? `确认导入 ${effectiveReadyCount} 题到 PostgreSQL`
              : '直接解析并写入 PostgreSQL'}
        </button>
      </div>
    </ModalDialog>
  );
}
