import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Bell,
  CalendarClock,
  CheckCircle2,
  ChevronRight,
  Edit3,
  ExternalLink,
  History,
  Loader2,
  Play,
  Plus,
  Radar,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Square,
  Trash2,
} from 'lucide-react';
import { api } from '../../../api/client';
import type {
  GeoBatchItem,
  GeoProject,
  GeoScheduleItem,
  MonitorPlatformInfo,
  QuestionFacetsResponse,
  ScheduleDashboardResponse,
  ScheduleFrequencyType,
  ScheduleQuestionScope,
} from '../../../api/types';
import { ScoreRing } from '../../../shared/geoCharts';
import { ModalDialog, SideDrawer } from '../../../shared/geoComponents';
import { useGeoStore } from '../../../shared/geoStore';
import { setPendingEvidenceFilter } from './evidenceNavState';
import ScheduleGanttTimeline from './ScheduleGanttTimeline';
import './inspection-center.css';

const WEEKDAY_OPTIONS: { value: number; label: string; short: string }[] = [
  { value: 1, label: '周一', short: '一' },
  { value: 2, label: '周二', short: '二' },
  { value: 3, label: '周三', short: '三' },
  { value: 4, label: '周四', short: '四' },
  { value: 5, label: '周五', short: '五' },
  { value: 6, label: '周六', short: '六' },
  { value: 7, label: '周日', short: '日' },
];

const PLATFORM_FALLBACK_LABELS: Record<string, string> = {
  deepseek: 'DeepSeek',
  zhipu: '智谱清言',
  doubao: '豆包',
  kimi: 'Kimi',
};

const STATUS_META: Record<string, { label: string; tone: string }> = {
  idle: { label: '待首次执行', tone: '' },
  queued: { label: '排队中', tone: 'info' },
  running: { label: '执行中', tone: 'accent' },
  completed: { label: '全部完成', tone: 'good' },
  partial_failed: { label: '部分失败（已剔除分母）', tone: 'warn' },
  failed: { label: '执行异常', tone: 'danger' },
  cancelled: { label: '已取消', tone: '' },
  skipped_quota: { label: '额度不足已跳过', tone: 'warn' },
  skipped_empty: { label: '无匹配问题已跳过', tone: 'warn' },
};

const TRIGGER_LABELS: Record<string, string> = {
  schedule_auto: '定时自动',
  schedule_manual: '手动立即执行',
  manual: '页面手动发起',
  manual_app: 'C 端人工导入',
  post_publish: '发布后复测',
};

function formatDateTime(iso: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
}

function formatFrequency(plan: GeoScheduleItem): string {
  if (plan.frequency_type === 'daily') {
    return `每天 · ${plan.run_time}`;
  }
  if (plan.frequency_type === 'post_publish') {
    return '发布后复测（待联调）';
  }
  const dayNames = (plan.weekdays || [])
    .slice()
    .sort((a, b) => a - b)
    .map((d) => WEEKDAY_OPTIONS.find((item) => item.value === d)?.short ?? String(d));
  return `每周${dayNames.length ? dayNames.join('、') : '一'} · ${plan.run_time}`;
}

function formatScope(plan: GeoScheduleItem): string {
  if (plan.question_scope === 'benchmark') {
    return `核心基准池（当前命中 ${plan.matched_question_count} 题）`;
  }
  if (plan.question_scope === 'high_priority') {
    return `仅高优先级（当前命中 ${plan.matched_question_count} 题）`;
  }
  if (plan.question_scope === 'service_line') {
    const lines = plan.service_lines.length ? plan.service_lines.join('、') : '未指定';
    return `按业务线：${lines}（${plan.matched_question_count} 题）`;
  }
  if (plan.question_scope === 'intent') {
    const intents = plan.intents.length ? plan.intents.join('、') : '未指定';
    return `按意图：${intents}（${plan.matched_question_count} 题）`;
  }
  if (plan.question_scope === 'source_batch') {
    const batches = (plan.source_batches || []).length ? (plan.source_batches || []).join('、') : '未指定';
    return `按专题批次：${batches}（${plan.matched_question_count} 题）`;
  }
  return `全部启用标准问法（${plan.matched_question_count} 题）`;
}

