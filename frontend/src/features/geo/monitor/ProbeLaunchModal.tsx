import { useEffect, useState } from 'react';
import { AlertTriangle, Play, ShieldCheck } from 'lucide-react';
import { api } from '../../../api/client';
import type {
  EstimateCostResponse,
  GeoBatchItem,
  GeoProject,
  MonitorPlatformInfo,
} from '../../../api/types';
import { ModalDialog } from '../../../shared/geoComponents';
import { useGeoStore } from '../../../shared/geoStore';

export type ProbeScopePreset = 'selected' | 'current_filter' | 'benchmark' | 'recent_7d' | 'all_canonical';

const EMPTY_IDS: string[] = [];

export interface ActiveFilterSnapshot {
  label: string;
  pool?: string;
  service_line?: string;
  intent?: string;
  source_batch?: string;
  query_type?: string;
  q?: string;
  recent_days?: number;
}

export default function ProbeLaunchModal({
  project,
  platforms,
  selectedQuestionIds = EMPTY_IDS,
  currentFilter,
  defaultScope,
  onClose,
  onLaunched,
}: {
  project: GeoProject;
  platforms: MonitorPlatformInfo[];
  selectedQuestionIds?: string[];
  currentFilter?: ActiveFilterSnapshot;
  defaultScope?: ProbeScopePreset;
  onClose: () => void;
  onLaunched: (batch: GeoBatchItem) => void;
}) {
  const { notify } = useGeoStore();
  const initialScope: ProbeScopePreset =
    defaultScope ||
    (selectedQuestionIds.length > 0
      ? 'selected'
      : currentFilter
        ? 'current_filter'
        : 'benchmark');

  const [scope, setScope] = useState<ProbeScopePreset>(initialScope);
  const [pickedPlatforms, setPickedPlatforms] = useState<string[]>(() => {
    const cfg = platforms.filter((p) => p.configured).map((p) => p.id);
    return cfg.length ? [cfg[0]] : [platforms[0]?.id || 'zhipu'];
  });
  const [estimate, setEstimate] = useState<EstimateCostResponse | null>(null);
  const [estimating, setEstimating] = useState(false);
  const [launching, setLaunching] = useState(false);
  const [error, setError] = useState('');

  const pickedPlatformsKey = pickedPlatforms.join(',');
  const selectedIdsKey = selectedQuestionIds.join(',');
  const currentFilterKey = currentFilter ? JSON.stringify(currentFilter) : '';

  useEffect(() => {
    if (!pickedPlatforms.length) {
      setEstimate(null);
      return;
    }
    let cancelled = false;
    const run = async () => {
      setEstimating(true);
      setError('');
      try {
        const payload =
          scope === 'selected'
            ? { platforms: pickedPlatforms, question_ids: selectedQuestionIds }
            : scope === 'current_filter' && currentFilter
              ? {
                  platforms: pickedPlatforms,
                  pool: currentFilter.pool,
                  service_line: currentFilter.service_line,
                  intent: currentFilter.intent,
                  source_batch: currentFilter.source_batch,
                  query_type: currentFilter.query_type,
                  q: currentFilter.q,
                  recent_days: currentFilter.recent_days,
                  only_canonical: true,
                }
              : scope === 'benchmark'
                ? { platforms: pickedPlatforms, pool: 'benchmark', only_canonical: true }
                : scope === 'recent_7d'
                  ? { platforms: pickedPlatforms, pool: 'all_active', recent_days: 7, only_canonical: true }
                  : { platforms: pickedPlatforms, pool: 'all_active', only_canonical: true };

        const res = await api.estimateProbeCost(project.id, payload);
        if (!cancelled) setEstimate(res);
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : '预算测算失败');
      } finally {
        if (!cancelled) setEstimating(false);
      }
    };
    void run();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project.id, scope, pickedPlatformsKey, selectedIdsKey, currentFilterKey]);

  const togglePlatform = (pid: string) => {
    setPickedPlatforms((prev) =>
      prev.includes(pid) ? prev.filter((x) => x !== pid) : [...prev, pid]
    );
  };

  const handleLaunch = async () => {
    if (!estimate || estimate.question_count === 0 || estimate.will_exceed_quota) return;
    setLaunching(true);
    setError('');
    try {
      const batch = await api.runOnlineBatchAsync(project.id, {
        platforms: pickedPlatforms,
        question_ids: estimate.matched_question_ids,
      });
      notify(`已提交异步在线监测（${estimate.question_count} 题 × ${pickedPlatforms.length} 平台），后台实时执行中`);
      onLaunched(batch);
    } catch (err) {
      setError(err instanceof Error ? err.message : '发起在线监测失败');
    } finally {
      setLaunching(false);
    }
  };

  return (
    <ModalDialog
      title="发起双轨在线监测 · 精准圈题与额度校验"
      subtitle="只探测标准代表问法（折叠变体不重复扣费）；失败样本不计入可见度分母且不扣减月额度"
      onClose={onClose}
    >
      <div className="stack">
        {error && <div className="error-box">{error}</div>}

        <div className="field">
          <label>1. 选择本次监测题目范围</label>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            {selectedQuestionIds.length > 0 && (
              <button
                type="button"
                className={`btn ${scope === 'selected' ? 'primary' : ''}`}
                onClick={() => setScope('selected')}
              >
                当前勾选 ({selectedQuestionIds.length} 题)
              </button>
            )}
            {currentFilter && (
              <button
                type="button"
                className={`btn ${scope === 'current_filter' ? 'primary' : ''}`}
                onClick={() => setScope('current_filter')}
              >
                当前筛选：{currentFilter.label}
              </button>
            )}
            <button
              type="button"
              className={`btn ${scope === 'benchmark' ? 'primary' : ''}`}
              onClick={() => setScope('benchmark')}
            >
              核心基准池（推荐）
            </button>
            <button
              type="button"
              className={`btn ${scope === 'recent_7d' ? 'primary' : ''}`}
              onClick={() => setScope('recent_7d')}
            >
              最近 7 天新增
            </button>
            <button
              type="button"
              className={`btn ${scope === 'all_canonical' ? 'primary' : ''}`}
              onClick={() => setScope('all_canonical')}
            >
              全部活跃标准问法
            </button>
          </div>
        </div>

        <div className="field">
          <label>2. 选择探测 AI 平台</label>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            {platforms.map((p) => {
              const checked = pickedPlatforms.includes(p.id);
              return (
                <label
                  key={p.id}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 6,
                    padding: '7px 12px',
                    borderRadius: 10,
                    border: `1px solid ${checked ? 'var(--accent)' : 'var(--border)'}`,
                    background: checked ? 'var(--accent-soft)' : 'var(--surface-elevated)',
                    cursor: 'pointer',
                    fontSize: 12.5,
                  }}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => togglePlatform(p.id)}
                  />
                  <strong>{p.label}</strong>
                  <span className={`mw-pill ${p.configured ? 'good' : 'warn'}`} style={{ fontSize: 10.5 }}>
                    {p.configured ? (p.web_search ? '已配·联网' : '已配') : '未配Key'}
                  </span>
                </label>
              );
            })}
          </div>
        </div>

        {/* Live Cost Estimation Box */}
        <div
          style={{
            padding: '12px 14px',
            minHeight: 58,
            display: 'flex',
            alignItems: 'center',
            borderRadius: 12,
            border: `1px solid ${estimate?.will_exceed_quota ? 'var(--danger)' : 'var(--border-strong)'}`,
            background: estimate?.will_exceed_quota ? 'var(--danger-soft)' : 'var(--accent-soft)',
          }}
        >
          {estimating ? (
            <div className="muted" style={{ fontSize: 12.5 }}>正在实时测算命中题数与额度…</div>
          ) : estimate ? (
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                {estimate.will_exceed_quota ? (
                  <AlertTriangle size={18} color="var(--danger)" />
                ) : (
                  <ShieldCheck size={18} color="var(--good)" />
                )}
                <div>
                  <div style={{ fontWeight: 700, fontSize: 13.5 }}>
                    命中 {estimate.question_count} 题 × {estimate.platform_count} 平台 = 预计最大消耗 {estimate.estimated_probes} 次
                  </div>
                  <div className="muted" style={{ fontSize: 12 }}>
                    当前月剩余额度 {estimate.remaining_quota} / {estimate.monthly_probe_quota} 次
                    {estimate.will_exceed_quota
                      ? '（超出剩余额度，请缩小题目范围或减少平台）'
                      : '（实际仅对返回成功的样本扣费）'}
                  </div>
                </div>
              </div>
            </div>
          ) : (
            <div className="muted" style={{ fontSize: 12.5 }}>请至少选择一个探测平台以测算消耗。</div>
          )}
        </div>

        <div className="form-actions" style={{ justifyContent: 'flex-end' }}>
          <button type="button" className="btn" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn primary"
            disabled={
              launching ||
              estimating ||
              !estimate ||
              estimate.question_count === 0 ||
              estimate.will_exceed_quota
            }
            onClick={handleLaunch}
          >
            <Play size={14} />
            {launching
              ? '正在提交批次…'
              : `确认发起监测（${estimate?.estimated_probes ?? 0} 次）`}
          </button>
        </div>
      </div>
    </ModalDialog>
  );
}
