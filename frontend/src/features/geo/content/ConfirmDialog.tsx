import { useEffect, useId, useRef, type ReactNode } from 'react';
import { AlertCircle, Loader2 } from 'lucide-react';

/**
 * 内容审校与发布模块的确认弹窗。
 * - 复用全局 .modal-backdrop 遮罩，面板样式使用本模块的 cp-dialog。
 * - 默认聚焦「取消」，避免误触回车直接完成不可撤销的操作。
 * - 处理中（busy）时禁止关闭；错误信息显示在弹窗内，便于就地重试。
 */
export default function ConfirmDialog({
  title,
  confirmLabel,
  cancelLabel = '取消',
  busy = false,
  error = '',
  confirmDisabled = false,
  onConfirm,
  onCancel,
  children,
}: {
  title: string;
  confirmLabel: string;
  cancelLabel?: string;
  busy?: boolean;
  error?: string;
  confirmDisabled?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
  children: ReactNode;
}) {
  const titleId = useId();
  const panelRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    panelRef.current?.querySelector<HTMLElement>('[data-autofocus]')?.focus();
    return () => previous?.focus?.();
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (!busy) onCancel();
        return;
      }
      if (e.key !== 'Tab' || !panelRef.current) return;
      const focusable = Array.from(
        panelRef.current.querySelectorAll<HTMLElement>('button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled)')
      );
      if (focusable.length === 0) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [busy, onCancel]);

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !busy) onCancel();
      }}
    >
      <div ref={panelRef} className="cp-dialog" role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <div className="cp-dialog-head">
          <h3 id={titleId}>{title}</h3>
        </div>
        <div className="cp-dialog-body">
          {children}
          {error && (
            <div className="cp-callout danger" role="alert">
              <AlertCircle size={15} />
              <span>{error}</span>
            </div>
          )}
        </div>
        <div className="cp-dialog-foot">
          <button type="button" className="cp-btn" data-autofocus disabled={busy} onClick={onCancel}>
            {cancelLabel}
          </button>
          <button type="button" className="cp-btn primary" disabled={busy || confirmDisabled} onClick={onConfirm}>
            {busy && <Loader2 size={14} className="cp-spin" />}
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
