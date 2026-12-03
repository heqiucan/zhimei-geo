import type { ReactNode } from 'react';
import { FlaskConical } from 'lucide-react';

export interface SubTabItem<T extends string = string> {
  id: T;
  label: string;
  count?: number | string;
  icon?: ReactNode;
}

export function SubTabBar<T extends string>({
  items,
  active,
  onChange,
}: {
  items: SubTabItem<T>[];
  active: T;
  onChange: (id: T) => void;
}) {
  return (
    <div className="subtab-bar no-print" role="tablist">
      {items.map((item) => (
        <button
          key={item.id}
          type="button"
          role="tab"
          aria-selected={active === item.id}
          className={`subtab-btn ${active === item.id ? 'active' : ''}`}
          onClick={() => onChange(item.id)}
        >
          {item.icon}
          <span>{item.label}</span>
          {item.count !== undefined && <span className="subtab-count">{item.count}</span>}
        </button>
      ))}
    </div>
  );
}

export function PlatformPillFilter({
  platforms,
  value,
  onChange,
}: {
  platforms: string[];
  value: string;
  onChange: (platform: string) => void;
}) {
  return (
    <div className="platform-pills no-print" role="group" aria-label="AI 平台筛选">
      {platforms.map((p) => (
        <button
          key={p}
          type="button"
          className={`platform-pill ${value === p ? 'active' : ''}`}
          onClick={() => onChange(p)}
        >
          {p}
        </button>
      ))}
    </div>
  );
}

export function PrototypeBadge({ line, note }: { line: 'A 线' | 'B 线'; note?: string }) {
  return (
    <span className="prototype-tag no-print">
      <FlaskConical size={12} />
      {note || `前端完整交互设计 · ${line}待接后端`}
    </span>
  );
}

export function ScoreRing({
  score,
  size = 44,
  stroke = 4.5,
  tone,
}: {
  score: number | null;
  size?: number;
  stroke?: number;
  tone?: 'good' | 'warn' | 'danger' | 'accent';
}) {
  const safe = score === null ? 0 : Math.max(0, Math.min(100, Math.round(score)));
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const offset = c - (safe / 100) * c;
  const resolvedTone =
    tone || (score === null ? 'accent' : safe >= 70 ? 'good' : safe >= 45 ? 'warn' : 'danger');
  const strokeColor =
    resolvedTone === 'good'
      ? 'var(--good)'
      : resolvedTone === 'warn'
        ? 'var(--warn)'
        : resolvedTone === 'danger'
          ? 'var(--danger)'
          : 'var(--accent)';

  return (
    <div
      style={{
        position: 'relative',
        width: size,
        height: size,
        display: 'inline-grid',
        placeItems: 'center',
        flexShrink: 0,
      }}
    >
      <svg width={size} height={size} style={{ transform: 'rotate(-90deg)' }}>
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke="var(--border)"
          strokeWidth={stroke}
        />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke={strokeColor}
          strokeWidth={stroke}
          strokeDasharray={c}
          strokeDashoffset={offset}
          strokeLinecap="round"
        />
      </svg>
      <span
        style={{
          position: 'absolute',
          fontSize: size >= 52 ? 14 : 11,
          fontWeight: 700,
          color: score === null ? 'var(--text-muted)' : 'var(--text)',
        }}
      >
        {score === null ? '—' : `${safe}%`}
      </span>
    </div>
  );
}

export function MiniTrendBars({
  values,
  tone = 'good',
}: {
  values: number[];
  tone?: 'good' | 'warn' | 'danger';
}) {
  const color =
    tone === 'good' ? 'var(--good)' : tone === 'warn' ? 'var(--warn)' : 'var(--danger)';
  return (
    <div className="mini-bars" aria-hidden="true">
      {values.map((v, i) => (
        <span
          key={i}
          style={{
            height: `${Math.max(18, Math.min(100, v))}%`,
            background: color,
            opacity: 0.45 + (i / Math.max(1, values.length - 1)) * 0.55,
          }}
        />
      ))}
    </div>
  );
}

export interface TrendSeries {
  id: string;
  label: string;
  color: string;
  isBrand?: boolean;
  points: number[];
}

export function VisibilityTrendChart({
  labels,
  series,
}: {
  labels: string[];
  series: TrendSeries[];
}) {
  const width = 560;
  const height = 210;
  const padL = 36;
  const padR = 16;
  const padT = 16;
  const padB = 28;
  const innerW = width - padL - padR;
  const innerH = height - padT - padB;
  const count = Math.max(2, labels.length);

  const toX = (idx: number) => padL + (idx / (count - 1)) * innerW;
  const toY = (val: number) => padT + innerH - (Math.max(0, Math.min(100, val)) / 100) * innerH;

  const buildPath = (pts: number[]) =>
    pts
      .map((val, idx) => {
        const x = toX(idx);
        const y = toY(val);
        if (idx === 0) return `M ${x} ${y}`;
        const prevX = toX(idx - 1);
        const prevY = toY(pts[idx - 1]);
        const cx = (prevX + x) / 2;
        return `C ${cx} ${prevY}, ${cx} ${y}, ${x} ${y}`;
      })
      .join(' ');

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      style={{ width: '100%', height: 'auto', display: 'block' }}
      role="img"
      aria-label="品牌与竞品 AI 可见度趋势图"
    >
      <defs>
        <linearGradient id="geoBrandArea" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#8b5cf6" stopOpacity="0.34" />
          <stop offset="100%" stopColor="#8b5cf6" stopOpacity="0.02" />
        </linearGradient>
      </defs>

      {[0, 25, 50, 75, 100].map((tick) => {
        const y = toY(tick);
        return (
          <g key={tick}>
            <line
              x1={padL}
              y1={y}
              x2={width - padR}
              y2={y}
              stroke="var(--border)"
              strokeDasharray="3 4"
            />
            <text
              x={padL - 6}
              y={y + 4}
              textAnchor="end"
              fill="var(--text-muted)"
              fontSize="10"
            >
              {tick}%
            </text>
          </g>
        );
      })}

      {series.map((s) => {
        if (s.points.length < 2) return null;
        const lineD = buildPath(s.points);
        const areaD = `${lineD} L ${toX(s.points.length - 1)} ${padT + innerH} L ${toX(0)} ${padT + innerH} Z`;
        return (
          <g key={s.id}>
            {s.isBrand && <path d={areaD} fill="url(#geoBrandArea)" />}
            <path
              d={lineD}
              fill="none"
              stroke={s.color}
              strokeWidth={s.isBrand ? 2.8 : 1.8}
              strokeLinecap="round"
            />
            {s.points.map((val, i) => (
              <circle
                key={i}
                cx={toX(i)}
                cy={toY(val)}
                r={s.isBrand ? 3.8 : 2.8}
                fill={s.color}
                stroke="var(--surface)"
                strokeWidth="1.5"
              />
            ))}
          </g>
        );
      })}

      {labels.map((lb, idx) => (
        <text
          key={`${lb}-${idx}`}
          x={toX(idx)}
          y={height - 8}
          textAnchor="middle"
          fill="var(--text-muted)"
          fontSize="11"
        >
          {lb}
        </text>
      ))}
    </svg>
  );
}
