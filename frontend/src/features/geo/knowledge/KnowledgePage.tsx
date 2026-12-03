import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import {
  AlertTriangle,
  Archive,
  Code2,
  Database,
  Download,
  FileUp,
  History,
  Pencil,
  Plus,
  Search,
  ShieldAlert,
  ShieldCheck,
  Undo2,
} from 'lucide-react';
import { api } from '../../../api/client';
import type {
  GeoProject,
  KnowledgeListResponse,
  KnowledgeSourceItem,
  KnowledgeVersionItem,
  MachineReadableExportResponse,
  UserProfile,
} from '../../../api/types';
import { ModalDialog, SideDrawer } from '../../../shared/geoComponents';
import { PrototypeBadge, SubTabBar } from '../../../shared/geoCharts';
import {
  downloadTextFile,
  KNOWLEDGE_CATEGORIES,
  scanMedicalTextLocal,
} from '../../../shared/geoPreviewData';
import { useGeoStore } from '../../../shared/geoStore';

type KnowledgeSubTab = 'assets' | 'batch_import';

interface KnowledgePageProps {
  project: GeoProject;
  userRole: UserProfile['role'];
}

function formatDateOnly(iso: string | null): string {
  if (!iso) return '';
  return iso.slice(0, 10);
}

function formatTime(iso: string | null): string {
  if (!iso) return '—';
  return new Date(iso).toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export default function KnowledgePage({ project, userRole }: KnowledgePageProps) {
  const { notify } = useGeoStore();
  const [data, setData] = useState<KnowledgeListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [subTab, setSubTab] = useState<KnowledgeSubTab>('assets');
  const [category, setCategory] = useState<string>('全部分类');
  const [statusFilter, setStatusFilter] = useState<string>('');
  const [search, setSearch] = useState('');

  // Create or new-version drawer
  const [drawerMode, setDrawerMode] = useState<'create' | 'revise' | null>(null);
  const [editingSource, setEditingSource] = useState<KnowledgeSourceItem | null>(null);
  const [title, setTitle] = useState('');
  const [cat, setCat] = useState<string>(KNOWLEDGE_CATEGORIES[0]);
  const [approvalNo, setApprovalNo] = useState('');
  const [expiresDate, setExpiresDate] = useState('');
  const [content, setContent] = useState('');
  const [formError, setFormError] = useState('');
  const [saving, setSaving] = useState(false);

  // Version history modal
  const [historySource, setHistorySource] = useState<KnowledgeSourceItem | null>(null);
  const [versions, setVersions] = useState<KnowledgeVersionItem[]>([]);
  const [loadingVersions, setLoadingVersions] = useState(false);

  // Machine-readable export modal
  const [exportData, setExportData] = useState<MachineReadableExportResponse | null>(null);
  const [exportTab, setExportTab] = useState<'schema' | 'llms'>('schema');
  const [loadingExport, setLoadingExport] = useState(false);

  const canCreate = userRole !== 'viewer';
  const canReview = userRole === 'org_admin' || userRole === 'compliance_reviewer';

  const loadSources = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await api.listKnowledgeSources(project.id, {
        category: category === '全部分类' ? undefined : category,
        status: statusFilter || undefined,
        q: search.trim() || undefined,
      });
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载医美权威事实库失败');
    } finally {
      setLoading(false);
    }
  }, [project.id, category, statusFilter, search]);

  useEffect(() => {
    const timer = setTimeout(() => {
      void loadSources();
    }, 150);
    return () => clearTimeout(timer);
  }, [loadSources]);

  const privacyScan = useMemo(() => scanMedicalTextLocal(`${title}\n${content}`), [title, content]);
  const privacyHits = privacyScan.findings.filter((f) => f.rule === '隐私脱敏拦截');

  const allowedCategories = data?.allowed_categories?.length
    ? data.allowed_categories
    : [...KNOWLEDGE_CATEGORIES];

  const openCreateDrawer = () => {
    setDrawerMode('create');
    setEditingSource(null);
    setTitle('');
    setCat(allowedCategories[0] || KNOWLEDGE_CATEGORIES[0]);
    setApprovalNo('');
    setExpiresDate('');
    setContent('');
    setFormError('');
  };

  const openReviseDrawer = (source: KnowledgeSourceItem) => {
    setDrawerMode('revise');
    setEditingSource(source);
    setTitle(source.title);
    setCat(source.category);
    setApprovalNo(source.approval_number);
    setExpiresDate(formatDateOnly(source.expires_at));
    setContent(source.content_text);
    setFormError('');
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (privacyHits.length > 0) return;
    setSaving(true);
    setFormError('');
    const expiresIso = expiresDate ? `${expiresDate}T23:59:59Z` : null;
    try {
      if (drawerMode === 'revise' && editingSource) {
        const updated = await api.createKnowledgeVersion(project.id, editingSource.id, {
          title: title.trim(),
          category: cat,
          content_text: content.trim(),
          approval_number: approvalNo.trim(),
          expires_at: expiresIso,
        });
        notify(`已生成不可变新版本 v${updated.current_version}（历史快照已永久保留）。`);
      } else {
        await api.createKnowledgeSource(project.id, {
          title: title.trim(),
          category: cat,
          content_text: content.trim(),
          approval_number: approvalNo.trim(),
          expires_at: expiresIso,
        });
        notify('已保存医美权威事实草稿到 PostgreSQL（待合规审核签发）。');
      }
      setDrawerMode(null);
      await loadSources();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : '保存失败');
    } finally {
      setSaving(false);
    }
  };

  const handleApprove = async (source: KnowledgeSourceItem) => {
    setError('');
    try {
      const updated = await api.approveKnowledgeSource(project.id, source.id);
      notify(`「${updated.title}」v${updated.current_version} 已审核签发并写入审计日志。`);
      await loadSources();
    } catch (err) {
      setError(err instanceof Error ? err.message : '审核签发失败');
    }
  };

  const handleRevoke = async (source: KnowledgeSourceItem) => {
    setError('');
    try {
      const updated = await api.revokeKnowledgeSource(project.id, source.id);
      notify(`已撤回「${updated.title}」v${updated.current_version} 审核状态（原快照保留）。`);
      await loadSources();
    } catch (err) {
      setError(err instanceof Error ? err.message : '撤回失败');
    }
  };

  const handleArchive = async (source: KnowledgeSourceItem) => {
    setError('');
    try {
      await api.archiveKnowledgeSource(project.id, source.id);
      notify(`已归档「${source.title}」（历史快照与审计记录永久保留）。`);
      await loadSources();
    } catch (err) {
      setError(err instanceof Error ? err.message : '归档失败');
    }
  };

  const openHistory = async (source: KnowledgeSourceItem) => {
    setHistorySource(source);
    setVersions([]);
    setLoadingVersions(true);
    try {
      setVersions(await api.listKnowledgeVersions(project.id, source.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载版本历史失败');
    } finally {
      setLoadingVersions(false);
    }
  };

  const openExport = async () => {
    setLoadingExport(true);
    setError('');
    try {
      setExportData(await api.exportKnowledgeMachineReadable(project.id));
      setExportTab('schema');
    } catch (err) {
      setError(err instanceof Error ? err.message : '导出机器可读文件失败');
    } finally {
      setLoadingExport(false);
    }
  };

  const counts = data?.counts || { total: 0, approved: 0, draft: 0, expiring_soon: 0, expired: 0 };
  const items = data?.items || [];

  return (
    <>
      <section className="card">
        <div className="section-head" style={{ marginBottom: 14 }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
              <h2>权威事实库</h2>
              <span className="badge good">不可变版本 · 审校留痕</span>
            </div>
            <p className="muted" style={{ margin: '6px 0 0' }}>
              总计 {counts.total} 份 · 已审核可用 {counts.approved} 份 · 待审核 {counts.draft} 份
              {counts.expiring_soon > 0 ? ` · ${counts.expiring_soon} 份 30 天内到期` : ''}
              {counts.expired > 0 ? ` · ${counts.expired} 份已过期` : ''}
            </p>
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button type="button" className="btn" onClick={openExport} disabled={loadingExport}>
              <Code2 size={15} />
              {loadingExport ? '生成中...' : '导出 Schema / llms.txt'}
            </button>
            {canCreate && (
              <button type="button" className="btn primary" onClick={openCreateDrawer}>
                <Plus size={15} />
                新增权威资料
              </button>
            )}
          </div>
        </div>

        <div style={{ marginBottom: 14 }}>
          <SubTabBar<KnowledgeSubTab>
            active={subTab}
            onChange={setSubTab}
            items={[
              { id: 'assets', label: '事实资产台账', count: counts.total, icon: <Database size={14} /> },
              { id: 'batch_import', label: '批量文档导入与脱敏', icon: <FileUp size={14} /> },
            ]}
          />
        </div>

        {error && (
          <div className="alert error" role="alert" style={{ marginBottom: 14 }}>
            {error}
          </div>
        )}

        {subTab === 'batch_import' ? (
          <div
            style={{
              padding: 28,
              borderRadius: 12,
              border: '1.5px dashed var(--border-strong)',
              background: 'var(--surface-elevated)',
              textAlign: 'center',
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              gap: 10,
            }}
          >
            <FileUp size={28} color="var(--accent)" />
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', justifyContent: 'center' }}>
              <strong>批量上传院区资质 Word / PDF / Excel 档案</strong>
              <PrototypeBadge line="B 线" note="文档解析 + pgvector 语义切片 · B 线待接后端" />
            </div>
            <p className="muted" style={{ maxWidth: 560, margin: 0, lineHeight: 1.6 }}>
              支持将医院《医疗机构执业许可证》、主诊医生简介、热玛吉/超声炮官方授权函、广审批件及价目说明一键解析切片；入库前自动执行手机号/身份证隐私硬脱敏，全部生成「待审核」草稿由法务签发后生效。
            </p>
            <div style={{ display: 'flex', gap: 8, marginTop: 6, flexWrap: 'wrap' }}>
              <button
                type="button"
                className="btn primary"
                onClick={() =>
                  notify('批量文档解析器为前端交互设计，当前可先点击右上角「新增权威资料」直接写入 PostgreSQL。')
                }
              >
                选择本地 PDF / Word / Excel 文件
              </button>
              <button type="button" className="btn" onClick={() => setSubTab('assets')}>
                返回实库台账
              </button>
            </div>
          </div>
        ) : (
          <>
        <div className="filter-bar" style={{ marginBottom: 12 }}>
          <label className="search-box">
            <Search size={15} color="var(--text-muted)" />
            <input
              aria-label="搜索事实资料"
              placeholder="按标题、凭证号或正文搜索..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </label>
          <select
            className="filter-select"
            aria-label="按审核状态筛选"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="">全部审核状态</option>
            <option value="approved">已审核可用</option>
            <option value="draft">待合规审核</option>
            <option value="revoked">已撤回</option>
            <option value="expired">已过期</option>
          </select>
        </div>

        <div className="chip-row" style={{ marginBottom: 16 }}>
          {['全部分类', ...allowedCategories].map((item) => (
            <button
              key={item}
              type="button"
              className={`chip ${category === item ? 'active' : ''}`}
              onClick={() => setCategory(item)}
            >
              {item}
            </button>
          ))}
        </div>

        {loading && !data ? (
          <div className="muted" style={{ padding: 20 }}>正在从 PostgreSQL 加载医美事实库...</div>
        ) : items.length === 0 ? (
          <div className="card" style={{ background: 'var(--surface-elevated)', textAlign: 'center', padding: 28 }}>
            <Database size={28} color="var(--accent)" />
            <h3 style={{ margin: '10px 0 6px' }}>当前项目还没有录入权威事实资料</h3>
            <p className="muted" style={{ margin: '0 0 14px' }}>
              请录入机构执业资质、主诊医师档案、正品仪器授权、广审号凭证或项目适用边界，经合规签发后即可用于官网导出和 AI 内容锚定。
            </p>
            {canCreate && (
              <button type="button" className="btn primary" onClick={openCreateDrawer}>
                <Plus size={15} />
                录入第一份权威资料
              </button>
            )}
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            {items.map((source) => (
              <article key={source.id} className="card" style={{ background: 'var(--surface-elevated)', padding: 16 }}>
                <div className="section-head" style={{ marginBottom: 8 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                    <Database size={18} color="var(--accent)" />
                    <div>
                      <strong>{source.title}</strong>
                      <div className="muted">
                        {source.category} · 当前 v{source.current_version}
                        {source.latest_approved_version && source.latest_approved_version !== source.current_version
                          ? `（线上仍锁定已审 v${source.latest_approved_version}）`
                          : ''}
                        {source.approval_number ? ` · 凭证号：${source.approval_number}` : ''}
                        {source.expires_at ? ` · 有效期至 ${formatDateOnly(source.expires_at)}` : ''}
                      </div>
                    </div>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    {source.expiry_state === 'expiring_soon' && (
                      <span className="badge warn">
                        <AlertTriangle size={12} />
                        30 天内到期
                      </span>
                    )}
                    {source.expiry_state === 'expired' && (
                      <span className="badge danger">
                        <AlertTriangle size={12} />
                        凭证已过期
                      </span>
                    )}
                    <span
                      className={`badge ${
                        source.status === 'approved'
                          ? 'good'
                          : source.status === 'expired' || source.status === 'revoked'
                            ? 'danger'
                            : 'warn'
                      }`}
                    >
                      {source.status === 'approved'
                        ? '已审核可用'
                        : source.status === 'draft'
                          ? '待合规审核'
                          : source.status === 'revoked'
                            ? '已撤回'
                            : '已过期'}
                    </span>
                  </div>
                </div>

                <p style={{ margin: '8px 0 12px', fontSize: 13, lineHeight: 1.65, whiteSpace: 'pre-wrap' }}>
                  {source.content_text}
                </p>

                <div className="section-head">
                  <span className="muted">
                    {source.approved_by_name
                      ? `签发人：${source.approved_by_name}（${formatTime(source.approved_at)}）`
                      : `创建/更新：${formatTime(source.updated_at)}`}
                  </span>
                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                    <button type="button" className="btn" onClick={() => openHistory(source)}>
                      <History size={14} />
                      版本历史 ({source.current_version})
                    </button>
                    {canCreate && (
                      <button type="button" className="btn" onClick={() => openReviseDrawer(source)}>
                        <Pencil size={14} />
                        编辑升版
                      </button>
                    )}
                    {canReview && source.status !== 'approved' && (
                      <button
                        type="button"
                        className="btn primary"
                        disabled={source.expiry_state === 'expired'}
                        title={source.expiry_state === 'expired' ? '已过期凭证请先编辑升版续期' : '审核通过当前版本'}
                        onClick={() => handleApprove(source)}
                      >
                        <ShieldCheck size={14} />
                        审核签发
                      </button>
                    )}
                    {canReview && source.status === 'approved' && (
                      <button type="button" className="btn" onClick={() => handleRevoke(source)}>
                        <Undo2 size={14} />
                        撤回审核
                      </button>
                    )}
                    {canReview && (
                      <button type="button" className="btn" onClick={() => handleArchive(source)}>
                        <Archive size={14} />
                        归档
                      </button>
                    )}
                  </div>
                </div>
              </article>
            ))}
          </div>
        )}
          </>
        )}
      </section>

      {drawerMode && (
        <SideDrawer
          title={drawerMode === 'revise' ? `编辑升版（生成 v${(editingSource?.current_version || 1) + 1}）` : '新增医美权威事实资料'}
          subtitle={
            drawerMode === 'revise'
              ? '历史版本快照永久保留，新版本需经合规员重新签发'
              : '提交后实时写入 PostgreSQL；前后端双重拦截手机号与身份证号'
          }
          onClose={() => setDrawerMode(null)}
        >
          {formError && (
            <div className="alert error" role="alert">
              {formError}
            </div>
          )}
          <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div className="field">
              <label>资料标题 *</label>
              <input
                required
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="例如：上海静安院医疗机构执业许可证"
              />
            </div>
            <div className="field">
              <label>医美信源分类 *</label>
              <select value={cat} onChange={(e) => setCat(e.target.value)}>
                {allowedCategories.map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
            </div>
            <div className="grid-2">
              <div className="field">
                <label>登记号 / 广审号 / 执业证号</label>
                <input
                  value={approvalNo}
                  onChange={(e) => setApprovalNo(e.target.value)}
                  placeholder="例如：PDY-2026-001"
                />
              </div>
              <div className="field">
                <label>有效期截止日（用于到期预警与拦截）</label>
                <input type="date" value={expiresDate} onChange={(e) => setExpiresDate(e.target.value)} />
              </div>
            </div>
            <div className="field">
              <label>客观事实正文 *（至少 5 字；严禁含个人手机号/身份证号）</label>
              <textarea
                required
                minLength={5}
                rows={8}
                value={content}
                onChange={(e) => setContent(e.target.value)}
                placeholder="请输入卫健委核准科目、主诊医师执业范围、仪器官方验真流程或项目禁忌边界..."
              />
            </div>

            {privacyHits.length > 0 && (
              <div className="alert error" role="alert">
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 4 }}>
                  <ShieldAlert size={16} />
                  <strong>隐私脱敏硬拦截（已禁止入库）</strong>
                </div>
                {privacyHits.map((h, idx) => (
                  <div key={idx}>• {h.message}（命中：{h.matched}）</div>
                ))}
              </div>
            )}

            <button type="submit" className="btn primary" disabled={saving || privacyHits.length > 0}>
              {saving ? '写入 PostgreSQL 中...' : drawerMode === 'revise' ? '保存为新版本草稿' : '保存为待审核草稿'}
            </button>
          </form>
        </SideDrawer>
      )}

      {historySource && (
        <ModalDialog
          title={`不可变版本历史 · ${historySource.title}`}
          subtitle="每一次修订均为独立追加快照，满足大医美集团法务审计追溯要求"
          onClose={() => setHistorySource(null)}
        >
          {loadingVersions ? (
            <div className="muted">正在加载版本链...</div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              {versions.map((v) => (
                <div key={v.id} className="alert">
                  <div className="section-head" style={{ marginBottom: 6 }}>
                    <div>
                      <strong>v{v.version}</strong>
                      {v.approval_number ? ` · 凭证号：${v.approval_number}` : ''}
                      {v.expires_at ? ` · 有效期至 ${formatDateOnly(v.expires_at)}` : ''}
                    </div>
                    <span className={`badge ${v.status === 'approved' ? 'good' : v.status === 'draft' ? 'warn' : 'danger'}`}>
                      {v.status}
                    </span>
                  </div>
                  <p style={{ margin: '6px 0', fontSize: 13, lineHeight: 1.6, whiteSpace: 'pre-wrap' }}>
                    {v.content_text}
                  </p>
                  <div className="muted">
                    创建时间：{formatTime(v.created_at)}
                    {v.approved_by_name ? ` ｜ 签发人：${v.approved_by_name}（${formatTime(v.approved_at)}）` : ''}
                  </div>
                </div>
              ))}
            </div>
          )}
        </ModalDialog>
      )}

      {exportData && (
        <ModalDialog
          title="Layer 1 机器可读导出（基于数据库真实已审核事实）"
          subtitle={`当前已纳入 ${exportData.approved_source_count} 份已审核且未过期资料；草稿与已过期凭证不会输出`}
          onClose={() => setExportData(null)}
        >
          <div className="chip-row">
            <button
              type="button"
              className={`chip ${exportTab === 'schema' ? 'active' : ''}`}
              onClick={() => setExportTab('schema')}
            >
              MedicalClinic JSON-LD
            </button>
            <button
              type="button"
              className={`chip ${exportTab === 'llms' ? 'active' : ''}`}
              onClick={() => setExportTab('llms')}
            >
              /llms.txt 索引文件
            </button>
          </div>
          <pre className="code-block">
            {exportTab === 'schema' ? exportData.schema_json_ld : exportData.llms_txt}
          </pre>
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
            <button
              type="button"
              className="btn primary"
              onClick={() => {
                if (exportTab === 'schema') {
                  downloadTextFile('medical-clinic-schema.json', exportData.schema_json_ld, 'application/ld+json');
                } else {
                  downloadTextFile('llms.txt', exportData.llms_txt, 'text/plain;charset=utf-8');
                }
                notify('文件已下载。');
              }}
            >
              <Download size={15} />
              下载 {exportTab === 'schema' ? 'JSON-LD 文件' : 'llms.txt'}
            </button>
          </div>
        </ModalDialog>
      )}
    </>
  );
}
