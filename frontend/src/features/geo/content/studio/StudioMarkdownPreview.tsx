import { useMemo, useState, type ReactNode } from 'react';
import { Clock, Database, FileText, X } from 'lucide-react';
import type { KnowledgeSourceItem } from '../../../../api/types';
import type { StudioChannel } from '../compliance/channels';

interface CitationEntry {
  index: number;
  title: string;
  category: string;
  version: number;
  approvalNumber: string;
  excerpt: string;
}

function renderInline(
  line: string,
  citations: Map<number, CitationEntry>,
  onPickCite: (idx: number) => void
): ReactNode[] {
  const tokenRe = /(\*\*[^*]+\*\*|`[^`]+`|\[\d+\])/g;
  const nodes: ReactNode[] = [];
  let cursor = 0;
  let key = 0;
  for (const m of line.matchAll(tokenRe)) {
    const start = m.index ?? 0;
    if (start > cursor) {
      nodes.push(line.slice(cursor, start));
    }
    const token = m[0];
    if (token.startsWith('**') && token.endsWith('**')) {
      nodes.push(<strong key={key++}>{token.slice(2, -2)}</strong>);
    } else if (token.startsWith('`') && token.endsWith('`')) {
      nodes.push(
        <code key={key++} className="st-md-code">
          {token.slice(1, -1)}
        </code>
      );
    } else {
      const idx = Number(token.slice(1, -1));
      const matched = citations.get(idx);
      nodes.push(
        <button
          key={key++}
          type="button"
          className={`st-cite-chip ${matched ? '' : 'missing'}`}
          title={matched ? `${matched.title} (v${matched.version})` : `未绑定编号 [${idx}]`}
          onClick={() => onPickCite(idx)}
        >
          [{idx}]
        </button>
      );
    }
    cursor = start + token.length;
  }
  if (cursor < line.length) nodes.push(line.slice(cursor));
  return nodes;
}

export default function StudioMarkdownPreview({
  text,
  channel,
  boundFacts,
  snapshotFacts,
}: {
  text: string;
  channel: StudioChannel;
  boundFacts: KnowledgeSourceItem[];
  snapshotFacts?: { title: string; category: string; version: number; approval_number?: string; excerpt: string }[];
}) {
  const [activeCiteIdx, setActiveCiteIdx] = useState<number | null>(null);

  const citationMap = useMemo(() => {
    const map = new Map<number, CitationEntry>();
    const list: CitationEntry[] =
      snapshotFacts && snapshotFacts.length > 0
        ? snapshotFacts.map((s, i) => ({
            index: i + 1,
            title: s.title,
            category: s.category,
            version: s.version,
            approvalNumber: s.approval_number || '',
            excerpt: s.excerpt,
          }))
        : boundFacts.map((f, i) => ({
            index: i + 1,
            title: f.title,
            category: f.category,
            version: f.current_version,
            approvalNumber: f.approval_number || '',
            excerpt: f.content_text,
          }));
    for (const item of list) map.set(item.index, item);
    return map;
  }, [boundFacts, snapshotFacts]);

  const charCount = text.replace(/\s/g, '').length;
  const estVideoSec = Math.max(1, Math.round(charCount / 4.2));
  const lines = text.split('\n');
  const activeCite = activeCiteIdx !== null ? citationMap.get(activeCiteIdx) || null : null;

  if (!text.trim()) {
    return (
      <div className="st-preview-empty">
        <FileText size={24} />
        <strong>暂无可预览内容</strong>
        <span className="cp-dim">切回「编辑」模式起草或粘贴文案后，即可在此查看排版与 [n] 事实溯源。</span>
      </div>
    );
  }

  return (
    <div className="st-preview-wrap cp-scroll">
      <div className="st-preview-inner">
        <div className="st-preview-meta">
          <span className="cp-tag">{channel.label}</span>
          <span className="cp-tag">{channel.aiHint}</span>
          <span className="cp-dim">{charCount} 字</span>
          {channel.id === 'doctor_video' && (
            <span className="cp-dim st-inline-meta">
              <Clock size={12} />
              约 {estVideoSec} 秒口播
            </span>
          )}
          <span className="cp-dim" style={{ marginLeft: 'auto' }}>
            点击正文中的 [1][2] 可核对事实原文
          </span>
        </div>

        {activeCiteIdx !== null && (
          <div className="st-cite-popover">
            <div className="st-cite-popover-head">
              <strong>
                <Database size={13} />
                {activeCite
                  ? `[${activeCite.index}] ${activeCite.title} · v${activeCite.version}`
                  : `未找到编号 [${activeCiteIdx}] 对应的已选事实`}
              </strong>
              <button
                type="button"
                className="cp-btn ghost icon"
                aria-label="关闭溯源浮框"
                onClick={() => setActiveCiteIdx(null)}
              >
                <X size={13} />
              </button>
            </div>
            {activeCite ? (
              <>
                <div className="cp-dim">
                  {activeCite.category}
                  {activeCite.approvalNumber ? ` · 广审号 ${activeCite.approvalNumber}` : ''}
                </div>
                <p>{activeCite.excerpt}</p>
              </>
            ) : (
              <p className="cp-dim">当前绑定的权威事实共 {citationMap.size} 份，请检查正文编号是否越界。</p>
            )}
          </div>
        )}

        <article className="st-md-body">
          {lines.map((raw, i) => {
            const trimmed = raw.trim();
            if (!trimmed) return <div key={i} className="st-md-gap" />;
            if (trimmed.startsWith('### ')) {
              return <h3 key={i}>{renderInline(trimmed.slice(4), citationMap, setActiveCiteIdx)}</h3>;
            }
            if (trimmed.startsWith('## ')) {
              return <h2 key={i}>{renderInline(trimmed.slice(3), citationMap, setActiveCiteIdx)}</h2>;
            }
            if (trimmed.startsWith('# ')) {
              return <h1 key={i}>{renderInline(trimmed.slice(2), citationMap, setActiveCiteIdx)}</h1>;
            }
            if (trimmed.startsWith('> ')) {
              return <blockquote key={i}>{renderInline(trimmed.slice(2), citationMap, setActiveCiteIdx)}</blockquote>;
            }
            if (/^[-*]\s+/.test(trimmed)) {
              return (
                <div key={i} className="st-md-li">
                  <span className="st-md-bullet">•</span>
                  <div>{renderInline(trimmed.replace(/^[-*]\s+/, ''), citationMap, setActiveCiteIdx)}</div>
                </div>
              );
            }
            const numMatch = trimmed.match(/^(\d+\.)\s+(.*)$/);
            if (numMatch) {
              return (
                <div key={i} className="st-md-li">
                  <span className="st-md-num">{numMatch[1]}</span>
                  <div>{renderInline(numMatch[2], citationMap, setActiveCiteIdx)}</div>
                </div>
              );
            }
            return <p key={i}>{renderInline(trimmed, citationMap, setActiveCiteIdx)}</p>;
          })}
        </article>
      </div>
    </div>
  );
}