export default function SchedulePanel({
  project,
  platforms,
  onQuotaChanged,
  onOpenBatchEvidence,
}: {
  project: GeoProject;
  platforms: MonitorPlatformInfo[];
  onQuotaChanged: () => void;
  onOpenBatchEvidence: (batchId: string) => void;
}) {
  const { notify } = useGeoStore();
  const [plans, setPlans] = useState<GeoScheduleItem[]>([]);
  const [facets, setFacets] = useState<QuestionFacetsResponse | null>(null);
  const [dashboard, setDashboard] = useState<ScheduleDashboardResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [creatingDiagBatch, setCreatingDiagBatch] = useState<string | null>(null);

  // Create / Edit modal state
  const [showForm, setShowForm] = useState(false);
  const [editingPlan, setEditingPlan] = useState<GeoScheduleItem | null>(null);
  const [saving, setSaving] = useState(false);
  const [name, setName] = useState('');
  const [frequencyType, setFrequencyType] = useState<ScheduleFrequencyType>('weekly');
  const [weekdays, setWeekdays] = useState<number[]>([1, 3, 5]);
  const [runTime, setRunTime] = useState('09:00');
  const [pickedPlatforms, setPickedPlatforms] = useState<string[]>(['zhipu']);
  const [questionScope, setQuestionScope] = useState<ScheduleQuestionScope>('benchmark');
  const [pickedServiceLines, setPickedServiceLines] = useState<string[]>([]);
  const [pickedIntents, setPickedIntents] = useState<string[]>([]);
  const [pickedBatches, setPickedBatches] = useState<string[]>([]);
  const [p0AlertEnabled, setP0AlertEnabled] = useState(true);
  const [webhookInput, setWebhookInput] = useState('');
  const [clearWebhook, setClearWebhook] = useState(false);

  // Trigger / Delete / History state
  const [triggeringId, setTriggeringId] = useState<string | null>(null);
  const [confirmDeletePlan, setConfirmDeletePlan] = useState<GeoScheduleItem | null>(null);
  const [historyPlan, setHistoryPlan] = useState<GeoScheduleItem | null>(null);
  const [historyBatches, setHistoryBatches] = useState<GeoBatchItem[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);

  const platformLabelMap = useMemo(() => {
    const map: Record<string, string> = { ...PLATFORM_FALLBACK_LABELS };
    platforms.forEach((p) => {
      map[p.id] = p.label;
    });
    return map;
  }, [platforms]);

  const availablePlatforms: MonitorPlatformInfo[] = useMemo(() => {
    if (platforms.length > 0) return platforms;
    return [
      { id: 'zhipu', label: '智谱清言', configured: false, web_search: true },
      { id: 'deepseek', label: 'DeepSeek', configured: false, web_search: false },
      { id: 'doubao', label: '豆包', configured: false, web_search: false },
      { id: 'kimi', label: 'Kimi', configured: false, web_search: false },
    ];
  }, [platforms]);

  const serviceLineOptions = useMemo(
    () => (facets?.service_lines || []).map((s) => s.name),
    [facets]
  );

  const intentOptions = useMemo(() => {
    const set = new Set<string>(['品类与城市找院', '资质核验', '术式客观对比', '价格与费用构成', '避坑与低价风险']);
    (facets?.intents || []).forEach((it) => set.add(it.name));
    return Array.from(set);
  }, [facets]);

  const sourceBatchOptions = useMemo(
    () => (facets?.source_batches || []).map((b) => b.name),
    [facets]
  );

  const loadSchedules = useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true);
      try {
        const [rows, fRes, dashRes] = await Promise.all([
          api.listSchedules(project.id),
          api.getQuestionFacets(project.id),
          api.getScheduleDashboard(project.id),
        ]);
        setPlans(rows);
        setFacets(fRes);
        setDashboard(dashRes);
        setError('');
      } catch (err) {
        setError(err instanceof Error ? err.message : '加载定时巡检计划失败');
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [project.id]
  );

  useEffect(() => {
    void loadSchedules();
  }, [loadSchedules]);

  // Poll every 2s whenever any schedule has an active queued/running batch.
  const hasRunningSchedule = useMemo(
    () =>
      plans.some(
        (p) =>
          p.last_status === 'queued' ||
          p.last_status === 'running' ||
          p.last_batch?.status === 'queued' ||
          p.last_batch?.status === 'running'
      ),
    [plans]
  );

  useEffect(() => {
    if (!hasRunningSchedule) return;
    const timer = window.setInterval(async () => {
      try {
        const [rows, dashRes] = await Promise.all([
          api.listSchedules(project.id),
          api.getScheduleDashboard(project.id),
        ]);
        setPlans(rows);
        setDashboard(dashRes);
        const stillRunning = rows.some(
          (p) =>
            p.last_status === 'queued' ||
            p.last_status === 'running' ||
            p.last_batch?.status === 'queued' ||
            p.last_batch?.status === 'running'
        );
        if (!stillRunning) {
          onQuotaChanged();
        }
      } catch {
        // Keep silent during background polling
      }
    }, 2000);
    return () => window.clearInterval(timer);
  }, [hasRunningSchedule, onQuotaChanged, project.id]);

  // Estimate matched question count in create/edit modal live from server facets.
  const formMatchedCount = useMemo(() => {
    if (!facets) return 0;
    if (questionScope === 'benchmark') return facets.benchmark_count;
    if (questionScope === 'high_priority') return facets.benchmark_count;
    if (questionScope === 'service_line') {
      if (!pickedServiceLines.length) return 0;
      return facets.service_lines
        .filter((s) => pickedServiceLines.includes(s.name))
        .reduce((acc, s) => acc + s.count, 0);
    }
    if (questionScope === 'intent') {
      if (!pickedIntents.length) return 0;
      return facets.intents
        .filter((i) => pickedIntents.includes(i.name))
        .reduce((acc, i) => acc + i.count, 0);
    }
    if (questionScope === 'source_batch') {
      if (!pickedBatches.length) return 0;
      return facets.source_batches
        .filter((b) => pickedBatches.includes(b.name))
        .reduce((acc, b) => acc + b.count, 0);
    }
    return facets.canonical_active_count;
  }, [facets, pickedBatches, pickedIntents, pickedServiceLines, questionScope]);

  const openCreateModal = () => {
    const defaultPlats = availablePlatforms.filter((p) => p.configured).map((p) => p.id);
    setEditingPlan(null);
    setName('');
    setFrequencyType('weekly');
    setWeekdays([1, 4]);
    setRunTime('09:00');
    setPickedPlatforms(defaultPlats.length ? defaultPlats : ['zhipu']);
    setQuestionScope('benchmark');
    setPickedServiceLines(serviceLineOptions.slice(0, 1));
    setPickedIntents(['资质核验']);
    setPickedBatches(sourceBatchOptions.slice(0, 1));
    setP0AlertEnabled(true);
    setWebhookInput('');
    setClearWebhook(false);
    setError('');
    setShowForm(true);
  };

  const openTemplateModal = (preset: 'benchmark_weekly' | 'p0_daily' | 'service_line_weekly') => {
    const defaultPlats = availablePlatforms.filter((p) => p.configured).map((p) => p.id);
    setEditingPlan(null);
    setPickedPlatforms(defaultPlats.length ? defaultPlats : ['zhipu']);
    setP0AlertEnabled(true);
    setWebhookInput('');
    setClearWebhook(false);
    setError('');
    if (preset === 'benchmark_weekly') {
      setName('核心基准池周巡检');
      setFrequencyType('weekly');
      setWeekdays([1, 4]);
      setRunTime('09:00');
      setQuestionScope('benchmark');
    } else if (preset === 'p0_daily') {
      setName('每日高危资质 P0 风控');
      setFrequencyType('daily');
      setWeekdays([1, 2, 3, 4, 5, 6, 7]);
      setRunTime('09:30');
      setQuestionScope('intent');
      const matchedIntents = ['资质核验', '避坑与低价风险'].filter((i) => intentOptions.includes(i));
      setPickedIntents(matchedIntents.length ? matchedIntents : intentOptions.slice(0, 1));
    } else {
      setName(serviceLineOptions[0] ? `${serviceLineOptions[0]}专题周复测` : '重点科室专题复测');
      setFrequencyType('weekly');
      setWeekdays([3]);
      setRunTime('10:00');
      if (serviceLineOptions.length > 0) {
        setQuestionScope('service_line');
        setPickedServiceLines([serviceLineOptions[0]]);
      } else {
        setQuestionScope('all_active');
      }
    }
    setShowForm(true);
  };

  const handleQuickDiagnosis = async (batchId: string, questionId: string) => {
    setCreatingDiagBatch(batchId);
    try {
      await api.createWorkflowTask(project.id, { question_id: questionId });
      notify('已将该批次 P0 误述问题转入「诊断与优化」队列，可立即前往生成纠偏内容。');
      window.location.hash = `#/optimize?project=${encodeURIComponent(project.id)}`;
    } catch (err) {
      setError(err instanceof Error ? err.message : '转入诊断优化队列失败');
    } finally {
      setCreatingDiagBatch(null);
    }
  };

  const openEditModal = (plan: GeoScheduleItem) => {
    setEditingPlan(plan);
    setName(plan.name);
    setFrequencyType(plan.frequency_type);
    setWeekdays(plan.weekdays.length ? plan.weekdays : [1, 3, 5]);
    setRunTime(plan.run_time || '09:00');
    setPickedPlatforms(plan.platforms.length ? plan.platforms : ['zhipu']);
    setQuestionScope(plan.question_scope);
    setPickedServiceLines(plan.service_lines || []);
    setPickedIntents(plan.intents || []);
    setPickedBatches(plan.source_batches || []);
    setP0AlertEnabled(plan.p0_alert_enabled);
    setWebhookInput('');
    setClearWebhook(false);
    setError('');
    setShowForm(true);
  };

  const togglePlatform = (pid: string) => {
    setPickedPlatforms((prev) =>
      prev.includes(pid) ? prev.filter((item) => item !== pid) : [...prev, pid]
    );
  };

  const toggleWeekday = (day: number) => {
    setWeekdays((prev) =>
      prev.includes(day) ? prev.filter((d) => d !== day) : [...prev, day].sort((a, b) => a - b)
    );
  };

  const toggleStringOption = (
    val: string,
    setter: React.Dispatch<React.SetStateAction<string[]>>
  ) => {
    setter((prev) => (prev.includes(val) ? prev.filter((item) => item !== val) : [...prev, val]));
  };

  const handleSubmitForm = async (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim() || pickedPlatforms.length === 0) return;
    if (frequencyType === 'weekly' && weekdays.length === 0) {
      setError('每周巡检请至少勾选一天（周一至周日）。');
      return;
    }
    if (questionScope === 'service_line' && pickedServiceLines.length === 0) {
      setError('按业务线筛选时，请至少勾选一个业务线。');
      return;
    }
    if (questionScope === 'intent' && pickedIntents.length === 0) {
      setError('按意图筛选时，请至少勾选一个意图。');
      return;
    }
    if (questionScope === 'source_batch' && pickedBatches.length === 0) {
      setError('按专题批次筛选时，请至少勾选一个专题批次。');
      return;
    }

    setSaving(true);
    setError('');
    try {
      if (editingPlan) {
        await api.updateSchedule(project.id, editingPlan.id, {
          name: name.trim(),
          frequency_type: frequencyType,
          weekdays: frequencyType === 'weekly' ? weekdays : [],
          run_time: runTime,
          platforms: pickedPlatforms,
          question_scope: questionScope,
          service_lines: questionScope === 'service_line' ? pickedServiceLines : [],
          intents: questionScope === 'intent' ? pickedIntents : [],
          source_batches: questionScope === 'source_batch' ? pickedBatches : [],
          p0_alert_enabled: p0AlertEnabled,
          ...(clearWebhook
            ? { p0_alert_webhook: '' }
            : webhookInput.trim()
              ? { p0_alert_webhook: webhookInput.trim() }
              : {}),
        });
        notify('定时巡检计划已更新并写入 PostgreSQL。');
      } else {
        await api.createSchedule(project.id, {
          name: name.trim(),
          frequency_type: frequencyType,
          weekdays: frequencyType === 'weekly' ? weekdays : [],
          run_time: runTime,
          platforms: pickedPlatforms,
          question_scope: questionScope,
          service_lines: questionScope === 'service_line' ? pickedServiceLines : [],
          intents: questionScope === 'intent' ? pickedIntents : [],
          source_batches: questionScope === 'source_batch' ? pickedBatches : [],
          p0_alert_enabled: p0AlertEnabled,
          p0_alert_webhook: webhookInput.trim(),
          reprobe_after_publish: frequencyType === 'post_publish',
          is_enabled: true,
        });
        notify('定时巡检计划已创建并写入数据库，刷新页面永久保留。');
      }
      setShowForm(false);
      setEditingPlan(null);
      await loadSchedules(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存定时巡检计划失败');
    } finally {
      setSaving(false);
    }
  };

  const handleToggleEnabled = async (plan: GeoScheduleItem) => {
    setError('');
    try {
      const updated = await api.updateSchedule(project.id, plan.id, {
        is_enabled: !plan.is_enabled,
      });
      setPlans((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      notify(updated.is_enabled ? `已启用「${updated.name}」。` : `已停用「${updated.name}」。`);
    } catch (err) {
      setError(err instanceof Error ? err.message : '切换启停状态失败');
    }
  };

  const handleConfirmDelete = async () => {
    if (!confirmDeletePlan) return;
    setError('');
    try {
      await api.deleteSchedule(project.id, confirmDeletePlan.id);
      setPlans((prev) => prev.filter((item) => item.id !== confirmDeletePlan.id));
      notify(`已删除定时计划「${confirmDeletePlan.name}」（历史监测批次已保留）。`);
      setConfirmDeletePlan(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : '删除定时计划失败');
    }
  };

  const handleRunNow = async (plan: GeoScheduleItem) => {
    setTriggeringId(plan.id);
    setError('');
    try {
      const res = await api.runScheduleNow(project.id, plan.id);
      setPlans((prev) => prev.map((item) => (item.id === res.schedule.id ? res.schedule : item)));
      notify(
        `已入队后台异步探测（批次 ${res.batch.id}，共 ${res.batch.total_count} 条采样），正在实时刷新进度…`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : '立即触发巡检失败');
    } finally {
      setTriggeringId(null);
    }
  };

  const handleCancelRunningBatch = async (batchId: string) => {
    setError('');
    try {
      await api.cancelBatch(project.id, batchId);
      notify(`已请求中止批次 ${batchId}，已完成样本将保留。`);
      await loadSchedules(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : '取消批次失败');
    }
  };

  const openHistoryDrawer = async (plan: GeoScheduleItem) => {
    setHistoryPlan(plan);
    setHistoryLoading(true);
    try {
      const rows = await api.listScheduleBatches(project.id, plan.id, 30);
      setHistoryBatches(rows);
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载历史批次失败');
      setHistoryBatches([]);
    } finally {
      setHistoryLoading(false);
    }
  };

  const kpi = dashboard?.kpi;
  const coverage = dashboard?.coverage;
  const health = dashboard?.health;
  const recentLogs = dashboard?.recent_logs || [];
  const todayKey =
    dashboard?.today_date_key || new Date().toISOString().slice(0, 10);

  return (
    <div className="ic-root">
      {/* ── Zone 1: Header + 4 Live Status KPI Cards ── */}
      <div className="ic-header">
        <div>
          <div className="ic-title-row">
            <h2>智能巡检中心</h2>
            <span className="ic-live-pill">
              <span className="ic-live-dot" />
              {dashboard?.scheduler_enabled === false
                ? '调度器已关闭'
                : `后台调度运行中 · ${dashboard?.poll_seconds ?? 60}s 心跳`}
            </span>
          </div>
          <p className="muted" style={{ margin: '4px 0 0', fontSize: 13 }}>
            自动化监测 AI 搜索曝光、推荐位次、竞品波动、官网引用与 P0 资质误述（失败样本不扣额度、不计分母）
          </p>
        </div>

        <div style={{ display: 'flex', gap: 8 }}>
          <button
            type="button"
            className="btn"
            onClick={() => void loadSchedules()}
            disabled={loading}
          >
            <RefreshCw size={14} />
            刷新
          </button>
          <button type="button" className="btn primary" onClick={openCreateModal}>
            <Plus size={15} />
            新建定时巡检
          </button>
        </div>
      </div>

      {error && (
        <div className="alert error" role="alert">
          {error}
        </div>
      )}

      <div className="ic-kpi-grid">
        <div className="ic-kpi-card hero">
          <span className="ic-kpi-label">运行中计划</span>
          <div className="ic-kpi-val-row">
            <span className="ic-kpi-val">{kpi?.running_plans ?? plans.filter((p) => p.is_enabled).length} 条</span>
          </div>
          <span className="ic-kpi-sub">
            共 {kpi?.total_plans ?? plans.length} 条计划 · {kpi?.paused_plans ?? plans.filter((p) => !p.is_enabled).length} 条已暂停
          </span>
        </div>

        <div className="ic-kpi-card">
          <span className="ic-kpi-label">近 7 天巡检</span>
          <div className="ic-kpi-val-row">
            <span className="ic-kpi-val">{kpi?.recent_7d_batches ?? 0} 批次</span>
          </div>
          <span className="ic-kpi-sub">
            有效采样 {kpi?.recent_7d_valid_probes ?? 0} 次 · 月余 {kpi?.remaining_quota ?? facets?.quota.remaining ?? 0} 次
          </span>
        </div>

        <div className="ic-kpi-card">
          <span className="ic-kpi-label">接口采样成功率</span>
          <div className="ic-kpi-val-row">
            <span className="ic-kpi-val">
              {kpi?.success_rate === null || kpi?.success_rate === undefined ? '—' : `${kpi.success_rate}%`}
            </span>
            {kpi?.success_rate !== null && kpi?.success_rate !== undefined && (
              <span className={`badge ${kpi.success_rate >= 90 ? 'good' : 'warn'}`}>
                {kpi.success_rate >= 90 ? '正常' : '有失败'}
              </span>
            )}
          </div>
          <span className="ic-kpi-sub">
            {kpi && kpi.recent_7d_failed_probes > 0
              ? `近 7 天失败 ${kpi.recent_7d_failed_probes} 次（不扣额度）`
              : '失败样本自动剔除分母且不扣额度'}
          </span>
        </div>

        <button
          type="button"
          className={`ic-kpi-card clickable ${(kpi?.recent_7d_p0_count || 0) > 0 ? 'danger' : ''}`}
          onClick={() => {
            setPendingEvidenceFilter({
              risk_level: (kpi?.recent_7d_p0_count || 0) > 0 ? 'p0' : undefined,
              viewMode: 'list',
              label: '来自智能巡检中心 · 异常样本追踪',
            });
            window.location.hash = `#/monitor_evidence?project=${encodeURIComponent(project.id)}`;
          }}
        >
          <span className="ic-kpi-label">待处理异常（近 7 天）</span>
          <div className="ic-kpi-val-row">
            <span
              className="ic-kpi-val"
              style={{
                color:
                  (kpi?.recent_7d_p0_count || 0) > 0
                    ? 'var(--danger)'
                    : (kpi?.pending_anomalies || 0) > 0
                      ? 'var(--warn)'
                      : undefined,
              }}
            >
              {kpi ? `${kpi.pending_anomalies} 条` : '—'}
            </span>
            {(kpi?.recent_7d_p0_count || 0) > 0 && (
              <span className="badge danger">P0 {kpi?.recent_7d_p0_count}</span>
            )}
          </div>
          <span className="ic-kpi-sub" style={{ color: '#7652e8' }}>
            点击查看异常证据 →
          </span>
        </button>
      </div>

      {/* ── Zone 2: Middle 2-Column Control Deck (62% Left / 38% Right) ── */}
      <div className="ic-deck">
        <div className="ic-col">
          <ScheduleGanttTimeline
            todayDateKey={todayKey}
            events={dashboard?.timeline_events || []}
            plans={plans}
            platformLabelMap={platformLabelMap}
            onCreateNew={openCreateModal}
            onEditPlan={openEditModal}
            onRunNow={(p) => void handleRunNow(p)}
            onCancelBatch={(bid) => void handleCancelRunningBatch(bid)}
            onOpenBatchEvidence={onOpenBatchEvidence}
          />

          <section className="ic-card">
            <div className="ic-card-head">
              <h3 className="ic-card-title">
                <Sparkles size={15} color="#7652E8" />
                医美推荐巡检策略模板
              </h3>
              <span className="muted" style={{ fontSize: 12 }}>点击模板一键预填新建</span>
            </div>
            <div className="ic-template-grid">
              <button
                type="button"
                className="ic-template-btn"
                onClick={() => openTemplateModal('benchmark_weekly')}
              >
                <strong style={{ fontSize: 13 }}>核心基准周巡检（推荐）</strong>
                <span className="muted" style={{ fontSize: 11.5 }}>
                  每周一/四 09:00 · 测核心基准池（{coverage?.benchmark_questions ?? facets?.benchmark_count ?? 0} 题）
                </span>
              </button>
              <button
                type="button"
                className="ic-template-btn"
                onClick={() => openTemplateModal('p0_daily')}
              >
                <strong style={{ fontSize: 13 }}>每日高危资质 P0 风控</strong>
                <span className="muted" style={{ fontSize: 11.5 }}>
                  每天 09:30 · 盯资质核验与避坑题，命中 P0 即时推群
                </span>
              </button>
              <button
                type="button"
                className="ic-template-btn"
                onClick={() => openTemplateModal('service_line_weekly')}
              >
                <strong style={{ fontSize: 13 }}>重点科室专题复测</strong>
                <span className="muted" style={{ fontSize: 11.5 }}>
                  每周三 10:00 · 跟踪新铺内容收录与排名爬坡
                </span>
              </button>
            </div>
          </section>

          {plans.length > 0 && (
            <section className="ic-card">
              <div className="ic-card-head">
                <h3 className="ic-card-title">
                  <CalendarClock size={15} color="#7652E8" />
                  已配置巡检计划（{plans.length}）
                </h3>
                <span className="muted" style={{ fontSize: 12 }}>支持启停、编辑、立即执行与查看历史批次</span>
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                {plans.map((plan) => {
                  const batch = plan.last_batch;
                  const isBatchActive =
                    batch?.status === 'queued' ||
                    batch?.status === 'running' ||
                    plan.last_status === 'queued' ||
                    plan.last_status === 'running';
                  const completedCount = batch
                    ? batch.completed_count ?? batch.valid_count + batch.failed_count
                    : 0;
                  const totalCount = batch?.total_count || 0;
                  const pct = totalCount > 0 ? Math.min(100, Math.round((completedCount / totalCount) * 100)) : 0;
                  const statusInfo = STATUS_META[batch?.status || plan.last_status] || {
                    label: plan.last_status,
                    tone: '',
                  };

                  return (
                    <div
                      key={plan.id}
                      style={{
                        padding: 13,
                        borderRadius: 11,
                        border: '1px solid var(--border)',
                        background: 'var(--surface-elevated)',
                        display: 'flex',
                        flexDirection: 'column',
                        gap: 8,
                        opacity: plan.is_enabled ? 1 : 0.66,
                      }}
                    >
                      <div
                        style={{
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'flex-start',
                          gap: 12,
                          flexWrap: 'wrap',
                        }}
                      >
                        <div style={{ flex: 1, minWidth: 220 }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 7, flexWrap: 'wrap' }}>
                            <strong>{plan.name}</strong>
                            <span className="badge accent">{formatFrequency(plan)}</span>
                            <span className={`badge ${statusInfo.tone}`}>{statusInfo.label}</span>
                            {plan.p0_alert_enabled && (
                              <span
                                className={`badge ${
                                  plan.p0_alert_webhook_configured || plan.uses_global_webhook ? 'good' : ''
                                }`}
                              >
                                <Bell size={10} />
                                {plan.p0_alert_webhook_configured || plan.uses_global_webhook
                                  ? 'P0 告警就绪'
                                  : 'P0 审计'}
                              </span>
                            )}
                          </div>

                          <div className="muted" style={{ marginTop: 5, fontSize: 12 }}>
                            平台：{plan.platforms.map((pid) => platformLabelMap[pid] || pid).join('、')} ｜{' '}
                            {formatScope(plan)} ｜ 单次最多 {plan.estimated_quota} 额度
                          </div>

                          <div className="muted" style={{ marginTop: 3, fontSize: 11.5 }}>
                            <CheckCircle2 size={11} style={{ verticalAlign: '-2px', marginRight: 4 }} />
                            {plan.frequency_type === 'post_publish' ? (
                              <span>发布回链后自动复测（待与 B 线发布流联调；当前支持手动立即执行）</span>
                            ) : plan.is_enabled ? (
                              <span>
                                下次自动执行：<strong>{formatDateTime(plan.next_run_at)}</strong>
                                {plan.last_run_at ? ` ｜ 最近执行：${formatDateTime(plan.last_run_at)}` : ''}
                              </span>
                            ) : (
                              <span>已暂停自动调度</span>
                            )}
                          </div>
                        </div>

                        <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                          {isBatchActive && batch ? (
                            <button
                              type="button"
                              className="btn"
                              onClick={() => void handleCancelRunningBatch(batch.id)}
                            >
                              <Square size={12} />
                              停止
                            </button>
                          ) : (
                            <button
                              type="button"
                              className="btn primary"
                              style={{ padding: '5px 10px', fontSize: 12 }}
                              disabled={triggeringId === plan.id || plan.matched_question_count === 0}
                              onClick={() => void handleRunNow(plan)}
                            >
                              {triggeringId === plan.id ? (
                                <Loader2 size={12} />
                              ) : (
                                <Play size={12} />
                              )}
                              立即执行
                            </button>
                          )}

                          <button
                            type="button"
                            className="btn"
                            title="历史执行批次"
                            onClick={() => void openHistoryDrawer(plan)}
                          >
                            <History size={13} />
                          </button>

                          <button
                            type="button"
                            className="btn"
                            aria-label="编辑定时任务"
                            onClick={() => openEditModal(plan)}
                          >
                            <Edit3 size={13} />
                          </button>

                          <button
                            type="button"
                            aria-label={plan.is_enabled ? '停用定时任务' : '启用定时任务'}
                            className={`switch-pill ${plan.is_enabled ? 'on' : ''}`}
                            onClick={() => void handleToggleEnabled(plan)}
                          />

                          <button
                            type="button"
                            className="btn"
                            aria-label="删除定时任务"
                            onClick={() => setConfirmDeletePlan(plan)}
                          >
                            <Trash2 size={13} />
                          </button>
                        </div>
                      </div>

                      {isBatchActive && batch && (
                        <div
                          style={{
                            padding: '8px 10px',
                            borderRadius: 9,
                            background: 'var(--bg)',
                            border: '1px solid var(--border)',
                          }}
                        >
                          <div
                            style={{
                              display: 'flex',
                              justifyContent: 'space-between',
                              fontSize: 11.5,
                              marginBottom: 5,
                            }}
                          >
                            <span>后台并发探测进行中（{batch.id}）</span>
                            <strong>
                              {completedCount} / {totalCount}（有效 {batch.valid_count} · 失败 {batch.failed_count}）
                            </strong>
                          </div>
                          <div className="ic-hbar-track">
                            <div
                              className="ic-hbar-fill"
                              style={{ width: `${Math.max(6, pct)}%`, background: '#7652E8' }}
                            />
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </section>
          )}
        </div>

        <div className="ic-col">
          <section className="ic-card">
            <div className="ic-card-head">
              <h3 className="ic-card-title">
                <Radar size={15} color="#7652E8" />
                巡检覆盖范围
              </h3>
              <span className="badge accent">{project.brand_name || project.name}</span>
            </div>

            <div className="ic-cov-grid">
              <div className="ic-cov-tile">
                <strong>{coverage?.active_canonical_questions ?? facets?.canonical_active_count ?? 0}</strong>
                <span>活跃标准问法</span>
              </div>
              <div className="ic-cov-tile">
                <strong>{coverage?.benchmark_questions ?? facets?.benchmark_count ?? 0}</strong>
                <span>核心基准池</span>
              </div>
              <div className="ic-cov-tile">
                <strong>{coverage?.monitored_entities ?? 1 + project.competitors.length} 家</strong>
                <span>本院 + {coverage?.competitor_count ?? project.competitors.length} 家竞品</span>
              </div>
              <div className="ic-cov-tile">
                <strong>
                  {coverage?.configured_platforms ?? availablePlatforms.filter((p) => p.configured).length} /{' '}
                  {coverage?.total_platforms ?? availablePlatforms.length}
                </strong>
                <span>AI 平台已就绪</span>
              </div>
            </div>

            <div>
              <div className="muted" style={{ fontSize: 11.5, marginBottom: 6 }}>AI 平台连通就绪度</div>
              <div className="ic-plat-row">
                {(coverage?.platforms || availablePlatforms).map((p) => (
                  <span key={p.id} className={`ic-plat-chip ${p.configured ? 'ok' : 'warn'}`}>
                    {p.label} · {p.configured ? (p.web_search ? '已配·联网' : '已就绪') : '未配 Key'}
                  </span>
                ))}
              </div>
            </div>

            <div>
              <div className="muted" style={{ fontSize: 11.5, marginBottom: 6 }}>每次巡检自动核查维度</div>
              <div className="ic-dim-row">
                {(coverage?.dimensions || ['品牌提及', '首推/前3位次', '官网/第三方引用', 'P0 误述核查', '证照到期预警']).map(
                  (dim) => (
                    <span key={dim} className="ic-dim-tag">
                      {dim}
                    </span>
                  )
                )}
              </div>
            </div>

            {((coverage?.expired_kb_count || 0) > 0 || (coverage?.expiring_kb_count || 0) > 0) && (
              <div className="alert" style={{ padding: '8px 10px', fontSize: 12, margin: 0 }}>
                <AlertTriangle size={13} style={{ verticalAlign: '-2px', marginRight: 5 }} />
                后台证照巡检提醒：
                {(coverage?.expired_kb_count || 0) > 0 ? `已过期 ${coverage?.expired_kb_count} 份 ` : ''}
                {(coverage?.expiring_kb_count || 0) > 0 ? `30 天内临期 ${coverage?.expiring_kb_count} 份` : ''}
              </div>
            )}
          </section>

          <section className="ic-card">
            <div className="ic-card-head">
              <h3 className="ic-card-title">
                <Activity size={15} color="#7652E8" />
                巡检链路健康度
              </h3>
              <span
                className={`badge ${
                  health?.status_label === '运行良好'
                    ? 'good'
                    : health?.status_label === '链路告警'
                      ? 'danger'
                      : 'warn'
                }`}
              >
                {health?.status_label || '待评估'}
              </span>
            </div>

            <div className="ic-health-body">
              <ScoreRing
                score={health?.overall_score !== null && health?.overall_score !== undefined ? Math.round(health.overall_score) : null}
                size={76}
                stroke={7}
              />
              <div className="ic-health-bars">
                {(health?.dimensions || []).map((dim) => {
                  const pct = dim.score ?? 0;
                  const barColor =
                    dim.score === null
                      ? 'var(--border)'
                      : dim.score >= 85
                        ? '#10B981'
                        : dim.score >= 50
                          ? '#7652E8'
                          : '#F59E0B';
                  return (
                    <div key={dim.key}>
                      <div className="ic-hbar-head">
                        <span>
                          {dim.label}{' '}
                          <span className="muted" style={{ fontSize: 11 }}>
                            ({dim.weight_pct}%)
                          </span>
                        </span>
                        <strong style={{ fontVariantNumeric: 'tabular-nums' }}>
                          {dim.score === null ? '—' : `${dim.score}%`}
                        </strong>
                      </div>
                      <div className="ic-hbar-track">
                        <div
                          className="ic-hbar-fill"
                          style={{ width: `${Math.max(dim.score === null ? 0 : 4, pct)}%`, background: barColor }}
                        />
                      </div>
                      <div className="muted" style={{ fontSize: 11, marginTop: 2 }}>{dim.detail}</div>
                    </div>
                  );
                })}
              </div>
            </div>
          </section>
        </div>
      </div>

      {/* ── Zone 3: Bottom Full-Width Recent Execution Logs & Anomaly Trace ── */}
      <section className="ic-card">
        <div className="ic-card-head">
          <h3 className="ic-card-title">
            <ShieldCheck size={15} color="#7652E8" />
            最近执行记录与异常追踪
          </h3>
          <button
            type="button"
            className="link-btn"
            style={{ fontSize: 12.5 }}
            onClick={() => {
              window.location.hash = `#/monitor_evidence?project=${encodeURIComponent(project.id)}`;
            }}
          >
            查看全部回答证据 <ArrowRight size={13} />
          </button>
        </div>

        {recentLogs.length === 0 ? (
          <div className="muted" style={{ textAlign: 'center', padding: '18px 10px', fontSize: 12.5 }}>
            当前项目暂无历史执行批次记录；新建计划并触发首次巡检后，这里将实时呈现耗时、成功/失败数、提及率变化与 P0 异常追踪。
          </div>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table className="ic-log-table">
              <thead>
                <tr>
                  <th>巡检任务</th>
                  <th>触发方式</th>
                  <th>执行时间</th>
                  <th>耗时</th>
                  <th>有效 / 失败</th>
                  <th>提及率变化</th>
                  <th>异常与操作</th>
                </tr>
              </thead>
              <tbody>
                {recentLogs.map((log) => {
                  const stMeta = STATUS_META[log.status] || { label: log.status, tone: '' };
                  return (
                    <tr key={log.batch_id}>
                      <td>
                        <strong>{log.schedule_name}</strong>
                      </td>
                      <td>
                        <span className="badge">{TRIGGER_LABELS[log.trigger_source] || log.trigger_source}</span>
                      </td>
                      <td>{formatDateTime(log.created_at)}</td>
                      <td>
                        {log.duration_seconds !== null ? `${log.duration_seconds}s` : '进行中'}
                      </td>
                      <td>
                        <span style={{ color: 'var(--good)', fontWeight: 600 }}>{log.valid_count}</span>
                        {' / '}
                        <span style={{ color: log.failed_count > 0 ? 'var(--warn)' : 'var(--text-muted)' }}>
                          {log.failed_count}
                        </span>
                        {' '}
                        <span className={`badge ${stMeta.tone}`} style={{ marginLeft: 4 }}>
                          {stMeta.label}
                        </span>
                      </td>
                      <td>
                        {log.mention_rate === null ? (
                          <span className="muted">—</span>
                        ) : (
                          <span>
                            <strong>{log.mention_rate}%</strong>
                            {log.mention_delta_pp !== null && (
                              <span
                                style={{
                                  marginLeft: 6,
                                  fontWeight: 600,
                                  color:
                                    log.mention_delta_pp > 0
                                      ? 'var(--good)'
                                      : log.mention_delta_pp < 0
                                        ? 'var(--danger)'
                                        : 'var(--text-muted)',
                                }}
                              >
                                {log.mention_delta_pp > 0 ? '+' : ''}
                                {log.mention_delta_pp}pp
                              </span>
                            )}
                          </span>
                        )}
                      </td>
                      <td>
                        <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                          {log.p0_count > 0 ? (
                            <>
                              <span className="badge danger">{log.p0_count} 条 P0</span>
                              {log.p0_question_ids.length > 0 && (
                                <button
                                  type="button"
                                  className="btn primary"
                                  style={{ padding: '3px 9px', fontSize: 11.5 }}
                                  disabled={creatingDiagBatch === log.batch_id}
                                  onClick={() =>
                                    void handleQuickDiagnosis(log.batch_id, log.p0_question_ids[0])
                                  }
                                >
                                  {creatingDiagBatch === log.batch_id ? '入队中…' : '一键转诊断'}
                                </button>
                              )}
                            </>
                          ) : (
                            <span className="muted" style={{ fontSize: 11.5 }}>0 误述</span>
                          )}
                          <button
                            type="button"
                            className="link-btn"
                            style={{ fontSize: 12 }}
                            onClick={() => onOpenBatchEvidence(log.batch_id)}
                          >
                            <ExternalLink size={12} />
                            查看证据
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {showForm && (
        <ModalDialog
          title={editingPlan ? '编辑定时监测巡检计划' : '新建定时监测巡检计划'}
          subtitle="保存后写入 PostgreSQL，后台调度器每 60 秒扫描到期计划并异步并发执行"
          onClose={() => {
            setShowForm(false);
            setEditingPlan(null);
          }}
        >
          <form onSubmit={handleSubmitForm} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <div className="field">
              <label>计划名称 *</label>
              <input
                required
                placeholder="例如：上海热玛吉高意向周巡检"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </div>

            <div className="grid-2">
              <div className="field">
                <label>执行频率</label>
                <select
                  value={frequencyType}
                  onChange={(e) => setFrequencyType(e.target.value as ScheduleFrequencyType)}
                >
                  <option value="daily">每天定时巡检</option>
                  <option value="weekly">每周指定星期</option>
                  <option value="post_publish">发布后自动复测（待 B 线发布流联调）</option>
                </select>
              </div>
              <div className="field">
                <label>触发时间（北京时间）</label>
                <input
                  type="time"
                  value={runTime}
                  disabled={frequencyType === 'post_publish'}
                  onChange={(e) => setRunTime(e.target.value)}
                />
              </div>
            </div>

            {frequencyType === 'weekly' && (
              <div className="field">
                <label>选择执行星期</label>
                <div className="chip-row">
                  {WEEKDAY_OPTIONS.map((d) => (
                    <button
                      key={d.value}
                      type="button"
                      className={`chip ${weekdays.includes(d.value) ? 'active' : ''}`}
                      onClick={() => toggleWeekday(d.value)}
                    >
                      {d.label}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {frequencyType === 'post_publish' && (
              <div className="alert">
                「发布后自动复测」已保留数据库配置字段，目前待与 B 线内容发布回链流联调自动触发；保存后可随时点击「立即执行」手动复测。
              </div>
            )}

            <div className="field">
              <label>巡检 AI 平台 *</label>
              <div className="chip-row">
                {availablePlatforms.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    className={`chip ${pickedPlatforms.includes(p.id) ? 'active' : ''}`}
                    onClick={() => togglePlatform(p.id)}
                  >
                    <span>{p.label}</span>
                    <span className="muted" style={{ fontSize: 11 }}>
                      {p.configured ? 'Key已配' : '未配Key'}
                    </span>
                  </button>
                ))}
              </div>
            </div>

            <div className="field">
              <label>题集范围</label>
              <select
                value={questionScope}
                onChange={(e) => setQuestionScope(e.target.value as ScheduleQuestionScope)}
              >
                <option value="benchmark">核心基准池（推荐 · 口径稳定控预算）</option>
                <option value="all_active">项目全部启用标准问法</option>
                <option value="high_priority">仅高优先级问题</option>
                <option value="service_line">按医美业务线筛选</option>
                <option value="intent">按用户意图筛选</option>
                <option value="source_batch">按专题 / 导入批次筛选</option>
              </select>
            </div>

            {questionScope === 'source_batch' && (
              <div className="field">
                <label>选择专题 / 导入批次</label>
                {sourceBatchOptions.length ? (
                  <div className="chip-row">
                    {sourceBatchOptions.map((b) => (
                      <button
                        key={b}
                        type="button"
                        className={`chip ${pickedBatches.includes(b) ? 'active' : ''}`}
                        onClick={() => toggleStringOption(b, setPickedBatches)}
                      >
                        {b}
                      </button>
                    ))}
                  </div>
                ) : (
                  <div className="muted" style={{ fontSize: 12 }}>
                    当前项目暂无已打专题标签的问题，可先在问题库批量设置专题标签或通过入库闸门导入。
                  </div>
                )}
              </div>
            )}

            {questionScope === 'service_line' && (
              <div className="field">
                <label>选择业务线</label>
                {serviceLineOptions.length ? (
                  <div className="chip-row">
                    {serviceLineOptions.map((line) => (
                      <button
                        key={line}
                        type="button"
                        className={`chip ${pickedServiceLines.includes(line) ? 'active' : ''}`}
                        onClick={() => toggleStringOption(line, setPickedServiceLines)}
                      >
                        {line}
                      </button>
                    ))}
                  </div>
                ) : (
                  <div className="muted" style={{ fontSize: 12 }}>
                    当前题库暂无业务线标签，请先添加问题或改选其他范围。
                  </div>
                )}
              </div>
            )}

            {questionScope === 'intent' && (
              <div className="field">
                <label>选择意图分类</label>
                <div className="chip-row">
                  {intentOptions.map((intent) => (
                    <button
                      key={intent}
                      type="button"
                      className={`chip ${pickedIntents.includes(intent) ? 'active' : ''}`}
                      onClick={() => toggleStringOption(intent, setPickedIntents)}
                    >
                      {intent}
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div className="alert" style={{ fontSize: 12 }}>
              预计命中 <strong>{formMatchedCount} 题</strong> ×{' '}
              <strong>{pickedPlatforms.length} 平台</strong> = 单次最多{' '}
              <strong>{formMatchedCount * pickedPlatforms.length} 条采样</strong>
              （仅成功样本扣减企业月额度，失败样本自动剔除分母）。
            </div>

            <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13 }}>
              <input
                type="checkbox"
                checked={p0AlertEnabled}
                onChange={(e) => setP0AlertEnabled(e.target.checked)}
              />
              命中 P0 医疗资质误述时自动推送企业微信 / 钉钉 Webhook 告警
            </label>

            {p0AlertEnabled && (
              <div className="field">
                <label>
                  计划独立 Webhook URL（可选，留空回退系统全局 ALERT_WEBHOOK_URL）
                </label>
                <input
                  type="url"
                  disabled={clearWebhook}
                  placeholder={
                    editingPlan?.p0_alert_webhook_configured
                      ? `已配置（${editingPlan.p0_alert_webhook_masked}），留空保持不变`
                      : 'https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=...'
                  }
                  value={webhookInput}
                  onChange={(e) => setWebhookInput(e.target.value)}
                />
                {editingPlan?.p0_alert_webhook_configured && (
                  <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, marginTop: 4 }}>
                    <input
                      type="checkbox"
                      checked={clearWebhook}
                      onChange={(e) => {
                        setClearWebhook(e.target.checked);
                        if (e.target.checked) setWebhookInput('');
                      }}
                    />
                    清空已保存的自定义 Webhook
                  </label>
                )}
              </div>
            )}

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
              <button
                type="button"
                className="btn"
                onClick={() => {
                  setShowForm(false);
                  setEditingPlan(null);
                }}
              >
                取消
              </button>
              <button
                type="submit"
                className="btn primary"
                disabled={saving || !name.trim() || pickedPlatforms.length === 0}
              >
                {saving ? '保存中...' : editingPlan ? '保存修改' : '保存巡检计划'}
              </button>
            </div>
          </form>
        </ModalDialog>
      )}

      {confirmDeletePlan && (
        <ModalDialog
          title="确认删除定时巡检计划"
          subtitle="将软删除该计划并停止后续定时调度，已生成的历史监测批次与原始回答证据会被完整保留"
          onClose={() => setConfirmDeletePlan(null)}
        >
          <div className="alert">
            确定删除「<strong>{confirmDeletePlan.name}</strong>」吗？
          </div>
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
            <button type="button" className="btn" onClick={() => setConfirmDeletePlan(null)}>
              取消
            </button>
            <button type="button" className="btn primary" onClick={() => void handleConfirmDelete()}>
              确认删除
            </button>
          </div>
        </ModalDialog>
      )}

      {historyPlan && (
        <SideDrawer
          title={`历史执行批次 · ${historyPlan.name}`}
          subtitle="按触发时间倒序展示最近 30 条真实巡检批次，点击可直达对应批次的回答证据"
          onClose={() => setHistoryPlan(null)}
        >
          {historyLoading ? (
            <div className="muted" style={{ padding: 20 }}>
              正在加载历史批次...
            </div>
          ) : historyBatches.length === 0 ? (
            <div className="muted" style={{ padding: 20 }}>
              该计划尚未产生执行批次，可点击卡片上的「立即执行」跑一轮真实探测。
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              {historyBatches.map((b) => {
                const st = STATUS_META[b.status] || { label: b.status, tone: '' };
                return (
                  <div
                    key={b.id}
                    className="alert"
                    style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10 }}
                  >
                    <div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                        <code>{b.id}</code>
                        <span className={`badge ${st.tone}`}>{st.label}</span>
                        <span className="badge">
                          {TRIGGER_LABELS[b.trigger_source || 'schedule_manual'] || b.trigger_source}
                        </span>
                      </div>
                      <div className="muted" style={{ marginTop: 4, fontSize: 12 }}>
                        时间：{formatDateTime(b.created_at)} ｜ 进度：
                        {b.completed_count ?? b.valid_count + b.failed_count}/{b.total_count}（有效{' '}
                        {b.valid_count} · 失败 {b.failed_count}
                        {(b.p0_count ?? 0) > 0 ? ` · P0 ${b.p0_count} 条` : ''}）
                      </div>
                    </div>
                    <button
                      type="button"
                      className="btn"
                      onClick={() => {
                        setHistoryPlan(null);
                        onOpenBatchEvidence(b.id);
                      }}
                    >
                      查看证据
                      <ChevronRight size={13} />
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </SideDrawer>
      )}
    </div>
  );
}
