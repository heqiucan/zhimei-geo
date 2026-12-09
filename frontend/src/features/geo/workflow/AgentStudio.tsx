import { Fragment, useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity,
  AlertTriangle,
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
  GroundingPreview,
  ModelRouteStatus,
} from '../../../api/types';
import type { GeoTab } from '../../../app/navigation';
import { ScoreRing } from '../../../shared/geoCharts';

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

function FactsPreviewPanel({ projectId }: { projectId: string }) {
  const [data, setData] = useState<GroundingPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');

  const run = async () => {
    setBusy(true);
    setErr('');
    try {
      setData(await api.groundingPreview(projectId));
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
      {err && <div className="alert error">{err}</div>}
      {data && data.count === 0 && (
        <div className="ag-callout danger">
          <AlertTriangle size={14} /> 当前没有可用事实：新任务会被强制阻断。请先到「权威事实库」审核签发资料。
        </div>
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
                </div>
                <p>{f.excerpt}</p>
              </div>
            </li>
          ))}
        </ul>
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

/* ---------- Main ---------- */

interface Props {
  project: GeoProject;
  modelRoutes?: ModelRouteStatus[];
  onNavigate: (tab: GeoTab) => void;
}

export default function AgentStudio({ project, modelRoutes, onNavigate }: Props) {
  const [data, setData] = useState<AgentsOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [selectedId, setSelectedId] = useState('grounding');
  const [onlySelected, setOnlySelected] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      setData(await api.workflowAgents(project.id));
    } catch (e) {
      setError(e instanceof Error ? e.message : '加载 Agent 信息失败');
    } finally {
      setLoading(false);
    }
  }, [project.id]);

  useEffect(() => {
    void load();
  }, [load]);

  const selected: AgentProfile | undefined = useMemo(
    () => data?.agents.find((a) => a.id === selectedId) || data?.agents[0],
    [data, selectedId]
  );

  const feed: AgentActivityItem[] = useMemo(() => {
    if (!data) return [];
    return onlySelected && selected ? data.activity.filter((a) => a.agent_id === selected.id) : data.activity;
  }, [data, onlySelected, selected]);

  if (loading && !data) return <div className="card muted">正在召集 Agent 团队...</div>;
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

  return (
    <>
      {/* ===== Team banner + pipeline ===== */}
      <section className="card ag-team">
        <div className="section-head">
          <div>
            <h3>五位 Agent，一条受控流水线</h3>
            <span className="muted">
              每位 Agent 只做一件事、每一步都写库留痕；最终签字的永远是人。
            </span>
          </div>
          <div className="ag-team-meta">
            <span className={`badge ${attention === 0 ? 'good' : 'warn'}`}>
              {attention === 0 ? '全员在岗' : `${attention} 位需关注`}
            </span>
            <span className="badge">
              {data.completed_tasks} / {data.total_tasks} 任务已终审
            </span>
            <button type="button" className="btn dq-btn" onClick={() => void load()} disabled={loading}>
              <RefreshCw size={13} className={loading ? 'dq-spin' : ''} />
              刷新
            </button>
          </div>
        </div>

        <div className="ag-pipeline" role="tablist" aria-label="Agent 流水线">
          {data.agents.map((a, i) => (
            <Fragment key={a.id}>
              {i > 0 && (
                <div className="ag-link" aria-hidden>
                  <span className="ag-link-line" />
                  <span className="ag-link-count">{a.stats.tasks_reached}</span>
                  <ArrowRight size={13} />
                </div>
              )}
              <button
                type="button"
                role="tab"
                aria-selected={a.id === selected.id}
                className={`ag-node ${a.id === selected.id ? 'active' : ''}`}
                onClick={() => setSelectedId(a.id)}
              >
                <span className="ag-node-top">
                  <Avatar id={a.id} />
                  <HealthDot health={a.health} />
                </span>
                <span className="ag-node-step">第 {a.step} 步</span>
                <strong>{a.name}</strong>
                <span className="ag-node-code">{a.codename}</span>
                <span className={`ag-kind ${a.kind}`}>{a.kind_label}</span>
                <span className="ag-node-stat">
                  {a.stats.runs > 0
                    ? `${a.stats.runs} 次 · ${a.stats.success_rate === null ? '—' : `${a.stats.success_rate}%`}`
                    : '尚未运行'}
                </span>
              </button>
            </Fragment>
          ))}
        </div>
        <div className="ag-pipeline-hint muted">点击任一 Agent 查看详情</div>
      </section>

      {/* ===== Detail + activity ===== */}
      <div className="ag-grid">
        <section className="card ag-detail">
          <div className="ag-detail-head">
            <Avatar id={selected.id} size="lg" />
            <div className="ag-detail-title">
              <div className="ag-detail-name">
                <h3>{selected.name}</h3>
                <span className="ag-node-code">{selected.codename}</span>
                <span className={`ag-kind ${selected.kind}`}>{selected.kind_label}</span>
              </div>
              <p className="ag-tagline">“{selected.tagline}”</p>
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
                <small>{st.success_rate === null ? '暂无数据' : `${st.done} / ${st.done + st.warn + st.blocked + st.failed}`}</small>
              </div>
            </div>
            <div className="ag-metric">
              <span>执行次数</span>
              <strong>{st.runs}</strong>
              <small>{st.tasks_reached} 个任务经过</small>
            </div>
            <div className="ag-metric">
              <span>阻断 / 失败</span>
              <strong className={st.blocked + st.failed > 0 ? 'bad' : ''}>
                {st.blocked + st.failed}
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

          {selected.try_it === 'facts_preview' && <FactsPreviewPanel projectId={project.id} />}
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
            <div className="ag-feed-empty muted">
              <Gauge size={18} />
              {data.activity.length === 0
                ? '还没有任何 Agent 运行记录。创建并执行一个优化任务后，这里会实时出现每一步的动态。'
                : '这位 Agent 暂无动态。'}
            </div>
          ) : (
            <ol className="ag-feed-list">
              {feed.map((ev) => (
                <li key={ev.id} className={`ag-feed-item ${ev.status}`}>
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
    </>
  );
}
