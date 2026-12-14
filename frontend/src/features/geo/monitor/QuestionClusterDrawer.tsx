import { useEffect, useState } from 'react';
import {
  Archive,
  GitBranch,
  GitMerge,
  Lock,
  Save,
  ShieldAlert,
  TrendingUp,
  Unlink,
} from 'lucide-react';
import { api } from '../../../api/client';
import type {
  GeoProject,
  QuestionActivePoolType,
  QuestionClusterDetailResponse,
  QuestionHistoryResponse,
  QuestionPoolType,
  QuestionQueryType,
} from '../../../api/types';
import { SideDrawer } from '../../../shared/geoComponents';
import { useGeoStore } from '../../../shared/geoStore';

const POOL_OPTIONS: { value: QuestionPoolType; label: string }[] = [
  { value: 'benchmark', label: '核心基准池（进入固定监测口径）' },
  { value: 'active', label: '常规监测池（活跃扩展题）' },
  { value: 'candidate', label: '候选待筛池' },
  { value: 'archived', label: '已归档停用' },
];

const QUERY_TYPE_OPTIONS: { value: QuestionQueryType; label: string }[] = [
  { value: 'generic', label: '行业泛品类' },
  { value: 'brand', label: '本院品牌词' },
  { value: 'competitor', label: '竞品品牌词' },
  { value: 'cross_city', label: '异城错位词' },
  { value: 'noise', label: '噪声词' },
];

