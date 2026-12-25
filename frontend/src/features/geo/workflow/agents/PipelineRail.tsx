import { Fragment, useEffect, useState } from 'react';
import { Pause, Play, RotateCcw } from 'lucide-react';
import { api } from '../../../../api/client';
import type { AgentProfile, AgentRecentRun, AgentTrace } from '../../../../api/types';
import Mascot from './Mascot';

const STATUS_LABEL: Record<string, string> = {
  done: '完成',
  warn: '警告',
  blocked: '被阻断',
  failed: '失败',
  idle: '未到达',
  current: '待人工',
  running: '进行中',
  pending: '待处理',
};
const STEP_MS = 1400;

function fmtMs(ms: number | null): string {
  if (ms === null) return '—';
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${ms} ms`;
}

function relTime(iso: string | null): string {
  if (!iso) return '';
  const m = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 60000));
  if (m < 1) return '刚刚';
  if (m < 60) return `${m} 分钟前`;
  const h = Math.floor(m / 60);
  return h < 24 ? `${h} 小时前` : `${Math.floor(h / 24)} 天前`;
}

interface Props {
  projectId: string;
  agents: AgentProfile[];
  selectedId: string;
  recentRuns: AgentRecentRun[];
  onSelect: (id: string) => void;
}

export default function PipelineRail({ projectId, agents, selectedId, recentRuns, onSelect }: Props) {
  const [runId, setRunId] = useState('');
  const [trace, setTrace] = useState<AgentTrace | null>(null);
  const [idx, setIdx] = useState(0); // number of steps already revealed
  const [playing, setPlaying] = useState(false);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState('');

  useEffect(() => {
    // Default to the latest run that actually travelled somewhere, not a task that is still queued.
    const travelled = (r: AgentRecentRun) => r.steps.filter((s) => s.status !== 'idle').length;
    const best = recentRuns.find((r) => travelled(r) >= 3) ?? recentRuns[0];
    setRunId((prev) => (prev && recentRuns.some((r) => r.task_id === prev) ? prev : best?.task_id || ''));
  }, [recentRuns]);

  const steps = trace?.steps ?? [];
  const current = steps[idx];
  const finished = !!trace && (idx >= steps.length || current?.status === 'idle');

  useEffect(() => {
    if (!playing || !trace || finished) {
      if (finished) setPlaying(false);
      return;
    }
    const t = window.setTimeout(() => setIdx((i) => i + 1), STEP_MS);
    return () => window.clearTimeout(t);
  }, [playing, trace, idx, finished]);

  const start = async () => {
    if (!runId) return;
    setLoading(true);
    setErr('');
    try {
      const data = await api.agentTaskTrace(projectId, runId);
      setTrace(data);
      setIdx(0);
      setPlaying(true);
    } catch (e) {
      setErr(e instanceof Error ? e.message : '读取任务回放失败');
    } finally {
      setLoading(false);
    }
  };

  const stop = () => {
    setPlaying(false);
    setTrace(null);
    setIdx(0);
  };

  const nodeState = (i: number): string => {
    if (!trace) return '';
    if (i < idx) return `st-${steps[i]?.status ?? 'idle'}`;
    if (i === idx && !finished) return 'st-running';
    return 'st-waiting';
  };

  return (
    <div className="agp">
      <div className="agp-rail" role="tablist" aria-label="Agent 流水线">
        {agents.map((a, i) => {
          const state = nodeState(i);
          return (
            <Fragment key={a.id}>
              {i > 0 && (
                <div
                  className={`agp-link${trace && idx === i && !finished ? ' flow' : ''}${trace && idx > i - 1 ? ' passed' : ''}`}
                  aria-hidden
                  style={{ '--c1': agents[i - 1].accent, '--c2': a.accent } as React.CSSProperties}
                >
                  <span className="agp-track" />
                  <span className="agp-packet" />
                  <span className="agp-count" title="经过该步骤的任务数">
                    {a.stats.tasks_reached}
                  </span>
                </div>
              )}
              <button
                type="button"
                role="tab"
                aria-selected={a.id === selectedId}
                className={`agp-node ${a.id === selectedId ? 'active' : ''} ${state}`}
                style={{ '--c': a.accent } as React.CSSProperties}
                onClick={() => onSelect(a.id)}
              >
                <Mascot kind={a.mascot} accent={a.accent} health={a.health} size={72} active={a.id === selectedId || state === 'st-running'} />
                <span className="agp-step">第 {a.step} 步</span>
                <strong>{a.name}</strong>
                <span className="agp-code">{a.codename}</span>
                <span className="agp-stat">
                  {a.stats.runs > 0
                    ? `${a.stats.runs} 次 · ${a.stats.success_rate === null ? '—' : `${a.stats.success_rate}%`}`
                    : '尚未运行'}
                </span>
              </button>
            </Fragment>
          );
        })}
      </div>

      <div className="agp-replay">
        {recentRuns.length === 0 ? (
          <span className="muted">还没有运行记录。执行一次优化任务后，这里可以逐步回放它是怎么穿过五位 Agent 的。</span>
        ) : (
          <>
            <label className="agp-select">
              <span className="muted">回放任务</span>
              <select value={runId} onChange={(e) => setRunId(e.target.value)} disabled={playing}>
                {recentRuns.map((r) => (
                  <option key={r.task_id} value={r.task_id}>
                    {(r.question_text || r.task_id).slice(0, 26)} · {relTime(r.created_at)}
                  </option>
                ))}
              </select>
            </label>
            {!trace ? (
              <button type="button" className="btn primary dq-btn" onClick={() => void start()} disabled={loading || !runId}>
                <Play size={13} />
                {loading ? '读取中...' : '回放这次任务'}
              </button>
            ) : (
              <>
                <button type="button" className="btn dq-btn" onClick={() => (finished ? void start() : setPlaying((p) => !p))}>
                  {finished ? <RotateCcw size={13} /> : playing ? <Pause size={13} /> : <Play size={13} />}
                  {finished ? '重播' : playing ? '暂停' : '继续'}
                </button>
                <button type="button" className="btn dq-btn" onClick={stop}>
                  退出回放
                </button>
              </>
            )}
          </>
        )}
      </div>
      {err && <div className="alert error">{err}</div>}

      {trace && (
        <div className={`agp-caption${finished ? ' end' : ''}`} aria-live="polite">
          {!finished && current ? (
            <>
              <strong>
                第 {current.step} 步 · {current.agent_name}
              </strong>
              <span className="muted">正在处理…</span>
            </>
          ) : (
            <>
              <strong>{current?.status === 'idle' ? `流程在第 ${current.step} 步之前停止` : '流程走完'}</strong>
              <span className="muted">
                总耗时 {fmtMs(trace.total_ms || null)} · {trace.total_tokens.toLocaleString()} tokens · 状态 {trace.status}
              </span>
            </>
          )}
          <ol className="agp-trace">
            {steps.slice(0, Math.min(idx, steps.length)).map((s) =>
              s.status === 'idle' ? null : (
                <li key={s.step} className={`st-${s.status}`}>
                  <span className="agp-trace-name">{s.agent_name}</span>
                  <span className="agp-trace-badge">{STATUS_LABEL[s.status] ?? s.status}</span>
                  <span className="agp-trace-sum">{s.summary}</span>
                  <span className="agp-trace-ms">
                    {fmtMs(s.duration_ms)}
                    {s.tokens > 0 ? ` · ${s.tokens} tk` : ''}
                  </span>
                </li>
              )
            )}
          </ol>
        </div>
      )}
    </div>
  );
}
