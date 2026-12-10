import { useMemo, useState } from 'react';
import { Filter, HelpCircle } from 'lucide-react';
import type { GeoObservationItem, MonitorOverviewPlatformMetric } from '../../../api/types';

interface PlatformPerformanceCardProps {
  observations: GeoObservationItem[];
  platformMetrics?: MonitorOverviewPlatformMetric[];
  platforms: string[];
  selectedPlatform: string;
  onChangePlatform: (platform: string) => void;
  officialCiteRate: number | null;
  thirdPartyCiteRate: number | null;
  totalValidCount: number;
  dateRangeDays: number;
}

interface PlatformBarItem {
  name: string;
  validCount: number;
  mentionRate: number | null;
  citeRate: number | null;
}

const SHORT_PLATFORM_LABEL: Record<string, string> = {
  deepseek: 'DeepSeek',
  DeepSeek: 'DeepSeek',
  zhipu: '智谱清言',
  智谱清言: '智谱清言',
  doubao: '豆包',
  豆包: '豆包',
  kimi: 'Kimi',
  Kimi: 'Kimi',
  qwen: '千问',
  千问: '千问',
  通义千问: '千问',
  yuanbao: '元宝',
  元宝: '元宝',
  腾讯元宝: '元宝',
};

export default function PlatformPerformanceCard({
  observations,
  platformMetrics,
  platforms,
  selectedPlatform,
  onChangePlatform,
  officialCiteRate,
  thirdPartyCiteRate,
  totalValidCount,
  dateRangeDays,
}: PlatformPerformanceCardProps) {
  const [hoverPlat, setHoverPlat] = useState<string | null>(null);

  const validObs = useMemo(
    () => observations.filter((o) => o.status === 'ok'),
    [observations]
  );

  const barItems = useMemo<PlatformBarItem[]>(() => {
    const targetPlatforms = platforms.filter((p) => p !== '全平台');
    const list =
      targetPlatforms.length > 0
        ? targetPlatforms
        : ['DeepSeek', '智谱清言', '豆包', 'Kimi', '千问', '元宝'];
    if (platformMetrics && platformMetrics.length > 0) {
      const byName = new Map(platformMetrics.map((m) => [m.platform, m]));
      return list.slice(0, 6).map((plat) => {
        const m = byName.get(plat);
        if (!m || m.snapshot_pair_count === 0) {
          return { name: plat, validCount: 0, mentionRate: null, citeRate: null };
        }
        return {
          name: plat,
          validCount: m.snapshot_pair_count,
          mentionRate: m.mention_rate,
          citeRate: m.citation_rate,
        };
      });
    }
    return list.slice(0, 6).map((plat) => {
      const subset = validObs.filter((o) => o.platform === plat);
      if (subset.length === 0) {
        return { name: plat, validCount: 0, mentionRate: null, citeRate: null };
      }
      const mHits = subset.filter((o) => o.mentioned).length;
      const cHits = subset.filter((o) => o.cited).length;
      return {
        name: plat,
        validCount: subset.length,
        mentionRate: Number(((mHits / subset.length) * 100).toFixed(1)),
        citeRate: Number(((cHits / subset.length) * 100).toFixed(1)),
      };
    });
  }, [platforms, platformMetrics, validObs]);

  const topPlatformName = useMemo(() => {
    if (selectedPlatform !== '全平台') return selectedPlatform;
    let best: PlatformBarItem | null = null;
    for (const item of barItems) {
      if (item.mentionRate === null) continue;
      if (!best || (best.mentionRate ?? -1) < item.mentionRate) {
        best = item;
      }
    }
    return best?.name || null;
  }, [barItems, selectedPlatform]);

  const coveredPlatforms = barItems.filter((b) => b.validCount > 0).length;
  const hoveredItem = barItems.find((b) => b.name === hoverPlat) || null;

  // SVG dimensions
  const width = 460;
  const height = 192;
  const padL = 38;
  const padR = 14;
  const padT = 16;
  const padB = 30;
  const innerW = width - padL - padR;
  const innerH = height - padT - padB;
  const slotW = innerW / Math.max(1, barItems.length);
  const barW = Math.min(34, Math.max(20, slotW * 0.44));

  const yForPct = (val: number) =>
    padT + innerH - (Math.max(0, Math.min(100, val)) / 100) * innerH;

  return (
    <section className="ov-card">
      <div className="ov-card-head">
        <div className="ov-card-title-wrap">
          <h3 className="ov-card-title">各 AI 平台表现对比</h3>
          <span
            className="metric-help-tip"
            title="按主流 AI 平台统计当前时间窗口下的品牌可见度占比；点击任意平台柱子可联动筛选整页指标"
          >
            <HelpCircle size={13} />
          </span>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <span className="ov-pill-tag">近 {dateRangeDays} 天</span>
          {selectedPlatform !== '全平台' && (
            <button
              type="button"
              className="ov-pill-tag"
              style={{ cursor: 'pointer', color: '#7652e8' }}
              title="恢复查看全部平台"
              onClick={() => onChangePlatform('全平台')}
            >
              <Filter size={12} />
              {SHORT_PLATFORM_LABEL[selectedPlatform] || selectedPlatform} ×
            </button>
          )}
        </div>
      </div>

      {/* Top Dual Highlight Metrics (matching Image 1 Analytics header) */}
      <div className="ov-dual-stats">
        <div className="ov-stat-block">
          <span className="ov-stat-label">官网直引率</span>
          <div className="ov-stat-row">
            <span className="ov-stat-num">
              {officialCiteRate === null ? '—' : `${officialCiteRate}%`}
            </span>
            <span className="ov-delta-chip neutral">
              {thirdPartyCiteRate === null ? '待采样' : `第三方 ${thirdPartyCiteRate}%`}
            </span>
          </div>
        </div>

        <div className="ov-stat-block">
          <span className="ov-stat-label">有效采样总量</span>
          <div className="ov-stat-row">
            <span className="ov-stat-num">{totalValidCount}</span>
            <span className={`ov-delta-chip ${coveredPlatforms > 0 ? 'up' : 'neutral'}`}>
              {coveredPlatforms > 0 ? `已覆盖 ${coveredPlatforms} 平台` : '暂无样本'}
            </span>
          </div>
        </div>
      </div>

      {/* Rounded Vertical Bar Chart */}
      <div className="ov-bar-stage" onMouseLeave={() => setHoverPlat(null)}>
        {hoveredItem && (
          <div className="ov-bar-tooltip">
            <strong>{SHORT_PLATFORM_LABEL[hoveredItem.name] || hoveredItem.name}</strong>
            <div className="muted" style={{ marginTop: 2 }}>
              可见度：{hoveredItem.mentionRate === null ? '—' : `${hoveredItem.mentionRate}%`} ·
              引用率：{hoveredItem.citeRate === null ? '—' : `${hoveredItem.citeRate}%`} ·
              样本：{hoveredItem.validCount} 条
            </div>
          </div>
        )}

        <svg
          viewBox={`0 0 ${width} ${height}`}
          style={{ width: '100%', height: 'auto', display: 'block' }}
          role="img"
          aria-label="各 AI 平台品牌可见度柱状图"
        >
          {[0, 25, 50, 75, 100].map((tick) => {
            const y = yForPct(tick);
            return (
              <g key={tick}>
                <line
                  x1={padL}
                  y1={y}
                  x2={width - padR}
                  y2={y}
                  stroke="var(--border)"
                  strokeWidth="1"
                  strokeDasharray={tick === 0 ? undefined : '3 4'}
                />
                <text
                  x={padL - 8}
                  y={y + 4}
                  textAnchor="end"
                  fill="var(--text-muted)"
                  fontSize="10.5"
                >
                  {tick}%
                </text>
              </g>
            );
          })}

          {barItems.map((item, idx) => {
            const cx = padL + slotW * idx + slotW / 2;
            const x = cx - barW / 2;
            const pct = item.mentionRate ?? 0;
            const hasData = item.validCount > 0;
            const barH = hasData ? Math.max(6, (pct / 100) * innerH) : 4;
            const y = padT + innerH - barH;
            const isHighlighted = hasData && item.name === topPlatformName;
            const isHovered = hoverPlat === item.name;
            const label = SHORT_PLATFORM_LABEL[item.name] || item.name;

            return (
              <g
                key={item.name}
                style={{ cursor: 'pointer' }}
                onMouseEnter={() => setHoverPlat(item.name)}
                onClick={() =>
                  onChangePlatform(selectedPlatform === item.name ? '全平台' : item.name)
                }
              >
                {/* Invisible hit column */}
                <rect
                  x={padL + slotW * idx}
                  y={padT}
                  width={slotW}
                  height={innerH + padB}
                  fill="transparent"
                />
                <rect
                  x={x}
                  y={y}
                  width={barW}
                  height={barH}
                  rx={7}
                  ry={7}
                  fill={
                    !hasData
                      ? 'var(--border)'
                      : isHighlighted || isHovered
                        ? '#7652E8'
                        : 'rgba(118, 82, 232, 0.22)'
                  }
                />
                {hasData && (
                  <text
                    x={cx}
                    y={Math.max(padT + 10, y - 5)}
                    textAnchor="middle"
                    fill={isHighlighted ? '#7652E8' : 'var(--text-muted)'}
                    fontSize="10.5"
                    fontWeight={isHighlighted ? 700 : 500}
                  >
                    {pct}%
                  </text>
                )}
                <text
                  x={cx}
                  y={height - 8}
                  textAnchor="middle"
                  fill={isHighlighted ? 'var(--text)' : 'var(--text-muted)'}
                  fontSize="11.5"
                  fontWeight={isHighlighted ? 700 : 500}
                >
                  {label}
                </text>
              </g>
            );
          })}
        </svg>

        {validObs.length === 0 && (
          <div
            className="muted"
            style={{
              textAlign: 'center',
              fontSize: 12,
              marginTop: -6,
            }}
          >
            暂无有效平台样本（发起监测后自动对比各 AI 平台表现）
          </div>
        )}
      </div>
    </section>
  );
}