export default function QuestionClusterDrawer({
  project,
  questionId,
  existingServiceLines = [],
  onClose,
  onChanged,
  onOpenEvidence,
}: {
  project: GeoProject;
  questionId: string;
  existingServiceLines?: string[];
  onClose: () => void;
  onChanged: () => void;
  onOpenEvidence: (questionId: string) => void;
}) {
  const { notify } = useGeoStore();
  const [detail, setDetail] = useState<QuestionClusterDetailResponse | null>(null);
  const [history, setHistory] = useState<QuestionHistoryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  // Editable fields
  const [text, setText] = useState('');
  const [serviceLine, setServiceLine] = useState('');
  const [intent, setIntent] = useState('');
  const [pool, setPool] = useState<QuestionPoolType>('candidate');
  const [queryType, setQueryType] = useState<QuestionQueryType>('generic');
  const [priority, setPriority] = useState<'high' | 'medium' | 'low'>('medium');
  const [sourceBatch, setSourceBatch] = useState('');

  // Fork panel for sampled questions (snapshot protection)
  const [showFork, setShowFork] = useState(false);
  const [forkText, setForkText] = useState('');
  const [archiveOldOnFork, setArchiveOldOnFork] = useState(true);

  const loadDetail = async () => {
    setLoading(true);
    setError('');
    try {
      const [res, hist] = await Promise.all([
        api.getQuestionDetail(project.id, questionId),
        api.getQuestionHistory(project.id, questionId, 20),
      ]);
      setDetail(res);
      setHistory(hist);
      const q = res.question;
      setText(q.text);
      setForkText(q.text);
      setServiceLine(q.service_line || '');
      setIntent(q.intent || '品类与城市找院');
      setPool(q.pool || 'candidate');
      setQueryType(q.query_type || 'generic');
      setPriority(q.priority || 'medium');
      setSourceBatch(q.source_batch || '');
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载问题详情失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadDetail();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project.id, questionId]);

  const handleSave = async () => {
    if (!detail) return;
    setSaving(true);
    setError('');
    try {
      await api.updateQuestion(project.id, questionId, {
        ...(detail.can_edit_text && text.trim() !== detail.question.text ? { text: text.trim() } : {}),
        service_line: serviceLine.trim() || '综合医美',
        intent: intent.trim() || '品类与城市找院',
        pool,
        query_type: queryType,
        priority,
        source_batch: sourceBatch.trim(),
      });
      notify('问题属性已更新');
      onChanged();
      await loadDetail();
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存失败');
    } finally {
      setSaving(false);
    }
  };

  const handleFork = async () => {
    if (!detail || !forkText.trim()) return;
    setSaving(true);
    setError('');
    try {
      const targetPool: QuestionActivePoolType =
        pool === 'benchmark' || pool === 'active' ? pool : 'benchmark';
      await api.forkQuestion(project.id, questionId, {
        text: forkText.trim(),
        service_line: serviceLine.trim() || detail.question.service_line,
        intent: intent.trim() || detail.question.intent,
        priority,
        pool: targetPool,
        source_batch: sourceBatch.trim(),
        archive_original: archiveOldOnFork,
      });
      notify(archiveOldOnFork ? '已派生新问法并归档旧题（历史观测完整保留）' : '已派生新问法');
      onChanged();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : '派生新问法失败');
    } finally {
      setSaving(false);
    }
  };

  const handleDetachVariant = async (variantId: string) => {
    setSaving(true);
    setError('');
    try {
      await api.detachClusterVariant(project.id, variantId);
      notify('已将该变体恢复为独立标准问法');
      onChanged();
      await loadDetail();
    } catch (err) {
      setError(err instanceof Error ? err.message : '移出变体失败');
    } finally {
      setSaving(false);
    }
  };

  return (
    <SideDrawer
      title="问题管理与同义变体簇"
      subtitle={detail ? `${detail.question.service_line} · ${detail.question.intent}` : '加载中…'}
      onClose={onClose}
    >
      {loading && <div className="muted">正在加载问题详情与变体列表…</div>}
      {error && (
        <div className="error-box" style={{ marginBottom: 12 }}>
          {error}
        </div>
      )}

      {detail && !loading && (
        <div className="stack">
          {/* Wording & Snapshot Protection */}
          <div className="field">
            <label style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <span>标准问法文案</span>
              {!detail.can_edit_text && (
                <span className="mw-pill warn" style={{ fontSize: 11 }}>
                  <Lock size={11} />
                  已有 {detail.observation_count} 条历史观测 · 禁止直接覆盖
                </span>
              )}
            </label>
            <textarea
              rows={3}
              value={text}
              disabled={!detail.can_edit_text}
              onChange={(e) => setText(e.target.value)}
              style={{ opacity: detail.can_edit_text ? 1 : 0.72 }}
            />
            {detail.question.origin_text && (
              <div className="muted" style={{ fontSize: 11.5, marginTop: 4 }}>
                原始词追溯：{detail.question.origin_text}
              </div>
            )}
          </div>

          {!detail.can_edit_text && (
            <div
              style={{
                padding: '10px 12px',
                borderRadius: 10,
                border: '1px solid var(--border-strong)',
                background: 'var(--accent-soft)',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                <span style={{ fontSize: 12.5, fontWeight: 600 }}>需要调整问法？</span>
                <button
                  type="button"
                  className="btn"
                  style={{ height: 28, fontSize: 12 }}
                  onClick={() => setShowFork((v) => !v)}
                >
                  <GitBranch size={13} />
                  {showFork ? '收起派生面板' : '派生新问法并归档旧题'}
                </button>
              </div>
              {showFork && (
                <div className="stack" style={{ marginTop: 10 }}>
                  <textarea
                    rows={2}
                    value={forkText}
                    onChange={(e) => setForkText(e.target.value)}
                    placeholder="输入修改后的新标准问法…"
                  />
                  <label className="mw-toggle-label">
                    <input
                      type="checkbox"
                      checked={archiveOldOnFork}
                      onChange={(e) => setArchiveOldOnFork(e.target.checked)}
                    />
                    同时归档旧题（保留旧题全部历史观测记录可查）
                  </label>
                  <button
                    type="button"
                    className="btn primary"
                    disabled={saving || !forkText.trim()}
                    onClick={handleFork}
                  >
                    <GitBranch size={14} />
                    确认派生新问法
                  </button>
                </div>
              )}
            </div>
          )}

          {/* Governance Metadata */}
          <div className="grid-2">
            <div className="field">
              <label>监测池层级</label>
              <select value={pool} onChange={(e) => setPool(e.target.value as QuestionPoolType)}>
                {POOL_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label>词性分类</label>
              <select value={queryType} onChange={(e) => setQueryType(e.target.value as QuestionQueryType)}>
                {QUERY_TYPE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="grid-2">
            <div className="field">
              <label>业务线（支持输入新科室）</label>
              <input
                list="drawer-sl-list"
                value={serviceLine}
                onChange={(e) => setServiceLine(e.target.value)}
              />
              <datalist id="drawer-sl-list">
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
              <label>意图分类</label>
              <input value={intent} onChange={(e) => setIntent(e.target.value)} />
            </div>
          </div>

          <div className="grid-2">
            <div className="field">
              <label>优先级</label>
              <select
                value={priority}
                onChange={(e) => setPriority(e.target.value as 'high' | 'medium' | 'low')}
              >
                <option value="high">高优先级</option>
                <option value="medium">中优先级</option>
                <option value="low">低优先级</option>
              </select>
            </div>
            <div className="field">
              <label>专题 / 导入批次标签</label>
              <input
                value={sourceBatch}
                onChange={(e) => setSourceBatch(e.target.value)}
                placeholder="例如：2026-12 热玛吉专项"
              />
            </div>
          </div>

          <div className="muted" style={{ fontSize: 11.5 }}>
            规范化词干指纹：<code>{detail.question.normalized_stem || '—'}</code>
          </div>

          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button type="button" className="btn primary" disabled={saving} onClick={handleSave}>
              <Save size={14} />
              {saving ? '保存中…' : '保存属性'}
            </button>
            <button
              type="button"
              className="btn"
              onClick={() => onOpenEvidence(detail.question.id)}
            >
              查看该题多平台证据 ({detail.observation_count})
            </button>
          </div>

          {/* Single-Question Exposure / Citation / Rank History Trend */}
          <div
            style={{
              marginTop: 8,
              paddingTop: 14,
              borderTop: '1px solid var(--border)',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, marginBottom: 10 }}>
              <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <TrendingUp size={15} color="var(--accent)" />
                <strong style={{ fontSize: 13.5 }}>单题历次监测趋势（曝光 / 引用 / 位次）</strong>
              </div>
              {history && history.total_rounds > 0 && (
                <span className="muted" style={{ fontSize: 11.5 }}>
                  共 {history.total_rounds} 轮 · 有效 {history.total_valid} / 失败 {history.total_failed}
                </span>
              )}
            </div>

            {!history || history.points.length === 0 ? (
              <div
                style={{
                  padding: '14px 12px',
                  borderRadius: 10,
                  border: '1px dashed var(--border)',
                  fontSize: 12.5,
                }}
                className="muted"
              >
                该题尚无历次监测记录；发起在线监测或导入 C 端回答后，自动绘制曝光率、引用率与最佳位次走势。
              </div>
            ) : (
              <div className="stack" style={{ gap: 10 }}>
                {/* Compact Trend KPIs */}
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: 8 }}>
                  <div
                    style={{
                      padding: '8px 10px',
                      borderRadius: 9,
                      border: '1px solid var(--border)',
                      background: 'var(--surface-elevated)',
                    }}
                  >
                    <div className="muted" style={{ fontSize: 11 }}>最新曝光率</div>
                    <div style={{ fontSize: 16, fontWeight: 700, marginTop: 2 }}>
                      {history.latest_mention_rate !== null ? `${history.latest_mention_rate}%` : '—'}
                      {history.mention_delta_pp !== null && (
                        <span
                          style={{
                            fontSize: 11,
                            marginLeft: 5,
                            color:
                              history.mention_delta_pp > 0
                                ? 'var(--good)'
                                : history.mention_delta_pp < 0
                                  ? 'var(--danger)'
                                  : 'var(--text-muted)',
                          }}
                        >
                          {history.mention_delta_pp > 0 ? `+${history.mention_delta_pp}pp` : `${history.mention_delta_pp}pp`}
                        </span>
                      )}
                    </div>
                  </div>
                  <div
                    style={{
                      padding: '8px 10px',
                      borderRadius: 9,
                      border: '1px solid var(--border)',
                      background: 'var(--surface-elevated)',
                    }}
                  >
                    <div className="muted" style={{ fontSize: 11 }}>最新引用率</div>
                    <div style={{ fontSize: 16, fontWeight: 700, marginTop: 2 }}>
                      {history.latest_citation_rate !== null ? `${history.latest_citation_rate}%` : '—'}
                    </div>
                  </div>
                  <div
                    style={{
                      padding: '8px 10px',
                      borderRadius: 9,
                      border: '1px solid var(--border)',
                      background: 'var(--surface-elevated)',
                    }}
                  >
                    <div className="muted" style={{ fontSize: 11 }}>最新最佳位次</div>
                    <div style={{ fontSize: 16, fontWeight: 700, marginTop: 2 }}>
                      {history.latest_best_rank ? `第 ${history.latest_best_rank} 位` : '—'}
                      {history.rank_delta !== null && history.rank_delta !== 0 && (
                        <span
                          style={{
                            fontSize: 11,
                            marginLeft: 5,
                            color: history.rank_delta > 0 ? 'var(--good)' : 'var(--danger)',
                          }}
                        >
                          {history.rank_delta > 0 ? `↑${history.rank_delta}` : `↓${Math.abs(history.rank_delta)}`}
                        </span>
                      )}
                    </div>
                  </div>
                </div>

                {/* Clean Pure-SVG Exposure & Citation Trend Chart */}
                {(() => {
                  const validPts = history.points.filter((p) => p.valid_count > 0 && p.mention_rate !== null);
                  if (validPts.length === 0) {
                    return (
                      <div className="muted" style={{ fontSize: 12 }}>
                        历史轮次均无有效成功样本（失败记录已剔除分母），暂不绘制曲线。
                      </div>
                    );
                  }
                  const W = 440;
                  const H = 128;
                  const padL = 32;
                  const padR = 16;
                  const padT = 14;
                  const padB = 24;
                  const innerW = W - padL - padR;
                  const innerH = H - padT - padB;
                  const xOf = (idx: number) =>
                    validPts.length === 1 ? padL + innerW / 2 : padL + (idx / (validPts.length - 1)) * innerW;
                  const yOf = (val: number) => padT + innerH - (Math.max(0, Math.min(100, val)) / 100) * innerH;
                  const mentionPath = validPts
                    .map((p, idx) => `${idx === 0 ? 'M' : 'L'} ${xOf(idx)} ${yOf(p.mention_rate ?? 0)}`)
                    .join(' ');
                  const citePath = validPts
                    .map((p, idx) => `${idx === 0 ? 'M' : 'L'} ${xOf(idx)} ${yOf(p.citation_rate ?? 0)}`)
                    .join(' ');

                  return (
                    <div
                      style={{
                        padding: '10px 10px 6px',
                        borderRadius: 10,
                        border: '1px solid var(--border)',
                        background: 'var(--bg)',
                      }}
                    >
                      <div style={{ display: 'flex', gap: 14, fontSize: 11, marginBottom: 4 }} className="muted">
                        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                          <span style={{ width: 10, height: 2.5, background: '#7c3aed', display: 'inline-block' }} />
                          曝光率 (%)
                        </span>
                        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                          <span style={{ width: 10, height: 2.5, background: '#0ea5a5', display: 'inline-block' }} />
                          引用率 (%)
                        </span>
                      </div>
                      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 'auto', display: 'block' }}>
                        {[0, 50, 100].map((tick) => {
                          const y = yOf(tick);
                          return (
                            <g key={tick}>
                              <line
                                x1={padL}
                                x2={W - padR}
                                y1={y}
                                y2={y}
                                stroke="var(--border)"
                                strokeDasharray={tick === 0 ? undefined : '3 3'}
                              />
                              <text x={padL - 5} y={y + 3.5} textAnchor="end" fontSize="9.5" fill="var(--text-muted)">
                                {tick}%
                              </text>
                            </g>
                          );
                        })}
                        {validPts.length > 1 && (
                          <>
                            <path d={mentionPath} fill="none" stroke="#7c3aed" strokeWidth="2.2" strokeLinecap="round" />
                            <path d={citePath} fill="none" stroke="#0ea5a5" strokeWidth="1.8" strokeDasharray="4 3" />
                          </>
                        )}
                        {validPts.map((p, idx) => {
                          const cx = xOf(idx);
                          return (
                            <g key={p.batch_id}>
                              <circle cx={cx} cy={yOf(p.mention_rate ?? 0)} r="3.6" fill="#7c3aed" />
                              <circle cx={cx} cy={yOf(p.citation_rate ?? 0)} r="3" fill="#0ea5a5" />
                              <text x={cx} y={H - 6} textAnchor="middle" fontSize="9.5" fill="var(--text-muted)">
                                {p.label}
                              </text>
                            </g>
                          );
                        })}
                      </svg>
                    </div>
                  );
                })()}

                {/* Chronological Round Table */}
                <div style={{ maxHeight: 170, overflowY: 'auto', border: '1px solid var(--border)', borderRadius: 9 }}>
                  <table className="mw-table" style={{ fontSize: 12 }}>
                    <thead>
                      <tr>
                        <th style={{ padding: '7px 8px' }}>轮次</th>
                        <th style={{ padding: '7px 8px' }}>曝光 / 引用</th>
                        <th style={{ padding: '7px 8px' }}>最佳位次</th>
                        <th style={{ padding: '7px 8px' }}>样本</th>
                      </tr>
                    </thead>
                    <tbody>
                      {[...history.points].reverse().map((pt) => (
                        <tr key={pt.batch_id}>
                          <td style={{ padding: '7px 8px', whiteSpace: 'nowrap' }}>{pt.label}</td>
                          <td style={{ padding: '7px 8px' }}>
                            {pt.mention_rate !== null ? `${pt.mention_rate}%` : '—'} /{' '}
                            {pt.citation_rate !== null ? `${pt.citation_rate}%` : '—'}
                          </td>
                          <td style={{ padding: '7px 8px' }}>
                            {pt.best_rank ? (
                              <span className="mw-pill good">第 {pt.best_rank} 位</span>
                            ) : (
                              <span className="muted">—</span>
                            )}
                          </td>
                          <td style={{ padding: '7px 8px' }}>
                            <span className="muted">
                              {pt.valid_count}成{pt.failed_count > 0 ? `/${pt.failed_count}败` : ''}
                            </span>
                            {pt.p0_count > 0 && (
                              <span className="mw-pill danger" style={{ marginLeft: 4, fontSize: 10 }}>
                                P0×{pt.p0_count}
                              </span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>

          {/* Synonym Cluster Variants */}
          <div
            style={{
              marginTop: 8,
              paddingTop: 14,
              borderTop: '1px solid var(--border)',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 8 }}>
              <GitMerge size={15} color="var(--accent)" />
              <strong style={{ fontSize: 13.5 }}>
                挂接的同义变体语料 ({detail.variants.length})
              </strong>
            </div>
            {detail.variants.length === 0 ? (
              <div className="muted" style={{ fontSize: 12.5 }}>
                当前暂无折叠变体。勾选多条相似问题后点击底部「合并为同一话题簇」，即可将其收拢于此，不占主表行数且不重复消耗监测额度。
              </div>
            ) : (
              <div className="stack" style={{ gap: 6 }}>
                {detail.variants.map((v) => (
                  <div
                    key={v.id}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      gap: 10,
                      padding: '8px 10px',
                      borderRadius: 9,
                      border: '1px solid var(--border)',
                      background: 'var(--surface-elevated)',
                      fontSize: 12.5,
                    }}
                  >
                    <div>
                      <div>{v.text}</div>
                      <div className="muted" style={{ fontSize: 11 }}>
                        来源：{v.source_batch || v.source_type}
                      </div>
                    </div>
                    <button
                      type="button"
                      className="btn"
                      style={{ height: 28, fontSize: 11.5 }}
                      disabled={saving}
                      onClick={() => handleDetachVariant(v.id)}
                    >
                      <Unlink size={12} />
                      移出变体
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          {detail.question.p0_count > 0 && (
            <div className="error-box" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <ShieldAlert size={16} />
              该题当前有 {detail.question.p0_count} 条 P0 权威事实冲突，建议立即点击上方「查看多平台证据」核查并优化。
            </div>
          )}

          {pool !== 'archived' && (
            <div style={{ paddingTop: 6, borderTop: '1px solid var(--border)' }}>
              <button
                type="button"
                className="btn"
                disabled={saving}
                onClick={async () => {
                  setSaving(true);
                  try {
                    await api.updateQuestion(project.id, questionId, { pool: 'archived' });
                    notify('已归档停用该问题（历史观测完整保留）');
                    onChanged();
                    onClose();
                  } finally {
                    setSaving(false);
                  }
                }}
              >
                <Archive size={14} />
                归档停用该问题
              </button>
            </div>
          )}
        </div>
      )}
    </SideDrawer>
  );
}
