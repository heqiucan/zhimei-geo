import { useMemo } from 'react';
import { AlertTriangle, CheckCircle2, Database, ShieldAlert } from 'lucide-react';
import type { KnowledgeSourceItem } from '../../../../api/types';

export interface FactSnapshotRef {
  title: string;
  category: string;
  version: number;
  approval_number?: string;
  excerpt: string;
  expiry_state?: string;
}

export default function FactVerificationTab({
  text,
  boundFacts,
  snapshotFacts,
}: {
  text: string;
  boundFacts: KnowledgeSourceItem[];
  snapshotFacts?: FactSnapshotRef[];
}) {
  const effectiveFacts: FactSnapshotRef[] = useMemo(() => {
    if (snapshotFacts && snapshotFacts.length > 0) return snapshotFacts;
    return boundFacts.map((f) => ({
      title: f.title,
      category: f.category,
      version: f.current_version,
      approval_number: f.approval_number,
      excerpt: f.content_text,
      expiry_state: f.expiry_state,
    }));
  }, [boundFacts, snapshotFacts]);

  const audit = useMemo(() => {
    const citedSet = new Set<number>();
    for (const m of text.matchAll(/\[(\d+)\]/g)) {
      citedSet.add(Number(m[1]));
    }
    const citedIndices = Array.from(citedSet).sort((a, b) => a - b);
    const outOfRange = citedIndices.filter((n) => n < 1 || n > effectiveFacts.length);

    // Check paragraphs containing price or percentage claims without any [n] citation
    const unverifiedClaims: string[] = [];
    for (const para of text.split('\n')) {
      const t = para.trim();
      if (!t || /\[\d+\]/.test(t)) continue;
      const matches = t.match(/(?:¥|￥)\s*\d[\d,.]*|\d+(?:\.\d+)?\s*(?:%|元|万元)/g);
      if (matches) {
        for (const item of matches) {
          if (unverifiedClaims.length < 8) unverifiedClaims.push(item);
        }
      }
    }

    const expiringFacts = effectiveFacts.filter(
      (f) => f.expiry_state === 'expiring_soon' || f.expiry_state === 'expired'
    );

    return { citedIndices, outOfRange, unverifiedClaims, expiringFacts };
  }, [text, effectiveFacts]);

  const citedCount = effectiveFacts.filter((_, i) => audit.citedIndices.includes(i + 1)).length;

  return (
    <div className="cp-inspector">
      <div className="st-verify-summary">
        <div className="st-verify-row">
          <span>事实引用覆盖</span>
          <strong>
            {citedCount} / {effectiveFacts.length} 份
          </strong>
        </div>
        <div className="st-verify-row">
          <span>越界引用编号</span>
          <strong className={audit.outOfRange.length ? 'st-danger-txt' : 'st-good-txt'}>
            {audit.outOfRange.length ? audit.outOfRange.map((n) => `[${n}]`).join('、') : '0 处'}
          </strong>
        </div>
        <div className="st-verify-row">
          <span>无出处金额 / 比例</span>
          <strong className={audit.unverifiedClaims.length ? 'st-warn-txt' : 'st-good-txt'}>
            {audit.unverifiedClaims.length ? `${audit.unverifiedClaims.length} 处` : '0 处'}
          </strong>
        </div>
      </div>

      {audit.outOfRange.length > 0 && (
        <div className="cp-callout danger" style={{ marginTop: 12 }}>
          <ShieldAlert size={15} />
          <span>
            正文出现越界编号 {audit.outOfRange.map((n) => `[${n}]`).join('、')}，超出当前绑定的{' '}
            {effectiveFacts.length} 份事实范围，请核实修正。
          </span>
        </div>
      )}

      {audit.unverifiedClaims.length > 0 && (
        <div className="cp-callout" style={{ marginTop: 10 }}>
          <AlertTriangle size={15} color="var(--warn)" />
          <span>
            检测到未附 [n] 来源的数据表述：{audit.unverifiedClaims.join('、')}，建议补充对应权威事实标注或删除。
          </span>
        </div>
      )}

      {audit.expiringFacts.length > 0 && (
        <div className="cp-callout" style={{ marginTop: 10 }}>
          <AlertTriangle size={15} color="var(--warn)" />
          <span>
            所选事实中有 {audit.expiringFacts.length} 份即将到期或已过期，签发前请确认最新广审/授权文件。
          </span>
        </div>
      )}

      <div className="cp-section">
        <div className="cp-section-title">
          当前锚定的权威事实<span className="cp-count">{effectiveFacts.length}</span>
        </div>
        {effectiveFacts.length === 0 ? (
          <div className="cp-empty">
            <Database size={16} style={{ marginBottom: 4 }} />
            <div>尚未绑定已审核事实，请点画布顶部「修改配置」勾选。</div>
          </div>
        ) : (
          effectiveFacts.map((f, idx) => {
            const used = audit.citedIndices.includes(idx + 1);
            return (
              <div key={`${f.title}-${idx}`} className="cp-snap">
                <div className="cp-snap-head">
                  <span className="cp-snap-no">[{idx + 1}]</span>
                  <strong>{f.title}</strong>
                  <span className="cp-tag">v{f.version}</span>
                </div>
                <em>
                  {f.category}
                  {f.approval_number ? ` · 广审 ${f.approval_number}` : ''}
                </em>
                <p>{f.excerpt}</p>
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  {used ? (
                    <span className="cp-tag good">
                      <CheckCircle2 size={11} style={{ marginRight: 3 }} />
                      正文已引用
                    </span>
                  ) : (
                    <span className="cp-tag">正文未引用</span>
                  )}
                  {f.expiry_state === 'expiring_soon' && <span className="cp-tag warn">即将到期</span>}
                  {f.expiry_state === 'expired' && <span className="cp-tag danger">已过期</span>}
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
