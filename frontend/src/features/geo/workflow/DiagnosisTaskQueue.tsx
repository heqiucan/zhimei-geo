import { useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  Bot,
  CheckCircle2,
  ChevronRight,
  CircleDashed,
  Clock,
  Database,
  FileText,
  Loader2,
  Play,
  Plus,
  Search,
  ShieldAlert,
  XCircle,
} from 'lucide-react';
import type { WorkflowTaskEventItem, WorkflowTaskItem } from '../../../api/types';
import type { GeoTab } from '../../../app/navigation';

type StatusKey = 'queued' | 'running' | 'awaiting_review' | 'completed' | 'blocked' | 'failed';
type Tone = 'good' | 'warn' | 'danger' | 'accent' | 'muted';

const STATUS_META: Record<StatusKey, { label: string; tone: Tone }> = {
  queued: { label: '待执行', tone: 'accent' },
  running: { label: '执行中', tone: 'accent' },
  awaiting_review: { label: '待终审', tone: 'warn' },
  completed: { label: '已完成', tone: 'good' },
  blocked: { label: '已阻断', tone: 'danger' },
  failed: { label: '执行失败', tone: 'danger' },
};

const STEP_NAMES = ['事实锚定', '缺口诊断', '合规起草', '红线护栏', '人工终审'];

function normalizeStatus(raw: string): StatusKey {
  if (raw === 'blocked_missing_facts') return 'blocked';
  if (raw in STATUS_META) return raw as StatusKey;
  return 'queued';
}

type StepState = 'done' | 'warn' | 'danger' | 'current' | 'pending';

function stepStates(task: WorkflowTaskItem): StepState[] {
  const status = normalizeStatus(task.status);
  return STEP_NAMES.map((_, i) => {
    const idx = i + 1;
    const ev = [...task.events].reverse().find((e) => e.step_index === idx);
    if (idx === 5) {
      if (status === 'completed') return 'done';
      if (status === 'awaiting_review') return 'current';
      return 'pending';
    }
    if (!ev) return status === 'running' && task.current_step === idx - 1 ? 'current' : 'pending';
    if (ev.status === 'done') return 'done';
    if (ev.status === 'warn') return 'warn';
    if (ev.status === 'blocked' || ev.status === 'failed') return 'danger';
    return 'current';
  });
}

