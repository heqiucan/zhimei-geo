import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import {
  AlertTriangle,
  Archive,
  BellRing,
  Code2,
  Database,
  Download,
  FileSearch,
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
import { SubTabBar } from '../../../shared/geoCharts';
import {
  downloadTextFile,
  KNOWLEDGE_CATEGORIES,
  scanMedicalTextLocal,
} from '../../../shared/geoPreviewData';
import { useGeoStore } from '../../../shared/geoStore';
import KnowledgeBatchImportPanel from './KnowledgeBatchImportPanel';
import KnowledgeMisstatementsDrawer from './KnowledgeMisstatementsDrawer';

type KnowledgeSubTab = 'assets' | 'batch_import';

const PATIENT_RECORD_RE = /(?:病历号|住院号|门诊号|就诊卡号|医保卡号)[：:\s]*[A-Za-z0-9-]{4,}|(?:患者姓名|求美者姓名|就诊人|病人姓名)[：:\s]*[\u4e00-\u9fff]{2,4}/;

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
  const [expiryFilter, setExpiryFilter] = useState<string>('');
  const [search, setSearch] = useState('');
  const [checkingExpiry, setCheckingExpiry] = useState(false);

  // Misstatement reverse-lookup drawer
  const [misstatementSource, setMisstatementSource] = useState<KnowledgeSourceItem | null>(null);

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
        expiry_status: expiryFilter || undefined,
        q: search.trim() || undefined,
      });
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载医美权威事实库失败');
    } finally {
      setLoading(false);
    }
  }, [project.id, category, statusFilter, expiryFilter, search]);

  useEffect(() => {
    const timer = setTimeout(() => {
      void loadSources();
    }, 150);
    return () => clearTimeout(timer);
  }, [loadSources]);

  const privacyScan = useMemo(() => scanMedicalTextLocal(`${title}\n${content}`), [title, content]);
  const privacyHits = useMemo(() => {
    const hits = privacyScan.findings
      .filter((f) => f.rule === '隐私脱敏拦截')
      .map((f) => ({ message: f.message, matched: f.matched }));
    const patientMatch = PATIENT_RECORD_RE.exec(`${title}\n${content}`);
    if (patientMatch) {
      const raw = patientMatch[0];
      hits.push({
        message: '检测到疑似患者病历号/患者姓名，严禁录入公开事实库',
        matched: raw.length > 4 ? `${raw.slice(0, 4)}****` : raw,
      });
    }
    return hits;
  }, [privacyScan, title, content]);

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

  const handleRunExpiryCheck = async () => {
    setCheckingExpiry(true);
    setError('');
    try {
      const res = await api.runKnowledgeExpiryCheck(project.id, false);
      notify(
        `到期巡检完成：核查 ${res.checked_sources} 份资料，临期 ${res.expiring_soon_count} 份、已过期 ${res.expired_count} 份；本次新增预警 ${res.alerted_count} 条` +
          (res.webhook_sent ? '（已推送 Webhook）' : '（已写入审计日志）') +
          '。'
      );
      await loadSources();
    } catch (err) {
      setError(err instanceof Error ? err.message : '执行到期预警巡检失败');
    } finally {
      setCheckingExpiry(false);
    }
  };

  const counts = data?.counts || {
    total: 0,
    approved: 0,
    draft: 0,
    expiring_soon: 0,
    expired: 0,
    with_misstatements: 0,
  };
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
              {counts.expiring_soon > 0 ? ` · ${counts.expiring_soon} 份 30 天内临期` : ''}
              {counts.expired > 0 ? ` · ${counts.expired} 份已过期` : ''}
              {(counts.with_misstatements || 0) > 0
                ? ` · ${counts.with_misstatements} 份关联 AI 误述`
                : ''}
            </p>
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            {canReview && (
              <button
                type="button"
                className="btn"
                onClick={handleRunExpiryCheck}
                disabled={checkingExpiry}
              >
                <BellRing size={15} />
                {checkingExpiry ? '巡检中...' : '到期巡检预警'}
              </button>
            )}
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
          <KnowledgeBatchImportPanel
            project={project}
            canCreate={canCreate}
            onImported={async () => {
              setSubTab('assets');
              await loadSources();
            }}
            onBack={() => setSubTab('assets')}
          />
        ) : (
          <>
        {(counts.expired > 0 || counts.expiring_soon > 0) && (
          <div
            className={`alert ${counts.expired > 0 ? 'error' : ''}`}
            style={{
              marginBottom: 12,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 10,
              flexWrap: 'wrap',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <AlertTriangle size={16} />
              <strong>证照 / 广审号到期治理预警：</strong>
              {counts.expired > 0 && (
                <span>
                  {counts.expired} 份已过期（已自动从官网导出及下游创作引用池剔除，历史版本保留）
                </span>
              )}
              {counts.expiring_soon > 0 && (
                <span>{counts.expiring_soon} 份 30 天内临期，请尽快编辑升版续期</span>
              )}
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {counts.expired > 0 && (
                <button
                  type="button"
                  className="btn"
                  onClick={() => setExpiryFilter(expiryFilter === 'expired' ? '' : 'expired')}
                >
                  {expiryFilter === 'expired' ? '取消只看已过期' : `只看已过期 (${counts.expired})`}
                </button>
              )}
              {counts.expiring_soon > 0 && (
                <button
                  type="button"
                  className="btn"
                  onClick={() =>
                    setExpiryFilter(expiryFilter === 'expiring_soon' ? '' : 'expiring_soon')
                  }
                >
                  {expiryFilter === 'expiring_soon'
                    ? '取消只看临期'
                    : `只看 30 天临期 (${counts.expiring_soon})`}
                </button>
              )}
            </div>
          </div>
        )}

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
          <select
            className="filter-select"
            aria-label="按有效期状态筛选"
            value={expiryFilter}
            onChange={(e) => setExpiryFilter(e.target.value)}
          >
            <option value="">全部有效期状态</option>
            <option value="valid">正常有效</option>
            <option value="expiring_soon">30 天内临期</option>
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
                    {(source.expiry_status || source.expiry_state) === 'expiring_soon' && (
                      <span className="badge warn">
                        <AlertTriangle size={12} />
                        {typeof source.days_until_expiry === 'number'
                          ? `临期 · 剩余 ${Math.max(0, source.days_until_expiry)} 天`
                          : '30 天内临期'}
                      </span>
                    )}
                    {(source.expiry_status || source.expiry_state) === 'expired' && (
                      <span className="badge danger">
                        <AlertTriangle size={12} />
                        {typeof source.days_until_expiry === 'number'
                          ? `已过期 ${Math.abs(source.days_until_expiry)} 天 · 已剔除导出`
                          : '凭证已过期 · 已剔除导出'}
                      </span>
                    )}
                    {(source.expiry_status || source.expiry_state) === 'valid' &&
                      source.expires_at &&
                      typeof source.days_until_expiry === 'number' && (
                        <span className="badge good">
                          有效期正常 · 剩余 {source.days_until_expiry} 天
                        </span>
                      )}
                    {(source.misstatement_count || 0) > 0 && (
                      <span className="badge danger">
                        <AlertTriangle size={12} />
                        AI 误述 {source.misstatement_count} 次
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
                    <button
                      type="button"
                      className="btn"
                      style={
                        (source.misstatement_count || 0) > 0
                          ? { borderColor: 'var(--danger, #dc2626)', color: 'var(--danger, #dc2626)' }
                          : undefined
                      }
                      onClick={() => setMisstatementSource(source)}
                    >
                      <FileSearch size={14} />
                      误述反查 ({source.misstatement_count || 0})
                    </button>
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
          subtitle={
            `当前已纳入 ${exportData.approved_source_count} 份已审核且未过期资料` +
            ((exportData.excluded_expired_count || 0) > 0
              ? `；已自动剔除 ${exportData.excluded_expired_count} 份过期证照（历史版本保留）`
              : '；草稿与已过期凭证不会输出')
          }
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
      {misstatementSource && (
        <KnowledgeMisstatementsDrawer
          project={project}
          source={misstatementSource}
          userRole={userRole}
          onClose={() => setMisstatementSource(null)}
        />
      )}
    </>
  );
}
