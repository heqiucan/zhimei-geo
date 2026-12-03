import { useMemo, useState } from 'react';
import { ArrowRight } from 'lucide-react';
import type { BatchTrendItem, GeoObservationItem, GeoProject } from '../../../api/types';

export type DateRangeDays = 7 | 30 | 90;

interface BrandVisibilityTrendCardProps {
  project: GeoProject;
  batches: BatchTrendItem[];
  observations: GeoObservationItem[];
  dateRangeDays: DateRangeDays;
  isDemoData: boolean;
  onGoMonitor: () => void;
}

interface SeriesPoint {
  value: number;
  delta: number | null;
}

interface AnalyticsSeries {
  id: string;
  name: string;
  color: string;
  isBrand: boolean;
  points: SeriesPoint[];
}

const LINE_COLORS = ['#7652E8', '#5B8DEF', '#2FA4A9', '#8E98B3'];

function formatBatchTick(iso: string, index: number, sameDayCounts: Record<string, number>, seenDay: Record<string, number>): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return `批次 ${index + 1}`;
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const dd = String(d.getDate()).padStart(2, '0');
  const dayKey = `${mm}-${dd}`;
  if ((sameDayCounts[dayKey] || 0) > 1) {
    seenDay[dayKey] = (seenDay[dayKey] || 0) + 1;
    return `${dayKey} #${seenDay[dayKey]}`;
  }
  return dayKey;
}

function formatFullTime(iso: string, fallbackIndex: number): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return `批次 ${fallbackIndex + 1}`;
  const yyyy = d.getFullYear();
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const dd = String(d.getDate()).padStart(2, '0');
  const hh = String(d.getHours()).padStart(2, '0');
  const mi = String(d.getMinutes()).padStart(2, '0');
  return `${yyyy}-${mm}-${dd} ${hh}:${mi}（批次 ${fallbackIndex + 1}）`;
}

/**
 * Fritsch-Carlson monotone cubic spline path builder.
 * Produces refined smooth curves that never overshoot [0, 100] bounds.
 */
function buildMonotonePath(coords: { x: number; y: number }[]): string {
  const n = coords.length;
  if (n === 0) return '';
  if (n === 1) return `M ${coords[0].x} ${coords[0].y}`;
  if (n === 2) return `M ${coords[0].x} ${coords[0].y} L ${coords[1].x} ${coords[1].y}`;

  const dx: number[] = [];
  const dy: number[] = [];
  const slopes: number[] = [];
  for (let i = 0; i < n - 1; i += 1) {
    dx.push(coords[i + 1].x - coords[i].x);
    dy.push(coords[i + 1].y - coords[i].y);
    slopes.push(dy[i] / (dx[i] || 1));
  }

  const m: number[] = new Array(n).fill(0);
  m[0] = slopes[0];
  m[n - 1] = slopes[n - 2];
  for (let i = 1; i < n - 1; i += 1) {
    if (slopes[i - 1] * slopes[i] <= 0) {
      m[i] = 0;
    } else {
      m[i] = (slopes[i - 1] + slopes[i]) / 2;
    }
  }

  for (let i = 0; i < n - 1; i += 1) {
    if (Math.abs(slopes[i]) < 1e-6) {
      m[i] = 0;
      m[i + 1] = 0;
    } else {
      const a = m[i] / slopes[i];
      const b = m[i + 1] / slopes[i];
      const h = Math.hypot(a, b);
      if (h > 3) {
        const t = 3 / h;
        m[i] = t * a * slopes[i];
        m[i + 1] = t * b * slopes[i];
      }
    }
  }

  let path = `M ${coords[0].x.toFixed(1)} ${coords[0].y.toFixed(1)}`;
  for (let i = 0; i < n - 1; i += 1) {
    // Tighter 0.22 handle tension keeps curves smooth yet crisp without exaggerated bends
    const segDx = dx[i] * 0.22;
    const c1x = coords[i].x + segDx;
    const c1y = coords[i].y + m[i] * segDx;
    const c2x = coords[i + 1].x - segDx;
    const c2y = coords[i + 1].y - m[i + 1] * segDx;
    path += ` C ${c1x.toFixed(1)} ${c1y.toFixed(1)}, ${c2x.toFixed(1)} ${c2y.toFixed(1)}, ${coords[i + 1].x.toFixed(1)} ${coords[i + 1].y.toFixed(1)}`;
  }
  return path;
}

