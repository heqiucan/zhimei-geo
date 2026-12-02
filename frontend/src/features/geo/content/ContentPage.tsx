import { useEffect, useMemo, useState, type FormEvent } from 'react';
import {
  ArrowLeft,
  CheckCircle2,
  Copy,
  Database,
  ExternalLink,
  FileCheck2,
  GitCompareArrows,
  Link2,
  Save,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import type { GeoProject } from '../../../api/types';
import { PreviewTag } from '../../../shared/geoComponents';
import {
  CHANNEL_LABELS,
  scanMedicalTextLocal,
  type ChannelType,
  type PreviewDraft,
} from '../../../shared/geoPreviewData';
import { useGeoStore } from '../../../shared/geoStore';

const STATUS_LABELS: Record<PreviewDraft['status'], string> = {
  draft: '草稿编辑中',
  in_review: '待合规终审',
  approved: '已签发可发布',
  published: '已登记发布',
};

export default function ContentPage({ project }: { project: GeoProject }) {
  const {
    getProjectData,
    updateDraftBody,
    saveDraftRevision,
    approveDraft,
    addPublication,
    focusedDraftId,
    setFocusedDraftId,
    notify,
  } = useGeoStore();
  const { drafts } = getProjectData(project);

  const [activeId, setActiveId] = useState<string>(() => focusedDraftId || drafts[0]?.id || '');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [activeChannel, setActiveChannel] = useState<ChannelType>('official_web');
  const [showDiff, setShowDiff] = useState(false);
  const [newPubChannel, setNewPubChannel] = useState<ChannelType>('zhihu');
  const [newPubUrl, setNewPubUrl] = useState('');

  useEffect(() => {
    if (focusedDraftId && drafts.some((d) => d.id === focusedDraftId)) {
      setActiveId(focusedDraftId);
      setFocusedDraftId('');
    }
  }, [focusedDraftId, drafts, setFocusedDraftId]);

  const activeDraft = drafts.find((d) => d.id === activeId) || null;
  const currentBody = activeDraft ? activeDraft.channel_bodies[activeChannel] : '';
  const previousBody = activeDraft?.previous_bodies?.[activeChannel] || '';
  const guardrail = useMemo(() => scanMedicalTextLocal(currentBody), [currentBody]);

  const filteredDrafts = drafts.filter((d) => statusFilter === 'all' || d.status === statusFilter);

  const handleAddPublication = (e: FormEvent) => {
    e.preventDefault();
    if (!activeDraft || !newPubUrl.trim()) return;
    addPublication(project, activeDraft.id, newPubChannel, newPubUrl);
    setNewPubUrl('');
  };

  const copyCurrentBody = () => {
    navigator.clipboard?.writeText(currentBody).catch(() => {});
    notify(`已复制「${CHANNEL_LABELS[activeChannel]}」正文到剪贴板。`);
  };

  if (!activeDraft) {
    return (
      <section className="card">
        <div className="section-head" style={{ marginBottom: 14 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <h2>GEO 信源内容台账</h2>
            <PreviewTag label="B 线 · 实时医美合规护栏" />
          </div>
          <select
            className="filter-select"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="all">全部状态 ({drafts.length})</option>
            <option value="in_review">待合规终审</option>
            <option value="approved">已签发可发布</option>
            <option value="published">已登记发布</option>
          </select>
        </div>
        <div className="table-scroll">
          <table className="table">
            <thead>
              <tr>
                <th>内容标题</th>
                <th>医美模板</th>
                <th>修订版</th>
                <th>事实快照</th>
                <th>已登记渠道</th>
                <th>状态</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {filteredDrafts.map((draft) => (
                <tr key={draft.id}>
                  <td><strong>{draft.title}</strong></td>
                  <td className="muted">{draft.template_label}</td>
                  <td><span className="badge">v{draft.revision}</span></td>
                  <td>{draft.source_snapshots.length} 份锁定快照</td>
                  <td>{draft.publications.length} 个链接</td>
                  <td>
                    <span className={`badge ${draft.status === 'approved' || draft.status === 'published' ? 'good' : 'warn'}`}>
                      {STATUS_LABELS[draft.status]}
                    </span>
                  </td>
                  <td>
                    <button type="button" className="btn primary" onClick={() => setActiveId(draft.id)}>
                      进入双栏审校台
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    );
  }

  return (
    <>
      <section className="card">
        <div className="section-head">
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <button type="button" className="btn" onClick={() => setActiveId('')}>
              <ArrowLeft size={14} />
              返回列表 ({drafts.length})
            </button>
            <div>
              <strong>{activeDraft.title}</strong>
              <div className="muted">
                {activeDraft.template_label} · 修订版 v{activeDraft.revision}
              </div>
            </div>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <span className={`badge ${activeDraft.status === 'approved' || activeDraft.status === 'published' ? 'good' : 'warn'}`}>
              {STATUS_LABELS[activeDraft.status]}
            </span>
            <button type="button" className="btn" onClick={() => setShowDiff((v) => !v)}>
              <GitCompareArrows size={14} />
              {showDiff ? '收起版本对比' : '版本对比'}
            </button>
            <button
              type="button"
              className="btn"
              onClick={() => saveDraftRevision(project, activeDraft.id, activeChannel)}
            >
              <Save size={14} />
              存为新版本
            </button>
            <button type="button" className="btn" onClick={copyCurrentBody}>
              <Copy size={14} />
              复制稿件
            </button>
            <button
              type="button"
              className="btn primary"
              disabled={!guardrail.passed}
              title={guardrail.passed ? '通过红线检查，可签发' : '存在未消除的医美红线拦截，禁止签发'}
              onClick={() => approveDraft(project, activeDraft.id)}
            >
              <FileCheck2 size={15} />
              {guardrail.passed ? '合规终审签发' : '存在红线 · 禁止签发'}
            </button>
          </div>
        </div>
      </section>

      <div className="split-review">
        {/* Left pane: Multi-channel editor */}
        <section className="card" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div className="section-head">
            <h3 style={{ margin: 0 }}>一鱼多吃 · 多渠道合规稿件编辑</h3>
            <PreviewTag label="可改稿测试右侧实时红线拦截" />
          </div>

          <div className="chip-row">
            {(Object.keys(CHANNEL_LABELS) as ChannelType[]).map((ch) => (
              <button
                key={ch}
                type="button"
                className={`chip ${activeChannel === ch ? 'active' : ''}`}
                onClick={() => setActiveChannel(ch)}
              >
                {CHANNEL_LABELS[ch]}
              </button>
            ))}
          </div>

          {showDiff && (
            <div className="diff-box">
              <div className="alert">
                <div className="muted" style={{ marginBottom: 6 }}>上一修订版对照</div>
                <pre className="code-block" style={{ maxHeight: 200 }}>
                  {previousBody || '当前为首个版本（修改后点击“存为新版本”即可保留上一版对比）。'}
                </pre>
              </div>
              <div className="alert">
                <div className="muted" style={{ marginBottom: 6 }}>当前编辑版本 (v{activeDraft.revision})</div>
                <pre className="code-block" style={{ maxHeight: 200 }}>
                  {currentBody}
                </pre>
              </div>
            </div>
          )}

          <div className="field">
            <label>
              正文内容（试填“永久有效”“术前术后对比”或手机号，右侧立刻红线拦截并锁死签发）
            </label>
            <textarea
              rows={18}
              value={currentBody}
              onChange={(e) => updateDraftBody(project, activeDraft.id, activeChannel, e.target.value)}
              style={{ lineHeight: 1.65, fontFamily: 'inherit' }}
            />
          </div>
        </section>

        {/* Right pane: Compliance Guardrail + Frozen Fact Snapshots + Publication URLs */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <section className="card">
            <div className="section-head" style={{ marginBottom: 10 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                {guardrail.passed ? (
                  <ShieldCheck size={18} color="var(--good)" />
                ) : (
                  <ShieldAlert size={18} color="var(--danger)" />
                )}
                <h3>ComplianceAgent · 医美红线扫描</h3>
              </div>
              <span className={`badge ${guardrail.passed ? 'good' : 'danger'}`}>
                {guardrail.passed ? '0 拦截 · 可签发' : `${guardrail.findings.length} 项硬拦截`}
              </span>
            </div>

            {guardrail.passed ? (
              <div className="alert" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <CheckCircle2 size={15} color="var(--good)" />
                <span className="muted">
                  未命中广告法极限词、疗效承诺、术前术后对比及隐私号码；仍须人工复核事实准确性。
                </span>
              </div>
            ) : (
              <div className="alert error" role="alert">
                {guardrail.findings.map((f, idx) => (
                  <div key={idx} style={{ marginBottom: 6 }}>
                    <strong>[{f.rule}] 命中「{f.matched}」</strong>
                    <div>{f.message}</div>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section className="card">
            <div className="section-head" style={{ marginBottom: 10 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <Database size={16} color="var(--accent)" />
                <h3>锁定事实原文快照（不可篡改）</h3>
              </div>
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              {activeDraft.source_snapshots.map((snap, idx) => (
                <div key={idx} className="alert">
                  <div>
                    <strong>[{idx + 1}] {snap.title}</strong>{' '}
                    <span className="badge">v{snap.version}</span>
                  </div>
                  <p className="muted" style={{ margin: '6px 0 0', lineHeight: 1.5 }}>
                    {snap.excerpt}
                  </p>
                </div>
              ))}
            </div>
          </section>

          <section className="card">
            <div className="section-head" style={{ marginBottom: 10 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <Link2 size={16} color="var(--accent)" />
                <h3>多渠道发布 URL 台账</h3>
              </div>
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginBottom: 12 }}>
              {activeDraft.publications.map((pub) => (
                <div key={pub.id} className="alert" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                  <div style={{ minWidth: 0 }}>
                    <span className="badge">{CHANNEL_LABELS[pub.channel]}</span>
                    <div className="muted" style={{ overflow: 'hidden', textOverflow: 'ellipsis', marginTop: 4 }}>
                      {pub.url}
                    </div>
                  </div>
                  <ExternalLink size={14} color="var(--text-muted)" />
                </div>
              ))}
              {activeDraft.publications.length === 0 && (
                <div className="muted">尚无外部发布记录，审核签发并发布后请在此登记链接。</div>
              )}
            </div>

            <form onSubmit={handleAddPublication} style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <select
                className="filter-select"
                value={newPubChannel}
                onChange={(e) => setNewPubChannel(e.target.value as ChannelType)}
              >
                {(Object.keys(CHANNEL_LABELS) as ChannelType[]).map((ch) => (
                  <option key={ch} value={ch}>{CHANNEL_LABELS[ch]}</option>
                ))}
              </select>
              <div style={{ display: 'flex', gap: 8 }}>
                <input
                  type="url"
                  required
                  value={newPubUrl}
                  onChange={(e) => setNewPubUrl(e.target.value)}
                  placeholder="https://www.zhihu.com/question/..."
                  style={{
                    flex: 1,
                    padding: '8px 10px',
                    borderRadius: 8,
                    border: '1px solid var(--border)',
                    background: 'var(--bg)',
                  }}
                />
                <button type="submit" className="btn">登记</button>
              </div>
            </form>
          </section>

          <section className="card">
            <h3 style={{ marginTop: 0, marginBottom: 8 }}>合规审校留痕</h3>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }} className="muted">
              {activeDraft.audit_trail.map((item, idx) => (
                <div key={idx}>
                  • <strong>{item.actor}</strong>：{item.action}（{item.time}）
                </div>
              ))}
            </div>
          </section>
        </div>
      </div>
    </>
  );
}
