import { useEffect, type ReactNode } from 'react';
import { CheckCircle2, FlaskConical, X } from 'lucide-react';
import type { PreviewObservation } from './geoPreviewData';

export function FloatingToast({
  message,
  onClose,
}: {
  message: string;
  onClose: () => void;
}) {
  useEffect(() => {
    if (!message) return;
    const timer = setTimeout(onClose, 3600);
    return () => clearTimeout(timer);
  }, [message, onClose]);

  if (!message) return null;
  return (
    <div className="toast-floating" role="status" aria-live="polite">
      <CheckCircle2 size={16} color="var(--good)" style={{ flexShrink: 0 }} />
      <span style={{ flex: 1 }}>{message}</span>
      <button
        type="button"
        onClick={onClose}
        aria-label="关闭提示"
        style={{ background: 'none', border: 'none', cursor: 'pointer', padding: 2, color: 'var(--text-muted)' }}
      >
        <X size={14} />
      </button>
    </div>
  );
}

export function PreviewTag({ label = '预览数据 · 待接真实 API' }: { label?: string }) {
  return (
    <span className="preview-pill no-print">
      <FlaskConical size={12} color="var(--accent)" />
      {label}
    </span>
  );
}

export function SideDrawer({
  title,
  subtitle,
  onClose,
  children,
}: {
  title: string;
  subtitle?: string;
  onClose: () => void;
  children: ReactNode;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  return (
    <div
      className="drawer-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="drawer-panel">
        <div className="section-head">
          <div>
            <h3>{title}</h3>
            {subtitle && <div className="muted">{subtitle}</div>}
          </div>
          <button type="button" className="btn" onClick={onClose} aria-label="关闭抽屉">
            <X size={16} />
            关闭
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}

export function ModalDialog({
  title,
  subtitle,
  onClose,
  children,
}: {
  title: string;
  subtitle?: string;
  onClose: () => void;
  children: ReactNode;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-panel">
        <div className="section-head">
          <div>
            <h3>{title}</h3>
            {subtitle && <div className="muted">{subtitle}</div>}
          </div>
          <button type="button" className="btn" onClick={onClose} aria-label="关闭弹窗">
            <X size={16} />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}

export function HighlightedText({
  text,
  brandTerms,
  riskTerms,
}: {
  text: string;
  brandTerms: string[];
  riskTerms: string[];
}) {
  const cleanBrand = brandTerms.filter(Boolean);
  const cleanRisk = riskTerms.filter(Boolean);
  const all = [...cleanRisk, ...cleanBrand].sort((a, b) => b.length - a.length);
  if (!all.length) return <>{text}</>;

  const escaped = all.map((s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  const regex = new RegExp(`(${escaped.join('|')})`, 'g');
  const parts = text.split(regex);

  return (
    <>
      {parts.map((part, idx) => {
        if (cleanRisk.includes(part)) {
          return (
            <mark key={idx} className="highlight-risk">
              {part}
            </mark>
          );
        }
        if (cleanBrand.includes(part)) {
          return (
            <mark key={idx} className="highlight-brand">
              {part}
            </mark>
          );
        }
        return <span key={idx}>{part}</span>;
      })}
    </>
  );
}

export function PlatformVisibilityCard({
  observations,
}: {
  observations: PreviewObservation[];
}) {
  const platforms = ['豆包', 'DeepSeek', 'Kimi'] as const;
  return (
    <section className="card">
      <div className="section-head" style={{ marginBottom: 14 }}>
        <h3>平台可见性对比</h3>
        <div style={{ display: 'flex', gap: 10, fontSize: 12 }} className="muted">
          <span style={{ color: '#34d399' }}>● 品牌提及</span>
          <span style={{ color: '#60a5fa' }}>● 来源引用</span>
        </div>
      </div>

      <div className="bar-list">
        {platforms.map((platform, idx) => {
          const valid = observations.filter(
            (row) => row.platform === platform && row.status === 'ok'
          );
          const mentions = valid.filter((row) => row.mentioned).length;
          const citations = valid.filter((row) => row.cited).length;
          const mentionPct = valid.length ? Math.round((mentions / valid.length) * 100) : null;
          const citePct = valid.length ? Math.round((citations / valid.length) * 100) : null;

          return (
            <div className="bar-row" key={platform}>
              <div className={`bar-avatar p-${idx}`}>{platform.slice(0, 1)}</div>
              <div className="bar-tracks">
                <div className="bar-title">
                  <strong>{platform}</strong>
                  <span className="muted">{valid.length} 个有效样本</span>
                </div>
                <div className="bar-track">
                  <span className="bar-fill" style={{ width: `${mentionPct ?? 0}%` }} />
                </div>
                <div className="bar-track">
                  <span className="bar-fill citation" style={{ width: `${citePct ?? 0}%` }} />
                </div>
              </div>
              <div className="bar-values">
                <b>{mentionPct === null ? '—' : `${mentionPct}%`}</b>
                <span className="muted">{citePct === null ? '—' : `${citePct}%`}</span>
              </div>
            </div>
          );
        })}
      </div>
      <p className="muted" style={{ marginBottom: 0, marginTop: 14 }}>
        统计口径：采样失败样本严格剔除分母，缺失值显示“—”。
      </p>
    </section>
  );
}
