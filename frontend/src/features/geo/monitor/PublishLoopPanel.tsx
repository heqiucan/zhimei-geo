import { useCallback, useEffect, useState, type FormEvent } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ClipboardCheck,
  Clock,
  Copy,
  Download,
  ExternalLink,
  Globe,
  Play,
  Plus,
  RefreshCw,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import { api } from '../../../api/client';
import type {
  GeoBatchItem,
  GeoProject,
  GeoQuestionRowItem,
  MonitorPlatformInfo,
  PublicationRefItem,
  PublishCampaignComparisonResponse,
  PublishCampaignItem,
} from '../../../api/types';
import { useGeoStore } from '../../../shared/geoStore';

interface PublishLoopPanelProps {
  project: GeoProject;
  platforms: MonitorPlatformInfo[];
  refreshToken: number;
  onReprobeLaunched: (batch: GeoBatchItem) => void;
  onOpenBatchEvidence: (batchId: string) => void;
}

const STAGE_STYLE: Record<string, { bg: string; fg: string; label: string }> = {
  passed: { bg: 'rgba(16, 185, 129, 0.14)', fg: '#059669', label: '通过' },
  partial: { bg: 'rgba(245, 158, 11, 0.16)', fg: '#B45309', label: '域名命中' },
  running: { bg: 'rgba(118, 82, 232, 0.14)', fg: '#6D4AFF', label: '复测中' },
  failed: { bg: 'rgba(225, 29, 72, 0.12)', fg: '#E11D48', label: '未通过' },
  not_observed: { bg: 'rgba(100, 116, 139, 0.14)', fg: '#475569', label: '未观察到' },
  not_connected: { bg: 'rgba(100, 116, 139, 0.12)', fg: '#64748B', label: '未接入日志' },
  pending: { bg: 'rgba(148, 163, 184, 0.14)', fg: '#64748B', label: '待执行' },
};

function fmtPct(v: number | null | undefined): string {
  return v === null || v === undefined ? '—' : `${v}%`;
}

function fmtDeltaPp(v: number | null | undefined): string {
  if (v === null || v === undefined) return '—';
  return `${v >= 0 ? '+' : ''}${v}pp`;
}

