import { useState, type FormEvent } from 'react';
import { ArrowRight, Building2, Pencil, Plus } from 'lucide-react';
import { api } from '../../../api/client';
import type { GeoProject } from '../../../api/types';
import { SideDrawer } from '../../../shared/geoComponents';
import { useGeoStore } from '../../../shared/geoStore';

interface ProjectsPageProps {
  projects: GeoProject[];
  canCreate: boolean;
  onOpenProject: (projectId: string) => void;
  onCreated: (project: GeoProject) => void;
  onUpdated: (project: GeoProject) => void;
}

const splitList = (value: string) =>
  value
    .split(/[，,\n]/)
    .map((x) => x.trim())
    .filter(Boolean);

export default function ProjectsPage({
  projects,
  canCreate,
  onOpenProject,
  onCreated,
  onUpdated,
}: ProjectsPageProps) {
  const { notify } = useGeoStore();
  const [drawerMode, setDrawerMode] = useState<'create' | 'edit' | null>(null);
  const [editingId, setEditingId] = useState('');
  const [name, setName] = useState('');
  const [city, setCity] = useState('');
  const [clinicName, setClinicName] = useState('');
  const [brandName, setBrandName] = useState('');
  const [aliases, setAliases] = useState('');
  const [doctors, setDoctors] = useState('');
  const [domains, setDomains] = useState('');
  const [competitors, setCompetitors] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  const openCreate = () => {
    setDrawerMode('create');
    setEditingId('');
    setName('');
    setCity('');
    setClinicName('');
    setBrandName('');
    setAliases('');
    setDoctors('');
    setDomains('');
    setCompetitors('');
    setError('');
  };

  const openEdit = (p: GeoProject) => {
    setDrawerMode('edit');
    setEditingId(p.id);
    setName(p.name);
    setCity(p.city);
    setClinicName(p.clinic_name);
    setBrandName(p.brand_name);
    setAliases(p.brand_aliases.join(', '));
    setDoctors(p.doctor_names.join(', '));
    setDomains(p.official_domains.join(', '));
    setCompetitors(p.competitors.join(', '));
    setError('');
  };

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setSaving(true);
    setError('');
    const payload = {
      name,
      city,
      clinic_name: clinicName,
      brand_name: brandName,
      brand_aliases: splitList(aliases),
      doctor_names: splitList(doctors),
      official_domains: splitList(domains),
      competitors: splitList(competitors),
    };
    try {
      if (drawerMode === 'edit' && editingId) {
        const updated = await api.updateProject(editingId, payload);
        setDrawerMode(null);
        onUpdated(updated);
        notify('院区配置已保存到 PostgreSQL。');
      } else {
        const created = await api.createProject(payload);
        setDrawerMode(null);
        onCreated(created);
        notify('新院区项目已创建并保存到 PostgreSQL。');
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存项目失败');
    } finally {
      setSaving(false);
    }
  };

  const cities = Array.from(new Set(projects.map((p) => p.city).filter(Boolean)));
  const totalDoctors = projects.reduce((sum, p) => sum + p.doctor_names.length, 0);
  const totalCompetitors = projects.reduce((sum, p) => sum + p.competitors.length, 0);

  return (
    <>
      <section className="card">
        <div className="section-head">
          <div>
            <h2>集团院区与 GEO 项目管理</h2>
            <p className="muted" style={{ margin: '4px 0 0' }}>
              按「城市院区 / 核心品项」独立维护品牌别名、执业医师、官方域名与当地竞品词典（直连 PostgreSQL）
            </p>
          </div>
          {canCreate && (
            <button type="button" className="btn primary" onClick={openCreate}>
              <Plus size={15} />
              新建院区项目
            </button>
          )}
        </div>
      </section>

      <div className="kpi-grid">
        <div className="card">
          <div className="muted">已纳管院区项目</div>
          <strong style={{ fontSize: 28, display: 'block', marginTop: 6 }}>{projects.length}</strong>
          <div className="muted">覆盖城市：{cities.join('、') || '待配置'}</div>
        </div>
        <div className="card">
          <div className="muted">纳管核心执业医师</div>
          <strong style={{ fontSize: 28, display: 'block', marginTop: 6 }}>{totalDoctors}</strong>
          <div className="muted">用于医生实体监测与合规档案核验</div>
        </div>
        <div className="card">
          <div className="muted">当地对标竞品机构</div>
          <strong style={{ fontSize: 28, display: 'block', marginTop: 6 }}>{totalCompetitors}</strong>
          <div className="muted">用于同城竞品声量（SOV）对照</div>
        </div>
      </div>

      <div className="grid-2">
        {projects.map((project) => (
          <article key={project.id} className="card">
            <div className="section-head" style={{ marginBottom: 10 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                <Building2 size={20} color="var(--accent)" />
                <div>
                  <strong>{project.name}</strong>
                  <div className="muted">
                    {project.city || '未填城市'} · {project.clinic_name || project.brand_name}
                  </div>
                </div>
              </div>
              <span className="badge accent">{project.domain_pack_id}</span>
            </div>

            <div className="muted" style={{ display: 'flex', flexDirection: 'column', gap: 4, marginBottom: 14 }}>
              <span>品牌别名：{project.brand_aliases.join('、') || '未配置'}</span>
              <span>监测医师：{project.doctor_names.join('、') || '未配置'}</span>
              <span>官方域名：{project.official_domains.join('、') || '未配置'}</span>
              <span>当地竞品：{project.competitors.join('、') || '未配置'}</span>
            </div>

            <div style={{ display: 'flex', gap: 8 }}>
              <button
                type="button"
                className="btn primary"
                onClick={() => onOpenProject(project.id)}
              >
                进入工作台
                <ArrowRight size={14} />
              </button>
              {canCreate && (
                <button type="button" className="btn" onClick={() => openEdit(project)}>
                  <Pencil size={14} />
                  编辑词典
                </button>
              )}
            </div>
          </article>
        ))}
      </div>

      {projects.length === 0 && (
        <div className="card muted">
          当前企业空间暂无院区项目。点击右上角“新建院区项目”创建首个医美 GEO 项目。
        </div>
      )}

      {drawerMode && (
        <SideDrawer
          title={drawerMode === 'edit' ? '编辑院区实体词典' : '新建医美院区 GEO 项目'}
          subtitle="保存后实时写入本机 PostgreSQL geo_projects 表"
          onClose={() => setDrawerMode(null)}
        >
          {error && <div className="alert error">{error}</div>}
          <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div className="field">
              <label>项目名称 *</label>
              <input
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="例如：上海静安院 · 抗衰光电"
              />
            </div>
            <div className="grid-2">
              <div className="field">
                <label>所在城市</label>
                <input value={city} onChange={(e) => setCity(e.target.value)} placeholder="上海" />
              </div>
              <div className="field">
                <label>主品牌名 *</label>
                <input
                  required
                  value={brandName}
                  onChange={(e) => setBrandName(e.target.value)}
                  placeholder="星悦医美"
                />
              </div>
            </div>
            <div className="field">
              <label>院区全称</label>
              <input
                value={clinicName}
                onChange={(e) => setClinicName(e.target.value)}
                placeholder="星悦医疗美容医院（上海静安院）"
              />
            </div>
            <div className="field">
              <label>品牌别名（逗号分隔）</label>
              <input value={aliases} onChange={(e) => setAliases(e.target.value)} placeholder="星悦医疗美容, 星悦上海院" />
            </div>
            <div className="field">
              <label>核心执业医师（逗号分隔）</label>
              <input value={doctors} onChange={(e) => setDoctors(e.target.value)} placeholder="林医师, 周医师" />
            </div>
            <div className="field">
              <label>官方信源域名（逗号分隔）</label>
              <input value={domains} onChange={(e) => setDomains(e.target.value)} placeholder="clinic.example.com" />
            </div>
            <div className="field">
              <label>当地主要竞品机构（逗号分隔）</label>
              <input value={competitors} onChange={(e) => setCompetitors(e.target.value)} placeholder="当地竞品A, 当地竞品B" />
            </div>
            <button type="submit" className="btn primary" disabled={saving}>
              {saving ? '保存中...' : drawerMode === 'edit' ? '保存修改' : '创建并进入项目'}
            </button>
          </form>
        </SideDrawer>
      )}
    </>
  );
}
