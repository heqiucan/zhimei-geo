import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import {
  AlertTriangle,
  Bell,
  CalendarClock,
  CheckCircle2,
  ChevronRight,
  Edit3,
  History,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  Square,
  Trash2,
} from 'lucide-react';
import { api } from '../../../api/client';
import type {
  GeoBatchItem,
  GeoProject,
  GeoQuestionItem,
  GeoScheduleItem,
  MonitorPlatformInfo,
  ScheduleFrequencyType,
  ScheduleQuestionScope,
} from '../../../api/types';
import { ModalDialog, SideDrawer } from '../../../shared/geoComponents';
import { useGeoStore } from '../../../shared/geoStore';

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
  return `全部启用问题（${plan.matched_question_count} 题）`;
}

export default function SchedulePanel({
  project,
  questions,
  platforms,
  onQuotaChanged,
  onOpenBatchEvidence,
}: {
  project: GeoProject;
  questions: GeoQuestionItem[];
  platforms: MonitorPlatformInfo[];
  onQuotaChanged: () => void;
  onOpenBatchEvidence: (batchId: string) => void;
}) {
  const { notify } = useGeoStore();
  const [plans, setPlans] = useState<GeoScheduleItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  // Create / Edit modal state
  const [showForm, setShowForm] = useState(false);
  const [editingPlan, setEditingPlan] = useState<GeoScheduleItem | null>(null);
  const [saving, setSaving] = useState(false);
  const [name, setName] = useState('');
  const [frequencyType, setFrequencyType] = useState<ScheduleFrequencyType>('weekly');
  const [weekdays, setWeekdays] = useState<number[]>([1, 3, 5]);
  const [runTime, setRunTime] = useState('09:00');
  const [pickedPlatforms, setPickedPlatforms] = useState<string[]>(['zhipu']);
  const [questionScope, setQuestionScope] = useState<ScheduleQuestionScope>('all_active');
  const [pickedServiceLines, setPickedServiceLines] = useState<string[]>([]);
  const [pickedIntents, setPickedIntents] = useState<string[]>([]);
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

  const serviceLineOptions = useMemo(() => {
    const set = new Set<string>();
    questions.forEach((q) => {
      if (q.service_line) set.add(q.service_line);
    });
    return Array.from(set);
  }, [questions]);

  const intentOptions = useMemo(() => {
    const set = new Set<string>(['品类与城市找院', '资质核验', '术式客观对比', '避坑与口碑']);
    questions.forEach((q) => {
      if (q.intent) set.add(q.intent);
    });
    return Array.from(set);
  }, [questions]);

  const loadSchedules = useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true);
      try {
        const rows = await api.listSchedules(project.id);
        setPlans(rows);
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
        const rows = await api.listSchedules(project.id);
        setPlans(rows);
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

  // Estimate matched question count in create/edit modal live.
  const formMatchedCount = useMemo(() => {
    if (questionScope === 'high_priority') {
      return questions.filter((q) => q.priority === 'high').length;
    }
    if (questionScope === 'service_line') {
      if (!pickedServiceLines.length) return 0;
      return questions.filter((q) => pickedServiceLines.includes(q.service_line)).length;
    }
    if (questionScope === 'intent') {
      if (!pickedIntents.length) return 0;
      return questions.filter((q) => pickedIntents.includes(q.intent)).length;
    }
    return questions.length;
  }, [pickedIntents, pickedServiceLines, questionScope, questions]);

  const openCreateModal = () => {
    const defaultPlats = availablePlatforms.filter((p) => p.configured).map((p) => p.id);
    setEditingPlan(null);
    setName('');
    setFrequencyType('weekly');
    setWeekdays([1, 3, 5]);
    setRunTime('09:00');
    setPickedPlatforms(defaultPlats.length ? defaultPlats : ['zhipu']);
    setQuestionScope('all_active');
    setPickedServiceLines(serviceLineOptions.slice(0, 1));
    setPickedIntents(['资质核验']);
    setP0AlertEnabled(true);
    setWebhookInput('');
    setClearWebhook(false);
    setError('');
    setShowForm(true);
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

  return (
    <section className="card">
      <div className="section-head" style={{ marginBottom: 14 }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <h3>定时监测巡检计划</h3>
            <span className="badge good">后台自动调度已启用 · 异步并发探测</span>
          </div>
          <p className="muted" style={{ margin: '6px 0 0' }}>
            按每天或每周周期自动在后台并发跑完目标题集（失败样本自动剔除分母且不扣额度），命中 P0
            资质误述即时推送企微 / 钉钉告警。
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
        <div className="alert error" role="alert" style={{ marginBottom: 14 }}>
          {error}
        </div>
      )}

      {loading && plans.length === 0 ? (
        <div className="muted" style={{ padding: '28px 12px', textAlign: 'center' }}>
          正在加载定时巡检计划...
        </div>
      ) : plans.length === 0 ? (
        <div
          style={{
            padding: '32px 16px',
            borderRadius: 12,
            border: '1px dashed var(--border)',
            textAlign: 'center',
          }}
        >
          <CalendarClock size={26} color="var(--accent)" style={{ marginBottom: 8 }} />
          <div>
            <strong>当前项目尚未配置定时巡检计划</strong>
          </div>
          <p className="muted" style={{ margin: '6px 0 14px' }}>
            当前题库共有 {questions.length} 条启用问题。创建计划后系统每 60 秒自动检查到期任务并在后台并发执行。
          </p>
          <button type="button" className="btn primary" onClick={openCreateModal}>
            <Plus size={15} />
            立即新建第一条巡检计划
          </button>
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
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
                  padding: 16,
                  borderRadius: 12,
                  border: '1px solid var(--border)',
                  background: 'var(--surface-elevated)',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 10,
                  opacity: plan.is_enabled ? 1 : 0.66,
                }}
              >
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'flex-start',
                    gap: 14,
                    flexWrap: 'wrap',
                  }}
                >
                  <div style={{ flex: 1, minWidth: 260 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                      <CalendarClock size={16} color="var(--accent)" />
                      <strong>{plan.name}</strong>
                      <span className="badge accent">{formatFrequency(plan)}</span>
                      <span className={`badge ${statusInfo.tone}`}>{statusInfo.label}</span>
                      {plan.p0_alert_enabled && (
                        <span
                          className={`badge ${
                            plan.p0_alert_webhook_configured || plan.uses_global_webhook ? 'good' : ''
                          }`}
                          title={
                            plan.p0_alert_webhook_configured
                              ? `已配置独立 Webhook：${plan.p0_alert_webhook_masked}`
                              : plan.uses_global_webhook
                                ? '使用系统全局 ALERT_WEBHOOK_URL'
                                : '未配置 Webhook 地址，命中 P0 时仅记录审计日志'
                          }
                        >
                          <Bell size={11} />
                          {plan.p0_alert_webhook_configured || plan.uses_global_webhook
                            ? 'P0 告警已配 Webhook'
                            : 'P0 告警（仅审计）'}
                        </span>
                      )}
                    </div>

                    <div className="muted" style={{ marginTop: 6 }}>
                      覆盖平台：
                      {plan.platforms.map((pid) => platformLabelMap[pid] || pid).join('、')} ｜ 题集范围：
                      {formatScope(plan)} ｜ 单次预估最多 {plan.estimated_quota} 额度
                    </div>

                    <div className="muted" style={{ marginTop: 4, fontSize: 12 }}>
                      <CheckCircle2 size={12} style={{ verticalAlign: '-2px', marginRight: 4 }} />
                      {plan.frequency_type === 'post_publish' ? (
                        <span>发布回链后自动复测（已预留配置，待与 B 线发布流联调；当前支持手动立即执行）</span>
                      ) : plan.is_enabled ? (
                        <span>下次自动执行：{formatDateTime(plan.next_run_at)}（北京时间）</span>
                      ) : (
                        <span>计划已停用</span>
                      )}
                      {plan.last_run_at && (
                        <span> ｜ 最近运行：{formatDateTime(plan.last_run_at)}</span>
                      )}
                      {batch && !isBatchActive && (
                        <span>
                          {' '}
                          ｜ 有效 {batch.valid_count} / 失败 {batch.failed_count}
                          {(batch.p0_count ?? 0) > 0 ? ` · P0 误述 ${batch.p0_count} 条` : ''}
                        </span>
                      )}
                    </div>

                    {plan.last_error && (
                      <div
                        style={{
                          marginTop: 6,
                          fontSize: 12,
                          color: 'var(--warn)',
                          display: 'flex',
                          alignItems: 'center',
                          gap: 6,
                        }}
                      >
                        <AlertTriangle size={13} />
                        {plan.last_error}
                      </div>
                    )}
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    {isBatchActive && batch ? (
                      <button
                        type="button"
                        className="btn"
                        onClick={() => void handleCancelRunningBatch(batch.id)}
                      >
                        <Square size={12} />
                        中止当前批
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="btn primary"
                        disabled={triggeringId === plan.id || plan.matched_question_count === 0}
                        title={
                          plan.matched_question_count === 0
                            ? '当前题集范围无启用问题，无法执行'
                            : '立即在后台异步跑一轮真实探测'
                        }
                        onClick={() => void handleRunNow(plan)}
                      >
                        {triggeringId === plan.id ? (
                          <Loader2 size={13} />
                        ) : (
                          <Play size={13} />
                        )}
                        立即执行
                      </button>
                    )}

                    {batch && !isBatchActive && (
                      <button
                        type="button"
                        className="btn"
                        onClick={() => onOpenBatchEvidence(batch.id)}
                      >
                        看本批证据
                        <ChevronRight size={13} />
                      </button>
                    )}

                    <button
                      type="button"
                      className="btn"
                      onClick={() => void openHistoryDrawer(plan)}
                      title="查看该计划触发的历史批次"
                    >
                      <History size={13} />
                      历史批次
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
                      padding: '10px 12px',
                      borderRadius: 10,
                      background: 'var(--bg)',
                      border: '1px solid var(--border)',
                    }}
                  >
                    <div
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        fontSize: 12,
                        marginBottom: 6,
                      }}
                    >
                      <span>
                        后台并发探测进行中（批次 <code>{batch.id}</code>）
                      </span>
                      <strong>
                        {completedCount} / {totalCount}（有效 {batch.valid_count} · 失败 {batch.failed_count}）
                      </strong>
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
                          width: `${Math.max(6, pct)}%`,
                          background: 'var(--accent)',
                          transition: 'width 0.3s ease',
                        }}
                      />
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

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
                <option value="all_active">项目全部启用问题</option>
                <option value="high_priority">仅高优先级问题</option>
                <option value="service_line">按医美业务线筛选</option>
                <option value="intent">按用户意图筛选</option>
              </select>
            </div>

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
    </section>
  );
}
