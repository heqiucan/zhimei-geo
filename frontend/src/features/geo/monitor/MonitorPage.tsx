import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import {
  Bot,
  ChevronRight,
  ExternalLink,
  FileSpreadsheet,
  Globe2,
  Plus,
  RefreshCw,
  ScanSearch,
  Search,
  ShieldAlert,
  Sparkles,
  Square,
  Upload,
  X,
} from 'lucide-react';
import { api } from '../../../api/client';
import type {
  GeoBatchItem,
  GeoObservationItem,
  GeoProject,
  GeoQuestionItem,
  MonitorPlatformInfo,
} from '../../../api/types';
import type { GeoTab } from '../../../app/navigation';
import { HighlightedText, ModalDialog, SideDrawer } from '../../../shared/geoComponents';
import { MiniTrendBars, ScoreRing, SubTabBar } from '../../../shared/geoCharts';
import { useGeoStore } from '../../../shared/geoStore';
import SchedulePanel from './SchedulePanel';
import QuestionImportModal from './QuestionImportModal';

export type MonitorSection = 'questions' | 'evidence' | 'schedules';
type EvidenceSubTab = 'evidence' | 'citations';

export default function MonitorPage({
  project,
  section = 'questions',
  onNavigate,
  onQuotaChanged,
}: {
  project: GeoProject;
  section?: MonitorSection;
  onNavigate: (tab: GeoTab) => void;
  onQuotaChanged: () => void;
}) {
  const { notify } = useGeoStore();
  const [questions, setQuestions] = useState<GeoQuestionItem[]>([]);
  const [observations, setObservations] = useState<GeoObservationItem[]>([]);
  const [serverFilteredObs, setServerFilteredObs] = useState<GeoObservationItem[] | null>(null);
  const [batches, setBatches] = useState<GeoBatchItem[]>([]);
  const [platforms, setPlatforms] = useState<MonitorPlatformInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [retryingBatch, setRetryingBatch] = useState(false);
  const [error, setError] = useState('');

  const [evidenceTab, setEvidenceTab] = useState<EvidenceSubTab>('evidence');

  useEffect(() => {
    if (section === 'evidence') {
      setEvidenceTab('evidence');
    }
  }, [section]);
  const [search, setSearch] = useState('');
  const [selectedQuestionId, setSelectedQuestionId] = useState('');
  const [batchFilter, setBatchFilter] = useState('');
  const [platformFilter, setPlatformFilter] = useState('');
  const [captureFilter, setCaptureFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [selectedObs, setSelectedObs] = useState<GeoObservationItem | null>(null);
  const [activeBatch, setActiveBatch] = useState<GeoBatchItem | null>(null);

  const [showAddQuestion, setShowAddQuestion] = useState(false);
  const [showCsvImport, setShowCsvImport] = useState(false);
  const [showFanout, setShowFanout] = useState(false);
  const [showProbeConfirm, setShowProbeConfirm] = useState(false);
  const [showManualImport, setShowManualImport] = useState(false);

  // Add single question
  const [newQText, setNewQText] = useState('');
  const [newQIntent, setNewQIntent] = useState('品类与城市找院');
  const [newQPriority, setNewQPriority] = useState<'high' | 'medium' | 'low'>('high');

  // Fan-out
  const [fanoutTopic, setFanoutTopic] = useState('热玛吉五代');
  const [fanoutCandidates, setFanoutCandidates] = useState<
    { text: string; city: string; service_line: string; intent: string; priority: 'high' | 'medium' | 'low'; source_type: 'fanout' }[]
  >([]);
  const [fanoutPicked, setFanoutPicked] = useState<Record<number, boolean>>({});

  // Online probe platforms
  const [selectedPlatforms, setSelectedPlatforms] = useState<string[]>(['zhipu']);
  const [probing, setProbing] = useState(false);

  // Manual C-end app import
  const [impQuestionId, setImpQuestionId] = useState('');
  const [impPlatform, setImpPlatform] = useState('豆包');
  const [impAnswer, setImpAnswer] = useState('');
  const [impUrl, setImpUrl] = useState('');
  const [saving, setSaving] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [summary, qList, obsList, batchList] = await Promise.all([
        api.monitorSummary(project.id),
        api.listQuestions(project.id),
        api.listObservations(project.id),
        api.listBatches(project.id),
      ]);
      setPlatforms(summary.platforms);
      setQuestions(qList);
      setObservations(obsList);
      setBatches(batchList);
      setImpQuestionId((prev) => (prev && qList.some((q) => q.id === prev) ? prev : qList[0]?.id || ''));
      const configured = summary.platforms.filter((p) => p.configured).map((p) => p.id);
      if (configured.length) {
        setSelectedPlatforms((prev) => (prev.length ? prev : [configured[0]]));
      }
      const running = batchList.find((b) => b.status === 'queued' || b.status === 'running') || null;
      setActiveBatch((prev) => {
        if (running) return running;
        if (prev && (prev.status === 'queued' || prev.status === 'running')) return null;
        return prev;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载监测数据失败');
    } finally {
      setLoading(false);
    }
  }, [project.id]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  // Poll active async batch every 2s until finished
  const activeBatchId = activeBatch?.id || '';
  const isActiveBatchRunning =
    activeBatch?.status === 'queued' || activeBatch?.status === 'running';

  useEffect(() => {
    if (!activeBatchId || !isActiveBatchRunning) return;
    const timer = window.setInterval(async () => {
      try {
        const latest = await api.getBatch(project.id, activeBatchId);
        setActiveBatch(latest);
        if (latest.status !== 'queued' && latest.status !== 'running') {
          notify(
            `在线监测批次完成：有效 ${latest.valid_count} 条，失败 ${latest.failed_count} 条（失败样本已剔除分母）。`
          );
          onQuotaChanged();
          await loadAll();
        }
      } catch {
        // Ignore transient poll errors
      }
    }, 2000);
    return () => window.clearInterval(timer);
  }, [activeBatchId, isActiveBatchRunning, loadAll, notify, onQuotaChanged, project.id]);

  // Server-side observation filtering on Evidence page (platform / capture_mode / risk_level / status / batch_id)
  const hasServerFilter = Boolean(batchFilter || platformFilter || captureFilter || statusFilter);

  useEffect(() => {
    if (section !== 'evidence' || !hasServerFilter) {
      setServerFilteredObs(null);
      return;
    }
    let active = true;
    const params: {
      batch_id?: string;
      platform?: string;
      capture_mode?: string;
      risk_level?: string;
      status?: string;
      mentioned?: boolean;
    } = {};
    if (batchFilter) params.batch_id = batchFilter;
    if (platformFilter) params.platform = platformFilter;
    if (captureFilter) params.capture_mode = captureFilter;
    if (statusFilter === 'p0') params.risk_level = 'p0';
    if (statusFilter === 'failed') params.status = 'failed';
    if (statusFilter === 'unmentioned') {
      params.status = 'ok';
      params.mentioned = false;
    }

    api
      .listObservations(project.id, params)
      .then((rows) => {
        if (active) setServerFilteredObs(rows);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : '筛选监测记录失败');
      });
    return () => {
      active = false;
    };
  }, [
    batchFilter,
    captureFilter,
    hasServerFilter,
    observations.length,
    platformFilter,
    project.id,
    section,
    statusFilter,
  ]);

  const evidenceBaseObs = serverFilteredObs ?? observations;
  const filteredObs = evidenceBaseObs.filter((row) => {
    if (selectedQuestionId && row.question_id !== selectedQuestionId) return false;
    if (search && !row.question_text.includes(search) && !row.answer_text.includes(search)) return false;
    return true;
  });

  const retryableBatch = useMemo(() => {
    const candidates = batches.filter(
      (b) => b.failed_count > 0 && b.status !== 'queued' && b.status !== 'running'
    );
    if (batchFilter) {
      return candidates.find((b) => b.id === batchFilter) || null;
    }
    return candidates[0] || null;
  }, [batches, batchFilter]);

  const handleAddQuestion = async (e: FormEvent) => {
    e.preventDefault();
    if (!newQText.trim()) return;
    setSaving(true);
    setError('');
    try {
      await api.createQuestions(project.id, [
        {
          text: newQText.trim(),
          city: project.city || '',
          intent: newQIntent,
          priority: newQPriority,
          source_type: 'manual',
        },
      ]);
      setNewQText('');
      setShowAddQuestion(false);
      notify('已添加目标问题并落库 PostgreSQL。');
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : '添加问题失败');
    } finally {
      setSaving(false);
    }
  };

  const openFanoutModal = async () => {
    setShowFanout(true);
    try {
      const cands = await api.fanoutPreview(project.id, { topic: fanoutTopic, city: project.city });
      setFanoutCandidates(cands);
      const initPicked: Record<number, boolean> = {};
      cands.forEach((_, idx) => {
        initPicked[idx] = true;
      });
      setFanoutPicked(initPicked);
    } catch (err) {
      setError(err instanceof Error ? err.message : '扩题失败');
    }
  };

  const refreshFanout = async () => {
    try {
      const cands = await api.fanoutPreview(project.id, { topic: fanoutTopic, city: project.city });
      setFanoutCandidates(cands);
      const initPicked: Record<number, boolean> = {};
      cands.forEach((_, idx) => {
        initPicked[idx] = true;
      });
      setFanoutPicked(initPicked);
    } catch (err) {
      setError(err instanceof Error ? err.message : '扩题失败');
    }
  };

  const applyFanout = async () => {
    const picked = fanoutCandidates.filter((_, idx) => fanoutPicked[idx]);
    if (!picked.length) return;
    setSaving(true);
    setError('');
    try {
      const created = await api.createQuestions(project.id, picked);
      setShowFanout(false);
      notify(`已将 ${created.length} 个扇出候选问题写入数据库。`);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : '入库失败');
    } finally {
      setSaving(false);
    }
  };

  const handleRunOnlineBatch = async () => {
    if (!selectedPlatforms.length) return;
    setProbing(true);
    setError('');
    try {
      const batch = await api.runOnlineBatchAsync(project.id, {
        platforms: selectedPlatforms,
        question_ids: selectedQuestionId ? [selectedQuestionId] : [],
      });
      setShowProbeConfirm(false);
      setActiveBatch(batch);
      notify(
        `已启动后台异步批量探测（批次 ${batch.id}，共 ${batch.total_count} 条采样），页面可自由切换，进度实时更新。`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : '发起在线监测失败');
    } finally {
      setProbing(false);
    }
  };

  const handleCancelActiveBatch = async () => {
    if (!activeBatch) return;
    setError('');
    try {
      const updated = await api.cancelBatch(project.id, activeBatch.id);
      setActiveBatch(updated);
      notify(`已请求中止批次 ${updated.id}，已完成样本保留。`);
      onQuotaChanged();
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : '取消监测批次失败');
    }
  };

  const handleManualImport = async (e: FormEvent) => {
    e.preventDefault();
    if (!impQuestionId || !impAnswer.trim()) return;
    setSaving(true);
    setError('');
    try {
      await api.importManualObservation(project.id, {
        question_id: impQuestionId,
        platform: impPlatform,
        answer_text: impAnswer.trim(),
        citation_urls: impUrl.trim() ? [impUrl.trim()] : [],
      });
      setImpAnswer('');
      setImpUrl('');
      setShowManualImport(false);
      notify('已录入 C 端真实回答并完成本地确定性解析，已落库 PostgreSQL。');
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : '录入失败');
    } finally {
      setSaving(false);
    }
  };

  const handleRetry = async (obs: GeoObservationItem) => {
    setError('');
    try {
      const res = await api.retryObservation(project.id, obs.id);
      notify(`单条重试完成，新状态：${res.status === 'ok' ? '成功' : res.error_code}`);
      onQuotaChanged();
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : '重试失败');
    }
  };

  const handleRetryBatchFailed = async (batchId: string) => {
    setRetryingBatch(true);
    setError('');
    try {
      const res = await api.retryBatchFailed(project.id, batchId);
      setActiveBatch(res.batch);
      notify(
        `已启动失败样本批量重跑（批次 ${res.batch.id}，共重试 ${res.retry_count} 条失败样本，已成功样本自动跳过）。`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : '一键重试失败样本启动失败');
    } finally {
      setRetryingBatch(false);
    }
  };

  const handleSendToOptimize = async (obs: GeoObservationItem) => {
    try {
      await api.createWorkflowTask(project.id, { question_id: obs.question_id });
      setSelectedObs(null);
      notify('已创建优化任务并写入数据库，正在前往诊断优化页。');
      onNavigate('optimize');
    } catch (err) {
      setError(err instanceof Error ? err.message : '创建优化任务失败');
    }
  };

  const plannedCount = (selectedQuestionId ? 1 : questions.length) * selectedPlatforms.length;
  const brandTerms = [project.brand_name, project.clinic_name, ...project.brand_aliases, ...project.doctor_names];
  const riskTerms = ['生活美容会所', '暂无法确认', '无医疗资质', ...project.competitors];

  // Aggregate per-question scores from real DB observations (Ref 2 Surva style)
  const questionStats = useMemo(() => {
    const engineDefs = [
      { key: 'DeepSeek', short: 'D' },
      { key: '智谱清言', short: '智' },
      { key: '豆包', short: '豆' },
      { key: 'Kimi', short: 'K' },
    ];
    return questions.map((q) => {
      const qObs = observations.filter((o) => o.question_id === q.id && o.status === 'ok');
      const mentionedCount = qObs.filter((o) => o.mentioned).length;
      const citedCount = qObs.filter((o) => o.cited).length;
      const p0Obs = qObs.find((o) => o.risk_level === 'p0');
      const score =
        qObs.length === 0
          ? null
          : Math.max(
              0,
              Math.min(
                100,
                Math.round(
                  (mentionedCount / qObs.length) * 65 +
                    (citedCount / qObs.length) * 35 -
                    (p0Obs ? 30 : 0)
                )
              )
            );
      const platformSummary = engineDefs
        .map((ed) => {
          const hit = qObs.filter((o) => o.platform === ed.key);
          if (!hit.length) return null;
          const pct = Math.round((hit.filter((o) => o.mentioned).length / hit.length) * 100);
          return `${ed.key} ${pct}%`;
        })
        .filter(Boolean)
        .join(' · ');

      return {
        q,
        qObs,
        p0Obs,
        score,
        platformSummary,
        engines: engineDefs.map((ed) => ({
          ...ed,
          hit: qObs.some((o) => o.platform === ed.key && o.mentioned),
          sampled: qObs.some((o) => o.platform === ed.key),
        })),
        miniBars: qObs.length
          ? [40, 52, 48, 60, Math.max(20, (score ?? 40) - 8), Math.max(20, score ?? 40)]
          : [20, 20, 20, 20, 20, 20],
      };
    });
  }, [questions, observations]);

  // Flatten live citation URLs across observations for AI 引用信源 tab
  const liveCitations = useMemo(() => {
    const rows: {
      url: string;
      domain: string;
      channelLabel: string;
      isOfficial: boolean;
      platform: string;
      questionText: string;
      obs: GeoObservationItem;
    }[] = [];
    observations.forEach((o) => {
      if (o.status !== 'ok') return;
      o.citations.forEach((c) => {
        rows.push({
          url: c.url,
          domain: c.domain || '外部来源',
          channelLabel: c.channel_label || '外部网站',
          isOfficial: Boolean(c.is_official),
          platform: o.platform,
          questionText: o.question_text,
          obs: o,
        });
      });
    });
    return rows;
  }, [observations]);

  const handleQuickCreateTask = async (questionId: string) => {
    try {
      await api.createWorkflowTask(project.id, { question_id: questionId });
      notify('已转入五步诊断优化队列！');
      onNavigate('optimize');
    } catch (err) {
      setError(err instanceof Error ? err.message : '创建优化任务失败');
    }
  };

  return (
    <>
      {section === 'schedules' ? (
        <SchedulePanel
          project={project}
          questions={questions}
          platforms={platforms}
          onQuotaChanged={onQuotaChanged}
          onOpenBatchEvidence={(bid) => {
            setBatchFilter(bid);
            setSelectedQuestionId('');
            onNavigate('monitor_evidence');
          }}
        />
      ) : (
        <section className="card">
          <div className="section-head" style={{ marginBottom: section === 'evidence' ? 14 : 0 }}>
            <div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                <h2>{section === 'questions' ? '问题库与可见度得分' : '回答与信源记录'}</h2>
                <span className="badge good">双轨监测已就绪</span>
              </div>
              <p className="muted" style={{ margin: '6px 0 0' }}>
                {section === 'questions'
                  ? `当前 ${questions.length} 个医美目标问题 · 支持桌面 CSV/Excel 批量导入与 Intent 扇出扩题`
                  : `当前 ${observations.length} 条落库监测证据 · 提取 ${liveCitations.length} 条 AI 外部引用链接`}
              </p>
            </div>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              {section === 'questions' ? (
                <>
                  <button type="button" className="btn" onClick={() => setShowAddQuestion(true)}>
                    <Plus size={15} />
                    手动加题
                  </button>
                  <button type="button" className="btn" onClick={() => setShowCsvImport(true)}>
                    <FileSpreadsheet size={15} />
                    批量导入
                  </button>
                  <button type="button" className="btn" onClick={openFanoutModal}>
                    <Sparkles size={15} />
                    Intent 扇出扩题
                  </button>
                  <button
                    type="button"
                    className="btn primary"
                    disabled={questions.length === 0}
                    onClick={() => setShowProbeConfirm(true)}
                  >
                    <ScanSearch size={15} />
                    发起在线监测
                  </button>
                </>
              ) : (
                <>
                  {retryableBatch && (
                    <button
                      type="button"
                      className="btn"
                      disabled={retryingBatch || isActiveBatchRunning}
                      title={`仅重跑批次 ${retryableBatch.id} 中尚未成功的失败样本`}
                      onClick={() => void handleRetryBatchFailed(retryableBatch.id)}
                    >
                      <RefreshCw size={15} />
                      {retryingBatch
                        ? '启动重试中...'
                        : `一键重试失败 (${retryableBatch.failed_count})`}
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn"
                    disabled={questions.length === 0}
                    onClick={() => setShowManualImport(true)}
                  >
                    <Upload size={15} />
                    导入 C 端真实回答
                  </button>
                  <button
                    type="button"
                    className="btn primary"
                    disabled={questions.length === 0}
                    onClick={() => setShowProbeConfirm(true)}
                  >
                    <ScanSearch size={15} />
                    发起在线监测
                  </button>
                </>
              )}
            </div>
          </div>

          {section === 'evidence' && (
            <SubTabBar<EvidenceSubTab>
              active={evidenceTab}
              onChange={setEvidenceTab}
              items={[
                {
                  id: 'evidence',
                  label: '问答快照证据',
                  count: observations.length,
                  icon: <ScanSearch size={14} />,
                },
                {
                  id: 'citations',
                  label: 'AI 引用信源追踪',
                  count: liveCitations.length,
                  icon: <Globe2 size={14} />,
                },
              ]}
            />
          )}

          {error && (
            <div className="alert error" role="alert" style={{ marginTop: 14 }}>
              {error}
            </div>
          )}

          {activeBatch && (activeBatch.status === 'queued' || activeBatch.status === 'running') && (
            <div
              className="alert"
              style={{
                marginTop: 14,
                display: 'flex',
                flexDirection: 'column',
                gap: 8,
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                <div>
                  <strong>后台并发批量探测进行中</strong>（批次 <code>{activeBatch.id}</code>） · 已完成{' '}
                  <strong>
                    {activeBatch.completed_count ?? activeBatch.valid_count + activeBatch.failed_count} /{' '}
                    {activeBatch.total_count}
                  </strong>
                  （有效 {activeBatch.valid_count} · 失败 {activeBatch.failed_count}）
                </div>
                <button
                  type="button"
                  className="btn"
                  onClick={() => void handleCancelActiveBatch()}
                >
                  <Square size={12} />
                  中止探测
                </button>
              </div>
              <div
                style={{
                  height: 6,
                  borderRadius: 999,
                  background: 'var(--border)',
                  overflow: 'hidden',
                }}
              >
                <div
                  style={{
                    height: '100%',
                    width: `${
                      activeBatch.total_count > 0
                        ? Math.max(
                            6,
                            Math.round(
                              (((activeBatch.completed_count ??
                                activeBatch.valid_count + activeBatch.failed_count) /
                                activeBatch.total_count) *
                                100)
                            )
                          )
                        : 10
                    }%`,
                    background: 'var(--accent)',
                    transition: 'width 0.3s ease',
                  }}
                />
              </div>
            </div>
          )}
        </section>
      )}

      {section === 'schedules' ? null : section === 'evidence' && evidenceTab === 'citations' ? (
        <section className="card">
          <div className="section-head" style={{ marginBottom: 12 }}>
            <div>
              <h3>AI 引用信源 URL 追踪明细</h3>
              <span className="muted">实时提取自所有成功监测回答，定位哪些站外媒体正在左右 AI 推荐结果</span>
            </div>
          </div>
          {liveCitations.length === 0 ? (
            <div className="muted" style={{ padding: '24px 12px', textAlign: 'center' }}>
              尚无提取到的外部引用链接。执行「智谱联网监测」或导入含链接的 C 端回答后自动汇总。
            </div>
          ) : (
            <div className="table-scroll">
              <table className="table">
                <thead>
                  <tr>
                    <th>渠道分类</th>
                    <th>域名与完整链接</th>
                    <th>来源 AI 平台</th>
                    <th>关联问题</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {liveCitations.map((c, idx) => (
                    <tr key={`${c.url}-${idx}`}>
                      <td>
                        <span className={`badge ${c.isOfficial ? 'good' : 'accent'}`}>
                          {c.channelLabel}
                        </span>
                      </td>
                      <td>
                        <div><strong>{c.domain}</strong></div>
                        <a
                          href={c.url}
                          target="_blank"
                          rel="noreferrer"
                          className="link-btn"
                          style={{ fontSize: 12, wordBreak: 'break-all' }}
                        >
                          {c.url} <ExternalLink size={11} style={{ verticalAlign: '-1px' }} />
                        </a>
                      </td>
                      <td>{c.platform}</td>
                      <td className="muted">{c.questionText}</td>
                      <td>
                        <button type="button" className="btn" onClick={() => setSelectedObs(c.obs)}>
                          查看原回答
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ) : section === 'questions' ? (
        <section className="card">
          <div className="section-head" style={{ marginBottom: 14 }}>
            <div>
              <h3>医美高意向问题得分总表</h3>
              <span className="muted">
                融合各 AI 平台提及率、来源引用率与 P0 误述风险；点击问题可直接查看证据或一键转入五步优化
              </span>
            </div>
          </div>

          {loading && !questions.length ? (
            <div className="muted" style={{ padding: 20 }}>正在加载问题库...</div>
          ) : questionStats.length === 0 ? (
            <div className="muted" style={{ padding: '24px 12px', textAlign: 'center' }}>
              尚无目标问题，请点击上方「手动加题」或「Intent 扇出扩题」一键生成高意向医美问题。
            </div>
          ) : (
            <div className="table-scroll">
              <table className="table">
                <thead>
                  <tr>
                    <th style={{ width: 70 }}>得分</th>
                    <th>医美高意向监测问题与各平台提及</th>
                    <th>意图标签</th>
                    <th>趋势</th>
                    <th>覆盖平台</th>
                    <th>风险与操作</th>
                  </tr>
                </thead>
                <tbody>
                  {questionStats.map(({ q, qObs, p0Obs, score, platformSummary, engines, miniBars }) => (
                    <tr key={q.id} className={p0Obs ? 'row-p0-highlight' : ''}>
                      <td>
                        <ScoreRing
                          score={score}
                          size={42}
                          stroke={4}
                          tone={p0Obs ? 'danger' : undefined}
                        />
                      </td>
                      <td>
                        <strong>{q.text}</strong>
                        <div className="muted" style={{ marginTop: 4 }}>
                          {p0Obs ? (
                            <span style={{ color: 'var(--danger)' }}>
                              ⚠ {p0Obs.platform} 出现 P0 误述：{p0Obs.inaccurate_reason}
                            </span>
                          ) : platformSummary ? (
                            platformSummary
                          ) : (
                            '尚无采样样本 · 点击右上角“发起在线监测”或“导入 C 端真实回答”'
                          )}
                        </div>
                      </td>
                      <td>
                        {p0Obs ? (
                          <span className="badge danger">P0 误述</span>
                        ) : (
                          <span className="badge accent">{q.intent}</span>
                        )}
                      </td>
                      <td>
                        <MiniTrendBars
                          values={miniBars}
                          tone={p0Obs ? 'danger' : (score ?? 0) >= 65 ? 'good' : 'warn'}
                        />
                      </td>
                      <td>
                        <div className="engine-dots">
                          {engines.map((e) => (
                            <span
                              key={e.key}
                              title={`${e.key}：${e.hit ? '已提及' : e.sampled ? '已采未提' : '待采样'}`}
                              className={`engine-dot ${e.hit ? 'hit' : ''}`}
                              style={{ opacity: e.sampled ? 1 : 0.4 }}
                            >
                              {e.short}
                            </span>
                          ))}
                        </div>
                      </td>
                      <td>
                        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                          {p0Obs ? (
                            <button
                              type="button"
                              className="btn primary"
                              onClick={() => handleQuickCreateTask(q.id)}
                            >
                              <Bot size={13} />
                              一键转入优化
                            </button>
                          ) : null}
                          <button
                            type="button"
                            className="btn"
                            onClick={() => {
                              if (qObs.length > 0) {
                                setSelectedObs(qObs[0]);
                              } else {
                                setSelectedQuestionId(q.id);
                                onNavigate('monitor_evidence');
                              }
                            }}
                          >
                            查看证据 ({qObs.length})
                            <ChevronRight size={13} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ) : (
        <section className="card">
          {batchFilter && (
            <div
              className="alert"
              style={{
                marginBottom: 14,
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                gap: 8,
              }}
            >
              <span>
                当前已按监测批次筛选：<code>{batchFilter}</code>（共 {filteredObs.length} 条记录）
              </span>
              <button type="button" className="btn" onClick={() => setBatchFilter('')}>
                <X size={13} />
                清除批次筛选
              </button>
            </div>
          )}
          <div className="chip-row" style={{ marginBottom: 14 }}>
            <button
              type="button"
              className={`chip ${selectedQuestionId === '' ? 'active' : ''}`}
              onClick={() => setSelectedQuestionId('')}
            >
              全部问题 ({questions.length})
            </button>
            {questions.map((q) => (
              <button
                key={q.id}
                type="button"
                className={`chip ${selectedQuestionId === q.id ? 'active' : ''}`}
                onClick={() => setSelectedQuestionId((prev) => (prev === q.id ? '' : q.id))}
              >
                <strong style={{ color: q.priority === 'high' ? 'var(--accent)' : 'var(--text-muted)' }}>
                  {q.priority === 'high' ? '高' : q.priority === 'medium' ? '中' : '低'}
                </strong>
                <span>{q.intent}</span>
                <span>{q.text.length > 18 ? `${q.text.slice(0, 18)}…` : q.text}</span>
              </button>
            ))}
          </div>

          <div className="filter-bar" style={{ marginBottom: 14 }}>
            <label className="search-box">
              <Search size={15} color="var(--text-muted)" />
              <input
                aria-label="搜索监测记录"
                placeholder="按问题或回答关键词筛选..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </label>
            <select className="filter-select" value={platformFilter} onChange={(e) => setPlatformFilter(e.target.value)}>
              <option value="">全部平台</option>
              <option value="智谱清言">智谱清言</option>
              <option value="DeepSeek">DeepSeek</option>
              <option value="豆包">豆包</option>
              <option value="Kimi">Kimi</option>
            </select>
            <select className="filter-select" value={captureFilter} onChange={(e) => setCaptureFilter(e.target.value)}>
              <option value="">全部轨道</option>
              <option value="api_auto">官方 API</option>
              <option value="manual_app">C 端人工</option>
            </select>
            <select className="filter-select" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
              <option value="">全部状态</option>
              <option value="p0">P0 误述</option>
              <option value="unmentioned">未提及</option>
              <option value="failed">采样失败</option>
            </select>
          </div>

          {loading && !questions.length && !observations.length ? (
            <div className="muted" style={{ padding: 20 }}>正在加载监测数据...</div>
          ) : (
            <div className="table-scroll">
              <table className="table">
                <thead>
                  <tr>
                    <th>问题 / 意图</th>
                    <th>平台与轨道</th>
                    <th>品牌提及与顺位</th>
                    <th>来源引用</th>
                    <th>竞品与顺位</th>
                    <th>风险与事实核查</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredObs.map((row) => (
                    <tr key={row.id} className={row.risk_level === 'p0' ? 'row-p0-highlight' : ''}>
                      <td>
                        <strong>{row.question_text}</strong>
                        <div className="muted">{row.question_city} · {row.question_intent}</div>
                      </td>
                      <td>
                        <div>{row.platform}</div>
                        <span className={`badge ${row.capture_mode === 'manual_app' ? 'info' : ''}`}>
                          {row.capture_mode === 'manual_app' ? 'C 端人工' : '官方 API'}
                        </span>
                      </td>
                      <td>
                        {row.status === 'failed' ? (
                          '—'
                        ) : row.mentioned ? (
                          <div style={{ display: 'flex', flexDirection: 'column', gap: 4, alignItems: 'flex-start' }}>
                            <span className="badge good">已提及</span>
                            {typeof row.brand_rank === 'number' && row.brand_rank > 0 && (
                              <span className={`badge ${row.brand_rank === 1 ? 'good' : 'accent'}`}>
                                推荐第 {row.brand_rank} 位
                              </span>
                            )}
                          </div>
                        ) : (
                          <span className="badge">未提及</span>
                        )}
                      </td>
                      <td>
                        {row.status === 'failed' ? (
                          '—'
                        ) : !row.cited ? (
                          '无引用'
                        ) : (
                          <div style={{ display: 'flex', flexDirection: 'column', gap: 4, alignItems: 'flex-start' }}>
                            {row.official_cited && <span className="badge good">官网直引</span>}
                            {row.third_party_cited && (
                              <span className="badge accent">
                                外部 {row.citations.filter((c) => !c.is_official).length} 条
                              </span>
                            )}
                            {!row.official_cited && !row.third_party_cited && (
                              <span>{row.citations.length} 条引用</span>
                            )}
                          </div>
                        )}
                      </td>
                      <td className="muted">
                        {row.competitors_found.length
                          ? row.competitors_found
                              .map((comp) => {
                                const rk = row.competitor_ranks?.[comp];
                                return typeof rk === 'number' && rk > 0 ? `${comp}(#${rk})` : comp;
                              })
                              .join('、')
                          : '—'}
                      </td>
                      <td>
                        {row.status === 'failed' ? (
                          <span className="badge warn">失败 ({row.error_code})</span>
                        ) : (
                          <div style={{ display: 'flex', flexDirection: 'column', gap: 4, alignItems: 'flex-start' }}>
                            {row.risk_level === 'p0' ? (
                              <span className="badge danger">P0 疑似误述</span>
                            ) : row.risk_level === 'p1' ? (
                              <span className="badge warn">缺口 / 无引用</span>
                            ) : (
                              <span className="badge good">正常观察</span>
                            )}
                            {(row.matched_fact_ids?.length || 0) > 0 && (
                              <span className="badge">
                                核验 {row.matched_fact_ids?.length} 份事实
                                {row.fact_check?.model_reviewed ? ' · AI复核' : ''}
                              </span>
                            )}
                          </div>
                        )}
                      </td>
                      <td>
                        {row.status === 'failed' ? (
                          <button type="button" className="btn" onClick={() => handleRetry(row)}>
                            <RefreshCw size={14} />
                            单条重试
                          </button>
                        ) : (
                          <button type="button" className="btn" onClick={() => setSelectedObs(row)}>
                            查看证据
                            <ChevronRight size={14} />
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {filteredObs.length === 0 && (
                <div className="muted" style={{ padding: '24px 12px', textAlign: 'center' }}>
                  {questions.length === 0
                    ? '请先点击上方“手动加题 / Intent 扇出扩题”建立医美问题库。'
                    : '尚无匹配的监测证据，可点击“发起在线监测”或“导入 C 端真实回答”。'}
                </div>
              )}
            </div>
          )}
        </section>
      )}

      {selectedObs && (
        <SideDrawer
          title="原始回答证据与规则解析"
          subtitle={`${selectedObs.platform} · ${selectedObs.capture_mode === 'manual_app' ? 'C 端 App 人工采集' : '官方 API'} · ${selectedObs.model_version}`}
          onClose={() => setSelectedObs(null)}
        >
          {selectedObs.risk_level === 'p0' && (
            <div className="risk-strip">
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <ShieldAlert size={18} color="var(--danger)" />
                <span>
                  <strong>P0 高危误述预警</strong>：{selectedObs.inaccurate_reason}
                </span>
              </div>
            </div>
          )}

          <div>
            <div className="muted" style={{ marginBottom: 6 }}>原始提问</div>
            <strong>{selectedObs.question_text}</strong>
          </div>

          <div className="alert" style={{ display: 'flex', flexDirection: 'column', gap: 6, fontSize: 13 }}>
            <div>
              <strong>推荐位次与信源解析</strong>：我方顺位{' '}
              <code>
                {typeof selectedObs.brand_rank === 'number' && selectedObs.brand_rank > 0
                  ? `第 ${selectedObs.brand_rank} 位`
                  : '未上榜 / 否定语境'}
              </code>
              {' ｜ '}官网直引：<strong>{selectedObs.official_cited ? '是' : '否'}</strong>
              {' ｜ '}第三方信源：<strong>{selectedObs.third_party_cited ? '是' : '否'}</strong>
            </div>
            {Object.keys(selectedObs.competitor_ranks || {}).length > 0 && (
              <div className="muted">
                竞品顺位：
                {Object.entries(selectedObs.competitor_ranks || {})
                  .sort((a, b) => a[1] - b[1])
                  .map(([name, rk]) => `${name} #${rk}`)
                  .join(' · ')}
              </div>
            )}
            <div className="muted">
              权威事实比对：已加载 {selectedObs.fact_check?.approved_fact_count ?? 0} 份有效事实，关联{' '}
              {selectedObs.matched_fact_ids?.length ?? 0} 份
              {selectedObs.fact_check?.model_reviewed ? '（已触发低成本模型复核）' : '（本地零成本规则核查）'}
            </div>
          </div>

          <div>
            <div className="muted" style={{ marginBottom: 6 }}>平台原始回答（绿=我方实体 · 红=竞品/风险信号）</div>
            <blockquote className="evidence-quote">
              <HighlightedText text={selectedObs.answer_text} brandTerms={brandTerms} riskTerms={riskTerms} />
            </blockquote>
          </div>

          <div>
            <div className="muted" style={{ marginBottom: 6 }}>抽取的引用信源</div>
            {selectedObs.citations.length ? (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {selectedObs.citations.map((c, idx) => (
                  <div key={idx} className="alert" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                    <div>
                      <strong>{c.channel_label}</strong> · <code>{c.domain}</code>
                      <div className="muted">{c.url}</div>
                    </div>
                    <span className={`badge ${c.is_official ? 'good' : ''}`}>
                      {c.is_official ? '官方域名' : '第三方信源'}
                      <ExternalLink size={12} />
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <div className="muted">本条回答未提供外部引用链接。</div>
            )}
          </div>

          <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
            <button type="button" className="btn primary" onClick={() => handleSendToOptimize(selectedObs)}>
              <Bot size={15} />
              一键转入诊断优化队列
            </button>
          </div>
        </SideDrawer>
      )}

      {showAddQuestion && (
        <ModalDialog title="添加医美目标问题" onClose={() => setShowAddQuestion(false)}>
          <form onSubmit={handleAddQuestion} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div className="field">
              <label>目标问题 *</label>
              <input
                required
                value={newQText}
                onChange={(e) => setNewQText(e.target.value)}
                placeholder={`例如：${project.city || '上海'}做热玛吉正规医院怎么查资质？`}
              />
            </div>
            <div className="grid-2">
              <div className="field">
                <label>医美意图分类</label>
                <select value={newQIntent} onChange={(e) => setNewQIntent(e.target.value)}>
                  <option>品类与城市找院</option>
                  <option>资质核验</option>
                  <option>术式客观对比</option>
                  <option>避坑与口碑</option>
                </select>
              </div>
              <div className="field">
                <label>优先级</label>
                <select value={newQPriority} onChange={(e) => setNewQPriority(e.target.value as 'high' | 'medium' | 'low')}>
                  <option value="high">高</option>
                  <option value="medium">中</option>
                  <option value="low">低</option>
                </select>
              </div>
            </div>
            <button type="submit" className="btn primary" disabled={saving}>
              {saving ? '保存中...' : '保存目标问题'}
            </button>
          </form>
        </ModalDialog>
      )}

      {showCsvImport && (
        <QuestionImportModal
          project={project}
          onClose={() => setShowCsvImport(false)}
          onImported={loadAll}
        />
      )}

      {showFanout && (
        <ModalDialog
          title="Intent 扇出扩题（Query Fan-out）"
          subtitle="输入核心医美品项，按四大高意向意图自动发散候选问题"
          onClose={() => setShowFanout(false)}
        >
          <div style={{ display: 'flex', gap: 8 }}>
            <input
              value={fanoutTopic}
              onChange={(e) => setFanoutTopic(e.target.value)}
              style={{ flex: 1, padding: '8px 12px', borderRadius: 8, border: '1px solid var(--border)', background: 'var(--bg)' }}
            />
            <button type="button" className="btn" onClick={refreshFanout}>重新发散</button>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {fanoutCandidates.map((item, idx) => (
              <label key={idx} className="alert" style={{ display: 'flex', gap: 10, alignItems: 'flex-start', cursor: 'pointer' }}>
                <input
                  type="checkbox"
                  checked={Boolean(fanoutPicked[idx])}
                  onChange={(e) => setFanoutPicked((p) => ({ ...p, [idx]: e.target.checked }))}
                />
                <div>
                  <span className="badge accent" style={{ marginBottom: 4 }}>{item.intent}</span>
                  <div>{item.text}</div>
                </div>
              </label>
            ))}
          </div>
          <button type="button" className="btn primary" disabled={saving} onClick={applyFanout}>
            <Sparkles size={15} />
            {saving ? '入库中...' : '将勾选问题写入数据库'}
          </button>
        </ModalDialog>
      )}

      {showProbeConfirm && (
        <ModalDialog
          title="发起真实在线监测 · 平台与额度确认"
          subtitle="将真实调用所选平台 API；未配置 Key 的平台会明确标记失败并剔除分母"
          onClose={() => setShowProbeConfirm(false)}
        >
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            {platforms.map((p) => {
              const checked = selectedPlatforms.includes(p.id);
              return (
                <label key={p.id} className="alert" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', cursor: 'pointer' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={(e) =>
                        setSelectedPlatforms((prev) =>
                          e.target.checked ? [...prev, p.id] : prev.filter((id) => id !== p.id)
                        )
                      }
                    />
                    <strong>{p.label}</strong>
                    {p.web_search && <span className="badge info">支持联网搜索</span>}
                  </div>
                  <span className={`badge ${p.configured ? 'good' : 'warn'}`}>
                    {p.configured ? 'Key 已配置' : '未配 Key'}
                  </span>
                </label>
              );
            })}
          </div>
          <div className="alert">
            预计执行：<strong>{plannedCount} 条采样</strong>（仅成功样本扣减企业月度额度；失败样本剔除分母）。
          </div>
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
            <button type="button" className="btn" onClick={() => setShowProbeConfirm(false)}>取消</button>
            <button
              type="button"
              className="btn primary"
              disabled={probing || selectedPlatforms.length === 0 || plannedCount === 0}
              onClick={handleRunOnlineBatch}
            >
              {probing ? '正在真实探测中...' : '确认发起真实探测'}
            </button>
          </div>
        </ModalDialog>
      )}

      {showManualImport && (
        <SideDrawer
          title="导入 C 端 App 真实回答（轨道 B）"
          subtitle="提交后立即执行本地确定性解析并永久落库 PostgreSQL"
          onClose={() => setShowManualImport(false)}
        >
          <form onSubmit={handleManualImport} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div className="field">
              <label>关联目标问题 *</label>
              <select value={impQuestionId} onChange={(e) => setImpQuestionId(e.target.value)}>
                {questions.map((q) => (
                  <option key={q.id} value={q.id}>{q.text}</option>
                ))}
              </select>
            </div>
            <div className="field">
              <label>来源平台（手机/网页 C 端）</label>
              <select value={impPlatform} onChange={(e) => setImpPlatform(e.target.value)}>
                <option value="豆包">豆包</option>
                <option value="DeepSeek">DeepSeek</option>
                <option value="Kimi">Kimi</option>
                <option value="智谱清言">智谱清言</option>
                <option value="腾讯元宝">腾讯元宝</option>
              </select>
            </div>
            <div className="field">
              <label>C 端原始回答全文 *</label>
              <textarea
                required
                rows={7}
                value={impAnswer}
                onChange={(e) => setImpAnswer(e.target.value)}
                placeholder="请粘贴你在手机 App 里实际看到的 AI 回答全文..."
              />
            </div>
            <div className="field">
              <label>回答附带的引用链接（可选）</label>
              <input
                value={impUrl}
                onChange={(e) => setImpUrl(e.target.value)}
                placeholder="https://www.zhihu.com/question/..."
              />
            </div>
            <button type="submit" className="btn primary" disabled={saving}>
              {saving ? '保存解析中...' : '保存并自动解析入库'}
            </button>
          </form>
        </SideDrawer>
      )}
    </>
  );
}
