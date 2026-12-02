import { useMemo, useState, type FormEvent } from 'react';
import {
  AlertTriangle,
  Code2,
  Database,
  Download,
  Plus,
  Search,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import type { GeoProject } from '../../../api/types';
import { ModalDialog, PreviewTag, SideDrawer } from '../../../shared/geoComponents';
import {
  downloadTextFile,
  KNOWLEDGE_CATEGORIES,
  scanMedicalTextLocal,
  type KnowledgeCategory,
} from '../../../shared/geoPreviewData';
import { useGeoStore } from '../../../shared/geoStore';

export default function KnowledgePage({ project }: { project: GeoProject }) {
  const { getProjectData, addSource, toggleSourceApproval, notify } = useGeoStore();
  const { sources } = getProjectData(project);

  const [category, setCategory] = useState<string>('全部分类');
  const [search, setSearch] = useState('');
  const [showAdd, setShowAdd] = useState(false);
  const [showExport, setShowExport] = useState(false);
  const [exportTab, setExportTab] = useState<'schema' | 'llms'>('schema');

  // Add source drawer state
  const [title, setTitle] = useState('');
  const [cat, setCat] = useState<KnowledgeCategory>('机构执业资质');
  const [approvalNo, setApprovalNo] = useState('');
  const [expiresAt, setExpiresAt] = useState('');
  const [content, setContent] = useState('');

  const privacyScan = useMemo(() => scanMedicalTextLocal(content), [content]);
  const privacyHits = privacyScan.findings.filter((f) => f.rule === '隐私脱敏拦截');

  const filtered = sources.filter((s) => {
    if (category !== '全部分类' && s.category !== category) return false;
    if (search && !s.title.includes(search) && !s.content_text.includes(search)) return false;
    return true;
  });
  const approvedList = sources.filter(
    (s) => s.status === 'approved' || s.status === 'expiring_soon'
  );
  const expiringCount = sources.filter((s) => s.status === 'expiring_soon').length;

  const schemaJson = useMemo(() => {
    const domain = project.official_domains[0] || 'demo-clinic.example.com';
    return JSON.stringify(
      {
        '@context': 'https://schema.org',
        '@type': 'MedicalClinic',
        name: project.clinic_name || project.brand_name,
        url: `https://${domain}`,
        address: {
          '@type': 'PostalAddress',
          addressLocality: project.city || '上海',
          addressCountry: 'CN',
        },
        medicalSpecialty: 'PlasticSurgery',
        employee: project.doctor_names.map((name) => ({
          '@type': 'Physician',
          name,
        })),
        hasCredential: approvedList
          .filter((s) => s.approval_number)
          .map((s) => ({
            '@type': 'EducationalOccupationalCredential',
            name: s.title,
            identifier: s.approval_number,
          })),
      },
      null,
      2
    );
  }, [project, approvedList]);

  const llmsTxt = useMemo(() => {
    const domain = project.official_domains[0] || 'demo-clinic.example.com';
    return [
      `# ${project.clinic_name || project.brand_name}`,
      '',
      `> 所属城市：${project.city || '未填'} ｜ 行业规则包：${project.domain_pack_id}`,
      '> 本索引仅收录经医务/法务人工审核的公开执业信息与客观科普，不构成任何医疗疗效承诺。',
      '',
      '## 已审核权威信源清单',
      ...approvedList.map(
        (s) =>
          `- [${s.category}] ${s.title} (v${s.version}${s.approval_number ? ` · 编号: ${s.approval_number}` : ''})`
      ),
      '',
      '## 官方核验入口',
      `- 官网主页：https://${domain}`,
    ].join('\n');
  }, [project, approvedList]);

  const handleAdd = (e: FormEvent) => {
    e.preventDefault();
    if (!title.trim() || !content.trim() || privacyHits.length > 0) return;
    addSource(project, {
      title: title.trim(),
      category: cat,
      approval_number: approvalNo.trim(),
      expires_at: expiresAt,
      content_text: content.trim(),
    });
    setTitle('');
    setApprovalNo('');
    setExpiresAt('');
    setContent('');
    setShowAdd(false);
  };

  return (
    <>
      <section className="card">
        <div className="section-head" style={{ marginBottom: 14 }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
              <h2>医美权威事实库（Layer 1 底座）</h2>
              <PreviewTag label="B 线 · 审核状态实时联动诊断优化" />
            </div>
            <p className="muted" style={{ margin: '6px 0 0' }}>
              已审核可用 {approvedList.length} 份 · 待审核 {sources.length - approvedList.length} 份
              {expiringCount > 0 ? ` · ${expiringCount} 份广审/资质即将到期` : ''}
            </p>
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button type="button" className="btn" onClick={() => setShowExport(true)}>
              <Code2 size={15} />
              导出 Schema / llms.txt
            </button>
            <button type="button" className="btn primary" onClick={() => setShowAdd(true)}>
              <Plus size={15} />
              新增权威资料
            </button>
          </div>
        </div>

        <div className="filter-bar" style={{ marginBottom: 14 }}>
          <label className="search-box">
            <Search size={15} color="var(--text-muted)" />
            <input
              aria-label="搜索事实资料"
              placeholder="按标题或正文检索已录入医美资料..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </label>
        </div>

        <div className="chip-row" style={{ marginBottom: 16 }}>
          {['全部分类', ...KNOWLEDGE_CATEGORIES].map((item) => (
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

        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          {filtered.map((source) => (
            <article key={source.id} className="card" style={{ background: 'var(--surface-elevated)', padding: 16 }}>
              <div className="section-head" style={{ marginBottom: 8 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <Database size={18} color="var(--accent)" />
                  <div>
                    <strong>{source.title}</strong>
                    <div className="muted">
                      {source.category} · v{source.version}
                      {source.approval_number ? ` · 凭证号：${source.approval_number}` : ''}
                      {source.expires_at ? ` · 有效期至 ${source.expires_at}` : ''}
                    </div>
                  </div>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  {source.status === 'expiring_soon' && (
                    <span className="badge danger">
                      <AlertTriangle size={12} />
                      广审即将到期
                    </span>
                  )}
                  <span
                    className={`badge ${
                      source.status === 'approved'
                        ? 'good'
                        : source.status === 'expiring_soon'
                          ? 'warn'
                          : ''
                    }`}
                  >
                    {source.status === 'draft'
                      ? '待合规审核'
                      : source.status === 'expiring_soon'
                        ? '已审核 · 待续期'
                        : '已审核可用'}
                  </span>
                </div>
              </div>

              <p style={{ margin: '8px 0 12px', fontSize: 13, lineHeight: 1.65 }}>
                {source.content_text}
              </p>

              <div className="section-head">
                <span className="muted">
                  审核人：{source.approved_by} · 更新于 {source.updated_at}
                </span>
                <button
                  type="button"
                  className={`btn ${source.status === 'draft' ? 'primary' : ''}`}
                  onClick={() => toggleSourceApproval(project, source.id)}
                >
                  <ShieldCheck size={14} />
                  {source.status === 'draft' ? '审核通过并锁定版本' : '撤回并升版重审'}
                </button>
              </div>
            </article>
          ))}
        </div>
      </section>

      {showAdd && (
        <SideDrawer
          title="新增医美权威事实资料"
          subtitle="仅审核通过的资料才允许进入 AI 内容生成；系统自动拦截手机号/身份证号"
          onClose={() => setShowAdd(false)}
        >
          <form onSubmit={handleAdd} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div className="field">
              <label>资料标题 *</label>
              <input
                required
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="例如：超声炮官方授权机构证书（上海院）"
              />
            </div>
            <div className="field">
              <label>医美信源分类</label>
              <select value={cat} onChange={(e) => setCat(e.target.value as KnowledgeCategory)}>
                {KNOWLEDGE_CATEGORIES.map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
            </div>
            <div className="grid-2">
              <div className="field">
                <label>登记号 / 广审号 / 执业证号（选填）</label>
                <input
                  value={approvalNo}
                  onChange={(e) => setApprovalNo(e.target.value)}
                  placeholder="例如：（沪）医广【2026】..."
                />
              </div>
              <div className="field">
                <label>有效期截止日（选填，用于到期预警）</label>
                <input type="date" value={expiresAt} onChange={(e) => setExpiresAt(e.target.value)} />
              </div>
            </div>
            <div className="field">
              <label>客观事实正文 *（可试填手机号 13812345678 测试实时脱敏拦截）</label>
              <textarea
                required
                rows={7}
                value={content}
                onChange={(e) => setContent(e.target.value)}
                placeholder="请输入经核实的机构资质、医生执业范围、仪器验真步骤或项目禁忌边界..."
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

            <button type="submit" className="btn primary" disabled={privacyHits.length > 0}>
              保存为待审核草稿
            </button>
          </form>
        </SideDrawer>
      )}

      {showExport && (
        <ModalDialog
          title="Layer 1 机器可读导出 · 官网 Schema & /llms.txt"
          subtitle="基于当前已审核资质实时生成，可直接交由企业官网技术部部署"
          onClose={() => setShowExport(false)}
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
          <pre className="code-block">{exportTab === 'schema' ? schemaJson : llmsTxt}</pre>
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
            <button
              type="button"
              className="btn primary"
              onClick={() => {
                if (exportTab === 'schema') {
                  downloadTextFile('medical-clinic-schema.json', schemaJson, 'application/ld+json');
                } else {
                  downloadTextFile('llms.txt', llmsTxt, 'text/plain;charset=utf-8');
                }
                notify('文件已开始下载。');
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
