import { Fragment, useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import {
  Activity,
  AlertTriangle,
  CircleSlash,
  Anchor,
  ArrowRight,
  CheckCircle2,
  Cpu,
  Gauge,
  Play,
  PenLine,
  Radar,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  UserCheck,
  XCircle,
  type LucideIcon,
} from 'lucide-react';
import { api } from '../../../api/client';
import type {
  AgentActivityItem,
  AgentHealth,
  AgentProfile,
  AgentsOverview,
  ComplianceScanResult,
  GeoProject,
  DiagnosisPreview,
  GeoQuestionItem,
  GroundingPreview,
  ModelRouteStatus,
} from '../../../api/types';
import type { GeoTab } from '../../../app/navigation';
import { ScoreRing } from '../../../shared/geoCharts';
import AgentStage from './agents/AgentStage';
import PipelineRail from './agents/PipelineRail';
import { CountUp, Sparkline } from './agents/widgets';
import './agents/agents.css';

const ICONS: Record<string, LucideIcon> = {
  grounding: Anchor,
  diagnosis: Radar,
  content: PenLine,
  compliance: ShieldCheck,
  human_review: UserCheck,
};

const HEALTH_LABEL: Record<AgentHealth, string> = {
  ready: '在岗',
  attention: '需关注',
  blocked: '被阻断',
  offline: '未就绪',
};

const SAMPLE_TEXT =
  '我院是本地最好的抗衰机构，项目立竿见影、永久有效。预约请联系 13812345678，面诊后确定方案。';

function relTime(iso: string | null): string {
  if (!iso) return '尚未运行';
  const diff = Math.max(0, Date.now() - new Date(iso).getTime());
  const m = Math.floor(diff / 60000);
  if (m < 1) return '刚刚';
  if (m < 60) return `${m} 分钟前`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h} 小时前`;
  return `${Math.floor(h / 24)} 天前`;
}

function fmtLatency(ms: number | null): string {
  if (ms === null) return '—';
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${ms} ms`;
}

function HealthDot({ health }: { health: AgentHealth }) {
  return <span className={`ag-health ${health}`} title={HEALTH_LABEL[health]} />;
}

function Avatar({ id, size = 'md' }: { id: string; size?: 'md' | 'lg' }) {
  const Icon = ICONS[id] || Sparkles;
  return (
    <span className={`ag-avatar ${id} ${size}`}>
      <Icon size={size === 'lg' ? 26 : 20} />
    </span>
  );
}

function highlight(text: string, terms: string[]) {
  const uniq = Array.from(new Set(terms.filter(Boolean)));
  if (uniq.length === 0) return text;
  const escaped = uniq.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  const parts = text.split(new RegExp(`(${escaped.join('|')})`, 'g'));
  return parts.map((p, i) =>
    uniq.includes(p) ? (
      <mark key={i} className="highlight-risk">
        {p}
      </mark>
    ) : (
      <Fragment key={i}>{p}</Fragment>
    )
  );
}

/* ---------- Try-it panels ---------- */

