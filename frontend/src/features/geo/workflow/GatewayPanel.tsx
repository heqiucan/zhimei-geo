import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type MouseEvent,
  type ReactNode,
} from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Coins,
  Gauge,
  Hourglass,
  Info,
  KeyRound,
  RefreshCw,
  Route,
  Server,
  ShieldAlert,
  TrendingUp,
  XCircle,
} from 'lucide-react';
import { api } from '../../../api/client';
import type {
  GatewayAlert,
  GatewayOverview,
  GatewayRoute,
  GatewayRouteNode,
  GeoProject,
  QuotaLevel,
} from '../../../api/types';
import './gateway.css';

/* ------------------------------------------------------------------ */
/* helpers                                                             */
/* ------------------------------------------------------------------ */

const LEVEL_LABEL: Record<QuotaLevel, string> = {
  ok: '额度充足',
  warn: '接近上限',
  critical: '即将用尽',
  blown: '已熔断',
};

const OP_LABEL: Record<string, string> = {
  geo_content_draft: '合规内容起草',
};

const TIER_LABEL: Record<string, string> = {
  fast: 'Fast 档 · 快速',
  strong: 'Strong 档 · 高质量',
};

const SHARE_COLORS = ['var(--accent)', '#38bdf8', 'var(--good)', 'var(--warn)', '#f472b6', '#94a3b8'];

/** Typed CSS custom property helper (avoids `as string` casts everywhere). */
const cssVars = (vars: Record<string, string | number>) => vars as CSSProperties;

function fmtTok(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return String(Math.round(n));
}

function fmtLatency(ms: number | null): string {
  if (ms === null) return '—';
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms)} ms`;
}

function relTime(iso: string | null): string {
  if (!iso) return '—';
  const m = Math.floor(Math.max(0, Date.now() - new Date(iso).getTime()) / 60000);
  if (m < 1) return '刚刚';
  if (m < 60) return `${m} 分钟前`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h} 小时前`;
  return `${Math.floor(h / 24)} 天前`;
}

