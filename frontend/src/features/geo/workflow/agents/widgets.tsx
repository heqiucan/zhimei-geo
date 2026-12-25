import { useEffect, useId, useRef, useState } from 'react';

export function prefersReducedMotion(): boolean {
  return typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
}

/** Number that eases from its previous value to the new one. Honors prefers-reduced-motion. */
export function CountUp({ value, decimals = 0, suffix = '' }: { value: number; decimals?: number; suffix?: string }) {
  const [shown, setShown] = useState(prefersReducedMotion() ? value : 0);
  const fromRef = useRef(shown);

  useEffect(() => {
    if (prefersReducedMotion()) {
      setShown(value);
      return;
    }
    const from = fromRef.current;
    const start = performance.now();
    const duration = 700;
    let raf = 0;
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      const next = from + (value - from) * eased;
      fromRef.current = next;
      setShown(next);
      if (t < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [value]);

  const text = decimals > 0 ? shown.toFixed(decimals) : Math.round(shown).toLocaleString();
  return (
    <>
      {text}
      {suffix}
    </>
  );
}

/** Tiny area+line chart, revealed left to right. */
export function Sparkline({ values, color, height = 44 }: { values: number[]; color: string; height?: number }) {
  const uid = useId().replace(/:/g, '');
  const w = 220;
  const pad = 4;
  const max = Math.max(1, ...values);
  const step = values.length > 1 ? (w - pad * 2) / (values.length - 1) : 0;
  const pts = values.map((v, i) => [pad + i * step, height - pad - (v / max) * (height - pad * 2)] as const);
  const line = pts.map(([x, y], i) => `${i === 0 ? 'M' : 'L'}${x.toFixed(1)} ${y.toFixed(1)}`).join(' ');
  const area = `${line} L${pts[pts.length - 1]?.[0] ?? pad} ${height} L${pad} ${height} Z`;
  const total = values.reduce((a, b) => a + b, 0);

  return (
    <svg
      className="ags-spark"
      viewBox={`0 0 ${w} ${height}`}
      preserveAspectRatio="none"
      role="img"
      aria-label={`近 ${values.length} 天共运行 ${total} 次`}
      style={{ height }}
    >
      <defs>
        <linearGradient id={`sp-${uid}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={color} stopOpacity="0.35" />
          <stop offset="100%" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      {total > 0 && <path d={area} fill={`url(#sp-${uid})`} className="ags-spark-area" />}
      <path d={line} className="ags-spark-line" stroke={color} />
    </svg>
  );
}
