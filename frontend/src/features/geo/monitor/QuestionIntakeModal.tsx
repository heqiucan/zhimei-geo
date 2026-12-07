import { useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  FileSpreadsheet,
  GitMerge,
  Plus,
  ShieldCheck,
  Sparkles,
  Upload,
} from 'lucide-react';
import { api } from '../../../api/client';
import type {
  GeoProject,
  IntakePreviewResponse,
  IntakeTriageItem,
  QuestionActivePoolType,
} from '../../../api/types';
import { ModalDialog } from '../../../shared/geoComponents';
import { useGeoStore } from '../../../shared/geoStore';

export type IntakeMode = 'manual' | 'csv' | 'fanout';

const ACTION_BADGE: Record<
  IntakeTriageItem['action'],
  { label: string; tone: 'good' | 'accent' | 'warn' | 'muted' }
> = {
  create: { label: '新增标准问法', tone: 'good' },
  rewrite_create: { label: '已改写GEO并新增', tone: 'good' },
  attach_variant: { label: '归入已有话题变体', tone: 'accent' },
  skip_cross_city: { label: '异城错位·默认跳过', tone: 'warn' },
  skip_noise: { label: '噪声词·已拦截', tone: 'muted' },
  skip_duplicate: { label: '重复词·已拦截', tone: 'muted' },
};

const INTENT_OPTIONS = [
  '品类与城市找院',
  '价格与费用构成',
  '术式客观对比',
  '资质核验',
  '避坑与低价风险',
  '术式原理科普',
];