/** Counts up from the previous value (or 0) so numbers "tick" on load and on refresh. */
function useCountUp(target: number, ms = 900): number {
  const [value, setValue] = useState(0);
  const prev = useRef(0);
  useEffect(() => {
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      prev.current = target;
      setValue(target);
      return undefined;
    }
    const from = prev.current;
    const t0 = performance.now();
    let raf = 0;
    const tick = (t: number) => {
      const p = Math.min(1, (t - t0) / ms);
      const eased = 1 - Math.pow(1 - p, 3);
      setValue(from + (target - from) * eased);
      if (p < 1) raf = requestAnimationFrame(tick);
      else prev.current = target;
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [target, ms]);
  return value;
}

function Num({ value, fmt = fmtTok }: { value: number; fmt?: (n: number) => string }) {
  return <>{fmt(useCountUp(value))}</>;
}

function AlertIcon({ level }: { level: GatewayAlert['level'] }) {
  if (level === 'danger') return <ShieldAlert size={16} />;
  if (level === 'warn') return <AlertTriangle size={16} />;
  return <Info size={16} />;
}

/* ------------------------------------------------------------------ */
/* animated ring gauge                                                 */
/* ------------------------------------------------------------------ */

function Ring({
  pct,
  level,
  size = 200,
  stroke = 14,
  ticks = false,
  children,
}: {
  pct: number;
  level: QuotaLevel;
  size?: number;
  stroke?: number;
  ticks?: boolean;
  children?: ReactNode;
}) {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const id = requestAnimationFrame(() => setReady(true));
    return () => cancelAnimationFrame(id);
  }, []);

  const c = size / 2;
  const r = c - stroke / 2 - 6;
  const circ = 2 * Math.PI * r;
  const shown = ready ? Math.min(100, Math.max(0, pct)) : 0;
  const tick = (p: number) => {
    const a = (p / 100) * 2 * Math.PI - Math.PI / 2;
    const r1 = r - stroke / 2 - 3;
    const r2 = r + stroke / 2 + 3;
    return { x1: c + r1 * Math.cos(a), y1: c + r1 * Math.sin(a), x2: c + r2 * Math.cos(a), y2: c + r2 * Math.sin(a) };
  };

  return (
    <div className={`gx-ring lv-${level}`} style={{ width: size, height: size }}>
      <svg viewBox={`0 0 ${size} ${size}`} width={size} height={size} aria-hidden="true">
        <circle className="gx-ring-track" cx={c} cy={c} r={r} strokeWidth={stroke} fill="none" />
        <circle
          className="gx-ring-fill"
          cx={c}
          cy={c}
          r={r}
          strokeWidth={stroke}
          fill="none"
          strokeLinecap="round"
          strokeDasharray={circ}
          strokeDashoffset={circ * (1 - shown / 100)}
          transform={`rotate(-90 ${c} ${c})`}
        />
        {ticks && (
          <>
            <line className="gx-tick" {...tick(80)} />
            <line className="gx-tick hard" {...tick(95)} />
          </>
        )}
      </svg>
      <div className="gx-ring-center">{children}</div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* route flow                                                          */
/* ------------------------------------------------------------------ */

function Wire({ label, on }: { label?: string; on: boolean }) {
  return (
    <div className={`gx-wire ${on ? 'on' : ''}`} aria-hidden="true">
      {label && <span className="gx-wire-label">{label}</span>}
      <b />
      <b />
      <b />
    </div>
  );
}

function FlowNode({
  role,
  node,
  emptyText,
}: {
  role: string;
  node: GatewayRouteNode | null;
  emptyText: string;
}) {
  if (!node) {
    return (
      <div className="gx-node empty">
        <span className="gx-node-role">{role}</span>
        <strong>未配置</strong>
        <small>{emptyText}</small>
      </div>
    );
  }
  const active = node.calls > 0;
  return (
    <div className={`gx-node ${active ? 'live' : ''} ${node.key_ready ? '' : 'nokey'}`}>
      <span className="gx-node-role">
        {role}
        <i>{!node.key_ready ? '不可用' : active ? '运行中' : '待命'}</i>
      </span>
      <strong>{node.provider}</strong>
      <em>{node.model}</em>
      <span className={`gx-key ${node.key_ready ? 'ok' : 'bad'}`}>
        <KeyRound size={11} />
        {node.key_ready ? 'Key 已就绪' : 'Key 未配置'}
      </span>
      {active ? (
        <div className="gx-node-stats">
          <div
            className={`gx-meter ${(node.success_rate ?? 100) < 60 ? 'bad' : (node.success_rate ?? 100) < 90 ? 'low' : ''}`}
            title={`成功率 ${node.success_rate ?? '—'}%`}
          >
            <span style={{ width: `${node.success_rate ?? 0}%` }} />
          </div>
          <small>
            {node.calls} 次 · {node.success_rate ?? '—'}% · {fmtLatency(node.avg_latency_ms)}
          </small>
        </div>
      ) : (
        <small>本月无调用</small>
      )}
    </div>
  );
}

function RouteLane({ route }: { route: GatewayRoute }) {
  return (
    <div className="gx-lane">
      <div className="gx-lane-head">
        <div>
          <strong>{TIER_LABEL[route.tier] || route.tier}</strong>
          <span className="muted">{route.purpose}</span>
        </div>
        <div className="gx-lane-stats">
          <span>{route.stats.calls} 次调用</span>
          <span>{fmtTok(route.stats.tokens)} tokens</span>
        </div>
      </div>
      <div className="gx-flow">
        <div className="gx-endpoint">
          <Route size={15} />
          <span>Agent 请求</span>
        </div>
        <Wire on={(route.primary?.calls ?? 0) > 0} />
        <FlowNode role="主模型" node={route.primary} emptyText="请在 .env 配置主模型" />
        <Wire label="失败 / 超时" on={(route.fallback?.calls ?? 0) > 0} />
        <FlowNode role="备用容灾" node={route.fallback} emptyText="无自动降级，主模型故障会直接失败" />
        <Wire label="仍失败" on={false} />
        <div className="gx-endpoint end">
          <XCircle size={15} />
          <span>明确报错</span>
          <small>不生成假内容</small>
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* usage chart (SVG area + line, hover tooltip)                        */
/* ------------------------------------------------------------------ */

const CW = 640;
const CH = 240;
const PAD = { l: 10, r: 10, t: 18, b: 28 };

function smoothPath(pts: [number, number][]): string {
  if (pts.length === 0) return '';
  let d = `M${pts[0][0].toFixed(1)},${pts[0][1].toFixed(1)}`;
  for (let i = 1; i < pts.length; i += 1) {
    const [x0, y0] = pts[i - 1];
    const [x1, y1] = pts[i];
    const cx = ((x0 + x1) / 2).toFixed(1);
    d += ` C${cx},${y0.toFixed(1)} ${cx},${y1.toFixed(1)} ${x1.toFixed(1)},${y1.toFixed(1)}`;
  }
  return d;
}

type Metric = 'tokens' | 'calls';

function UsageChart({ series }: { series: GatewayOverview['series'] }) {
  const [metric, setMetric] = useState<Metric>('tokens');
  const [hover, setHover] = useState<number | null>(null);

  const n = series.length;
  const values = series.map((d) => d[metric]);
  const max = Math.max(1, ...values) * 1.12;
  const total = values.reduce((a, b) => a + b, 0);
  const peak = values.reduce((best, v, i) => (v > values[best] ? i : best), 0);

  const xAt = (i: number) => PAD.l + (n <= 1 ? (CW - PAD.l - PAD.r) / 2 : (i * (CW - PAD.l - PAD.r)) / (n - 1));
  const yAt = (v: number) => PAD.t + (1 - v / max) * (CH - PAD.t - PAD.b);
  const pts: [number, number][] = values.map((v, i) => [xAt(i), yAt(v)]);
  const line = smoothPath(pts);
  const base = CH - PAD.b;
  const area = pts.length ? `${line} L${pts[pts.length - 1][0].toFixed(1)},${base} L${pts[0][0].toFixed(1)},${base} Z` : '';

  const onMove = (e: MouseEvent<HTMLDivElement>) => {
    if (n < 2) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const ratio = (e.clientX - rect.left) / rect.width;
    const idx = Math.round(((ratio * CW - PAD.l) / (CW - PAD.l - PAD.r)) * (n - 1));
    setHover(Math.min(n - 1, Math.max(0, idx)));
  };

  const active = hover ?? peak;
  const d = series[active];
  const fmt = (v: number) => (metric === 'tokens' ? fmtTok(v) : String(v));

  return (
    <section className="gx-card gx-rise" style={cssVars({ '--i': 4 })}>
      <div className="gx-card-head">
        <div>
          <h3>近 14 天用量趋势</h3>
          <span className="muted">全集团 · 红点表示当天有失败调用 · 鼠标移动查看每天详情</span>
        </div>
        <div className="gx-toggle" role="tablist" aria-label="切换指标">
          {(['tokens', 'calls'] as Metric[]).map((m) => (
            <button
              key={m}
              type="button"
              role="tab"
              aria-selected={metric === m}
              className={metric === m ? 'active' : ''}
              onClick={() => setMetric(m)}
            >
              {m === 'tokens' ? 'Token' : '调用次数'}
            </button>
          ))}
        </div>
      </div>

      {total > 0 && (
      <div className="gx-chart-readout">
        <div>
          <span className="muted">
            {hover === null ? '峰值日' : '当日'} · {d?.date.slice(5)}
          </span>
          <strong>{d ? fmt(d[metric]) : '—'}</strong>
        </div>
        <div>
          <span className="muted">14 天合计</span>
          <strong>{fmt(total)}</strong>
        </div>
        <div>
          <span className="muted">当日失败</span>
          <strong className={d && d.failed > 0 ? 'bad' : ''}>{d ? d.failed : 0}</strong>
        </div>
      </div>
      )}

      <div
        className={`gx-chart-box ${total === 0 ? 'empty' : ''}`}
        onMouseMove={total > 0 ? onMove : undefined}
        onMouseLeave={() => setHover(null)}
        role="img"
        aria-label={`近14天${metric === 'tokens' ? 'Token' : '调用次数'}趋势图`}
      >
        <svg viewBox={`0 0 ${CW} ${CH}`}>
          <defs>
            <linearGradient id="gx-area" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="var(--accent)" stopOpacity="0.42" />
              <stop offset="100%" stopColor="var(--accent)" stopOpacity="0" />
            </linearGradient>
          </defs>
          {[0, 1, 2, 3].map((g) => {
            const y = PAD.t + (g * (CH - PAD.t - PAD.b)) / 3;
            return <line key={g} className="gx-grid" x1={PAD.l} x2={CW - PAD.r} y1={y} y2={y} />;
          })}
          {area && <path key={`a-${metric}`} className="gx-area" d={area} fill="url(#gx-area)" />}
          {line && <path key={`l-${metric}`} className="gx-line" d={line} pathLength={1} fill="none" />}
          {series.map((s, i) =>
            i % 2 === 0 || i === n - 1 ? (
              <text key={s.date} className="gx-axis" x={xAt(i)} y={CH - 8} textAnchor="middle">
                {s.date.slice(5)}
              </text>
            ) : null
          )}
          {series.map((s, i) =>
            s.failed > 0 ? <circle key={`f-${s.date}`} className="gx-fail" cx={xAt(i)} cy={base + 1} r={3.5} /> : null
          )}
          {total > 0 && pts[active] && (
            <g className="gx-cursor">
              <line x1={pts[active][0]} x2={pts[active][0]} y1={PAD.t} y2={base} />
              <circle cx={pts[active][0]} cy={pts[active][1]} r={5} />
            </g>
          )}
        </svg>
        {total === 0 && (
          <div className="gx-chart-empty">
            <Gauge size={22} />
            <strong>近 14 天还没有用量</strong>
            <span>执行一次优化任务后，这里会画出每天的消耗曲线。</span>
          </div>
        )}
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ */
/* main                                                                */
/* ------------------------------------------------------------------ */

export default function GatewayPanel({ project }: { project: GeoProject }) {
  const [data, setData] = useState<GatewayOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [auto, setAuto] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      setData(await api.gatewayOverview(project.id));
    } catch (e) {
      setError(e instanceof Error ? e.message : '加载模型网关信息失败');
    } finally {
      setLoading(false);
    }
  }, [project.id]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!auto) return undefined;
    const id = window.setInterval(() => void load(), 30000);
    return () => window.clearInterval(id);
  }, [auto, load]);

  const maxLat = useMemo(() => Math.max(1, ...(data?.by_model.map((m) => m.avg_latency_ms ?? 0) ?? [1])), [data]);

  if (loading && !data) {
    return (
      <div className="gx" aria-busy="true">
        <div className="gx-skel hero" />
        <div className="gx-skel" />
        <div className="gx-skel" />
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
  if (!data) return null;

  const q = data.quota;
  const projectShare =
    q.log_tokens_this_month > 0 ? Math.round((q.project_tokens_this_month / q.log_tokens_this_month) * 100) : 0;
  const projPct = q.token_quota > 0 ? (q.projected_month_tokens / q.token_quota) * 100 : 0;
  const willRunOut = q.days_left_at_pace !== null && q.days_left_at_pace < q.days_left_in_month;
  const sr = data.totals.success_rate;

  const health: 'ok' | 'warn' | 'danger' =
    q.token_level === 'blown' || q.token_level === 'critical' || (sr !== null && sr < 80)
      ? 'danger'
      : q.token_level === 'warn' || willRunOut || (sr !== null && sr < 95)
        ? 'warn'
        : 'ok';
  const idle = data.totals.calls === 0;
  const headline = idle
    ? '网关已就绪，本月还没有调用'
    : { ok: '网关运行正常', warn: '网关可用，但需要留意', danger: '网关需要立即处理' }[health];
  const updated = new Date(data.generated_at).toLocaleTimeString('zh-CN', { hour12: false });
  const modelTotal = data.by_model.reduce((a, m) => a + m.tokens, 0);

  return (
    <div className="gx">
      {/* ===== live status strip ===== */}
      <div className={`gx-live ${health}`}>
        <span className="gx-pulse" aria-hidden="true" />
        <div className="gx-live-text">
          <strong>{headline}</strong>
          <span>
            {idle
              ? '执行第一个优化任务后，这里会开始显示用量和成功率。'
              : `本月 ${data.totals.calls} 次调用 · 成功率 ${sr ?? '—'}%`}
            {!idle && q.days_left_at_pace !== null && ` · 按当前速度约 ${q.days_left_at_pace} 天后用尽额度`}
          </span>
        </div>
        <div className="gx-live-actions">
          <span className="muted">更新于 {updated}</span>
          <label className="gx-switch">
            <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} />
            <span aria-hidden="true" />
            每 30 秒自动刷新
          </label>
          <button type="button" className="btn dq-btn" onClick={() => void load()} disabled={loading}>
            <RefreshCw size={13} className={loading ? 'dq-spin' : ''} />
            刷新
          </button>
        </div>
      </div>

      {/* ===== quota hero ===== */}
      <section className="gx-card gx-hero gx-rise" style={cssVars({ '--i': 0 })}>
        <div className="gx-aurora" aria-hidden="true" />
        <div className="gx-hero-grid">
          <div className="gx-hero-ring">
            <Ring pct={q.token_pct} level={q.token_level} size={220} stroke={16} ticks>
              <span className="gx-ring-cap">本月已用</span>
              <strong className="gx-ring-num">
                <Num value={q.token_pct} fmt={(n) => `${Math.round(n)}%`} />
              </strong>
              <span className={`gx-level lv-${q.token_level}`}>{LEVEL_LABEL[q.token_level]}</span>
            </Ring>
          </div>

          <div className="gx-hero-main">
            <div className="gx-hero-title">
              <h3>Token 额度</h3>
              <span className="muted">额度按集团共享；达到上限后网关会熔断，所有模型调用将被拒绝。</span>
            </div>
            <div className="gx-big">
              <strong>
                <Num value={q.token_used} />
              </strong>
              <span>/ {fmtTok(q.token_quota)} tokens</span>
            </div>

            <div className="gx-pace" aria-label="月底预测">
              <div className="gx-pace-track">
                <div className={`gx-pace-used lv-${q.token_level}`} style={{ width: `${Math.min(100, q.token_pct)}%` }} />
                <span className="gx-pace-mark warn" style={{ left: '80%' }} title="80% 预警线" />
                <span className="gx-pace-mark hard" style={{ left: '95%' }} title="95% 危险线" />
                <span
                  className={`gx-pace-proj ${projPct > 100 ? 'over' : ''}`}
                  style={{ left: `${Math.min(100, projPct)}%` }}
                  title="按当前速度的月底预计用量"
                />
              </div>
              <div className="gx-pace-legend">
                <span>
                  <i className="dot used" /> 已用
                </span>
                <span>
                  <i className="dot proj" /> 月底预计 {fmtTok(q.projected_month_tokens)}
                  {projPct > 100 && <b>（预计超出 {Math.round(projPct - 100)}%）</b>}
                </span>
              </div>
            </div>

            <div className="gx-kpis">
              <div className="gx-kpi">
                <Coins size={16} />
                <span>剩余额度</span>
                <strong>
                  <Num value={q.token_remaining} />
                </strong>
              </div>
              <div className="gx-kpi">
                <Activity size={16} />
                <span>日均消耗</span>
                <strong>
                  <Num value={q.daily_avg_tokens} />
                </strong>
              </div>
              <div className="gx-kpi">
                <TrendingUp size={16} />
                <span>本月预计</span>
                <strong>
                  <Num value={q.projected_month_tokens} />
                </strong>
              </div>
              <div className={`gx-kpi ${willRunOut ? 'bad' : ''}`}>
                <Hourglass size={16} />
                <span>按此速度</span>
                <strong>{q.days_left_at_pace === null ? '无消耗' : `${q.days_left_at_pace} 天`}</strong>
              </div>
            </div>
          </div>

          <div className="gx-hero-side">
            <div className="gx-mini">
              <Ring pct={q.probe_pct} level={q.probe_level} size={84} stroke={9}>
                <strong className="gx-mini-pct">
                  <Num value={q.probe_pct} fmt={(n) => `${Math.round(n)}%`} />
                </strong>
              </Ring>
              <div>
                <span className="gx-label">监测探针额度</span>
                <strong>
                  {q.probe_used.toLocaleString()} <small>/ {q.probe_quota.toLocaleString()} 条</small>
                </strong>
                <span className={`gx-level lv-${q.probe_level}`}>{LEVEL_LABEL[q.probe_level]}</span>
              </div>
            </div>
            <div className="gx-mini">
              <Ring pct={projectShare} level="ok" size={84} stroke={9}>
                <strong className="gx-mini-pct">
                  <Num value={projectShare} fmt={(n) => `${Math.round(n)}%`} />
                </strong>
              </Ring>
              <div>
                <span className="gx-label">本项目占比</span>
                <strong>
                  {fmtTok(q.project_tokens_this_month)} <small>tokens</small>
                </strong>
                <span className="muted gx-note">占本月全集团调用</span>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ===== alerts ===== */}
      {data.alerts.length > 0 && (
        <section className="gx-card gx-rise" style={cssVars({ '--i': 1 })}>
          <div className="gx-card-head">
            <h3>需要留意</h3>
            <span className="gx-count">{data.alerts.length} 项</span>
          </div>
          <ul className="gx-alerts">
            {data.alerts.map((a, i) => (
              <li key={i} className={`gx-alert ${a.level}`} style={cssVars({ '--d': `${i * 70}ms` })}>
                <AlertIcon level={a.level} />
                <div>
                  <strong>{a.title}</strong>
                  <span>{a.detail}</span>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      {/* ===== routing ===== */}
      <section className="gx-card gx-rise" style={cssVars({ '--i': 2 })}>
        <div className="gx-card-head">
          <div>
            <h3>模型路由 · 实时链路</h3>
            <span className="muted">
              每次调用先走主模型，失败或超时自动切到备用；两者都失败则明确报错，不会编造内容。流动的光点表示本月有真实流量经过。
            </span>
          </div>
        </div>
        <div className="gx-lanes">
          {data.routes.map((r) => (
            <RouteLane key={r.tier} route={r} />
          ))}
        </div>
      </section>

      {/* ===== usage chart ===== */}
      <UsageChart series={data.series} />

      {/* ===== by model ===== */}
      <section className="gx-card gx-rise" style={cssVars({ '--i': 5 })}>
        <div className="gx-card-head">
          <div>
            <h3>本月按模型 / 用途</h3>
            <span className="muted">
              共 {data.totals.calls} 次 · 成功率 {sr ?? '—'}% · 平均 {fmtLatency(data.totals.avg_latency_ms)}
            </span>
          </div>
        </div>
        {data.by_model.length === 0 ? (
          <div className="gx-empty">
            <Gauge size={22} />
            <strong>本月还没有模型调用</strong>
            <span>执行一次优化任务后，这里会出现真实用量。</span>
          </div>
        ) : (
          <>
            <div className="gx-share" role="img" aria-label="各模型 Token 占比">
              {data.by_model.map((m, i) => (
                <span
                  key={`${m.provider}/${m.model}`}
                  style={{
                    ...cssVars({ '--d': `${i * 90}ms` }),
                    flexGrow: Math.max(m.tokens, 1),
                    background: SHARE_COLORS[i % SHARE_COLORS.length],
                  }}
                  title={`${m.provider} ${m.model} · ${fmtTok(m.tokens)} tokens`}
                />
              ))}
            </div>
            <div className="table-scroll">
              <table className="gx-table">
                <thead>
                  <tr>
                    <th>模型</th>
                    <th>占比</th>
                    <th>调用</th>
                    <th>成功率</th>
                    <th>Tokens</th>
                    <th>平均耗时</th>
                  </tr>
                </thead>
                <tbody>
                  {data.by_model.map((m, i) => (
                    <tr key={`${m.provider}/${m.model}`}>
                      <td>
                        <i className="gx-swatch" style={{ background: SHARE_COLORS[i % SHARE_COLORS.length] }} />
                        <Server size={12} /> {m.provider} <em>{m.model}</em>
                      </td>
                      <td>{modelTotal > 0 ? Math.round((m.tokens / modelTotal) * 100) : 0}%</td>
                      <td>{m.calls}</td>
                      <td>{m.success_rate ?? '—'}%</td>
                      <td>{fmtTok(m.tokens)}</td>
                      <td>
                        <span className="gx-lat">
                          <span className="gx-lat-bar">
                            <span style={{ width: `${((m.avg_latency_ms ?? 0) / maxLat) * 100}%` }} />
                          </span>
                          {fmtLatency(m.avg_latency_ms)}
                        </span>
                      </td>
                    </tr>
                  ))}
                  {data.by_operation.length > 0 && (
                    <tr className="gx-subhead">
                      <td colSpan={6}>按用途</td>
                    </tr>
                  )}
                  {data.by_operation.map((o) => (
                    <tr key={o.operation}>
                      <td>{OP_LABEL[o.operation] || o.operation}</td>
                      <td>—</td>
                      <td>{o.calls}</td>
                      <td>{o.success_rate ?? '—'}%</td>
                      <td>{fmtTok(o.tokens)}</td>
                      <td>{fmtLatency(o.avg_latency_ms)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </section>

      {/* ===== recent calls ===== */}
      <section className="gx-card gx-rise" style={cssVars({ '--i': 6 })}>
        <div className="gx-card-head">
          <div>
            <h3>本项目最近调用</h3>
            <span className="muted">每次网关调用都会记账，失败也会记录原因</span>
          </div>
        </div>
        {data.recent_calls.length === 0 ? (
          <div className="gx-empty">
            <Gauge size={22} />
            <strong>本项目还没有模型调用记录</strong>
            <span>每次调用都会按时间顺序出现在这里。</span>
          </div>
        ) : (
          <ol className="gx-feed">
            {data.recent_calls.map((c, i) => {
              const ok = c.outcome === 'ok';
              return (
                <li key={c.id} className={ok ? 'ok' : 'bad'} style={cssVars({ '--d': `${Math.min(i, 12) * 45}ms` })}>
                  <span className="gx-feed-icon">{ok ? <CheckCircle2 size={15} /> : <XCircle size={15} />}</span>
                  <div className="gx-feed-main">
                    <strong>
                      {OP_LABEL[c.operation] || c.operation}
                      <span className={`dq-pill ${ok ? 'good' : 'danger'}`}>
                        {ok ? '成功' : c.outcome === 'timeout' ? '超时' : '失败'}
                      </span>
                    </strong>
                    <small>
                      {TIER_LABEL[c.tier]?.split(' ')[0] || c.tier} · {c.provider} <em>{c.model}</em>
                    </small>
                    {c.error_message && <div className="gx-err">{c.error_message}</div>}
                  </div>
                  <div className="gx-feed-meta">
                    <span>{c.tokens === null ? '—' : `${c.tokens.toLocaleString()} tokens`}</span>
                    <span>{fmtLatency(c.latency_ms)}</span>
                    <time>{relTime(c.created_at)}</time>
                  </div>
                </li>
              );
            })}
          </ol>
        )}
      </section>
    </div>
  );
}