function relTime(iso: string): string {
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return '—';
  const diff = Math.max(0, Date.now() - t);
  const m = Math.floor(diff / 60000);
  if (m < 1) return '刚刚';
  if (m < 60) return `${m} 分钟前`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h} 小时前`;
  const d = Math.floor(h / 24);
  if (d < 30) return `${d} 天前`;
  return new Date(iso).toLocaleDateString('zh-CN');
}

function fullTime(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? '—' : d.toLocaleString('zh-CN', { hour12: false });
}

function EventIcon({ status }: { status: string }) {
  if (status === 'done') return <CheckCircle2 size={15} color="var(--good)" />;
  if (status === 'warn') return <ShieldAlert size={15} color="var(--warn)" />;
  if (status === 'blocked') return <AlertTriangle size={15} color="var(--danger)" />;
  if (status === 'failed') return <XCircle size={15} color="var(--danger)" />;
  return <CircleDashed size={15} color="var(--accent)" />;
}

function payloadChips(ev: WorkflowTaskEventItem): string[] {
  const p = ev.payload || {};
  const chips: string[] = [];
  if (typeof p.provider === 'string' && typeof p.model === 'string') chips.push(`${p.provider} / ${p.model}`);
  if (typeof p.prompt_tokens === 'number' || typeof p.completion_tokens === 'number') {
    const total = Number(p.prompt_tokens || 0) + Number(p.completion_tokens || 0);
    chips.push(`${total.toLocaleString()} tokens`);
  }
  if (typeof p.latency_ms === 'number') chips.push(`${(p.latency_ms / 1000).toFixed(1)} s`);
  if (typeof p.approved_fact_count === 'number') chips.push(`${p.approved_fact_count} 份已审事实`);
  return chips;
}

function StepBar({ task }: { task: WorkflowTaskItem }) {
  const states = stepStates(task);
  return (
    <div className="dq-stepbar" aria-label="流水线进度">
      {states.map((s, i) => (
        <span key={i} className={`dq-seg ${s}`} title={`Step ${i + 1} · ${STEP_NAMES[i]}`} />
      ))}
    </div>
  );
}

function StatusPill({ status }: { status: StatusKey }) {
  const meta = STATUS_META[status];
  return (
    <span className={`dq-pill ${meta.tone}`}>
      <span className="dq-dot" />
      {meta.label}
    </span>
  );
}

interface Props {
  tasks: WorkflowTaskItem[];
  loading: boolean;
  questionCount: number;
  runningTaskId: string;
  onCreate: () => void;
  onRun: (task: WorkflowTaskItem) => void;
  onOpenDraft: (draftId: string | null) => void;
  onNavigate: (tab: GeoTab) => void;
}

type Filter = 'all' | StatusKey;

export default function DiagnosisTaskQueue({
  tasks,
  loading,
  questionCount,
  runningTaskId,
  onCreate,
  onRun,
  onOpenDraft,
  onNavigate,
}: Props) {
  const [filter, setFilter] = useState<Filter>('all');
  const [query, setQuery] = useState('');
  const [openId, setOpenId] = useState('');

  const counts = useMemo(() => {
    const c: Record<Filter, number> = {
      all: tasks.length,
      queued: 0,
      running: 0,
      awaiting_review: 0,
      completed: 0,
      blocked: 0,
      failed: 0,
    };
    tasks.forEach((t) => {
      c[normalizeStatus(t.status)] += 1;
    });
    return c;
  }, [tasks]);

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    return tasks.filter((t) => {
      if (filter !== 'all' && normalizeStatus(t.status) !== filter) return false;
      if (q && !t.question_text.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [tasks, filter, query]);

  const summary = [
    { key: 'all' as Filter, label: '全部任务', value: counts.all, hint: '本项目累计', tone: 'accent' as Tone },
    { key: 'queued' as Filter, label: '待执行', value: counts.queued + counts.running, hint: '可立即起草', tone: 'accent' as Tone },
    { key: 'awaiting_review' as Filter, label: '待终审', value: counts.awaiting_review, hint: '等待法务/医务', tone: 'warn' as Tone },
    { key: 'blocked' as Filter, label: '已阻断', value: counts.blocked + counts.failed, hint: '缺事实或失败', tone: 'danger' as Tone },
    { key: 'completed' as Filter, label: '已完成', value: counts.completed, hint: '已终审签发', tone: 'good' as Tone },
  ];

  const chips: { key: Filter; label: string }[] = [
    { key: 'all', label: '全部' },
    { key: 'queued', label: '待执行' },
    { key: 'awaiting_review', label: '待终审' },
    { key: 'completed', label: '已完成' },
    { key: 'blocked', label: '已阻断' },
    { key: 'failed', label: '失败' },
  ];

  if (loading && tasks.length === 0) {
    return <div className="card muted">正在加载诊断任务队列...</div>;
  }

  return (
    <>
      <div className="dq-summary">
        {summary.map((s) => (
          <button
            key={s.key}
            type="button"
            className={`dq-stat ${s.tone} ${filter === s.key ? 'active' : ''}`}
            onClick={() => setFilter(s.key)}
          >
            <span className="dq-stat-label">{s.label}</span>
            <strong>{s.value}</strong>
            <span className="dq-stat-hint">{s.hint}</span>
          </button>
        ))}
      </div>

      <section className="card dq-panel">
        <div className="dq-toolbar">
          <div className="dq-search">
            <Search size={14} />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜索目标问题..."
              aria-label="搜索目标问题"
            />
          </div>
          <div className="dq-chips" role="tablist">
            {chips.map((c) => (
              <button
                key={c.key}
                type="button"
                role="tab"
                aria-selected={filter === c.key}
                className={`dq-chip ${filter === c.key ? 'active' : ''}`}
                onClick={() => setFilter(c.key)}
              >
                {c.label}
                <span>{counts[c.key]}</span>
              </button>
            ))}
          </div>
        </div>

        {tasks.length === 0 ? (
          <div className="dq-empty">
            <div className="dq-empty-icon">
              <Bot size={22} />
            </div>
            <h3>还没有诊断任务</h3>
            <p className="muted">
              {questionCount === 0
                ? '请先前往「问题监测」添加目标问题，再从监测证据或此处发起优化任务。'
                : '选择一个监测问题，系统会先做事实锚定，再诊断缺口并起草合规内容。'}
            </p>
            <div className="dq-flow" aria-label="五步流水线">
              {STEP_NAMES.map((n, i) => (
                <span key={n} className="dq-flow-step">
                  <em>{i + 1}</em>
                  {n}
                </span>
              ))}
            </div>
            {questionCount > 0 ? (
              <button type="button" className="btn primary" onClick={onCreate}>
                <Plus size={15} />
                创建第一个优化任务
              </button>
            ) : (
              <button type="button" className="btn" onClick={() => onNavigate('monitor')}>
                <Search size={14} />
                去问题监测添加问题
              </button>
            )}
          </div>
        ) : (
        <div className="dq-table" role="table">
          <div className="dq-row dq-head" role="row">
            <span />
            <span>目标问题</span>
            <span>状态</span>
            <span>流水线进度</span>
            <span>更新</span>
            <span className="dq-right">操作</span>
          </div>

          {visible.length === 0 && <div className="dq-nomatch muted">没有符合筛选条件的任务。</div>}

          {visible.map((task) => {
            const status = normalizeStatus(task.status);
            const open = openId === task.id;
            const running = runningTaskId === task.id;
            const doneSteps = stepStates(task).filter((s) => s === 'done').length;
            return (
              <div key={task.id} className={`dq-item ${open ? 'open' : ''} ${status}`}>
                <div
                  className="dq-row dq-main"
                  role="row"
                  tabIndex={0}
                  onClick={() => setOpenId(open ? '' : task.id)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      setOpenId(open ? '' : task.id);
                    }
                  }}
                >
                  <span className="dq-caret">
                    <ChevronRight size={15} />
                  </span>
                  <span className="dq-question">
                    <strong title={task.question_text}>{task.question_text}</strong>
                    {task.missing_facts.length > 0 && (
                      <small className="dq-warn-line">
                        <AlertTriangle size={11} /> {task.missing_facts[0]}
                      </small>
                    )}
                  </span>
                  <span>
                    <StatusPill status={status} />
                  </span>
                  <span className="dq-progress">
                    <StepBar task={task} />
                    <small>{doneSteps} / 5 步</small>
                  </span>
                  <span className="dq-time" title={fullTime(task.updated_at)}>
                    <Clock size={12} />
                    {relTime(task.updated_at)}
                  </span>
                  <span className="dq-actions" onClick={(e) => e.stopPropagation()}>
                    {task.draft_id ? (
                      <button type="button" className="btn dq-btn" onClick={() => onOpenDraft(task.draft_id)}>
                        <FileText size={13} />
                        审校台
                        <ArrowRight size={13} />
                      </button>
                    ) : status === 'blocked' ? (
                      <button type="button" className="btn dq-btn" onClick={() => onNavigate('knowledge')}>
                        <Database size={13} />
                        补审事实
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="btn primary dq-btn"
                        disabled={running}
                        onClick={() => onRun(task)}
                      >
                        {running ? <Loader2 size={13} className="dq-spin" /> : <Play size={13} />}
                        {running ? '执行中' : status === 'failed' ? '重试' : '执行'}
                      </button>
                    )}
                  </span>
                </div>

                {open && (
                  <div className="dq-detail">
                    <div className="dq-detail-main">
                      <div className="dq-detail-title">执行记录</div>
                      <ol className="dq-events">
                        {task.events.map((ev) => (
                          <li key={ev.id} className={`dq-event ${ev.status}`}>
                            <span className="dq-event-icon">
                              <EventIcon status={ev.status} />
                            </span>
                            <div className="dq-event-body">
                              <div className="dq-event-head">
                                <strong>
                                  Step {ev.step_index} · {ev.agent_name}
                                </strong>
                                <span className="muted">{fullTime(ev.created_at)}</span>
                              </div>
                              <p>{ev.summary}</p>
                              {payloadChips(ev).length > 0 && (
                                <div className="dq-meta-chips">
                                  {payloadChips(ev).map((c) => (
                                    <span key={c}>{c}</span>
                                  ))}
                                </div>
                              )}
                            </div>
                          </li>
                        ))}
                        {task.events.length === 0 && <li className="muted">暂无执行记录。</li>}
                      </ol>
                    </div>
                    <aside className="dq-detail-side">
                      <div className="dq-detail-title">任务信息</div>
                      <dl>
                        <dt>创建时间</dt>
                        <dd>{fullTime(task.created_at)}</dd>
                        <dt>当前步骤</dt>
                        <dd>
                          {task.current_step > 0
                            ? `Step ${task.current_step} · ${STEP_NAMES[Math.min(task.current_step, 5) - 1]}`
                            : '未开始'}
                        </dd>
                        <dt>关联草稿</dt>
                        <dd>{task.draft_id ? '已生成' : '尚未生成'}</dd>
                      </dl>
                      {task.missing_facts.length > 0 && (
                        <div className="dq-gap-box">
                          <strong>
                            <AlertTriangle size={13} /> 事实缺口（禁止 AI 编造）
                          </strong>
                          {task.missing_facts.map((m, i) => (
                            <span key={i}>{m}</span>
                          ))}
                        </div>
                      )}
                    </aside>
                  </div>
                )}
              </div>
            );
          })}
        </div>
        )}

        {tasks.length > 0 && (
          <div className="dq-foot muted">
            显示 {visible.length} / {tasks.length} 个任务 · 点击行查看完整执行记录
          </div>
        )}
      </section>
    </>
  );
}