export default function QuestionIntakeModal({
  project,
  initialMode = 'manual',
  existingServiceLines = [],
  onClose,
  onCommitted,
}: {
  project: GeoProject;
  initialMode?: IntakeMode;
  existingServiceLines?: string[];
  onClose: () => void;
  onCommitted: (info: {
    sourceBatch: string;
    targetPool: QuestionActivePoolType;
    createdCount: number;
    attachedCount: number;
    createdIds: string[];
  }) => void;
}) {
  const { notify } = useGeoStore();
  const fileRef = useRef<HTMLInputElement | null>(null);

  const [step, setStep] = useState<1 | 2>(1);
  const [mode, setMode] = useState<IntakeMode>(initialMode);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  // Step 1 inputs
  const [manualText, setManualText] = useState('');
  const [manualServiceLine, setManualServiceLine] = useState('');
  const [manualIntent, setManualIntent] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [pasteText, setPasteText] = useState('');
  const [rewriteToGeo, setRewriteToGeo] = useState(false);
  const [fanoutTopic, setFanoutTopic] = useState('热玛吉五代');

  // Step 2 triage state
  const [preview, setPreview] = useState<IntakePreviewResponse | null>(null);
  const [triageItems, setTriageItems] = useState<IntakeTriageItem[]>([]);
  const [targetPool, setTargetPool] = useState<QuestionActivePoolType>('candidate');
  const [sourceBatch, setSourceBatch] = useState('');
  const [filterTab, setFilterTab] = useState<'all' | 'create' | 'variant' | 'warn' | 'blocked'>('all');

  const runPreview = async (overrideRewrite?: boolean, overrideRaw?: string, overrideMode?: IntakeMode) => {
    const activeMode = overrideMode || mode;
    const useRewrite = typeof overrideRewrite === 'boolean' ? overrideRewrite : rewriteToGeo;
    setError('');
    setBusy(true);
    try {
      let textPayload = overrideRaw;
      let filePayload: File | null = null;
      if (textPayload === undefined) {
        if (activeMode === 'manual') {
          if (!manualText.trim()) {
            setError('请输入至少一条监测问题（支持每行一条批量输入）。');
            setBusy(false);
            return;
          }
          textPayload = manualText.trim();
        } else if (activeMode === 'csv') {
          if (!file && !pasteText.trim()) {
            setError('请先选择 CSV / XLSX 文件，或直接粘贴表格文本。');
            setBusy(false);
            return;
          }
          filePayload = file;
          textPayload = pasteText.trim() || undefined;
        } else {
          if (!fanoutTopic.trim()) {
            setError('请输入要扩题的医美项目/核心词（例如：热玛吉五代、双眼皮）。');
            setBusy(false);
            return;
          }
          const fanned = await api.fanoutPreview(project.id, {
            topic: fanoutTopic.trim(),
            city: project.city,
          });
          textPayload = fanned.map((x) => x.text).join('\n');
        }
      }

      const res = await api.previewQuestionIntake(project.id, {
        file: filePayload,
        rawText: textPayload,
        sourceType: activeMode,
        rewriteToGeo: useRewrite,
        serviceLine: activeMode === 'manual' && manualServiceLine.trim() ? manualServiceLine.trim() : undefined,
        intent: activeMode === 'manual' && manualIntent ? manualIntent : undefined,
      });

      setPreview(res);
      setTriageItems(res.items);
      setTargetPool(res.default_pool);
      setSourceBatch(res.suggested_batch);
      setFilterTab('all');
      setStep(2);
    } catch (err) {
      setError(err instanceof Error ? err.message : '入库质检解析失败');
    } finally {
      setBusy(false);
    }
  };

  const toggleItemSelected = (idx: number) => {
    setTriageItems((prev) =>
      prev.map((it) => (it.index === idx ? { ...it, selected: !it.selected } : it))
    );
  };

  const toggleRewriteInStep2 = async (nextVal: boolean) => {
    setRewriteToGeo(nextVal);
    if (!preview) return;
    if (mode === 'fanout') {
      const raw = triageItems.map((x) => x.raw_text).join('\n');
      await runPreview(nextVal, raw, 'fanout');
    } else {
      await runPreview(nextVal);
    }
  };

  const selectedItems = triageItems.filter(
    (it) => it.selected && it.action !== 'skip_noise'
  );

  const visibleItems = triageItems.filter((it) => {
    if (filterTab === 'create') return it.action === 'create' || it.action === 'rewrite_create';
    if (filterTab === 'variant') return it.action === 'attach_variant';
    if (filterTab === 'warn') return it.action === 'skip_cross_city' || it.query_type === 'competitor';
    if (filterTab === 'blocked') return it.action === 'skip_noise' || it.action === 'skip_duplicate';
    return true;
  });

  const handleCommit = async () => {
    if (!preview || !selectedItems.length) {
      setError('请至少勾选 1 条可入库问题。');
      return;
    }
    setError('');
    setBusy(true);
    try {
      const res = await api.commitQuestionIntake(project.id, {
        source_type: preview.source_type,
        target_pool: targetPool,
        source_batch: sourceBatch.trim(),
        items: selectedItems.map((it) => ({
          text: it.text,
          origin_text: it.rewritten ? it.raw_text : '',
          city: it.city,
          service_line: it.service_line,
          intent: it.intent,
          priority: it.priority,
          query_type: it.query_type,
          action: it.action === 'attach_variant' && it.matched_question_id ? 'attach_variant' : 'create',
          attach_to_question_id: it.action === 'attach_variant' ? it.matched_question_id : null,
        })),
      });
      notify(
        `入库成功：新增 ${res.created_count} 条标准问法${res.attached_variant_count ? `，归并 ${res.attached_variant_count} 条同义变体` : ''}`
      );
      onCommitted({
        sourceBatch: res.source_batch,
        targetPool,
        createdCount: res.created_count,
        attachedCount: res.attached_variant_count,
        createdIds: res.created_ids,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : '确认入库失败');
    } finally {
      setBusy(false);
    }
  };

  return (
    <ModalDialog
      title="添加与导入监测问题 · 统一入库质检闸门"
      subtitle={`当前院区：${project.name}（${project.city || '未设城市'}）· 自动去重、识别异城/竞品/噪声并支持同义归簇`}
      onClose={onClose}
    >
      {/* 3-Step Governance Stepper */}
      <div className="mw-stepper">
        <div className={`mw-step-item ${step === 1 ? 'active' : 'done'}`}>
          <span className="mw-step-num">{step > 1 ? '✓' : '1'}</span>
          <span>录入 / 上传 / 扇出</span>
        </div>
        <span className="muted">→</span>
        <div className={`mw-step-item ${step === 2 ? 'active' : ''}`}>
          <span className="mw-step-num">2</span>
          <span>质检分诊与去重归簇</span>
        </div>
        <span className="muted">→</span>
        <div className="mw-step-item">
          <span className="mw-step-num">3</span>
          <span>入库并自动定位「最近新增」</span>
        </div>
      </div>

      {error && (
        <div className="error-box" style={{ marginBottom: 12 }}>
          {error}
        </div>
      )}

      {step === 1 ? (
        <div className="stack">
          {/* Source mode selector */}
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button
              type="button"
              className={`btn ${mode === 'manual' ? 'primary' : ''}`}
              onClick={() => {
                setMode('manual');
                setError('');
              }}
            >
              <Plus size={14} />
              手动加题
            </button>
            <button
              type="button"
              className={`btn ${mode === 'csv' ? 'primary' : ''}`}
              onClick={() => {
                setMode('csv');
                setError('');
              }}
            >
              <FileSpreadsheet size={14} />
              批量导入 (CSV / XLSX / 粘贴)
            </button>
            <button
              type="button"
              className={`btn ${mode === 'fanout' ? 'primary' : ''}`}
              onClick={() => {
                setMode('fanout');
                setError('');
              }}
            >
              <Sparkles size={14} />
              Intent 扇出扩题
            </button>
          </div>

          {mode === 'manual' && (
            <div className="stack">
              <div className="field">
                <label>问题文本（每行 1 题，支持一次输入多条）</label>
                <textarea
                  rows={5}
                  value={manualText}
                  onChange={(e) => setManualText(e.target.value)}
                  placeholder={`例如：\n${project.city || '成都'}正规医院做热玛吉五代一般多少钱？\n${project.city || '成都'}全切双眼皮和埋线双眼皮哪个恢复快？`}
                />
              </div>
              <div className="grid-2">
                <div className="field">
                  <label>业务线（留空自动识别，支持输入新科室）</label>
                  <input
                    list="mw-service-line-options"
                    value={manualServiceLine}
                    onChange={(e) => setManualServiceLine(e.target.value)}
                    placeholder="如：眼部整形 / 光电抗衰祛斑 / 口腔美容"
                  />
                  <datalist id="mw-service-line-options">
                    {Array.from(
                      new Set([
                        ...existingServiceLines,
                        '眼部整形',
                        '鼻部整形',
                        '光电抗衰祛斑',
                        '注射微整',
                        '吸脂塑形',
                        '胸部整形',
                        '私密抗衰',
                        '口腔美容',
                        '毛发种植',
                      ])
                    ).map((sl) => (
                      <option key={sl} value={sl} />
                    ))}
                  </datalist>
                </div>
                <div className="field">
                  <label>意图分类（留空自动识别）</label>
                  <select value={manualIntent} onChange={(e) => setManualIntent(e.target.value)}>
                    <option value="">自动识别意图</option>
                    {INTENT_OPTIONS.map((opt) => (
                      <option key={opt} value={opt}>
                        {opt}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            </div>
          )}

          {mode === 'csv' && (
            <div className="stack">
              <div className="field">
                <label>上传 CSV / Excel (.xlsx) 文件（自动兼容中文 GBK / UTF-8 与双列搜索词表）</label>
                <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                  <input
                    ref={fileRef}
                    type="file"
                    accept=".csv,.tsv,.txt,.xlsx"
                    style={{ display: 'none' }}
                    onChange={(e) => setFile(e.target.files?.[0] || null)}
                  />
                  <button type="button" className="btn" onClick={() => fileRef.current?.click()}>
                    <Upload size={14} />
                    {file ? `已选：${file.name}` : '选择文件'}
                  </button>
                  {file && (
                    <button type="button" className="mw-text-btn" onClick={() => setFile(null)}>
                      清除文件
                    </button>
                  )}
                </div>
              </div>
              <div className="field">
                <label>或直接粘贴 Excel 多行词表</label>
                <textarea
                  rows={5}
                  value={pasteText}
                  onChange={(e) => setPasteText(e.target.value)}
                  placeholder="支持单列关键词、双列词表或「问题,意图,优先级」结构化文本，系统下一步将自动去重、拦噪声、识别异城词。"
                />
              </div>
              <label className="mw-toggle-label">
                <input
                  type="checkbox"
                  checked={rewriteToGeo}
                  onChange={(e) => setRewriteToGeo(e.target.checked)}
                />
                自动将 2~10 字的 SEO 短词（如「韩式双眼皮」）改写为自然语言 GEO 问法（保留原词可追溯）
              </label>
            </div>
          )}

          {mode === 'fanout' && (
            <div className="stack">
              <div className="field">
                <label>输入核心品项 / 仪器的名称，系统自动按医美 4 大意图扇出标准提问</label>
                <input
                  value={fanoutTopic}
                  onChange={(e) => setFanoutTopic(e.target.value)}
                  placeholder="例如：热玛吉五代、超声炮、全切双眼皮、肋骨鼻综合"
                />
              </div>
              <div className="muted" style={{ fontSize: 12.5 }}>
                下一步会进入统一质检分诊，自动排查与库内已有题目的重复，并允许自选入池位置与专题标签。
              </div>
            </div>
          )}

          <div className="form-actions" style={{ justifyContent: 'flex-end' }}>
            <button type="button" className="btn" onClick={onClose}>
              取消
            </button>
            <button
              type="button"
              className="btn primary"
              disabled={busy}
              onClick={() => runPreview()}
            >
              {busy ? '正在质检分诊…' : '下一步：运行入库质检分诊 →'}
            </button>
          </div>
        </div>
      ) : (
        <div className="stack">
          {/* 4 Triage Summary Cards */}
          {preview && (
            <div className="mw-triage-grid">
              <div
                className="mw-triage-stat good"
                style={{ cursor: 'pointer' }}
                onClick={() => setFilterTab(filterTab === 'create' ? 'all' : 'create')}
              >
                <strong>{preview.create_count} 条</strong>
                <span>可直接新增标准问法</span>
              </div>
              <div
                className="mw-triage-stat accent"
                style={{ cursor: 'pointer' }}
                onClick={() => setFilterTab(filterTab === 'variant' ? 'all' : 'variant')}
              >
                <strong>{preview.attach_variant_count} 条</strong>
                <span>自动归入已有话题变体</span>
              </div>
              <div
                className="mw-triage-stat warn"
                style={{ cursor: 'pointer' }}
                onClick={() => setFilterTab(filterTab === 'warn' ? 'all' : 'warn')}
              >
                <strong>{preview.warning_count} 条</strong>
                <span>异城 / 竞品词预警</span>
              </div>
              <div
                className="mw-triage-stat"
                style={{ cursor: 'pointer' }}
                onClick={() => setFilterTab(filterTab === 'blocked' ? 'all' : 'blocked')}
              >
                <strong>{preview.blocked_count} 条</strong>
                <span>重复 & 噪声已拦截</span>
              </div>
            </div>
          )}

          {/* Target pool & batch config bar */}
          <div
            style={{
              display: 'flex',
              gap: 10,
              flexWrap: 'wrap',
              alignItems: 'center',
              padding: '10px 12px',
              borderRadius: 10,
              background: 'var(--surface-elevated)',
              border: '1px solid var(--border)',
            }}
          >
            <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12.5 }}>
              <span className="muted">目标监测池：</span>
              <select
                className="mw-select"
                value={targetPool}
                onChange={(e) => setTargetPool(e.target.value as QuestionActivePoolType)}
              >
                <option value="candidate">候选待筛池（推荐 · 不拉爆定时巡检）</option>
                <option value="benchmark">核心基准池（进入固定监测口径）</option>
                <option value="active">常规监测池（活跃扩展题）</option>
              </select>
            </label>
            <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12.5, flex: '1 1 200px' }}>
              <span className="muted" style={{ whiteSpace: 'nowrap' }}>专题/批次：</span>
              <input
                className="mw-search-input"
                style={{ paddingLeft: 10 }}
                value={sourceBatch}
                onChange={(e) => setSourceBatch(e.target.value)}
                placeholder="如：2026-12 热玛吉新词导入"
              />
            </label>
            <label className="mw-toggle-label">
              <input
                type="checkbox"
                checked={rewriteToGeo}
                disabled={busy}
                onChange={(e) => toggleRewriteInStep2(e.target.checked)}
              />
              SEO 短词改写 GEO 问法
            </label>
          </div>

          {/* Triage preview table */}
          <div style={{ maxHeight: 300, overflowY: 'auto', border: '1px solid var(--border)', borderRadius: 10 }}>
            <table className="mw-table">
              <thead>
                <tr>
                  <th style={{ width: 42 }}>入库</th>
                  <th>原始词 / 建议标准问法</th>
                  <th>识别分类与词性</th>
                  <th>分诊动作</th>
                </tr>
              </thead>
              <tbody>
                {visibleItems.slice(0, 120).map((it) => {
                  const badge = ACTION_BADGE[it.action];
                  const disabled = it.action === 'skip_noise';
                  return (
                    <tr key={it.index} style={{ opacity: disabled ? 0.55 : 1 }}>
                      <td>
                        <input
                          type="checkbox"
                          disabled={disabled}
                          checked={it.selected && !disabled}
                          onChange={() => toggleItemSelected(it.index)}
                        />
                      </td>
                      <td>
                        <div className="mw-q-title" style={{ fontSize: 12.5 }}>
                          {it.rewritten ? (
                            <>
                              <span className="muted" style={{ fontWeight: 400 }}>{it.raw_text} → </span>
                              {it.text}
                            </>
                          ) : (
                            it.text
                          )}
                        </div>
                        {it.matched_question_text && (
                          <div className="mw-q-sub">
                            <GitMerge size={11} />
                            命中{it.matched_is_archived ? '历史已归档' : '库内已有'}：「{it.matched_question_text}」
                          </div>
                        )}
                        {it.cross_city_name && (
                          <div className="mw-q-sub" style={{ color: 'var(--warn)' }}>
                            <AlertTriangle size={11} />
                            城市「{it.cross_city_name}」与当前院区「{project.city || '未设'}」不符
                          </div>
                        )}
                      </td>
                      <td style={{ fontSize: 12 }}>
                        <div>{it.service_line} · {it.intent}</div>
                        <div className="muted" style={{ fontSize: 11 }}>
                          {it.query_type === 'competitor'
                            ? `竞品词 (${it.matched_entity})`
                            : it.query_type === 'brand'
                              ? '本院品牌词'
                              : it.query_type === 'cross_city'
                                ? '异城错位词'
                                : it.query_type === 'noise'
                                  ? '表头/噪声词'
                                  : '行业泛品类'}
                        </div>
                      </td>
                      <td>
                        <span className={`mw-pill ${badge.tone}`}>{badge.label}</span>
                      </td>
                    </tr>
                  );
                })}
                {!visibleItems.length && (
                  <tr>
                    <td colSpan={4} className="muted" style={{ textAlign: 'center', padding: 20 }}>
                      当前筛选分类下暂无条目
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          {visibleItems.length > 120 && (
            <div className="muted" style={{ fontSize: 12 }}>
              列表仅展示前 120 条预览，确认入库将提交全部已勾选的 {selectedItems.length} 条。
            </div>
          )}

          {/* Footer */}
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 12,
              flexWrap: 'wrap',
              paddingTop: 6,
            }}
          >
            <div className="muted" style={{ fontSize: 12, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
              <ShieldCheck size={14} color="var(--good)" />
              {targetPool === 'candidate'
                ? '入库候选池不增加定时核心巡检额度；完成后自动定位「最近新增」便于单独试测'
                : '确认后将自动定位到本批「最近新增」，可直接一键发起单批监测'}
            </div>
            <div style={{ display: 'flex', gap: 8 }}>
              <button type="button" className="btn" onClick={() => setStep(1)} disabled={busy}>
                上一步
              </button>
              <button
                type="button"
                className="btn primary"
                disabled={busy || selectedItems.length === 0}
                onClick={handleCommit}
              >
                <CheckCircle2 size={14} />
                {busy ? '正在入库…' : `确认入库 ${selectedItems.length} 条并查看「最近新增」`}
              </button>
            </div>
          </div>
        </div>
      )}
    </ModalDialog>
  );
}
