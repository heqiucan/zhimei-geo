import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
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
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import { api } from '../../../api/client';
import type { GeoProject, UserProfile, WorkflowDraftItem } from '../../../api/types';
import type { GeoTab } from '../../../app/navigation';
import { SubTabBar } from '../../../shared/geoCharts';
import { CHANNEL_LABELS, scanMedicalTextLocal, type ChannelType } from '../../../shared/geoPreviewData';
import { useGeoStore } from '../../../shared/geoStore';
import AiStudioPanel from './AiStudioPanel';
import AutoPublishPanel from './AutoPublishPanel';

export type ContentSection = 'studio' | 'review';
type ReviewSubTab = 'review' | 'publish' | 'records';

const STATUS_LABELS: Record<string, string> = {
  draft: '草稿编辑中',
  in_review: '待合规终审',
  approved: '已签发可发布',
  published: '已登记发布',
};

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
  const [drafts, setDrafts] = useState<WorkflowDraftItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [reviewTab, setReviewTab] = useState<ReviewSubTab>('review');
  const [activeId, setActiveId] = useState<string>('');

  useEffect(() => {
    if (section === 'studio') {
      setActiveId('');
    }
  }, [section]);
  const [editorBody, setEditorBody] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [showDiff, setShowDiff] = useState(false);
  const [newPubChannel, setNewPubChannel] = useState<ChannelType>('official_web');
  const [newPubUrl, setNewPubUrl] = useState('');
  const [busy, setBusy] = useState(false);

  const canReview = userRole === 'org_admin' || userRole === 'compliance_reviewer';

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
  const openDraft = (draft: WorkflowDraftItem) => {
    setActiveId(draft.id);
    setEditorBody(draft.body_md);
    setShowDiff(false);
  };

  const liveGuardrail = useMemo(() => scanMedicalTextLocal(editorBody), [editorBody]);
  const dirty = activeDraft ? editorBody !== activeDraft.body_md : false;

  const handleSaveRevision = async () => {
    if (!activeDraft || !editorBody.trim()) return;
    setBusy(true);
    setError('');
    try {
      const updated = await api.createDraftRevision(project.id, activeDraft.id, {
        body_md: editorBody,
      });
      setDrafts((prev) => prev.map((d) => (d.id === updated.id ? updated : d)));
      setEditorBody(updated.body_md);
      notify(`已保存不可变修订版 v${updated.current_revision} 到 PostgreSQL。`);
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存修订版失败');
    } finally {
      setBusy(false);
    }
  };

  const handleApprove = async () => {
    if (!activeDraft || !liveGuardrail.passed) return;
    setBusy(true);
    setError('');
    try {
      let target = activeDraft;
      if (dirty) {
        target = await api.createDraftRevision(project.id, activeDraft.id, { body_md: editorBody });
      }
      const approved = await api.approveWorkflowDraft(project.id, target.id);
      setDrafts((prev) => prev.map((d) => (d.id === approved.id ? approved : d)));
      setEditorBody(approved.body_md);
      notify(`已通过医美红线终审签发 v${approved.current_revision}，审计日志已留痕。`);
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
      setDrafts((prev) => prev.map((d) => (d.id === updated.id ? updated : d)));
      setNewPubUrl('');
      notify('外部发布 URL 已登记落库（待下一复测周期验证收录变化）。');
    } catch (err) {
      setError(err instanceof Error ? err.message : '登记发布链接失败');
    } finally {
      setBusy(false);
    }
  };

  const filteredDrafts = drafts.filter((d) => statusFilter === 'all' || d.status === statusFilter);
  const allPublications = useMemo(
    () =>
      drafts.flatMap((d) =>
        d.publications.map((p) => ({
          ...p,
          draftTitle: d.title,
          draftId: d.id,
        }))
      ),
    [drafts]
  );

  if (section === 'studio') {
    return (
      <AiStudioPanel
        project={project}
        onDraftCreated={(draftId) => {
          setFocusedDraftId(draftId);
          setReviewTab('review');
          onNavigate('content');
          void loadDrafts();
        }}
      />
    );
  }

  if (!activeDraft) {
    return (
      <>
        <section className="card">
          <div className="section-head" style={{ marginBottom: 14 }}>
            <div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                <h2>内容审校与发布</h2>
                <span className="badge good">医美红线硬门禁</span>
              </div>
              <p className="muted" style={{ margin: '6px 0 0' }}>
                双栏医美红线终审签发 → 官方渠道定时自动分发 → 多渠道发布 URL 回链追踪。
              </p>
            </div>
            <button type="button" className="btn primary" onClick={() => onNavigate('content_studio')}>
              <Sparkles size={15} />
              前往 AI 合规创作台
            </button>
          </div>

          <SubTabBar<ReviewSubTab>
            active={reviewTab}
            onChange={setReviewTab}
            items={[
              {
                id: 'review',
                label: '待审校台账',
                count: drafts.length,
                icon: <FileCheck2 size={14} />,
              },
              {
                id: 'publish',
                label: '审后自动分发',
                icon: <Send size={14} />,
              },
              {
                id: 'records',
                label: '发布回链台账',
                count: allPublications.length,
                icon: <Link2 size={14} />,
              },
            ]}
          />
        </section>

        {reviewTab === 'publish' ? (
          <AutoPublishPanel drafts={drafts} onGoReview={() => setReviewTab('review')} />
        ) : reviewTab === 'records' ? (
          <section className="card">
            <div className="section-head" style={{ marginBottom: 14 }}>
              <div>
                <h3>多渠道外部发布 URL 回链台账</h3>
                <span className="muted">真实落库自 geo_publications，支持追踪每篇合规信源的外部发布与复测周期</span>
              </div>
            </div>
            {allPublications.length === 0 ? (
              <div className="muted" style={{ padding: 24, textAlign: 'center' }}>
                尚未登记外部发布链接。请在「双栏合规终审」签发内容后登记官网、知乎或公众号链接。
              </div>
            ) : (
              <div className="table-scroll">
                <table className="table">
                  <thead>
                    <tr>
                      <th>内容标题</th>
                      <th>分发渠道</th>
                      <th>发布链接 URL</th>
                      <th>登记时间</th>
                    </tr>
                  </thead>
                  <tbody>
                    {allPublications.map((pub) => (
                      <tr key={pub.id}>
                        <td><strong>{pub.draftTitle}</strong></td>
                        <td>
                          <span className="badge accent">
                            {CHANNEL_LABELS[pub.channel as ChannelType] || pub.channel}
                          </span>
                        </td>
                        <td>
                          <a
                            href={pub.published_url}
                            target="_blank"
                            rel="noreferrer"
                            className="link-btn"
                          >
                            {pub.published_url} <ExternalLink size={12} />
                          </a>
                        </td>
                        <td className="muted">{pub.published_at.slice(0, 16).replace('T', ' ')}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        ) : (
          <section className="card">
            <div className="section-head" style={{ marginBottom: 14 }}>
              <div>
                <h3>GEO 信源内容台账</h3>
                <span className="muted">点击任意稿件进入双栏医美合规审校台查看冻结事实快照与修订版本链</span>
              </div>
              <select className="filter-select" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
                <option value="all">全部状态 ({drafts.length})</option>
                <option value="in_review">待合规终审</option>
                <option value="approved">已签发可发布</option>
                <option value="published">已登记发布</option>
              </select>
            </div>

            {error && <div className="alert error" style={{ marginBottom: 12 }}>{error}</div>}

            {loading && drafts.length === 0 ? (
              <div className="muted" style={{ padding: 20 }}>正在加载内容台账...</div>
            ) : filteredDrafts.length === 0 ? (
              <div className="muted" style={{ padding: 24, textAlign: 'center' }}>
                尚无内容草稿。你可以切换到上方「AI 合规创作台」主动创作，或前往「诊断优化」执行五步流水线生成。
              </div>
            ) : (
              <div className="table-scroll">
                <table className="table">
                  <thead>
                    <tr>
                      <th>内容标题</th>
                      <th>模板 / 渠道</th>
                      <th>修订版</th>
                      <th>事实快照</th>
                      <th>护栏状态</th>
                      <th>发布链接</th>
                      <th>状态</th>
                      <th>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredDrafts.map((draft) => (
                      <tr key={draft.id}>
                        <td><strong>{draft.title}</strong></td>
                        <td className="muted">{draft.template_type} · {draft.channel}</td>
                        <td><span className="badge">v{draft.current_revision}</span></td>
                        <td>{draft.source_snapshots.length} 份锁定快照</td>
                        <td>
                          <span className={`badge ${draft.guardrail_report.passed ? 'good' : 'danger'}`}>
                            {draft.guardrail_report.passed ? '0 拦截' : `${draft.guardrail_report.block_count || 1} 项拦截`}
                          </span>
                        </td>
                        <td>{draft.publications.length} 个</td>
                        <td>
                          <span className={`badge ${draft.status === 'approved' || draft.status === 'published' ? 'good' : 'warn'}`}>
                            {STATUS_LABELS[draft.status] || draft.status}
                          </span>
                        </td>
                        <td>
                          <button type="button" className="btn primary" onClick={() => openDraft(draft)}>
                            进入双栏审校台
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        )}
      </>
    );
  }

  return (
    <>
      <section className="card">
        <div className="section-head">
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <button type="button" className="btn" onClick={() => setActiveId('')}>
              <ArrowLeft size={14} />
              返回台账 ({drafts.length})
            </button>
            <div>
              <strong>{activeDraft.title}</strong>
              <div className="muted">
                {activeDraft.template_type} · {activeDraft.channel} · 修订版 v{activeDraft.current_revision}
              </div>
            </div>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <span className={`badge ${activeDraft.status === 'approved' || activeDraft.status === 'published' ? 'good' : 'warn'}`}>
              {STATUS_LABELS[activeDraft.status] || activeDraft.status}
            </span>
            <button type="button" className="btn" onClick={() => setShowDiff((v) => !v)}>
              <GitCompareArrows size={14} />
              {showDiff ? '收起版本对比' : '版本对比'}
            </button>
            <button type="button" className="btn" disabled={busy || !dirty} onClick={handleSaveRevision}>
              <Save size={14} />
              存为新修订版
            </button>
            <button
              type="button"
              className="btn"
              onClick={() => {
                navigator.clipboard?.writeText(editorBody).catch(() => {});
                notify('正文已复制到剪贴板。');
              }}
            >
              <Copy size={14} />
              复制
            </button>
            {canReview && (
              <button
                type="button"
                className="btn primary"
                disabled={busy || !liveGuardrail.passed}
                onClick={handleApprove}
              >
                <FileCheck2 size={15} />
                {liveGuardrail.passed ? '合规终审签发' : '存在红线 · 禁止签发'}
              </button>
            )}
          </div>
        </div>
      </section>

      {error && <div className="alert error">{error}</div>}

      <div className="split-review">
        <section className="card" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <h3 style={{ margin: 0 }}>Markdown 正文编辑（不可变版本留痕）</h3>

          {showDiff && (
            <div className="diff-box">
              <div className="alert">
                <div className="muted" style={{ marginBottom: 6 }}>上一修订版快照</div>
                <pre className="code-block" style={{ maxHeight: 220 }}>
                  {activeDraft.previous_body_md || '当前为首个版本（修改后点击“存为新修订版”即可对比历史版本）。'}
                </pre>
              </div>
              <div className="alert">
                <div className="muted" style={{ marginBottom: 6 }}>当前编辑正文 (v{activeDraft.current_revision})</div>
                <pre className="code-block" style={{ maxHeight: 220 }}>{editorBody}</pre>
              </div>
            </div>
          )}

          <div className="field">
            <label>正文内容（前后端双重医美红线扫描，试填“永久有效”或手机号会立即锁定签发按钮）</label>
            <textarea
              rows={20}
              value={editorBody}
              onChange={(e) => setEditorBody(e.target.value)}
              style={{ lineHeight: 1.65, fontFamily: 'inherit' }}
            />
          </div>
        </section>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <section className="card">
            <div className="section-head" style={{ marginBottom: 10 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                {liveGuardrail.passed ? (
                  <ShieldCheck size={18} color="var(--good)" />
                ) : (
                  <ShieldAlert size={18} color="var(--danger)" />
                )}
                <h3>ComplianceAgent · 医美红线扫描</h3>
              </div>
              <span className={`badge ${liveGuardrail.passed ? 'good' : 'danger'}`}>
                {liveGuardrail.passed ? '0 拦截 · 可签发' : `${liveGuardrail.findings.length} 项硬拦截`}
              </span>
            </div>

            {liveGuardrail.passed ? (
              <div className="alert" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <CheckCircle2 size={15} color="var(--good)" />
                <span className="muted">未命中广告法红线禁用词与个人隐私号码；签发时后端还会二次强制复核。</span>
              </div>
            ) : (
              <div className="alert error" role="alert">
                {liveGuardrail.findings.map((f, idx) => (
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
                    <strong>[{idx + 1}] {snap.title}</strong> <span className="badge">v{snap.version}</span>
                  </div>
                  <p className="muted" style={{ margin: '6px 0 0', lineHeight: 1.5 }}>{snap.excerpt}</p>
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
                    <span className="badge">{CHANNEL_LABELS[pub.channel as ChannelType] || pub.channel}</span>
                    <div className="muted" style={{ overflow: 'hidden', textOverflow: 'ellipsis', marginTop: 4 }}>
                      {pub.published_url}
                    </div>
                  </div>
                  <ExternalLink size={14} color="var(--text-muted)" />
                </div>
              ))}
              {activeDraft.publications.length === 0 && (
                <div className="muted">签发通过后即可在此登记官网/公众号/知乎等发布链接。</div>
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
                  style={{ flex: 1, padding: '8px 10px', borderRadius: 8, border: '1px solid var(--border)', background: 'var(--bg)' }}
                />
                <button
                  type="submit"
                  className="btn"
                  disabled={busy || (activeDraft.status !== 'approved' && activeDraft.status !== 'published')}
                >
                  登记
                </button>
              </div>
            </form>
          </section>

          {activeDraft.approved_by_name && (
            <section className="card">
              <div className="muted">
                合规签发人：<strong>{activeDraft.approved_by_name}</strong>（{activeDraft.approved_at?.slice(0, 16).replace('T', ' ')}）
              </div>
            </section>
          )}
        </div>
      </div>
    </>
  );
}
