import {
  forwardRef,
  useCallback,
  useImperativeHandle,
  useLayoutEffect,
  useMemo,
  useRef,
  type ReactNode,
} from 'react';
import { buildSegments, type Finding } from './complianceEngine';

export interface HighlightEditorHandle {
  focusRange: (start: number, end: number) => void;
}

interface Props {
  value: string;
  findings: Finding[];
  onChange: (next: string) => void;
  placeholder?: string;
  minHeight?: number;
  readOnly?: boolean;
  activeFindingId?: string | null;
  /** 内容为空时叠加在编辑器上的引导（点击空白处仍可直接输入） */
  emptyState?: ReactNode;
}

/**
 * 带红线高亮的 Markdown 编辑器：textarea 之上叠加透明文字的底层高亮层。
 * 两层使用相同的字体与排版；滚动同步直接操作 DOM（不经 React state），
 * 因此高亮与文字始终同帧对齐，不会出现拖影或延迟。
 */
const HighlightEditor = forwardRef<HighlightEditorHandle, Props>(function HighlightEditor(
  { value, findings, onChange, placeholder, minHeight = 420, readOnly, activeFindingId, emptyState },
  ref
) {
  const taRef = useRef<HTMLTextAreaElement>(null);
  const backRef = useRef<HTMLDivElement>(null);

  const segments = useMemo(() => buildSegments(value, findings), [value, findings]);

  const syncScroll = useCallback(() => {
    const ta = taRef.current;
    const back = backRef.current;
    if (ta && back) back.scrollTop = ta.scrollTop;
  }, []);

  // 滚动条宽度补偿：保证两层换行位置完全一致
  useLayoutEffect(() => {
    const ta = taRef.current;
    const back = backRef.current;
    if (!ta || !back) return;
    const measure = () => {
      back.style.setProperty('--cp-sb', `${ta.offsetWidth - ta.clientWidth}px`);
      back.scrollTop = ta.scrollTop;
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(ta);
    return () => ro.disconnect();
  }, [value]);

  useImperativeHandle(ref, () => ({
    focusRange(start, end) {
      const ta = taRef.current;
      const back = backRef.current;
      if (!ta) return;
      ta.focus({ preventScroll: true });
      ta.setSelectionRange(start, end);
      // 以高亮层中命中片段的真实位置（含自动换行）为准居中滚动
      const mark = back?.querySelector<HTMLElement>(`mark[data-start="${start}"]`);
      const top = mark
        ? mark.offsetTop - ta.clientHeight / 3
        : (value.slice(0, start).split('\n').length - 3) * (parseFloat(getComputedStyle(ta).lineHeight) || 24);
      ta.scrollTo({ top: Math.max(0, top), behavior: 'smooth' });
    },
  }));

  const showEmpty = !value && !!emptyState;

  return (
    <div className="cp-editor" style={{ minHeight }}>
      <div ref={backRef} className="cp-editor-backdrop" aria-hidden="true">
        {segments.map((s, i) =>
          s.finding ? (
            <mark
              key={i}
              data-start={s.finding.start}
              className={`cp-mark ${s.finding.severity} ${activeFindingId === s.finding.id ? 'active' : ''}`}
            >
              {s.text}
            </mark>
          ) : (
            <span key={i}>{s.text}</span>
          )
        )}
        {'\n'}
      </div>
      <textarea
        ref={taRef}
        className="cp-editor-input"
        value={value}
        readOnly={readOnly}
        spellCheck={false}
        placeholder={showEmpty ? '' : placeholder}
        aria-label="内容编辑器"
        onChange={(e) => onChange(e.target.value)}
        onScroll={syncScroll}
      />
      {showEmpty && <div className="cp-editor-empty">{emptyState}</div>}
    </div>
  );
});

export default HighlightEditor;
