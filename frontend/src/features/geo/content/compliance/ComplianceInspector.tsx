import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  CircleDashed,
  MinusCircle,
  ShieldAlert,
  ShieldCheck,
  Wand2,
  XCircle,
} from 'lucide-react';
import {
  CATEGORY_META,
  type ChecklistItem,
  type ComplianceAnalysis,
  type Finding,
} from './complianceEngine';

/** 数值平滑过渡，避免分数跳变 */
function useCountUp(target: number, duration = 420) {
  const [value, setValue] = useState(target);
  const fromRef = useRef(target);
  useEffect(() => {
    const from = fromRef.current;
    if (from === target) return;
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
      fromRef.current = target;
      setValue(target);
      return;
    }
    let raf = 0;
    const t0 = performance.now();
    const tick = (now: number) => {
      const p = Math.min(1, (now - t0) / duration);
      const eased = 1 - Math.pow(1 - p, 3);
      const next = Math.round(from + (target - from) * eased);
      fromRef.current = next;
      setValue(next);
      if (p < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [target, duration]);
  return value;
}

function CheckIcon({ state }: { state: ChecklistItem['state'] }) {
  if (state === 'pass') return <CheckCircle2 size={15} className="cp-ic good" />;
  if (state === 'fail') return <XCircle size={15} className="cp-ic danger" />;
  if (state === 'warn') return <AlertTriangle size={15} className="cp-ic warn" />;
  return <MinusCircle size={15} className="cp-ic muted" />;
}

export function ReadinessChecklist({ items }: { items: ChecklistItem[] }) {
  return (
    <ul className="cp-checklist">
      {items.map((it) => (
        <li key={it.id} className={it.state}>
          <CheckIcon state={it.state} />
          <span className="cp-check-label">{it.label}</span>
          {it.detail && <span className="cp-check-detail">{it.detail}</span>}
        </li>
      ))}
    </ul>
  );
}

type SevFilter = 'all' | 'block' | 'warn';

export function FindingList({
  findings,
  activeId,
  onSelect,
  onApply,
}: {
  findings: Finding[];
  activeId?: string | null;
  onSelect?: (f: Finding) => void;
  onApply?: (f: Finding) => void;
}) {
  const [filter, setFilter] = useState<SevFilter>('all');
  const listRef = useRef<HTMLUListElement>(null);

  const blockN = findings.filter((f) => f.severity === 'block').length;
  const warnN = findings.length - blockN;
  // 过滤项清空后自动回到「全部」
  const effective: SevFilter = (filter === 'block' && !blockN) || (filter === 'warn' && !warnN) ? 'all' : filter;
  const visible = effective === 'all' ? findings : findings.filter((f) => f.severity === effective);

  useEffect(() => {
    if (!activeId) return;
    listRef.current
      ?.querySelector<HTMLElement>(`[data-fid="${activeId}"]`)
      ?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }, [activeId]);

  if (findings.length === 0) {
    return (
      <div className="cp-empty-ok">
        <ShieldCheck size={20} />
        <div>
          <strong>未发现风险项</strong>
          <span>签发时后端会再次强制复核，前后端双重门禁。</span>
        </div>
      </div>
    );
  }

  return (
    <div className="cp-findings-wrap">
      {blockN > 0 && warnN > 0 && (
        <div className="cp-seg sm" role="tablist" aria-label="风险级别筛选">
          {(
            [
              ['all', '全部', findings.length],
              ['block', '红线', blockN],
              ['warn', '提示', warnN],
            ] as [SevFilter, string, number][]
          ).map(([id, label, n]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={effective === id}
              className={effective === id ? 'active' : ''}
              onClick={() => setFilter(id)}
            >
              {label}
              <span>{n}</span>
            </button>
          ))}
        </div>
      )}
      <ul className="cp-findings" ref={listRef}>
        {visible.map((f) => (
          <li
            key={f.id}
            data-fid={f.id}
            className={`cp-finding ${f.severity} ${activeId === f.id ? 'active' : ''}`}
            onClick={() => onSelect?.(f)}
          >
            <div className="cp-finding-head">
              <span className={`cp-sev ${f.severity}`}>{f.severity === 'block' ? '红线' : '提示'}</span>
              <span className="cp-finding-cat">{CATEGORY_META[f.category].label}</span>
              <code className="cp-finding-term">{f.matched}</code>
            </div>
            <p>{f.message}</p>
            {f.suggestion !== undefined && onApply && (
              <button
                type="button"
                className="cp-fix"
                onClick={(e) => {
                  e.stopPropagation();
                  onApply(f);
                }}
              >
                <Wand2 size={12} />
                {f.suggestion
                  ? `改写为「${f.suggestion.length > 16 ? f.suggestion.slice(0, 16) + '…' : f.suggestion}」`
                  : '删除该片段'}
              </button>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function ComplianceInspector({
  analysis,
  activeId,
  onSelect,
  onApply,
  onApplyAll,
  defaultChecklistCollapsed = false,
  backendScanBadge,
}: {
  analysis: ComplianceAnalysis;
  activeId?: string | null;
  onSelect?: (f: Finding) => void;
  onApply?: (f: Finding) => void;
  onApplyAll?: () => void;
  defaultChecklistCollapsed?: boolean;
  backendScanBadge?: {
    status: 'idle' | 'scanning' | 'passed' | 'blocked' | 'error';
    blockCount?: number;
    message?: string;
  };
}) {
  const [checklistOpen, setChecklistOpen] = useState(!defaultChecklistCollapsed);
  const empty = analysis.grade === 'empty';
  const shown = useCountUp(empty ? 0 : analysis.score);
  const fixable = analysis.blocks.filter((f) => f.suggestion).length;
  const StatusIcon =
    analysis.grade === 'risky' ? ShieldAlert : analysis.grade === 'empty' ? CircleDashed : ShieldCheck;

  const applicable = analysis.checklist.filter((c) => c.state !== 'na');
  const ready = applicable.filter((c) => c.state === 'pass').length;

  return (
    <div className="cp-inspector">
      <div className="cp-score">
        <div className="cp-score-top">
          <div className="cp-score-num" role="img" aria-label={empty ? '尚无合规分' : `合规分 ${analysis.score}`}>
            <strong className={empty ? 'none' : ''}>{empty ? '未评分' : shown}</strong>
            {!empty && <span>/ 100</span>}
          </div>
          <div className={`cp-grade ${analysis.grade}`}>
            <StatusIcon size={14} />
            {analysis.gradeLabel}
          </div>
        </div>
        <div className="cp-score-bar" aria-hidden="true">
          <span className={analysis.grade} style={{ width: `${empty ? 0 : analysis.score}%` }} />
        </div>
        <div className="cp-score-split">
          <span>
            <b className={analysis.blocks.length ? 'danger' : ''}>{analysis.blocks.length}</b>红线
          </span>
          <span>
            <b className={analysis.warns.length ? 'warn' : ''}>{analysis.warns.length}</b>提示
          </span>
          <span>
            <b>{analysis.stats.citations}</b>事实引用
          </span>
        </div>
        {backendScanBadge && backendScanBadge.status !== 'idle' && (
          <div className={`st-backend-badge ${backendScanBadge.status}`}>
            {backendScanBadge.status === 'scanning'
              ? '后端护栏复核中…'
              : backendScanBadge.status === 'passed'
                ? '后端护栏复核通过（0 拦截）'
                : backendScanBadge.status === 'blocked'
                  ? `后端护栏拦截：${backendScanBadge.blockCount ?? 0} 处红线/隐私`
                  : backendScanBadge.message || '后端护栏复核暂不可用（当前仅本地扫描）'}
          </div>
        )}
      </div>

      {onApplyAll && analysis.blocks.length > 0 && (
        <button type="button" className="cp-btn primary block" disabled={fixable === 0} onClick={onApplyAll}>
          <Wand2 size={14} />
          {fixable > 0 ? `预览规则改写 Diff（${fixable} 处红线）` : '红线需人工改写'}
        </button>
      )}

      <div className="cp-section">
        <button
          type="button"
          className="st-collapse-head"
          aria-expanded={checklistOpen}
          onClick={() => setChecklistOpen((v) => !v)}
        >
          <span className="cp-section-title">
            签发就绪度
            <span className="cp-section-aside">
              {ready}/{applicable.length}
            </span>
          </span>
          {checklistOpen ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
        </button>
        {checklistOpen && <ReadinessChecklist items={analysis.checklist} />}
      </div>

      <div className="cp-section">
        <div className="cp-section-title">
          风险明细<span className="cp-count">{analysis.findings.length}</span>
        </div>
        {empty ? (
          <p className="cp-hint">在左侧大画布起草或粘贴内容后，将在此列出命中的红线词与改写建议。</p>
        ) : (
          <FindingList findings={analysis.findings} activeId={activeId} onSelect={onSelect} onApply={onApply} />
        )}
      </div>
    </div>
  );
}