export default function BrandVisibilityTrendCard({
  project,
  batches,
  observations,
  dateRangeDays,
  isDemoData,
  onGoMonitor,
}: BrandVisibilityTrendCardProps) {
  const [hiddenIds, setHiddenIds] = useState<string[]>([]);
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  // Chronological valid batches inside selected time window
  const validBatches = useMemo(() => {
    return [...batches]
      .filter((b) => b.valid_count > 0 && b.mention_rate !== null)
      .sort((a, b) => new Date(a.created_at).getTime() - new Date(b.created_at).getTime());
  }, [batches]);

  const validObservations = useMemo(
    () => observations.filter((o) => o.status === 'ok'),
    [observations]
  );

  // Build real multi-brand series strictly from real batch & observation data
  const chartModel = useMemo(() => {
    const obsByBatch = new Map<string, GeoObservationItem[]>();
    validObservations.forEach((o) => {
      const list = obsByBatch.get(o.batch_id) || [];
      list.push(o);
      obsByBatch.set(o.batch_id, list);
    });

    const sameDayCounts: Record<string, number> = {};
    validBatches.forEach((b) => {
      const d = new Date(b.created_at);
      if (!Number.isNaN(d.getTime())) {
        const key = `${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
        sameDayCounts[key] = (sameDayCounts[key] || 0) + 1;
      }
    });
    const seenDay: Record<string, number> = {};
    const tickLabels = validBatches.map((b, i) => formatBatchTick(b.created_at, i, sameDayCounts, seenDay));
    const fullLabels = validBatches.map((b, i) => formatFullTime(b.created_at, i));

    // Competitor names ranked by observed hits across current window (max 3 comparison lines)
    const compHitCounter = new Map<string, number>();
    project.competitors.forEach((name) => compHitCounter.set(name, 0));
    validObservations.forEach((o) => {
      o.competitors_found.forEach((name) => {
        compHitCounter.set(name, (compHitCounter.get(name) || 0) + 1);
      });
    });
    const topCompetitors = Array.from(compHitCounter.entries())
      .sort((a, b) => b[1] - a[1])
      .slice(0, 3)
      .map(([name]) => name);

    const makeSeriesPoints = (rawValues: number[]): SeriesPoint[] =>
      rawValues.map((val, idx) => ({
        value: val,
        delta: idx === 0 ? null : Number((val - rawValues[idx - 1]).toFixed(1)),
      }));

    const brandRaw = validBatches.map((b) => {
      const bObs = obsByBatch.get(b.id);
      if (bObs && bObs.length > 0) {
        return Number(((bObs.filter((o) => o.mentioned).length / bObs.length) * 100).toFixed(1));
      }
      return Number((b.mention_rate ?? 0).toFixed(1));
    });

    const series: AnalyticsSeries[] = [
      {
        id: project.brand_name,
        name: project.brand_name,
        color: LINE_COLORS[0],
        isBrand: true,
        points: makeSeriesPoints(brandRaw),
      },
      ...topCompetitors.map((compName, idx) => {
        const compRaw = validBatches.map((b) => {
          const bObs = obsByBatch.get(b.id) || [];
          if (bObs.length === 0) return 0;
          const hits = bObs.filter((o) => o.competitors_found.includes(compName)).length;
          return Number(((hits / bObs.length) * 100).toFixed(1));
        });
        return {
          id: compName,
          name: compName,
          color: LINE_COLORS[(idx + 1) % LINE_COLORS.length],
          isBrand: false,
          points: makeSeriesPoints(compRaw),
        };
      }),
    ];

    return { tickLabels, fullLabels, series };
  }, [validBatches, validObservations, project.brand_name, project.competitors]);

  // Core metric strip values (strictly real)
  const totalValidCount = validObservations.length;
  const brandHitCount = validObservations.filter((o) => o.mentioned).length;
  const currentBrandRate =
    totalValidCount > 0 ? Number(((brandHitCount / totalValidCount) * 100).toFixed(1)) : null;

  const brandSeries = chartModel.series[0];
  const latestBrandDelta =
    brandSeries && brandSeries.points.length >= 2
      ? brandSeries.points[brandSeries.points.length - 1].delta
      : null;

  // Honest lightweight data state badge
  const statusBadge = useMemo(() => {
    if (totalValidCount === 0 || validBatches.length === 0) {
      return { label: '暂无样本', tone: 'empty' as const };
    }
    if (validBatches.length < 2) {
      return { label: '样本不足', tone: 'warn' as const };
    }
    if (isDemoData) {
      return { label: '演示数据', tone: 'demo' as const };
    }
    return { label: '真实数据', tone: 'real' as const };
  }, [totalValidCount, validBatches.length, isDemoData]);

  const toggleSeries = (id: string) => {
    setHiddenIds((prev) => (prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]));
  };

  // SVG geometry
  const width = 820;
  const height = 252;
  const padL = 44;
  const padR = 24;
  const padT = 22;
  const padB = 34;
  const innerW = width - padL - padR;
  const innerH = height - padT - padB;
  const nPoints = validBatches.length;

  const xForIndex = (idx: number) => {
    if (nPoints <= 1) return padL + innerW / 2;
    return padL + (idx / (nPoints - 1)) * innerW;
  };
  const yForValue = (val: number) =>
    padT + innerH - (Math.max(0, Math.min(100, val)) / 100) * innerH;

  // Evenly skip X-axis labels if > 8 batches so labels stay clean and uncrowded
  const xLabelStep = nPoints > 8 ? Math.ceil(nPoints / 7) : 1;

  const visibleSeries = chartModel.series.filter((s) => !hiddenIds.includes(s.id));
  const activeHoverIdx = hoverIdx !== null && hoverIdx < nPoints ? hoverIdx : null;

  return (
    <section className="ga-scope ga-card">
      {/* 1. Module Header */}
      <div className="ga-header">
        <div>
          <h3 className="ga-title">品牌 AI 可见度趋势</h3>
          <p className="ga-subtitle">追踪品牌在主流 AI 平台中的曝光变化</p>
        </div>

        <div className="ga-controls">
          <span className="ga-status-tag" title="同步受页面顶部时间范围控制">
            统计窗口：近 {dateRangeDays} 天
          </span>
          <span className="ga-status-tag" title="当前图表数据来源与样本充分度">
            <span className={`ga-status-dot ${statusBadge.tone}`} />
            {statusBadge.label}
          </span>
        </div>
      </div>

      {/* 2. Compact Horizontal Metric Summary Strip */}
      <div className="ga-metric-strip">
        <div className="ga-metric-item">
          <span className="ga-metric-label">当前品牌 AI 可见度</span>
          <span className="ga-metric-value hero">
            {currentBrandRate === null ? '—' : `${currentBrandRate}%`}
          </span>
          <span className="ga-metric-sub">{project.brand_name}</span>
        </div>

        <div className="ga-metric-item">
          <span className="ga-metric-label">较上一周期变化</span>
          <span
            className={`ga-metric-value ${
              latestBrandDelta === null
                ? 'ga-delta-flat'
                : latestBrandDelta > 0
                  ? 'ga-delta-up'
                  : latestBrandDelta < 0
                    ? 'ga-delta-down'
                    : 'ga-delta-flat'
            }`}
          >
            {latestBrandDelta === null
              ? '—'
              : `${latestBrandDelta > 0 ? '+' : ''}${latestBrandDelta}pp`}
          </span>
          <span className="ga-metric-sub">
            {latestBrandDelta === null ? '需至少 2 个有效批次' : '相邻采样批次对比'}
          </span>
        </div>

        <div className="ga-metric-item">
          <span className="ga-metric-label">监测周期</span>
          <span className="ga-metric-value">近 {dateRangeDays} 天</span>
          <span className="ga-metric-sub">共 {validBatches.length} 个有效批次</span>
        </div>

        <div className="ga-metric-item">
          <span className="ga-metric-label">有效命中样本数</span>
          <span className="ga-metric-value">{brandHitCount}</span>
          <span className="ga-metric-sub">总有效样本 {totalValidCount} 条</span>
        </div>
      </div>

      {/* 3. Interactive Legend */}
      {nPoints > 0 && (
        <div className="ga-legend-row">
          <div className="ga-legend-items" role="group" aria-label="点击切换折线显示">
            {chartModel.series.map((s) => {
              const dimmed = hiddenIds.includes(s.id);
              const latestVal = s.points.length ? s.points[s.points.length - 1].value : null;
              return (
                <button
                  key={s.id}
                  type="button"
                  className={`ga-legend-btn ${dimmed ? 'dimmed' : ''}`}
                  onClick={() => toggleSeries(s.id)}
                >
                  <span className="ga-legend-swatch" style={{ background: s.color }} />
                  <span>{s.name}</span>
                  {s.isBrand && <span className="ga-brand-pill">当前品牌</span>}
                  {latestVal !== null && (
                    <span style={{ color: 'var(--ga-muted)', fontVariantNumeric: 'tabular-nums' }}>
                      {latestVal}%
                    </span>
                  )}
                </button>
              );
            })}
          </div>
          <span style={{ fontSize: 12, color: 'var(--ga-muted)' }}>
            点击图例可切换对比折线 · 悬停查看周期明细
          </span>
        </div>
      )}

      {/* 4. Line Chart Stage (0% - 100% fixed Y-axis, zero fake curves) */}
      <div className="ga-chart-stage" onMouseLeave={() => setHoverIdx(null)}>
        {nPoints === 0 ? (
          <div style={{ position: 'relative' }}>
            <svg viewBox={`0 0 ${width} ${height}`} style={{ width: '100%', height: 'auto', display: 'block', opacity: 0.55 }}>
              {[0, 25, 50, 75, 100].map((tick) => {
                const y = yForValue(tick);
                return (
                  <g key={tick}>
                    <line
                      x1={padL}
                      y1={y}
                      x2={width - padR}
                      y2={y}
                      stroke="var(--ga-divider)"
                      strokeDasharray="3 4"
                    />
                    <text x={padL - 10} y={y + 4} textAnchor="end" fill="var(--ga-muted)" fontSize="11">
                      {tick}%
                    </text>
                  </g>
                );
              })}
            </svg>
            <div
              className="ga-empty-box"
              style={{
                position: 'absolute',
                inset: 0,
                justifyContent: 'center',
                padding: 16,
              }}
            >
              <strong>近 {dateRangeDays} 天暂无有效监测样本</strong>
              <span style={{ fontSize: 13 }}>
                不绘制虚假趋势曲线。前往「问题监测」完成在线探测或导入 C 端回答后自动呈现真实趋势。
              </span>
              <button type="button" className="btn" onClick={onGoMonitor} style={{ marginTop: 4 }}>
                前往问题监测
                <ArrowRight size={13} />
              </button>
            </div>
          </div>
        ) : (
          <>
            <svg
              viewBox={`0 0 ${width} ${height}`}
              style={{ width: '100%', height: 'auto', display: 'block' }}
              role="img"
              aria-label="品牌与竞品 AI 可见度折线趋势图"
            >
              <defs>
                <linearGradient id="gaBrandSubtleFill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#7652E8" stopOpacity="0.09" />
                  <stop offset="100%" stopColor="#7652E8" stopOpacity="0" />
                </linearGradient>
              </defs>

              {/* Fixed 0% - 100% Y-axis dashed gridlines */}
              {[0, 25, 50, 75, 100].map((tick) => {
                const y = yForValue(tick);
                return (
                  <g key={tick}>
                    <line
                      x1={padL}
                      y1={y}
                      x2={width - padR}
                      y2={y}
                      stroke="var(--ga-divider)"
                      strokeWidth="1"
                      strokeDasharray={tick === 0 ? undefined : '3 4'}
                    />
                    <text
                      x={padL - 10}
                      y={y + 4}
                      textAnchor="end"
                      fill="var(--ga-muted)"
                      fontSize="11"
                    >
                      {tick}%
                    </text>
                  </g>
                );
              })}

              {/* Hover crosshair guide line */}
              {activeHoverIdx !== null && (
                <line
                  x1={xForIndex(activeHoverIdx)}
                  y1={padT}
                  x2={xForIndex(activeHoverIdx)}
                  y2={padT + innerH}
                  stroke="var(--ga-divider)"
                  strokeWidth="1.2"
                />
              )}

              {/* Data lines & subtle brand area fill (only when >= 2 real batches) */}
              {visibleSeries.map((s) => {
                const coords = s.points.map((pt, i) => ({
                  x: xForIndex(i),
                  y: yForValue(pt.value),
                }));
                const linePath = nPoints >= 2 ? buildMonotonePath(coords) : '';
                const areaPath =
                  s.isBrand && nPoints >= 2
                    ? `${linePath} L ${coords[coords.length - 1].x.toFixed(1)} ${(padT + innerH).toFixed(1)} L ${coords[0].x.toFixed(1)} ${(padT + innerH).toFixed(1)} Z`
                    : '';

                return (
                  <g key={s.id}>
                    {areaPath && <path d={areaPath} fill="url(#gaBrandSubtleFill)" />}
                    {linePath && (
                      <path
                        d={linePath}
                        fill="none"
                        stroke={s.color}
                        strokeWidth={s.isBrand ? 2.2 : 1.75}
                        strokeLinecap="round"
                        strokeLinejoin="round"
                      />
                    )}
                    {coords.map((c, idx) => {
                      const isLatest = idx === nPoints - 1;
                      const isHovered = activeHoverIdx === idx;
                      const radius = isHovered ? 5.2 : isLatest ? 4.2 : 2.8;
                      return (
                        <circle
                          key={idx}
                          cx={c.x}
                          cy={c.y}
                          r={radius}
                          fill={s.color}
                          stroke="var(--ga-card-bg)"
                          strokeWidth={isHovered || isLatest ? 2 : 1.4}
                        />
                      );
                    })}
                  </g>
                );
              })}

              {/* X-axis tick labels */}
              {chartModel.tickLabels.map((label, idx) => {
                const show = idx === 0 || idx === nPoints - 1 || idx % xLabelStep === 0;
                if (!show) return null;
                return (
                  <text
                    key={`${label}-${idx}`}
                    x={xForIndex(idx)}
                    y={height - 10}
                    textAnchor="middle"
                    fill="var(--ga-muted)"
                    fontSize="11"
                  >
                    {label}
                  </text>
                );
              })}

              {/* Invisible wide hover hit columns for smooth pointer interaction */}
              {validBatches.map((b, idx) => {
                const colW = nPoints <= 1 ? innerW : innerW / (nPoints - 1);
                const x = Math.max(padL, xForIndex(idx) - colW / 2);
                const w = Math.min(width - padR - x, colW);
                return (
                  <rect
                    key={b.id}
                    x={x}
                    y={padT}
                    width={Math.max(18, w)}
                    height={innerH}
                    fill="transparent"
                    style={{ cursor: 'crosshair' }}
                    onMouseEnter={() => setHoverIdx(idx)}
                  />
                );
              })}
            </svg>

            {/* Floating Hover Tooltip */}
            {activeHoverIdx !== null && (
              <div
                className="ga-tooltip"
                style={{
                  left:
                    activeHoverIdx > nPoints / 2
                      ? '16px'
                      : 'auto',
                  right:
                    activeHoverIdx > nPoints / 2
                      ? 'auto'
                      : '16px',
                }}
              >
                <div className="ga-tooltip-head">{chartModel.fullLabels[activeHoverIdx]}</div>
                {visibleSeries.map((s) => {
                  const pt = s.points[activeHoverIdx];
                  if (!pt) return null;
                  const deltaClass =
                    pt.delta === null
                      ? 'ga-delta-flat'
                      : pt.delta > 0
                        ? 'ga-delta-up'
                        : pt.delta < 0
                          ? 'ga-delta-down'
                          : 'ga-delta-flat';
                  return (
                    <div key={s.id} className="ga-tooltip-row">
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minWidth: 0 }}>
                        <span
                          style={{
                            width: 7,
                            height: 7,
                            borderRadius: '50%',
                            background: s.color,
                            flexShrink: 0,
                          }}
                        />
                        <span
                          style={{
                            overflow: 'hidden',
                            textOverflow: 'ellipsis',
                            whiteSpace: 'nowrap',
                            fontWeight: s.isBrand ? 600 : 400,
                          }}
                        >
                          {s.name}
                        </span>
                      </span>
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8, flexShrink: 0, fontVariantNumeric: 'tabular-nums' }}>
                        <strong>{pt.value}%</strong>
                        <span className={deltaClass} style={{ minWidth: 44, textAlign: 'right', fontSize: 11.5 }}>
                          {pt.delta === null ? '—' : `${pt.delta > 0 ? '+' : ''}${pt.delta}pp`}
                        </span>
                      </span>
                    </div>
                  );
                })}
              </div>
            )}
          </>
        )}
      </div>

      {/* 5. Insufficient Sample Notice (only 1 valid batch — never fabricate a curve) */}
      {nPoints === 1 && (
        <div className="ga-notice-bar">
          <span>
            当前仅完成 <strong>1 个有效监测批次</strong>，已标出单点基准值；连续完成 2 次及以上监测后将自动绘制完整变化趋势线。
          </span>
          <button type="button" className="btn" onClick={onGoMonitor}>
            发起新一轮监测
            <ArrowRight size={13} />
          </button>
        </div>
      )}
    </section>
  );
}
