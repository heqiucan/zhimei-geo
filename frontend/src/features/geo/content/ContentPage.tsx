import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react';
import {
  ArrowLeft,
  Check,
  ChevronRight,
  Copy,
  Database,
  ExternalLink,
  FileCheck2,
  GitCompareArrows,
  Link2,
  Loader2,
  Save,
  Search,
  Send,
  ShieldCheck,
  Sparkles,
  Undo2,
} from 'lucide-react';
import { api } from '../../../api/client';
import type { GeoProject, UserProfile, WorkflowDraftItem } from '../../../api/types';
import type { GeoTab } from '../../../app/navigation';
import { useGeoStore } from '../../../shared/geoStore';
import AutoPublishPanel from './AutoPublishPanel';
import AiStudioPanel from './AiStudioPanel';
import ComplianceInspector from './compliance/ComplianceInspector';
import {
  analyzeCompliance,
  applyAllFixes,
  applyFinding,
  lineDiff,
  type Finding,
} from './compliance/complianceEngine';
import { PUBLISH_CHANNELS, channelShort, templateLabel } from './compliance/channels';
import HighlightEditor, { type HighlightEditorHandle } from './compliance/HighlightEditor';
import './compliance/compliance.css';
import './review.css';

export type ContentSection = 'studio' | 'review';
type ReviewSubTab = 'ledger' | 'publish' | 'records';
type InspectorTab = 'compliance' | 'facts' | 'publish' | 'activity';

const STATUS_META: Record<string, { label: string; tone: 'warn' | 'good' | 'info' | 'muted' }> = {
  draft: { label: '草稿', tone: 'muted' },
  in_review: { label: '待审核', tone: 'warn' },
  approved: { label: '审核通过', tone: 'good' },
  published: { label: '已发布', tone: 'info' },
  rejected: { label: '已驳回', tone: 'warn' },
};

const STATUS_FILTERS: { id: string; label: string }[] = [
  { id: 'all', label: '全部' },
  { id: 'draft', label: '草稿' },
  { id: 'in_review', label: '待审核' },
  { id: 'approved', label: '审核通过' },
  { id: 'published', label: '已发布' },
  { id: 'rejected', label: '已驳回' },
];

const fmtTime = (iso?: string | null) => (iso ? iso.slice(0, 16).replace('T', ' ') : '—');

function StatusChip({ status }: { status: string }) {
  const m = STATUS_META[status] || { label: status, tone: 'muted' as const };
  return (
    <span className={`cp-status ${m.tone}`}>
      <i />
      {m.label}
    </span>
  );
}

function MiniScore({ score, blocks }: { score: number; blocks: number }) {
  const tone = blocks > 0 ? 'danger' : score >= 90 ? 'good' : score >= 75 ? 'info' : 'warn';
  return (
    <div className="cp-miniscore">
      <div className="cp-minibar">
        <span className={tone} style={{ width: `${score}%` }} />
      </div>
      <strong>{score}</strong>
    </div>
  );
}

