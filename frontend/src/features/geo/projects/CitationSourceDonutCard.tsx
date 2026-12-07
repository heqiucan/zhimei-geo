import { useMemo } from 'react';
import { HelpCircle } from 'lucide-react';
import type { GeoObservationItem } from '../../../api/types';

interface CitationSourceDonutCardProps {
  observations: GeoObservationItem[];
  effectiveCiteRate: number | null;
  onInspectCitations: (channelLabel?: string) => void;
}

interface SourceSlice {
  label: string;
  count: number;
  pct: number;
  color: string;
}

const SLICE_COLORS = ['#7652E8', '#38BDF8', '#34D399', '#FBBF24', '#A78BFA'];

export default function CitationSourceDonutCard({
  observations,
  effectiveCiteRate,
  onInspectCitations,
}: CitationSourceDonutCardProps) {
  const { totalCitations, slices } = useMemo(() => {
    const valid = observations.filter((o) => o.status === 'ok');
    const bucket = new Map<string, number>();
    let total = 0;

    for (const obs of valid) {
      for (const c of obs.citations || []) {
        const key = c.is_official ? '机构官网' : c.channel_label || '其他外部网站';
        bucket.set(key, (bucket.get(key) || 0) + 1);
        total += 1;
      }
    }

    if (total === 0) {
      return { totalCitations: 0, slices: [] as SourceSlice[] };
    }

    const sorted = Array.from(bucket.entries()).sort((a, b) => {
      if (a[0] === '机构官网') return -1;
      if (b[0] === '机构官网') return 1;
      return b[1] - a[1];
    });

    const top = sorted.slice(0, 3);
    const tailCount = sorted.slice(3).reduce((acc, [, n]) => acc + n, 0);
    if (tailCount > 0) {
      const existingOther = top.find(([k]) => k === '其他外部网站');
      if (existingOther) {
        existingOther[1] += tailCount;
      } else {
        top.push(['其他外部网站', tailCount]);
      }
    }

    const computed: SourceSlice[] = top.map(([label, count], idx) => ({
      label,
      count,
      pct: Math.round((count / total) * 100),
      color: SLICE_COLORS[idx % SLICE_COLORS.length],
    }));
    return { totalCitations: total, slices: computed };
  }, [observations]);

  const size = 148;
  const stroke = 18;
  const r = (size - stroke) / 2;
  const circ = 2 * Math.PI * r;

  const arcSegments = useMemo(() => {
    let offset = 0;
    return slices.map((s) => {
      const len = (s.count / Math.max(1, totalCitations)) * circ;
      const seg = { ...s, dashArray: `${Math.max(2, len - 2)} ${circ}`, dashOffset: -offset };
      offset += len;
      return seg;
    });
  }, [slices, totalCitations, circ]);

  return (
    <section className="ov-card">
      <div className="ov-card-head">
        <div className="ov-card-title-wrap">
          <h3 className="ov-card-title">AI 引用信源分布</h3>
          <span
            className="metric-help-tip"
            title="统计当前筛选范围内 AI 回答附带的可核验引用网址渠道分布（区分机构官网与外部媒体/社区）"
          >
            <HelpCircle size={13} />
          </span>
        </div>
        <span className="ov-pill-tag">{totalCitations} 条引用</span>
      </div>

      <div className="ov-donut-wrap">
        <div style={{ position: 'relative', width: size, height: size }}>
          <svg
            width={size}
            height={size}
            viewBox={`0 0 ${size} ${size}`}
            role="img"
            aria-label="AI 引用信源渠道占比环形图"
          >
            <circle
              cx={size / 2}
              cy={size / 2}
              r={r}
              fill="none"
              stroke="var(--border)"
              strokeWidth={stroke}
              opacity={0.55}
            />
            {arcSegments.map((seg) => (
              <circle
                key={seg.label}
                cx={size / 2}
                cy={size / 2}
                r={r}
                fill="none"
                stroke={seg.color}
                strokeWidth={stroke}
                strokeDasharray={seg.dashArray}
                strokeDashoffset={seg.dashOffset}
                strokeLinecap="butt"
                transform={`rotate(-90 ${size / 2} ${size / 2})`}
              />
            ))}
          </svg>
          <div
            style={{
              position: 'absolute',
              inset: 0,
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'center',
              pointerEvents: 'none',
            }}
          >
            <strong
              style={{
                fontSize: 22,
                fontWeight: 700,
                lineHeight: 1.1,
                fontVariantNumeric: 'tabular-nums',
              }}
            >
              {effectiveCiteRate === null ? '—' : `${effectiveCiteRate}%`}
            </strong>
            <span className="muted" style={{ fontSize: 11.5, marginTop: 2 }}>
              {effectiveCiteRate === null ? '暂无引用' : '总引用率'}
            </span>
          </div>
        </div>

        {slices.length === 0 ? (
          <div className="muted" style={{ fontSize: 12, textAlign: 'center', lineHeight: 1.5 }}>
            当前窗口暂无可解析引用网址，发起监测或导入含来源链接的回答后自动生成信源占比。
          </div>
        ) : (
          <div className="ov-donut-legend">
            {slices.map((s) => (
              <button
                key={s.label}
                type="button"
                className="ov-donut-row"
                title={`点击前往回答与信源记录查看「${s.label}」`}
                onClick={() => onInspectCitations(s.label)}
              >
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
                  <span className="ov-donut-dot" style={{ background: s.color }} />
                  <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {s.label}
                  </span>
                </span>
                <span style={{ fontVariantNumeric: 'tabular-nums', color: 'var(--text-muted)' }}>
                  <strong style={{ color: 'var(--text)' }}>{s.pct}%</strong> · {s.count}
                </span>
              </button>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}
