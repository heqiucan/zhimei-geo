import { useEffect, useState, type FormEvent } from 'react';
import { ArrowRight, Check, LayoutGrid, Pencil, Plus, Search, Table2 } from 'lucide-react';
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
  const [query, setQuery] = useState('');
  const [view, setView] = useState<'cards' | 'board'>('cards');
  const [cityFilter, setCityFilter] = useState('');
  const [rates, setRates] = useState<Record<string, number | null>>({});

  // 每个院区的真实提及率；读取失败时显示“—”
  useEffect(() => {
    let cancelled = false;
    projects.forEach((p) => {
      api
        .reportSummary(p.id)
        .then((r) => {
          if (!cancelled) setRates((prev) => ({ ...prev, [p.id]: r.mention_rate }));
        })
        .catch(() => undefined);
    });
    return () => {
      cancelled = true;
    };
  }, [projects]);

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
        notify('院区配置已保存。');
      } else {
        const created = await api.createProject(payload);
        setDrawerMode(null);
        onCreated(created);
        notify('新院区项目已创建。');
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存项目失败');
    } finally {
      setSaving(false);
    }
  };

  // 停用后不能发起诊断或新建内容，历史数据保留
  const toggleArchived = async () => {
    const current = projects.find((p) => p.id === editingId);
    if (!current) return;
    const archive = current.status !== 'archived';
    if (archive && !window.confirm(`停用「${current.name}」后将不能发起诊断和新建内容，历史数据保留。确定停用？`)) return;
    setSaving(true);
    setError('');
    try {
      const updated = await api.updateProject(editingId, { status: archive ? 'archived' : 'active' });
      setDrawerMode(null);
      onUpdated(updated);
      notify(archive ? '院区已停用。' : '院区已重新启用。');
    } catch (err) {
      setError(err instanceof Error ? err.message : '操作失败');
    } finally {
      setSaving(false);
    }
  };

  const cities = Array.from(new Set(projects.map((p) => p.city).filter(Boolean)));
  const totalDoctors = projects.reduce((sum, p) => sum + p.doctor_names.length, 0);
  const totalCompetitors = projects.reduce((sum, p) => sum + p.competitors.length, 0);

  const keyword = query.trim().toLowerCase();
  const visible = projects.filter(
    (p) =>
      (!cityFilter || p.city === cityFilter) &&
      [p.name, p.city, p.clinic_name, p.brand_name].join(' ').toLowerCase().includes(keyword)
  );
  const dictionaries = (p: GeoProject) => [
    { label: '品牌别名', items: p.brand_aliases },
    { label: '监测医师', items: p.doctor_names },
    { label: '官方域名', items: p.official_domains },
    { label: '当地竞品', items: p.competitors },
  ];
  const slots = projects.length * 4;
  const filledSlots = projects.reduce((n, p) => n + dictionaries(p).filter((l) => l.items.length).length, 0);
  const readiness = slots ? Math.round((filledSlots / slots) * 100) : 0;
  const firstGap = projects
    .map((p) => ({ p, gap: dictionaries(p).find((l) => !l.items.length) }))
    .find((x) => x.gap);
  // 同一城市固定同一颜色
  const hue = (city: string) => [262, 205, 160, 28, 338][(city.codePointAt(0) ?? 0) % 5];

  return (
    <>
      {projects.length > 0 && (
        <section className="adm-hero">
          <div className="adm-dial" style={{ '--p': readiness } as React.CSSProperties}>
            <strong>{readiness}%</strong>
          </div>
          <div className="adm-hero-text">
            <h3>监测词典完整度</h3>
            <p>
              {projects.length} 个院区，{cities.length} 个城市，{totalDoctors} 位监测医师，{totalCompetitors} 家对标竞品
            </p>
          </div>
          {firstGap ? (
            <div className="adm-next">
              <span>下一步</span>
              <strong>
                为「{firstGap.p.name}」补充{firstGap.gap!.label}
              </strong>
              {canCreate && (
                <button type="button" className="btn" onClick={() => openEdit(firstGap.p)}>
                  去补充
                </button>
              )}
            </div>
          ) : (
            <div className="adm-next done">
              <strong>所有院区词典都已配置</strong>
            </div>
          )}
        </section>
      )}

      <div className="adm-toolbar">
        <label className="adm-search">
          <Search size={16} />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="搜索院区、城市或品牌"
            aria-label="搜索院区"
          />
        </label>
        <div className="adm-chips" aria-label="按城市筛选">
          {['', ...cities].map((city) => (
            <button
              key={city || 'all'}
              type="button"
              aria-pressed={cityFilter === city}
              onClick={() => setCityFilter(city)}
            >
              {city || '全部城市'}
            </button>
          ))}
        </div>
        <div className="adm-views">
          <button type="button" aria-pressed={view === 'cards'} onClick={() => setView('cards')}>
            <LayoutGrid size={16} />
            卡片
          </button>
          <button type="button" aria-pressed={view === 'board'} onClick={() => setView('board')}>
            <Table2 size={16} />
            配置看板
          </button>
        </div>
        {canCreate && (
          <button type="button" className="btn primary" onClick={openCreate}>
            <Plus size={16} />
            新建院区
          </button>
        )}
      </div>

      {view === 'cards' ? (
        <div className="adm-clinics">
          {visible.map((project) => (
            <article key={project.id} className={`adm-clinic ${project.status === 'archived' ? 'off' : ''}`} style={{ '--h': hue(project.city) } as React.CSSProperties}>
              <header>
                <span className="adm-seal" aria-hidden>
                  {(project.city || project.name).slice(0, 1)}
                </span>
                <div>
                  <h3>
                    {project.name}
                    {project.status === 'archived' && <span className="badge warn">已停用</span>}
                  </h3>
                  <p>
                    {project.city || '未填城市'}，{project.clinic_name || project.brand_name}
                  </p>
                </div>
              </header>
              <div className="adm-score">
                <strong>{rates[project.id] === null || rates[project.id] === undefined ? '—' : `${rates[project.id]}%`}</strong>
                <span>AI 回答提及率</span>
              </div>
              <ul className="adm-dicts">
                {dictionaries(project).map((l) => (
                  <li key={l.label} className={l.items.length ? 'on' : ''} title={l.items.join('、') || '未配置'}>
                    <b>{l.items.length}</b>
                    {l.label}
                  </li>
                ))}
              </ul>
              <footer>
                <button type="button" className="btn primary" onClick={() => onOpenProject(project.id)}>
                  进入工作台
                  <ArrowRight size={15} />
                </button>
                {canCreate && (
                  <button type="button" className="btn" onClick={() => openEdit(project)}>
                    <Pencil size={15} />
                    编辑词典
                  </button>
                )}
              </footer>
            </article>
          ))}
        </div>
      ) : (
        <section className="card adm-board">
          <div className="table-scroll">
            <table className="table">
              <thead>
                <tr>
                  <th>院区</th>
                  {['品牌别名', '监测医师', '官方域名', '当地竞品'].map((h) => (
                    <th key={h}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {visible.map((p) => (
                  <tr key={p.id}>
                    <td>
                      <strong>{p.name}</strong>
                    </td>
                    {dictionaries(p).map((l) => (
                      <td key={l.label}>
                        <button
                          type="button"
                          className={l.items.length ? 'cell on' : 'cell'}
                          disabled={!canCreate}
                          title={l.items.join('、') || '点击补充'}
                          aria-label={`${p.name} ${l.label} ${l.items.length ? `${l.items.length} 条` : '未配置'}`}
                          onClick={() => openEdit(p)}
                        >
                          {l.items.length ? <Check size={15} /> : <Plus size={15} />}
                          {l.items.length ? `${l.items.length} 条` : '待补充'}
                        </button>
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {visible.length === 0 && (
        <div className="adm-empty">
          {projects.length === 0 ? '还没有院区项目。新建第一个院区后即可开始监测。' : '没有匹配的院区。'}
        </div>
      )}

      {drawerMode && (
        <SideDrawer
          title={drawerMode === 'edit' ? '编辑院区实体词典' : '新建医美院区 GEO 项目'}
          subtitle="多个词条请用逗号分隔"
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
            {drawerMode === 'edit' && (
              <button type="button" className="btn" disabled={saving} onClick={toggleArchived}>
                {projects.find((p) => p.id === editingId)?.status === 'archived' ? '重新启用院区' : '停用院区'}
              </button>
            )}
            <button type="submit" className="btn primary" disabled={saving}>
              {saving ? '保存中...' : drawerMode === 'edit' ? '保存修改' : '创建并进入项目'}
            </button>
          </form>
        </SideDrawer>
      )}
    </>
  );
}