export default function PublishLoopPanel({
  project,
  platforms,
  refreshToken,
  onReprobeLaunched,
  onOpenBatchEvidence,
}: PublishLoopPanelProps) {
  const { notify } = useGeoStore();

  const [campaigns, setCampaigns] = useState<PublishCampaignItem[]>([]);
  const [publications, setPublications] = useState<PublicationRefItem[]>([]);
  const [questions, setQuestions] = useState<GeoQuestionRowItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [showCreate, setShowCreate] = useState(false);
  const [selectedPubId, setSelectedPubId] = useState('');
  const [title, setTitle] = useState('');
  const [channel, setChannel] = useState('official_web');
  const [publishedUrl, setPublishedUrl] = useState('');
  const [selectedQuestionIds, setSelectedQuestionIds] = useState<string[]>([]);
  const [selectedPlatformIds, setSelectedPlatformIds] = useState<string[]>(['deepseek', 'zhipu']);
  const [baselineDays, setBaselineDays] = useState(30);
  const [notes, setNotes] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState('');

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [comparison, setComparison] = useState<PublishCampaignComparisonResponse | null>(null);
  const [comparisonLoading, setComparisonLoading] = useState(false);
  const [busyAuditId, setBusyAuditId] = useState<string | null>(null);
  const [busyReprobeId, setBusyReprobeId] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const [loopList, pubList, qPage] = await Promise.all([
        api.listPublishLoops(project.id),
        api.listPublishLoopPublications(project.id),
        api.listQuestionsPaged(project.id, {
          pool: 'all_active',
          only_canonical: true,
          page: 1,
          page_size: 80,
        }),
      ]);
      setCampaigns(loopList);
      setPublications(pubList);
      setQuestions(qPage.items);
      if (loopList.length > 0) {
        setSelectedId((prev) =>
          prev && loopList.some((c) => c.id === prev) ? prev : loopList[0].id
        );
      } else {
        setSelectedId(null);
        setComparison(null);
      }
    } catch (err: unknown) {
      setLoadError(err instanceof Error ? err.message : '加载发布验收闭环数据失败');
    } finally {
      setLoading(false);
    }
  }, [project.id]);

  useEffect(() => {
    void loadData();
  }, [loadData, refreshToken]);

  const loadComparison = useCallback(
    async (campaignId: string) => {
      setComparisonLoading(true);
      try {
        const res = await api.getPublishLoopComparison(project.id, campaignId);
        setComparison(res);
      } catch (err: unknown) {
        notify(err instanceof Error ? err.message : '加载同口径前后对照失败');
      } finally {
        setComparisonLoading(false);
      }
    },
    [notify, project.id]
  );

  useEffect(() => {
    if (!selectedId) return;
    void loadComparison(selectedId);
  }, [selectedId, refreshToken, loadComparison]);

  const handleSelectPublication = (pubId: string) => {
    setSelectedPubId(pubId);
    const pub = publications.find((p) => p.publication_id === pubId);
    if (!pub) return;
    setTitle(pub.title);
    setChannel(pub.channel || 'official_web');
    setPublishedUrl(pub.published_url);
    if (pub.question_id) {
      setSelectedQuestionIds((prev) =>
        prev.includes(pub.question_id) ? prev : [pub.question_id, ...prev]
      );
    }
  };

  const toggleQuestion = (qid: string) => {
    setSelectedQuestionIds((prev) =>
      prev.includes(qid) ? prev.filter((x) => x !== qid) : [...prev, qid]
    );
  };

  const togglePlatform = (pid: string) => {
    setSelectedPlatformIds((prev) =>
      prev.includes(pid) ? prev.filter((x) => x !== pid) : [...prev, pid]
    );
  };

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    setFormError('');
    if (!publishedUrl.trim().startsWith('https://')) {
      setFormError('请输入公网可访问的 https:// 发布链接。');
      return;
    }
    if (selectedQuestionIds.length === 0) {
      setFormError('请至少绑定 1 个目标问题以锁定同口径基线。');
      return;
    }
    if (selectedPlatformIds.length === 0) {
      setFormError('请至少选择 1 个监测平台。');
      return;
    }
    setSubmitting(true);
    try {
      const created = await api.createPublishLoop(project.id, {
        publication_id: selectedPubId || null,
        title: title.trim() || undefined,
        channel,
        published_url: publishedUrl.trim(),
        target_question_ids: selectedQuestionIds,
        target_platforms: selectedPlatformIds,
        baseline_analysis_version: 'rules_v2',
        baseline_window_days: baselineDays,
        notes: notes.trim(),
      });
      setShowCreate(false);
      setSelectedPubId('');
      setTitle('');
      setPublishedUrl('');
      setSelectedQuestionIds([]);
      setNotes('');
      notify('已登记发布闭环并锁定发布前同口径基线快照');
      await loadData();
      setSelectedId(created.id);
    } catch (err: unknown) {
      setFormError(err instanceof Error ? err.message : '创建发布验收闭环失败');
    } finally {
      setSubmitting(false);
    }
  };

  const handleRunAudit = async (campaignId: string) => {
    setBusyAuditId(campaignId);
    try {
      const res = await api.auditPublishLoop(project.id, campaignId);
      notify(
        res.page_accessible
          ? `官网验收完成：页面可访问，JSON-LD ${res.jsonld_valid ? '通过' : '需补齐'}，llms.txt ${res.llms_txt_status}`
          : `官网验收未通过：${res.page_access_detail || res.page_access_status}`
      );
      await loadData();
      if (selectedId === campaignId) {
        await loadComparison(campaignId);
      }
    } catch (err: unknown) {
      notify(err instanceof Error ? err.message : '执行官网落地验收失败');
    } finally {
      setBusyAuditId(null);
    }
  };

  const handleRunReprobe = async (campaignId: string) => {
    setBusyReprobeId(campaignId);
    try {
      const res = await api.reprobePublishLoop(project.id, campaignId);
      notify(`已发起发布后定向复测（批次 ${res.batch.id}，计划 ${res.batch.total_count} 探针）`);
      onReprobeLaunched(res.batch);
      await loadData();
      if (selectedId === campaignId) {
        await loadComparison(campaignId);
      }
    } catch (err: unknown) {
      notify(err instanceof Error ? err.message : '发起发布后定向复测失败');
    } finally {
      setBusyReprobeId(null);
    }
  };

  const handleDownloadMarkdown = () => {
    if (!comparison) return;
    const blob = new Blob([comparison.markdown_content], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = comparison.markdown_filename;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleCopyMarkdown = async () => {
    if (!comparison) return;
    try {
      await navigator.clipboard.writeText(comparison.markdown_content);
      notify('已复制同口径前后对照 Markdown 报告');
    } catch {
      notify('浏览器限制剪贴板写入，请点击下载按钮导出报告');
    }
  };

  const platformChoices =
    platforms.length > 0
      ? platforms
      : [
          { id: 'deepseek', label: 'DeepSeek', configured: true, web_search: false },
          { id: 'zhipu', label: '智谱清言', configured: true, web_search: true },
          { id: 'doubao', label: '豆包', configured: false, web_search: false },
          { id: 'kimi', label: 'Kimi', configured: false, web_search: false },
          { id: 'qwen', label: '千问', configured: false, web_search: false },
          { id: 'yuanbao', label: '元宝', configured: false, web_search: false },
        ];

  return (
    <div className="stack">
      <section className="card" style={{ padding: '14px 18px' }}>
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 12,
            flexWrap: 'wrap',
          }}
        >
          <div>
            <h3 style={{ margin: 0, fontSize: 16 }}>发布落地验收与关联问题复测闭环</h3>
            <p className="muted" style={{ margin: '4px 0 0', fontSize: 12.5 }}>
              登记上线 URL 并锁定发布前同口径基线（固定问题集 × 平台 × rules_v2）→ 官网落地验收 → 发起 post_publish 复测 → 生成可审计前后对照报告。
            </p>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <button type="button" className="btn" onClick={() => void loadData()}>
              <RefreshCw size={13} />
              刷新
            </button>
            <button
              type="button"
              className="btn primary"
              onClick={() => {
                setFormError('');
                setShowCreate((v) => !v);
              }}
            >
              <Plus size={14} />
              {showCreate ? '收起新建表单' : '登记发布验收闭环'}
            </button>
          </div>
        </div>

        {loadError && (
          <div
            role="alert"
            style={{
              marginTop: 10,
              padding: '8px 12px',
              borderRadius: 8,
              border: '1px solid rgba(225,29,72,0.3)',
              background: 'rgba(225,29,72,0.06)',
              color: 'var(--danger)',
              fontSize: 12.5,
              display: 'flex',
              alignItems: 'center',
              gap: 6,
            }}
          >
            <AlertTriangle size={14} />
            {loadError}
          </div>
        )}

        {showCreate && (
          <form
            onSubmit={handleCreate}
            style={{
              marginTop: 14,
              paddingTop: 14,
              borderTop: '1px solid var(--border)',
              display: 'grid',
              gap: 12,
            }}
          >
            {publications.length > 0 && (
              <div>
                <label className="muted" style={{ fontSize: 12, display: 'block', marginBottom: 4 }}>
                  快速关联「内容审校与发布」已登记记录（可选）
                </label>
                <select
                  className="filter-select"
                  style={{ width: '100%' }}
                  value={selectedPubId}
                  onChange={(e) => handleSelectPublication(e.target.value)}
                >
                  <option value="">— 手动填写官网/媒体 URL —</option>
                  {publications.map((p) => (
                    <option key={p.publication_id} value={p.publication_id}>
                      [{p.channel}] {p.title} ({p.published_url})
                    </option>
                  ))}
                </select>
              </div>
            )}

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 10 }}>
              <div>
                <label className="muted" style={{ fontSize: 12, display: 'block', marginBottom: 4 }}>
                  闭环标题
                </label>
                <input
                  className="input"
                  placeholder="例如：热玛吉五代官方授权说明页上线"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                />
              </div>
              <div>
                <label className="muted" style={{ fontSize: 12, display: 'block', marginBottom: 4 }}>
                  发布页面链接（仅公网 https://）*
                </label>
                <input
                  className="input"
                  placeholder="https://clinic.example.com/thermage-guide"
                  value={publishedUrl}
                  onChange={(e) => setPublishedUrl(e.target.value)}
                  required
                />
              </div>
              <div>
                <label className="muted" style={{ fontSize: 12, display: 'block', marginBottom: 4 }}>
                  渠道与基线窗口
                </label>
                <div style={{ display: 'flex', gap: 8 }}>
                  <select
                    className="filter-select"
                    value={channel}
                    onChange={(e) => setChannel(e.target.value)}
                  >
                    <option value="official_web">机构官网</option>
                    <option value="zhihu">知乎专栏</option>
                    <option value="xiaohongshu">小红书</option>
                    <option value="wechat">微信公众号</option>
                  </select>
                  <select
                    className="filter-select"
                    value={baselineDays}
                    onChange={(e) => setBaselineDays(Number(e.target.value))}
                  >
                    <option value={7}>基线近 7 天</option>
                    <option value={30}>基线近 30 天</option>
                    <option value={90}>基线近 90 天</option>
                  </select>
                </div>
              </div>
            </div>

            <div>
              <label className="muted" style={{ fontSize: 12, display: 'block', marginBottom: 4 }}>
                锁定复测 AI 平台（基线与复测将严格使用同一组平台）*
              </label>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                {platformChoices.map((p) => {
                  const checked = selectedPlatformIds.includes(p.id);
                  return (
                    <label
                      key={p.id}
                      style={{
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: 5,
                        padding: '4px 10px',
                        borderRadius: 999,
                        border: `1px solid ${checked ? 'var(--accent)' : 'var(--border)'}`,
                        background: checked ? 'var(--accent-soft)' : 'var(--surface)',
                        fontSize: 12.5,
                        cursor: 'pointer',
                      }}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => togglePlatform(p.id)}
                      />
                      {p.label}
                    </label>
                  );
                })}
              </div>
            </div>

            <div>
              <label className="muted" style={{ fontSize: 12, display: 'block', marginBottom: 4 }}>
                绑定目标问题（已选 {selectedQuestionIds.length} 题，将锁定为对照与复测范围）*
              </label>
              <div
                style={{
                  maxHeight: 150,
                  overflowY: 'auto',
                  border: '1px solid var(--border)',
                  borderRadius: 8,
                  padding: 8,
                  display: 'grid',
                  gap: 4,
                }}
              >
                {questions.length === 0 ? (
                  <span className="muted" style={{ fontSize: 12 }}>
                    当前项目暂无活跃问题，请先在「问题库与得分」添加问题。
                  </span>
                ) : (
                  questions.map((q) => (
                    <label
                      key={q.id}
                      style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12.5, cursor: 'pointer' }}
                    >
                      <input
                        type="checkbox"
                        checked={selectedQuestionIds.includes(q.id)}
                        onChange={() => toggleQuestion(q.id)}
                      />
                      <span>{q.text}</span>
                      <span className="muted" style={{ fontSize: 11 }}>
                        ({q.service_line})
                      </span>
                    </label>
                  ))
                )}
              </div>
            </div>

            <div>
              <input
                className="input"
                placeholder="备注说明（例如：补充了卫健委执业登记号与林医师主诊经历）"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
              />
            </div>

            {formError && (
              <div style={{ color: 'var(--danger)', fontSize: 12.5 }}>{formError}</div>
            )}

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
              <button type="button" className="btn" onClick={() => setShowCreate(false)}>
                取消
              </button>
              <button type="submit" className="btn primary" disabled={submitting}>
                {submitting ? '锁定基线中…' : '创建并锁定基线快照'}
              </button>
            </div>
          </form>
        )}
      </section>

      {loading ? (
        <div className="card muted" style={{ padding: 20, fontSize: 13 }}>
          正在加载发布验收闭环记录…
        </div>
      ) : campaigns.length === 0 ? (
        <div className="card" style={{ padding: 28, textAlign: 'center' }}>
          <ClipboardCheck size={28} color="var(--accent)" />
          <h4 style={{ margin: '10px 0 4px' }}>尚未登记发布验收闭环</h4>
          <p className="muted" style={{ fontSize: 13, margin: '0 auto 14px', maxWidth: 480 }}>
            上线一篇合规官网页面或权威科普后，在此绑定对应问题并锁定发布前基线，即可执行官网落地验收、一键定向复测，并用固定口径比较前后真实变化。
          </p>
          <button type="button" className="btn primary" onClick={() => setShowCreate(true)}>
            <Plus size={14} />
            立即登记第一条发布闭环
          </button>
        </div>
      ) : (
        <div style={{ display: 'grid', gap: 14 }}>
          {/* Campaign cards */}
          <div style={{ display: 'grid', gap: 10 }}>
            {campaigns.map((item) => {
              const isSelected = item.id === selectedId;
              return (
                <div
                  key={item.id}
                  className="card"
                  style={{
                    padding: '14px 16px',
                    borderColor: isSelected ? 'var(--accent)' : 'var(--border)',
                    cursor: 'pointer',
                  }}
                  onClick={() => setSelectedId(item.id)}
                >
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'flex-start',
                      justifyContent: 'space-between',
                      gap: 12,
                      flexWrap: 'wrap',
                    }}
                  >
                    <div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                        <strong style={{ fontSize: 14.5 }}>{item.title}</strong>
                        <span className="pill">{item.channel}</span>
                        <span className="pill">锁定口径 {item.baseline_analysis_version}</span>
                        <span className="muted" style={{ fontSize: 12 }}>
                          {item.target_question_ids.length} 题 × {item.target_platforms.length} 平台
                        </span>
                      </div>
                      <div style={{ marginTop: 4, fontSize: 12.5, display: 'flex', alignItems: 'center', gap: 6 }}>
                        <Globe size={12} color="var(--text-muted)" />
                        <a
                          href={item.published_url}
                          target="_blank"
                          rel="noreferrer"
                          onClick={(e) => e.stopPropagation()}
                          style={{ color: 'var(--accent)', wordBreak: 'break-all' }}
                        >
                          {item.published_url}
                          <ExternalLink size={11} style={{ marginLeft: 4, verticalAlign: 'middle' }} />
                        </a>
                      </div>
                    </div>

                    <div
                      style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}
                      onClick={(e) => e.stopPropagation()}
                    >
                      <button
                        type="button"
                        className="btn"
                        disabled={busyAuditId === item.id}
                        onClick={() => void handleRunAudit(item.id)}
                      >
                        <ShieldCheck size={13} />
                        {busyAuditId === item.id ? '验收中…' : '执行官网验收'}
                      </button>
                      <button
                        type="button"
                        className="btn primary"
                        disabled={
                          busyReprobeId === item.id ||
                          item.reprobe_batch_status === 'queued' ||
                          item.reprobe_batch_status === 'running'
                        }
                        onClick={() => void handleRunReprobe(item.id)}
                      >
                        <Play size={13} />
                        {busyReprobeId === item.id
                          ? '提交复测中…'
                          : item.reprobe_batch_status === 'running' || item.reprobe_batch_status === 'queued'
                            ? '复测执行中…'
                            : '发起定向复测'}
                      </button>
                    </div>
                  </div>

                  {/* Four strictly separated verification stages */}
                  <div
                    style={{
                      marginTop: 12,
                      display: 'grid',
                      gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))',
                      gap: 8,
                    }}
                  >
                    {item.four_stage_status.map((st) => {
                      const style = STAGE_STYLE[st.status] || STAGE_STYLE.pending;
                      return (
                        <div
                          key={st.key}
                          style={{
                            padding: '8px 10px',
                            borderRadius: 10,
                            border: '1px solid var(--border)',
                            background: 'var(--surface-elevated)',
                          }}
                        >
                          <div
                            style={{
                              display: 'flex',
                              alignItems: 'center',
                              justifyContent: 'space-between',
                              gap: 6,
                              fontSize: 12,
                              fontWeight: 600,
                            }}
                          >
                            <span>{st.label}</span>
                            <span
                              style={{
                                padding: '1px 7px',
                                borderRadius: 999,
                                fontSize: 11,
                                background: style.bg,
                                color: style.fg,
                              }}
                            >
                              {style.label}
                            </span>
                          </div>
                          <div className="muted" style={{ fontSize: 11.5, marginTop: 4, lineHeight: 1.4 }}>
                            {st.detail}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>

          {/* Selected campaign audit detail + apples-to-apples before/after comparison */}
          {comparisonLoading ? (
            <div className="card muted" style={{ padding: 18, fontSize: 13 }}>
              正在生成同口径前后对照报告…
            </div>
          ) : (
            comparison && (
              <section className="card" style={{ padding: '16px 18px', display: 'grid', gap: 16 }}>
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 12,
                    flexWrap: 'wrap',
                  }}
                >
                  <div>
                    <h4 style={{ margin: 0, fontSize: 15 }}>
                      同口径前后对照：{comparison.campaign.title}
                    </h4>
                    <div className="muted" style={{ fontSize: 12, marginTop: 3 }}>
                      锁定规则版本：{String(comparison.audit_metadata.analysis_version || 'rules_v2')} ·
                      {comparison.campaign.reprobe_batch_id
                        ? ` 复测批次 ${comparison.campaign.reprobe_batch_id}`
                        : ' 尚未完成复测'}
                    </div>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    {comparison.campaign.reprobe_batch_id && (
                      <button
                        type="button"
                        className="btn"
                        onClick={() => onOpenBatchEvidence(comparison.campaign.reprobe_batch_id!)}
                      >
                        查看复测回答原文
                      </button>
                    )}
                    <button type="button" className="btn" onClick={() => void handleCopyMarkdown()}>
                      <Copy size={13} />
                      复制报告
                    </button>
                    <button type="button" className="btn" onClick={handleDownloadMarkdown}>
                      <Download size={13} />
                      导出 Markdown
                    </button>
                  </div>
                </div>

                {/* Summary metrics table */}
                <div style={{ overflowX: 'auto' }}>
                  <table className="table">
                    <thead>
                      <tr>
                        <th>对比维度（同问题集 × 同平台 × 同规则版本）</th>
                        <th>发布前基线</th>
                        <th>发布后复测</th>
                        <th>观察变化</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr>
                        <td>有效截面（题×平台）与失败率</td>
                        <td>
                          {comparison.baseline.snapshot_pair_count}/{comparison.baseline.expected_pairs}（失败率{' '}
                          {fmtPct(comparison.baseline.failure_rate)}）
                        </td>
                        <td>
                          {comparison.reprobe
                            ? `${comparison.reprobe.snapshot_pair_count}/${comparison.reprobe.expected_pairs}（失败率 ${fmtPct(comparison.reprobe.failure_rate)}）`
                            : '待复测'}
                        </td>
                        <td>—</td>
                      </tr>
                      <tr>
                        <td>品牌提及率</td>
                        <td>{fmtPct(comparison.baseline.mention_rate)}</td>
                        <td>{comparison.reprobe ? fmtPct(comparison.reprobe.mention_rate) : '—'}</td>
                        <td>
                          <strong>{fmtDeltaPp(comparison.deltas.mention_rate_pp)}</strong>
                        </td>
                      </tr>
                      <tr>
                        <td>明确推荐位次均值</td>
                        <td>
                          {comparison.baseline.avg_brand_rank !== null
                            ? `第 ${comparison.baseline.avg_brand_rank} 位`
                            : '—'}
                        </td>
                        <td>
                          {comparison.reprobe && comparison.reprobe.avg_brand_rank !== null
                            ? `第 ${comparison.reprobe.avg_brand_rank} 位`
                            : '—'}
                        </td>
                        <td>
                          {comparison.deltas.avg_brand_rank_delta !== null &&
                          comparison.deltas.avg_brand_rank_delta !== undefined
                            ? comparison.deltas.avg_brand_rank_delta > 0
                              ? `提升 ${comparison.deltas.avg_brand_rank_delta} 位`
                              : `变化 ${comparison.deltas.avg_brand_rank_delta} 位`
                            : '—'}
                        </td>
                      </tr>
                      <tr>
                        <td>官网引用率（含原生搜索引用率）</td>
                        <td>
                          {fmtPct(comparison.baseline.official_citation_rate)}（原生{' '}
                          {fmtPct(comparison.baseline.provider_citation_rate)}）
                        </td>
                        <td>
                          {comparison.reprobe
                            ? `${fmtPct(comparison.reprobe.official_citation_rate)}（原生 ${fmtPct(comparison.reprobe.provider_citation_rate)}）`
                            : '—'}
                        </td>
                        <td>{fmtDeltaPp(comparison.deltas.official_citation_rate_pp)}</td>
                      </tr>
                      <tr>
                        <td>本次发布 URL 精确命中次数</td>
                        <td>{comparison.baseline.target_url_cited_count} 次</td>
                        <td>
                          {comparison.reprobe
                            ? `${comparison.reprobe.target_url_cited_count} 次`
                            : '—'}
                        </td>
                        <td>
                          {comparison.deltas.target_url_cited_delta !== null &&
                          comparison.deltas.target_url_cited_delta !== undefined
                            ? `${comparison.deltas.target_url_cited_delta >= 0 ? '+' : ''}${comparison.deltas.target_url_cited_delta} 次`
                            : '—'}
                        </td>
                      </tr>
                      <tr>
                        <td>高危 P0 事实冲突数</td>
                        <td>{comparison.baseline.p0_count} 条</td>
                        <td>{comparison.reprobe ? `${comparison.reprobe.p0_count} 条` : '—'}</td>
                        <td>
                          {comparison.deltas.p0_count_delta !== null &&
                          comparison.deltas.p0_count_delta !== undefined
                            ? `${comparison.deltas.p0_count_delta >= 0 ? '+' : ''}${comparison.deltas.p0_count_delta} 条`
                            : '—'}
                        </td>
                      </tr>
                    </tbody>
                  </table>
                </div>

                {/* Per-question diff */}
                {comparison.per_question_diffs.length > 0 && (
                  <div>
                    <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 6 }}>逐题前后明细</div>
                    <div style={{ overflowX: 'auto' }}>
                      <table className="table">
                        <thead>
                          <tr>
                            <th>绑定目标问题</th>
                            <th>基线提及</th>
                            <th>复测提及</th>
                            <th>变化</th>
                            <th>命中发布 URL</th>
                            <th>P0 变化</th>
                          </tr>
                        </thead>
                        <tbody>
                          {comparison.per_question_diffs.map((row) => (
                            <tr key={row.question_id}>
                              <td>{row.question_text}</td>
                              <td>{fmtPct(row.baseline_mention_rate)}</td>
                              <td>{fmtPct(row.reprobe_mention_rate)}</td>
                              <td>{fmtDeltaPp(row.mention_delta_pp)}</td>
                              <td>{row.reprobe_target_url_cited_count} 次</td>
                              <td>
                                {row.baseline_p0_count} → {row.reprobe_p0_count}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                {/* Website audit checklist */}
                {comparison.campaign.latest_audit && (
                  <div
                    style={{
                      padding: 12,
                      borderRadius: 10,
                      border: '1px solid var(--border)',
                      background: 'var(--surface-elevated)',
                      display: 'grid',
                      gap: 8,
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                      <strong style={{ fontSize: 13 }}>最近一次官网落地验收单</strong>
                      <span className="muted" style={{ fontSize: 11.5, display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                        <Clock size={12} />
                        {new Date(comparison.campaign.latest_audit.created_at).toLocaleString()}
                      </span>
                    </div>
                    {comparison.campaign.latest_audit.checks.map((chk) => (
                      <div
                        key={chk.key}
                        style={{ display: 'flex', alignItems: 'flex-start', gap: 8, fontSize: 12.5 }}
                      >
                        {chk.passed ? (
                          <CheckCircle2 size={15} color="#059669" style={{ flexShrink: 0, marginTop: 2 }} />
                        ) : (
                          <XCircle size={15} color="#E11D48" style={{ flexShrink: 0, marginTop: 2 }} />
                        )}
                        <div>
                          <strong>{chk.label}</strong>
                          <span className="muted" style={{ marginLeft: 8 }}>
                            {chk.detail}
                          </span>
                        </div>
                      </div>
                    ))}
                    {comparison.campaign.latest_audit.editorial_suggestions.length > 0 && (
                      <div style={{ marginTop: 4, paddingTop: 8, borderTop: '1px solid var(--border)' }}>
                        <div className="muted" style={{ fontSize: 12, fontWeight: 600, marginBottom: 4 }}>
                          编辑与合规优化建议（仅供参考，不构成引用承诺）
                        </div>
                        <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12, color: 'var(--text-muted)' }}>
                          {comparison.campaign.latest_audit.editorial_suggestions.map((tip, i) => (
                            <li key={i}>{tip}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                )}

                <div className="muted" style={{ fontSize: 11.5 }}>
                  {String(comparison.audit_metadata.methodology_note || '')}
                </div>
              </section>
            )
          )}
        </div>
      )}
    </div>
  );
}