function FactsPreviewPanel({ projectId, questions }: { projectId: string; questions: GeoQuestionItem[] }) {
  const [data, setData] = useState<GroundingPreview | null>(null);
  const [questionId, setQuestionId] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');

  const run = async () => {
    setBusy(true);
    setErr('');
    try {
      setData(await api.groundingPreview(projectId, questionId || undefined));
    } catch (e) {
      setErr(e instanceof Error ? e.message : '预览失败');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="ag-try">
      <div className="ag-try-head">
        <div>
          <strong>试一试 · 预览事实快照</strong>
          <span className="muted">看看下一次任务会锚定哪些已审核事实（不调用模型，0 成本）</span>
        </div>
        <button type="button" className="btn primary dq-btn" onClick={run} disabled={busy}>
          <Play size={13} />
          {busy ? '读取中...' : '运行预览'}
        </button>
      </div>
      <select
        value={questionId}
        onChange={(e) => setQuestionId(e.target.value)}
        aria-label="选择目标问题"
        style={{ width: '100%', padding: '8px 10px', borderRadius: 10, background: 'var(--surface)', border: '1px solid var(--border)' }}
      >
        <option value="">不指定问题（查看全部可用事实）</option>
        {questions.map((q) => (
          <option key={q.id} value={q.id}>
            {q.text}
          </option>
        ))}
      </select>
      {err && <div className="alert error">{err}</div>}
      {data && (data.blocked || data.count === 0) && (
        <div className="ag-callout danger">
          <AlertTriangle size={14} /> {data.block_reason || '当前没有可用事实：新任务会被强制阻断。请先到「权威事实库」审核签发资料。'}
        </div>
      )}
      {data?.coverage && data.coverage.length > 0 && (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }} aria-label="资料覆盖情况">
          {data.coverage.map((c) => (
            <span
              key={c.code}
              className={`badge ${c.status === 'covered' ? 'good' : c.critical ? 'warn' : ''}`}
              title={c.status === 'covered' ? `已覆盖 ${c.count} 份` : c.critical ? '关键资料缺失' : '暂无'}
            >
              {c.status === 'covered' ? <CheckCircle2 size={12} /> : <CircleSlash size={12} />} {c.label}
            </span>
          ))}
        </div>
      )}
      {data?.warnings && data.warnings.length > 0 && (
        <ul style={{ margin: 0, paddingLeft: 18, color: 'var(--warn)', fontSize: 12.5, lineHeight: 1.6 }}>
          {data.warnings.map((w, i) => (
            <li key={`${w.code}-${i}`}>{w.message}</li>
          ))}
        </ul>
      )}
      {data && data.count > 0 && (
        <ul className="ag-facts">
          {data.items.map((f, i) => (
            <li key={`${f.title}-${i}`}>
              <span className="ag-fact-idx">[{i + 1}]</span>
              <div>
                <strong>{f.title}</strong>
                <div className="ag-fact-meta">
                  {f.category} · v{f.version}
                  {f.approval_number ? ` · 批文 ${f.approval_number}` : ''}
                  {data.selected?.[i]?.reasons?.length ? ` · ${data.selected[i].reasons.join('、')}` : ''}
                </div>
                <p>{f.excerpt}</p>
              </div>
            </li>
          ))}
        </ul>
      )}
      {data?.excluded && data.excluded.length > 0 && (
        <details>
          <summary style={{ cursor: 'pointer', fontSize: 13 }}>{data.excluded.length} 份资料未被采用（点开看原因）</summary>
          <ul style={{ margin: '8px 0 0', padding: 0, listStyle: 'none', display: 'grid', gap: 6, fontSize: 13 }}>
            {data.excluded.map((x) => (
              <li key={`${x.source_id}-${x.reason_code}`} style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                <strong>{x.title}</strong>
                <span className="muted">{x.reason}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
      {data?.snapshot_hash && (
        <div className="muted" style={{ fontSize: 12 }} title={data.snapshot_hash}>
          快照指纹 {data.snapshot_hash.slice(0, 12)}…（内容一变，指纹就变）
        </div>
      )}
    </div>
  );
}

function ComplianceTryPanel({ projectId }: { projectId: string }) {
  const [text, setText] = useState('');
  const [result, setResult] = useState<ComplianceScanResult | null>(null);
  const [scanned, setScanned] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');

  const run = async () => {
    if (!text.trim()) return;
    setBusy(true);
    setErr('');
    try {
      setResult(await api.complianceTryScan(projectId, text));
      setScanned(text);
    } catch (e) {
      setErr(e instanceof Error ? e.message : '扫描失败');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="ag-try">
      <div className="ag-try-head">
        <div>
          <strong>试一试 · 红线扫描</strong>
          <span className="muted">粘贴任意文案，立即检测禁用词与隐私信息（本地规则，不上传外部模型，不留存）</span>
        </div>
        <button type="button" className="btn dq-btn" onClick={() => setText(SAMPLE_TEXT)}>
          <Sparkles size={13} />
          填入示例
        </button>
      </div>
      <textarea
        className="ag-textarea"
        rows={4}
        value={text}
        maxLength={20000}
        onChange={(e) => setText(e.target.value)}
        placeholder="在这里粘贴要检测的医美文案..."
      />
      <div className="ag-try-actions">
        <span className="muted">{text.length} / 20000 字</span>
        <button type="button" className="btn primary dq-btn" onClick={run} disabled={busy || !text.trim()}>
          <ShieldCheck size={13} />
          {busy ? '扫描中...' : '运行扫描'}
        </button>
      </div>
      {err && <div className="alert error">{err}</div>}
      {result && (
        <div className={`ag-scan ${result.passed ? 'pass' : 'fail'}`}>
          <div className="ag-scan-head">
            {result.passed ? <CheckCircle2 size={16} /> : <XCircle size={16} />}
            <strong>{result.passed ? '通过：0 项拦截' : `未通过：${result.block_count} 项拦截`}</strong>
          </div>
          <p className="ag-scan-text">
            {highlight(
              scanned,
              result.findings.filter((f) => f.rule === 'medical_ad_prohibited_term').map((f) => f.matched_text)
            )}
          </p>
          {result.findings.length > 0 && (
            <ul className="ag-findings">
              {result.findings.map((f, i) => (
                <li key={i}>
                  <code>{f.matched_text}</code>
                  <span>{f.message}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

function ModelRoutePanel({ routes }: { routes?: ModelRouteStatus[] }) {
  const strong = routes?.find((r) => r.tier === 'strong');
  return (
    <div className="ag-try">
      <div className="ag-try-head">
        <div>
          <strong>模型路由 · Strong 档</strong>
          <span className="muted">起草师使用的主备模型与 Key 状态（实库读取）</span>
        </div>
      </div>
      {!strong ? (
        <div className="muted">暂未读取到模型路由信息。</div>
      ) : (
        <div className="ag-route">
          <div>
            <span className="muted">主模型</span>
            <strong>{strong.primary}</strong>
          </div>
          <div>
            <span className="muted">备用容灾</span>
            <strong>{strong.fallback || '未配置'}</strong>
          </div>
          <div className="chip-row">
            {Object.entries(strong.live_keys_configured).map(([k, ok]) => (
              <span key={k} className={`badge ${ok ? 'good' : ''}`}>
                {k}：{ok ? 'Key 已就绪' : '未配置'}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function DiagnosisTryPanel({ projectId }: { projectId: string }) {
  const [questions, setQuestions] = useState<GeoQuestionItem[]>([]);
  const [questionId, setQuestionId] = useState('');
  const [data, setData] = useState<DiagnosisPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');

  useEffect(() => {
    let alive = true;
    api
      .listQuestions(projectId)
      .then((list) => {
        if (!alive) return;
        setQuestions(list);
        setQuestionId(list[0]?.id || '');
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [projectId]);

  const run = async () => {
    setBusy(true);
    setErr('');
    try {
      setData(await api.diagnosisPreview(projectId, questionId || undefined));
    } catch (e) {
      setErr(e instanceof Error ? e.message : '诊断预览失败');
    } finally {
      setBusy(false);
    }
  };

  const bar = (label: string, v: number | null) => (
    <div className="ag-bar">
      <span>{label}</span>
      <div className="ag-bar-track">
        <i style={{ width: `${Math.min(100, v ?? 0)}%` }} />
      </div>
      <strong>{v === null ? '—' : `${v}%`}</strong>
    </div>
  );

  return (
    <div className="ag-try">
      <div className="ag-try-head">
        <div>
          <strong>试一试 · 缺口诊断预览</strong>
          <span className="muted">对已有监测样本做一次诊断（确定性规则，不调用模型，不写库）</span>
        </div>
        <button type="button" className="btn primary dq-btn" onClick={() => void run()} disabled={busy || questions.length === 0}>
          <Play size={13} />
          {busy ? '分析中...' : '运行诊断'}
        </button>
      </div>
      {questions.length === 0 ? (
        <div className="muted">当前项目还没有监测问题，先去「监测」里添加问题。</div>
      ) : (
        <select className="ag-select-q" value={questionId} onChange={(e) => setQuestionId(e.target.value)}>
          {questions.map((q) => (
            <option key={q.id} value={q.id}>
              {q.text}
            </option>
          ))}
        </select>
      )}
      {err && <div className="alert error">{err}</div>}
      {data && (
        <div className="ag-diag">
          {data.sample_count === 0 ? (
            <div className="ag-callout">
              <AlertTriangle size={14} /> 这个问题还没有有效监测样本，起草师会按标准医美信源结构写作。
            </div>
          ) : (
            <>
              {bar('品牌提及率', data.mention_rate)}
              {bar('官方信源引用率', data.official_cited_rate)}
              <div className="chip-row">
                <span className="badge">{data.sample_count} 个平台样本</span>
                <span className={`badge ${data.p0_count ? 'bad' : ''}`}>P0 误述 {data.p0_count}</span>
                <span className={`badge ${data.p1_count ? 'warn' : ''}`}>P1 {data.p1_count}</span>
                {data.top_competitors.slice(0, 3).map((c) => (
                  <span key={c.name} className="badge">
                    竞品 {c.name} ×{c.count}
                  </span>
                ))}
              </div>
            </>
          )}
          <div className="ag-label">将传给起草师的重点</div>
          <ul className="ag-rules">
            {data.focus.map((f) => (
              <li key={f}>{f}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/* ---------- Live feed empty state ---------- */

function FeedEmpty({ agents, hasAny, onStart }: { agents: AgentProfile[]; hasAny: boolean; onStart?: () => void }) {
  if (hasAny) {
    return (
      <div className="ag-feed-empty muted">
        <Gauge size={18} />
        这位 Agent 暂无动态。
      </div>
    );
  }
  return (
    <div className="ag-empty">
      <div className="ag-empty-intro">
        <span className="ag-empty-pulse">
          <Activity size={18} />
        </span>
        <div>
          <strong>等待第一个任务</strong>
          <p>创建并执行优化任务后，每位 Agent 的每一步都会在这里实时出现。下面是它们将依次出场的顺序：</p>
        </div>
      </div>
      <ol className="ag-ghost">
        {agents.map((a, i) => {
          const Icon = ICONS[a.id] || Sparkles;
          return (
            <li key={a.id} style={{ '--c': a.accent, '--i': i } as CSSProperties}>
              <span className="ag-ghost-ico">
                <Icon size={15} />
              </span>
              <div className="ag-ghost-txt">
                <strong>{a.name}</strong>
                <small>{a.outputs[0] || a.role}</small>
              </div>
              <span className="ag-ghost-step">{i + 1}</span>
            </li>
          );
        })}
      </ol>
      {onStart && (
        <button type="button" className="btn primary dq-btn ag-empty-cta" onClick={onStart}>
          <Play size={13} />
          去创建优化任务
        </button>
      )}
    </div>
  );
}

/* ---------- Main ---------- */

const POLL_MS = 12000;

interface Props {
  project: GeoProject;
  questions?: GeoQuestionItem[];
  modelRoutes?: ModelRouteStatus[];
  onNavigate: (tab: GeoTab) => void;
  /** Optional: jump to the task queue so the empty feed can offer a one-click start. */
  onCreateTask?: () => void;
}

export default function AgentStudio({ project, questions = [], modelRoutes, onNavigate, onCreateTask }: Props) {
  const [data, setData] = useState<AgentsOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [selectedId, setSelectedId] = useState('grounding');
  const [onlySelected, setOnlySelected] = useState(false);
  const [freshIds, setFreshIds] = useState<Set<string>>(new Set());
  const seenIds = useRef<Set<string> | null>(null);

  const load = useCallback(
    async (silent = false) => {
      if (!silent) {
        setLoading(true);
        setError('');
      }
      try {
        const next = await api.workflowAgents(project.id);
        const ids = new Set(next.activity.map((a) => a.id));
        if (seenIds.current) {
          const known = seenIds.current;
          const fresh = new Set([...ids].filter((id) => !known.has(id)));
          if (fresh.size > 0) {
            setFreshIds(fresh);
            window.setTimeout(() => setFreshIds(new Set()), 6000);
          }
        }
        seenIds.current = ids;
        setData(next);
      } catch (e) {
        if (!silent) setError(e instanceof Error ? e.message : '加载 Agent 信息失败');
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [project.id]
  );

  useEffect(() => {
    seenIds.current = null;
    void load();
  }, [load]);

  // Quiet background sync so the feed and the pipeline feel alive.
  useEffect(() => {
    const t = window.setInterval(() => {
      if (document.visibilityState === 'visible') void load(true);
    }, POLL_MS);
    return () => window.clearInterval(t);
  }, [load]);

  const selected: AgentProfile | undefined = useMemo(
    () => data?.agents.find((a) => a.id === selectedId) || data?.agents[0],
    [data, selectedId]
  );

  const feed: AgentActivityItem[] = useMemo(() => {
    if (!data) return [];
    return onlySelected && selected ? data.activity.filter((a) => a.agent_id === selected.id) : data.activity;
  }, [data, onlySelected, selected]);

  if (loading && !data) {
    return (
      <div className="card ags-loading">
        <span className="ags-loading-dots">
          <i />
          <i />
          <i />
        </span>
        正在召集 Agent 团队...
      </div>
    );
  }
  if (error && !data) {
    return (
      <div className="alert error" role="alert">
        {error}
      </div>
    );
  }
  if (!data || !selected) return null;

  const attention = data.agents.filter((a) => a.health !== 'ready').length;
  const st = selected.stats;
  const finishedRuns = st.done + st.warn + st.blocked + st.failed;

  return (
    <div className="ag-root">
      {/* ===== Team banner + live pipeline ===== */}
      <section className="card ag-team">
        <div className="section-head">
          <div>
            <h3>五位 Agent，一条受控流水线</h3>
            <span className="muted">每位 Agent 只做一件事、每一步都写库留痕；最终签字的永远是人。</span>
          </div>
          <div className="ag-team-meta">
            <span className="ags-live" title={`每 ${POLL_MS / 1000} 秒自动同步`}>
              <i /> 实时
            </span>
            <span className={`badge ${attention === 0 ? 'good' : 'warn'}`}>
              {attention === 0 ? '全员在岗' : `${attention} 位需关注`}
            </span>
            <span className="badge">
              <CountUp value={data.completed_tasks} /> / <CountUp value={data.total_tasks} /> 任务已终审
            </span>
            <button type="button" className="btn dq-btn" onClick={() => void load()} disabled={loading}>
              <RefreshCw size={13} className={loading ? 'dq-spin' : ''} />
              刷新
            </button>
          </div>
        </div>
        <PipelineRail
          projectId={project.id}
          agents={data.agents}
          selectedId={selected.id}
          recentRuns={data.recent_runs ?? []}
          onSelect={setSelectedId}
        />
      </section>

      {/* ===== Swipeable explainer ===== */}
      <AgentStage agents={data.agents} selectedId={selected.id} onSelect={setSelectedId} />

      {/* ===== Live metrics + activity ===== */}
      <div className="ag-grid">
        <section className="card ag-detail" style={{ '--c': selected.accent } as CSSProperties} key={selected.id}>
          <div className="ag-detail-head">
            <Avatar id={selected.id} />
            <div className="ag-detail-title">
              <div className="ag-detail-name">
                <h3>{selected.name}</h3>
                <span className="ag-node-code">{selected.codename}</span>
                <span className={`ag-kind ${selected.kind}`}>{selected.kind_label}</span>
              </div>
            </div>
            <span className={`ag-status-chip ${selected.health}`}>
              <HealthDot health={selected.health} />
              {HEALTH_LABEL[selected.health]}
              <small>{selected.health_note}</small>
            </span>
          </div>

          <p className="ag-role">{selected.role}</p>

          <div className="ag-metrics">
            <div className="ag-metric">
              <span>成功率</span>
              <div className="ag-metric-ring">
                <ScoreRing score={st.success_rate} size={46} />
                <small>{st.success_rate === null ? '暂无数据' : `${st.done} / ${finishedRuns}`}</small>
              </div>
            </div>
            <div className="ag-metric">
              <span>执行次数</span>
              <strong>
                <CountUp value={st.runs} />
              </strong>
              <small>{st.tasks_reached} 个任务经过</small>
            </div>
            <div className="ag-metric">
              <span>阻断 / 失败</span>
              <strong className={st.blocked + st.failed > 0 ? 'bad' : ''}>
                <CountUp value={st.blocked + st.failed} />
              </strong>
              <small>{st.warn > 0 ? `另有 ${st.warn} 次警告` : '无警告'}</small>
            </div>
            <div className="ag-metric">
              <span>{selected.kind === 'llm' ? '平均耗时 · Token' : '最近运行'}</span>
              {selected.kind === 'llm' ? (
                <>
                  <strong>{fmtLatency(st.avg_latency_ms)}</strong>
                  <small>{st.total_tokens.toLocaleString()} tokens</small>
                </>
              ) : (
                <>
                  <strong className="ag-metric-sm">{relTime(st.last_run_at)}</strong>
                  <small>{selected.kind === 'human' ? '等待人工操作' : '确定性执行'}</small>
                </>
              )}
            </div>
          </div>

          <div className="ags-trend">
            <div className="ags-trend-head">
              <span className="ag-label">近 14 天活跃度</span>
              <small className="muted">共 {st.trend.reduce((a, b) => a + b, 0)} 次</small>
            </div>
            <Sparkline values={st.trend} color={selected.accent} />
          </div>

          <div className="ag-io">
            <div>
              <div className="ag-label">输入</div>
              <ul>
                {selected.inputs.map((x) => (
                  <li key={x}>{x}</li>
                ))}
              </ul>
            </div>
            <div className="ag-io-arrow">
              <ArrowRight size={16} />
            </div>
            <div>
              <div className="ag-label">输出</div>
              <ul>
                {selected.outputs.map((x) => (
                  <li key={x}>{x}</li>
                ))}
              </ul>
            </div>
          </div>

          <div className="ag-twocol">
            <div>
              <div className="ag-label">能力</div>
              <div className="chip-row">
                {selected.capabilities.map((c) => (
                  <span key={c} className="badge accent">
                    {c}
                  </span>
                ))}
              </div>
            </div>
            <div>
              <div className="ag-label">
                <ShieldCheck size={12} /> 红线（绝不会做）
              </div>
              <ul className="ag-rules">
                {selected.guardrails.map((g) => (
                  <li key={g}>{g}</li>
                ))}
              </ul>
            </div>
          </div>

          <div className="ag-engine muted">
            <Cpu size={13} /> 驱动方式：{selected.engine}
            {selected.tier && ` · ${selected.tier.toUpperCase()} 档`}
          </div>

          {selected.id === 'diagnosis' && <DiagnosisTryPanel projectId={project.id} />}
          {selected.try_it === 'facts_preview' && <FactsPreviewPanel projectId={project.id} questions={questions} />}
          {selected.try_it === 'compliance_scan' && <ComplianceTryPanel projectId={project.id} />}
          {selected.try_it === 'model_route' && <ModelRoutePanel routes={modelRoutes} />}
          {selected.try_it === 'review_queue' && (
            <div className="ag-try">
              <div className="ag-try-head">
                <div>
                  <strong>终审队列</strong>
                  <span className="muted">{selected.health_note}</span>
                </div>
                <button type="button" className="btn primary dq-btn" onClick={() => onNavigate('content')}>
                  <UserCheck size={13} />
                  进入审校台
                  <ArrowRight size={13} />
                </button>
              </div>
            </div>
          )}
        </section>

        <aside className="card ag-feed">
          <div className="section-head">
            <h3 className="ag-feed-title">
              <Activity size={15} /> 实时动态
            </h3>
            <label className="ag-toggle">
              <input type="checkbox" checked={onlySelected} onChange={(e) => setOnlySelected(e.target.checked)} />
              仅看 {selected.name}
            </label>
          </div>
          {feed.length === 0 ? (
            <FeedEmpty agents={data.agents} hasAny={data.activity.length > 0} onStart={onCreateTask} />
          ) : (
            <ol className="ag-feed-list">
              {feed.map((ev, i) => (
                <li
                  key={ev.id}
                  className={`ag-feed-item ${ev.status}${freshIds.has(ev.id) ? ' is-new' : ''}`}
                  style={{ '--i': i } as CSSProperties}
                >
                  <Avatar id={ev.agent_id} />
                  <div className="ag-feed-body">
                    <div className="ag-feed-line">
                      <strong>{ev.agent_name}</strong>
                      <span className="muted">{relTime(ev.created_at)}</span>
                    </div>
                    <p>{ev.summary}</p>
                    {ev.question_text && <small title={ev.question_text}>问题：{ev.question_text}</small>}
                  </div>
                  <span className={`ag-ev-dot ${ev.status}`} title={ev.status} />
                </li>
              ))}
            </ol>
          )}
        </aside>
      </div>
    </div>
  );
}