export default function ContentPage({
  project,
  userRole,
  section = 'review',
  onNavigate,
}: {
  project: GeoProject;
  userRole: UserProfile['role'];
  section?: ContentSection;
  onNavigate: (tab: GeoTab) => void;
}) {
  const { focusedDraftId, setFocusedDraftId, notify } = useGeoStore();
  const editorRef = useRef<HighlightEditorHandle>(null);

  const [drafts, setDrafts] = useState<WorkflowDraftItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const [reviewTab, setReviewTab] = useState<ReviewSubTab>('ledger');
  const [activeId, setActiveId] = useState('');
  const [editorBody, setEditorBody] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [ledgerView, setLedgerView] = useState<'board' | 'list'>('board');
  const [query, setQuery] = useState('');
  const [showDiff, setShowDiff] = useState(false);
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>('compliance');
  const [activeFindingId, setActiveFindingId] = useState<string | null>(null);
  const [newPubChannel, setNewPubChannel] = useState('official_web');
  const [newPubUrl, setNewPubUrl] = useState('');

  const canReview = userRole === 'org_admin' || userRole === 'compliance_reviewer';
  const canWrite = userRole === 'org_admin' || userRole === 'operator';
  const canRevise = userRole !== 'viewer';
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState('');
  const [comment, setComment] = useState('');

  useEffect(() => {
    if (section === 'studio') setActiveId('');
  }, [section]);

  const loadDrafts = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const list = await api.listWorkflowDrafts(project.id);
      setDrafts(list);
      if (focusedDraftId && list.some((d) => d.id === focusedDraftId)) {
        const picked = list.find((d) => d.id === focusedDraftId)!;
        setActiveId(picked.id);
        setEditorBody(picked.body_md);
        setFocusedDraftId('');
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载内容草稿失败');
    } finally {
      setLoading(false);
    }
  }, [project.id, focusedDraftId, setFocusedDraftId]);

  useEffect(() => {
    void loadDrafts();
  }, [loadDrafts]);

  const activeDraft = drafts.find((d) => d.id === activeId) || null;
  const dirty = activeDraft ? editorBody !== activeDraft.body_md : false;

  const analysis = useMemo(
    () => analyzeCompliance(editorBody, { boundFactCount: activeDraft?.source_snapshots.length ?? 0 }),
    [editorBody, activeDraft?.source_snapshots.length]
  );

  const ledgerRows = useMemo(
    () => drafts.map((d) => ({ draft: d, analysis: analyzeCompliance(d.body_md, { boundFactCount: d.source_snapshots.length }) })),
    [drafts]
  );

  const kpis = useMemo(() => {
    const pending = drafts.filter((d) => d.status === 'in_review' || d.status === 'draft').length;
    const approved = drafts.filter((d) => d.status === 'approved').length;
    const published = drafts.filter((d) => d.status === 'published').length;
    const withBlocks = ledgerRows.filter((r) => r.analysis.blocks.length > 0).length;
    const avg = ledgerRows.length ? Math.round(ledgerRows.reduce((s, r) => s + r.analysis.score, 0) / ledgerRows.length) : null;
    return { pending, approved, published, withBlocks, avg };
  }, [drafts, ledgerRows]);

  const filteredRows = ledgerRows.filter(
    ({ draft }) =>
      (statusFilter === 'all' || draft.status === statusFilter) &&
      (!query.trim() || draft.title.toLowerCase().includes(query.trim().toLowerCase()))
  );

  const allPublications = useMemo(
    () => drafts.flatMap((d) => d.publications.map((p) => ({ ...p, draftTitle: d.title, draftId: d.id }))),
    [drafts]
  );

  const openDraft = (d: WorkflowDraftItem) => {
    setActiveId(d.id);
    setEditorBody(d.body_md);
    setShowDiff(false);
    setInspectorTab('compliance');
    setActiveFindingId(null);
    setRejecting(false);
    setReason('');
    setComment('');
    setError('');
  };

  const replaceDraft = (updated: WorkflowDraftItem) =>
    setDrafts((prev) => prev.map((d) => (d.id === updated.id ? updated : d)));

  const runAction = async (
    action: () => Promise<WorkflowDraftItem>,
    done: string,
    failed: string,
    keepText = false
  ) => {
    setBusy(true);
    setError('');
    try {
      const updated = await action();
      replaceDraft(updated);
      if (!keepText) setEditorBody(updated.body_md);
      notify(done);
      return true;
    } catch (err) {
      setError(err instanceof Error ? err.message : failed);
      return false;
    } finally {
      setBusy(false);
    }
  };

  const handleSaveRevision = async () => {
    if (!activeDraft || !editorBody.trim()) return;
    // 草稿与已驳回稿件保存后仍是草稿；其它状态改了正文必须重新审核
    const submit = !['draft', 'rejected'].includes(activeDraft.status);
    await runAction(
      () => api.createDraftRevision(project.id, activeDraft.id, { body_md: editorBody, submit }),
      submit ? '已保存新版本，等待审核。' : '草稿已保存。',
      '保存失败'
    );
  };

  const handleSubmitReview = async () => {
    if (!activeDraft) return;
    await runAction(
      () =>
        dirty
          ? api.createDraftRevision(project.id, activeDraft.id, { body_md: editorBody, submit: true })
          : api.submitDraft(project.id, activeDraft.id),
      '已提交审核。',
      '提交失败'
    );
  };

  const handleReject = async (e: FormEvent) => {
    e.preventDefault();
    if (!activeDraft || reason.trim().length < 2) return;
    const ok = await runAction(
      () => api.rejectDraft(project.id, activeDraft.id, reason.trim()),
      '已驳回，原因已记录。',
      '驳回失败'
    );
    if (ok) {
      setRejecting(false);
      setReason('');
    }
  };

  const handleComment = async (e: FormEvent) => {
    e.preventDefault();
    if (!activeDraft || !comment.trim()) return;
    const ok = await runAction(
      () => api.addDraftComment(project.id, activeDraft.id, comment.trim()),
      '评论已添加。',
      '评论失败',
      true
    );
    if (ok) setComment('');
  };

  const handleApprove = async () => {
    if (!activeDraft || !analysis.passed) return;
    setBusy(true);
    setError('');
    try {
      let target = activeDraft;
      if (dirty) target = await api.createDraftRevision(project.id, activeDraft.id, { body_md: editorBody });
      const approved = await api.approveWorkflowDraft(project.id, target.id);
      replaceDraft(approved);
      setEditorBody(approved.body_md);
      notify(`审核通过 v${approved.current_revision}。`);
    } catch (err) {
      setError(err instanceof Error ? err.message : '签发失败');
    } finally {
      setBusy(false);
    }
  };

  const handleAddPublication = async (e: FormEvent) => {
    e.preventDefault();
    if (!activeDraft || !newPubUrl.trim()) return;
    setBusy(true);
    setError('');
    try {
      const updated = await api.recordDraftPublication(project.id, activeDraft.id, {
        channel: newPubChannel,
        published_url: newPubUrl.trim(),
      });
      replaceDraft(updated);
      setNewPubUrl('');
      notify('外部发布 URL 已登记，待下一复测周期验证收录变化。');
    } catch (err) {
      setError(err instanceof Error ? err.message : '登记发布链接失败');
    } finally {
      setBusy(false);
    }
  };

  const handleSelectFinding = (f: Finding) => {
    setActiveFindingId(f.id);
    editorRef.current?.focusRange(f.start, f.end);
  };

  /* ───────────── 创作台 ───────────── */
  if (section === 'studio') {
    return (
      <AiStudioPanel
        project={project}
        canWrite={canWrite}
        onDraftCreated={(draftId) => {
          setFocusedDraftId(draftId);
          setReviewTab('ledger');
          onNavigate('content');
          void loadDrafts();
        }}
      />
    );
  }

  /* ───────────── 双栏审校台 ───────────── */
  if (activeDraft) {
    const diff = showDiff ? lineDiff(activeDraft.previous_body_md || '', editorBody) : [];
    const signed = activeDraft.status === 'approved' || activeDraft.status === 'published';
    const editable = activeDraft.status === 'draft' || activeDraft.status === 'rejected';
    const canSign = canReview && analysis.passed && (activeDraft.status === 'in_review' || (signed && dirty));
    const kindLabel = { comment: '评论', submit: '提交审核', approve: '审核通过', reject: '驳回' };
    const timeline = [
      ...activeDraft.comments.map((c) => ({
        t: c.created_at,
        title: `${kindLabel[c.kind]} v${c.revision}`,
        sub: [c.author_name, c.body].filter(Boolean).join('：'),
      })),
      ...activeDraft.publications.map((p) => ({
        t: p.published_at,
        title: `登记发布 · ${channelShort(p.channel)}`,
        sub: p.published_url,
      })),
    ].sort((a, b) => (a.t < b.t ? 1 : -1));

    return (
      <div className="cp-root rv is-workspace">
        <div className="cp-desk-head">
          <button type="button" className="cp-btn ghost" onClick={() => setActiveId('')}>
            <ArrowLeft size={14} />
            台账
          </button>
          <div className="cp-desk-title">
            <strong>{activeDraft.title}</strong>
            <span>
              {channelShort(activeDraft.channel)} · {templateLabel(activeDraft.template_type)} · v{activeDraft.current_revision}
              {dirty && <b className="cp-tag warn">未保存修改</b>}
            </span>
          </div>
          <StatusChip status={activeDraft.status} />
          <div className="cp-desk-actions">
            <button type="button" className={`cp-btn ${showDiff ? 'active' : ''}`} onClick={() => setShowDiff((v) => !v)}>
              <GitCompareArrows size={14} />
              版本对比
            </button>
            <button
              type="button"
              className="cp-btn"
              onClick={() => {
                navigator.clipboard?.writeText(editorBody).catch(() => {});
                notify('正文已复制到剪贴板。');
              }}
            >
              <Copy size={14} />
              复制
            </button>
            {canRevise && (
              <button type="button" className="cp-btn" disabled={busy || !dirty} onClick={handleSaveRevision}>
                {busy ? <Loader2 size={14} className="cp-spin" /> : <Save size={14} />}
                {editable ? '保存草稿' : signed ? '保存并重新送审' : '保存修订版'}
              </button>
            )}
            {canWrite && editable && (
              <button
                type="button"
                className="cp-btn primary"
                disabled={busy || (activeDraft.status === 'rejected' && !dirty)}
                onClick={handleSubmitReview}
              >
                <Send size={14} />
                提交审核
              </button>
            )}
            {canReview && (activeDraft.status === 'in_review' || activeDraft.status === 'approved') && (
              <button type="button" className="cp-btn" disabled={busy || dirty} onClick={() => setRejecting((v) => !v)}>
                <Undo2 size={14} />
                驳回
              </button>
            )}
            {canReview && !editable && (
              <button type="button" className="cp-btn primary" disabled={busy || !canSign} onClick={handleApprove}>
                {busy ? <Loader2 size={14} className="cp-spin" /> : <FileCheck2 size={14} />}
                {!analysis.passed ? '有红线，不能通过' : signed && !dirty ? '已通过' : '审核通过'}
              </button>
            )}
          </div>
        </div>

        {rejecting && (
          <form className="cp-callout neutral rv-reject" onSubmit={handleReject}>
            <input
              className="cp-input"
              autoFocus
              required
              minLength={2}
              maxLength={1000}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="写清楚驳回原因，作者会看到"
              aria-label="驳回原因"
            />
            <button type="submit" className="cp-btn primary" disabled={busy || reason.trim().length < 2}>
              确认驳回
            </button>
            <button type="button" className="cp-btn" onClick={() => setRejecting(false)}>
              取消
            </button>
          </form>
        )}
        {activeDraft.status === 'rejected' && (
          <div className="cp-callout danger">已驳回：{activeDraft.rejection_reason}。修改正文后可重新提交。</div>
        )}
        {error && <div className="cp-callout danger">{error}</div>}
        {!canReview && (
          <div className="cp-callout info">
            <ShieldCheck size={15} />
            <span>审核通过和驳回仅限「集团管理员」与「医务/法务合规员」。</span>
          </div>
        )}

        <div className="cp-desk">
          <section className="cp-panel cp-canvas">
            {showDiff ? (
              <div className="cp-diff">
                <div className="cp-diff-head">
                  <strong>修订对比</strong>
                  <span className="cp-dim">上一修订版 → 当前编辑稿</span>
                </div>
                {activeDraft.previous_body_md ? (
                  <div className="cp-diff-body">
                    {diff.map((l, i) => (
                      <div key={i} className={`cp-diff-line ${l.type}`}>
                        <span>{l.type === 'add' ? '+' : l.type === 'del' ? '−' : ' '}</span>
                        <code>{l.text || ' '}</code>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="cp-empty">当前为首个版本；修改后点击「存为新修订版」即可与历史版本对比。</div>
                )}
              </div>
            ) : (
              <HighlightEditor
                ref={editorRef}
                value={editorBody}
                findings={analysis.findings}
                activeFindingId={activeFindingId}
                onChange={setEditorBody}
                minHeight={460}
              />
            )}
            <div className="cp-statusbar">
              <span className={`cp-dot ${analysis.grade}`} />
              <span className="cp-statusbar-msg">
                {analysis.passed ? '前端扫描通过，签发时后端将再次强制复核。' : `发现 ${analysis.blocks.length} 处红线，修正后方可签发。`}
              </span>
              <span className="cp-dim cp-statusbar-end">
                {analysis.stats.chars} 字 · 引用 {analysis.stats.citations} 条事实
              </span>
            </div>
          </section>

          <aside className="cp-panel cp-side">
            <div className="cp-tabs" role="tablist">
              {(
                [
                  ['compliance', '合规检查'],
                  ['facts', `事实快照 ${activeDraft.source_snapshots.length}`],
                  ['publish', `发布 ${activeDraft.publications.length}`],
                  ['activity', '动态'],
                ] as [InspectorTab, string][]
              ).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  role="tab"
                  aria-selected={inspectorTab === id}
                  className={inspectorTab === id ? 'active' : ''}
                  onClick={() => setInspectorTab(id)}
                >
                  {label}
                </button>
              ))}
            </div>

            <div className="cp-scroll" key={inspectorTab}>
            {inspectorTab === 'compliance' && (
              <ComplianceInspector
                analysis={analysis}
                activeId={activeFindingId}
                onSelect={handleSelectFinding}
                onApply={(f) => setEditorBody((t) => applyFinding(t, f))}
                onApplyAll={() => {
                  const { text, replaced } = applyAllFixes(editorBody);
                  setEditorBody(text);
                  notify(replaced ? `已改写 ${replaced} 处红线，请复核语义后再保存。` : '没有可自动改写的红线。');
                }}
              />
            )}

            {inspectorTab === 'facts' && (
              <div className="cp-inspector">
                <div className="cp-callout neutral">
                  <Database size={15} />
                  <span>生成时锁定的权威事实原文快照，不可篡改，用于追溯每句话的依据。</span>
                </div>
                {activeDraft.source_snapshots.length === 0 && <div className="cp-empty">此稿件没有绑定事实快照。</div>}
                {activeDraft.source_snapshots.map((s, i) => (
                  <div key={i} className="cp-snap">
                    <div className="cp-snap-head">
                      <span className="cp-snap-no">[{i + 1}]</span>
                      <strong>{s.title}</strong>
                      <span className="cp-tag">v{s.version}</span>
                    </div>
                    <em>{s.category}</em>
                    <p>{s.excerpt}</p>
                    {analysis.stats.citedFactIdx.includes(i + 1) ? (
                      <span className="cp-tag good">
                        <Check size={11} />
                        正文已引用
                      </span>
                    ) : (
                      <span className="cp-tag muted">正文未引用</span>
                    )}
                  </div>
                ))}
              </div>
            )}

            {inspectorTab === 'publish' && (
              <div className="cp-inspector">
                {activeDraft.publications.length === 0 ? (
                  <div className="cp-empty">审核通过后即可在此登记官网 / 公众号 / 知乎等发布链接。</div>
                ) : (
                  activeDraft.publications.map((p) => (
                    <a key={p.id} className="cp-pub" href={p.published_url} target="_blank" rel="noreferrer">
                      <span className="cp-tag">{channelShort(p.channel)}</span>
                      <span className="cp-pub-url">{p.published_url}</span>
                      <ExternalLink size={13} />
                    </a>
                  ))
                )}
                <form className="cp-pub-form" onSubmit={handleAddPublication}>
                  <select className="cp-input" value={newPubChannel} onChange={(e) => setNewPubChannel(e.target.value)}>
                    {PUBLISH_CHANNELS.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.label}
                      </option>
                    ))}
                  </select>
                  <input
                    className="cp-input"
                    type="url"
                    required
                    value={newPubUrl}
                    onChange={(e) => setNewPubUrl(e.target.value)}
                    placeholder="https://…"
                  />
                  <button type="submit" className="cp-btn primary block" disabled={busy || !signed || !canWrite}>
                    <Link2 size={13} />
                    登记发布链接
                  </button>
                  {!signed && <span className="cp-hint">仅审核通过的稿件可登记发布链接。</span>}
                </form>
              </div>
            )}

            {inspectorTab === 'activity' && (
              <div className="cp-inspector">
                {canRevise && (
                  <form className="cp-pub-form" onSubmit={handleComment}>
                    <input
                      className="cp-input"
                      maxLength={1000}
                      value={comment}
                      onChange={(e) => setComment(e.target.value)}
                      placeholder="写一条审校意见"
                      aria-label="审校意见"
                    />
                    <button type="submit" className="cp-btn block" disabled={busy || !comment.trim()}>
                      添加评论
                    </button>
                  </form>
                )}
                {timeline.length === 0 && <div className="cp-empty">还没有审校记录。</div>}
                <ol className="cp-timeline">
                  {timeline.map((e, i) => (
                    <li key={i}>
                      <i />
                      <div>
                        <strong>{e.title}</strong>
                        <span>{e.sub}</span>
                        <em>{fmtTime(e.t)}</em>
                      </div>
                    </li>
                  ))}
                </ol>
              </div>
            )}
            </div>
          </aside>
        </div>
      </div>
    );
  }

  /* ───────────── 台账 ───────────── */
  // 优先处理：先看含红线的待审稿，其次最早更新的待审稿
  const waiting = ledgerRows
    .filter((r) => r.draft.status !== 'approved' && r.draft.status !== 'published')
    .sort((a, b) => b.analysis.blocks.length - a.analysis.blocks.length || (a.draft.updated_at < b.draft.updated_at ? -1 : 1));
  const next = waiting[0];
  const lanes = [
    { id: 'draft', label: '草稿', hint: '继续编辑' },
    { id: 'in_review', label: '待审核', hint: '等待审核' },
    { id: 'rejected', label: '已驳回', hint: '修改后重提' },
    { id: 'approved', label: '审核通过', hint: '可以发布' },
    { id: 'published', label: '已发布', hint: '已登记链接' },
  ];
  const laneOf = (status: string) => (lanes.some((l) => l.id === status) ? status : 'draft');
  const searched = ledgerRows.filter(({ draft }) => draft.title.toLowerCase().includes(query.trim().toLowerCase()));

  return (
    <div className="cp-root rv">
      <header className="cp-page-head">
        <div>
          <h2>内容审校与发布</h2>
          <p>提交、审核、发布。含红线词的稿件无法通过审核。</p>
        </div>
        <button type="button" className="cp-btn primary" onClick={() => onNavigate('content_studio')}>
          <Sparkles size={14} />
          新建合规内容
        </button>
      </header>

      {!loading && drafts.length > 0 && (
        <section className={`rv-next ${next?.analysis.blocks.length ? 'blocked' : ''}`}>
          {next ? (
            <>
              <div className="rv-ring" style={{ '--p': next.analysis.score } as React.CSSProperties}>
                <strong>{next.analysis.score}</strong>
              </div>
              <div className="rv-next-text">
                <span>下一篇要处理（共 {waiting.length} 篇未通过）</span>
                <h3>{next.draft.title}</h3>
                <p>
                  {next.analysis.blocks.length
                    ? `发现 ${next.analysis.blocks.length} 处红线，修正后才能通过`
                    : '本地扫描未发现红线'}
                </p>
              </div>
              <button type="button" className="cp-btn primary" onClick={() => openDraft(next.draft)}>
                打开审校
                <ChevronRight size={15} />
              </button>
            </>
          ) : (
            <div className="rv-next-text">
              <h3>没有待处理的稿件</h3>
              <p>
                {kpis.approved} 篇审核通过，{kpis.published} 篇已发布
              </p>
            </div>
          )}
        </section>
      )}

      <div className="cp-tabs main" role="tablist">
        {(
          [
            ['ledger', '内容台账', drafts.length, <FileCheck2 key="a" size={14} />],
            ['publish', '发布计划', drafts.reduce((n, d) => n + d.publish_plans.filter((x) => x.status === 'planned').length, 0), <Send key="b" size={14} />],
            ['records', '发布回链', allPublications.length, <Link2 key="c" size={14} />],
          ] as [ReviewSubTab, string, number | undefined, ReactNode][]
        ).map(([id, label, count, icon]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={reviewTab === id}
            className={reviewTab === id ? 'active' : ''}
            onClick={() => setReviewTab(id)}
          >
            {icon}
            {label}
            {count !== undefined && <span className="cp-count">{count}</span>}
          </button>
        ))}
      </div>

      {reviewTab === 'publish' ? (
        <div className="cp-fade" key="publish">
          <AutoPublishPanel
            projectId={project.id}
            drafts={drafts}
            canWrite={canWrite}
            onUpdated={replaceDraft}
            onGoReview={() => setReviewTab('ledger')}
          />
        </div>
      ) : reviewTab === 'records' ? (
        <section className="cp-panel cp-fade" key="records">
          {allPublications.length === 0 ? (
            <div className="cp-empty big">
              <Link2 size={22} />
              <strong>尚未登记外部发布链接</strong>
              <span>在审校台签发内容后，登记官网、知乎或公众号链接即可追踪收录。</span>
            </div>
          ) : (
            <div className="cp-table-wrap">
              <table className="cp-table">
                <thead>
                  <tr>
                    <th>内容</th>
                    <th>渠道</th>
                    <th>发布链接</th>
                    <th>登记时间</th>
                  </tr>
                </thead>
                <tbody>
                  {allPublications.map((p) => (
                    <tr key={p.id}>
                      <td>
                        <strong>{p.draftTitle}</strong>
                      </td>
                      <td>
                        <span className="cp-tag">{channelShort(p.channel)}</span>
                      </td>
                      <td>
                        <a className="cp-link" href={p.published_url} target="_blank" rel="noreferrer">
                          {p.published_url}
                          <ExternalLink size={12} />
                        </a>
                      </td>
                      <td className="cp-dim">{fmtTime(p.published_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ) : (
        <section className="cp-panel cp-fade" key="ledger">
          <div className="cp-filterbar">
            <div className="cp-seg" aria-label="视图">
              <button type="button" className={ledgerView === 'board' ? 'active' : ''} onClick={() => setLedgerView('board')}>
                看板
              </button>
              <button type="button" className={ledgerView === 'list' ? 'active' : ''} onClick={() => setLedgerView('list')}>
                列表
              </button>
            </div>
            {ledgerView === 'list' && (
              <div className="cp-seg">
                {STATUS_FILTERS.map((f) => {
                  const n = f.id === 'all' ? drafts.length : drafts.filter((d) => d.status === f.id).length;
                  return (
                    <button
                      key={f.id}
                      type="button"
                      className={statusFilter === f.id ? 'active' : ''}
                      onClick={() => setStatusFilter(f.id)}
                    >
                      {f.label}
                      <span>{n}</span>
                    </button>
                  );
                })}
              </div>
            )}
            <label className="cp-search">
              <Search size={14} />
              <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="搜索内容标题" />
            </label>
          </div>

          {error && <div className="cp-callout danger">{error}</div>}

          {loading && drafts.length === 0 ? (
            <div className="cp-skeleton tall" />
          ) : ledgerView === 'board' && drafts.length > 0 ? (
            <div className="rv-board">
              {lanes.map((lane) => {
                const rows = searched.filter((r) => laneOf(r.draft.status) === lane.id);
                return (
                  <div key={lane.id} className={`rv-lane ${lane.id}`}>
                    <header>
                      <h4>
                        {lane.label}
                        <span>{rows.length}</span>
                      </h4>
                      <small>{lane.hint}</small>
                    </header>
                    {rows.length === 0 && <div className="rv-none">暂无稿件</div>}
                    {rows.map(({ draft, analysis: a }) => (
                      <button key={draft.id} type="button" className="rv-card" onClick={() => openDraft(draft)}>
                        <strong>{draft.title}</strong>
                        <span>
                          {channelShort(draft.channel)}，{templateLabel(draft.template_type)}，v{draft.current_revision}
                        </span>
                        <div>
                          <b className={a.blocks.length ? 'bad' : 'ok'}>
                            {a.blocks.length ? `${a.blocks.length} 处红线` : '无红线'}
                          </b>
                          <em>合规分 {a.score}</em>
                        </div>
                        {(lane.id === 'approved' || lane.id === 'published') && (
                          <i aria-hidden>{lane.id === 'approved' ? '通过' : '发布'}</i>
                        )}
                      </button>
                    ))}
                  </div>
                );
              })}
            </div>
          ) : filteredRows.length === 0 ? (
            <div className="cp-empty big">
              <Sparkles size={22} />
              <strong>{drafts.length === 0 ? '还没有内容稿件' : '没有符合条件的稿件'}</strong>
              <span>
                {drafts.length === 0
                  ? '前往「AI 合规创作台」起草，或在「诊断与优化」运行五步流水线。'
                  : '调整状态筛选或搜索关键词。'}
              </span>
              {drafts.length === 0 && (
                <button type="button" className="cp-btn primary" onClick={() => onNavigate('content_studio')}>
                  前往创作台
                </button>
              )}
            </div>
          ) : (
            <div className="cp-table-wrap">
              <table className="cp-table clickable">
                <thead>
                  <tr>
                    <th>内容</th>
                    <th>合规评分</th>
                    <th>红线</th>
                    <th>事实</th>
                    <th>修订</th>
                    <th>状态</th>
                    <th>更新</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {filteredRows.map(({ draft, analysis: a }) => (
                    <tr key={draft.id} onClick={() => openDraft(draft)}>
                      <td>
                        <strong className="cp-row-title">{draft.title}</strong>
                        <div className="cp-dim">
                          {channelShort(draft.channel)} · {templateLabel(draft.template_type)}
                        </div>
                      </td>
                      <td>
                        <MiniScore score={a.score} blocks={a.blocks.length} />
                      </td>
                      <td>
                        {a.blocks.length > 0 ? (
                          <span className="cp-tag danger">{a.blocks.length} 项</span>
                        ) : (
                          <span className="cp-tag good">0</span>
                        )}
                      </td>
                      <td>{draft.source_snapshots.length} 份</td>
                      <td>v{draft.current_revision}</td>
                      <td>
                        <StatusChip status={draft.status} />
                      </td>
                      <td className="cp-dim cp-nowrap">{fmtTime(draft.updated_at)}</td>
                      <td className="cp-chevron">
                        <ChevronRight size={15} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
