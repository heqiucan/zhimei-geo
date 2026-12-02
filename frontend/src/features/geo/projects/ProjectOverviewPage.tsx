import {
  ArrowRight,
  BarChart3,
  Bot,
  Database,
  FileCheck2,
  Globe2,
  MessageSquare,
  ScanSearch,
  ShieldAlert,
} from 'lucide-react';
import type { GeoProject } from '../../../api/types';
import type { GeoTab } from '../../../app/navigation';
import { PlatformVisibilityCard, PreviewTag } from '../../../shared/geoComponents';
import { useGeoStore } from '../../../shared/geoStore';

interface ProjectOverviewPageProps {
  project: GeoProject;
  onNavigate: (tab: GeoTab) => void;
}

export default function ProjectOverviewPage({
  project,
  onNavigate,
}: ProjectOverviewPageProps) {
  const { getProjectData } = useGeoStore();
  const data = getProjectData(project);

  const validObs = data.observations.filter((o) => o.status === 'ok');
  const failedCount = data.observations.length - validObs.length;
  const mentions = validObs.filter((o) => o.mentioned).length;
  const citations = validObs.filter((o) => o.cited).length;
  const p0Count = validObs.filter((o) => o.risk_level === 'p0').length;
  const approvedSources = data.sources.filter(
    (s) => s.status === 'approved' || s.status === 'expiring_soon'
  ).length;
  const pendingDrafts = data.drafts.filter(
    (d) => d.status === 'draft' || d.status === 'in_review'
  ).length;
  const blockedTasks = data.tasks.filter((t) => t.status === 'blocked_missing_facts').length;

  const mentionPct = validObs.length ? `${Math.round((mentions / validObs.length) * 100)}%` : '—';
  const citePct = validObs.length ? `${Math.round((citations / validObs.length) * 100)}%` : '—';

  const kpis = [
    {
      label: '品牌提及率',
      value: mentionPct,
      foot: `${mentions} / ${validObs.length} 个有效样本`,
      icon: MessageSquare,
      tab: 'monitor' as GeoTab,
    },
    {
      label: '来源引用率',
      value: citePct,
      foot: `${citations} 条回答包含可核验引用`,
      icon: Globe2,
      tab: 'reports' as GeoTab,
    },
    {
      label: '高危信号 / 失败',
      value: String(p0Count + failedCount),
      foot: `${p0Count} 条 P0 误述 · ${failedCount} 条超时`,
      icon: ShieldAlert,
      tab: 'optimize' as GeoTab,
    },
    {
      label: '内容待审核签发',
      value: String(pendingDrafts),
      foot: `共 ${data.drafts.length} 份合规信源产物`,
      icon: FileCheck2,
      tab: 'content' as GeoTab,
    },
  ];

  const stages = [
    {
      title: '权威事实底座',
      count: `${approvedSources} / ${data.sources.length} 份已审核`,
      icon: Database,
      tab: 'knowledge' as GeoTab,
    },
    {
      title: '双轨问题监测',
      count: `${data.questions.length} 个高意向问题`,
      icon: ScanSearch,
      tab: 'monitor' as GeoTab,
    },
    {
      title: '多智能体诊断优化',
      count: blockedTasks ? `${data.tasks.length} 个任务 (${blockedTasks} 阻断)` : `${data.tasks.length} 个优化任务`,
      icon: Bot,
      tab: 'optimize' as GeoTab,
    },
    {
      title: '医美合规审校台',
      count: `${pendingDrafts} 份待法务签发`,
      icon: FileCheck2,
      tab: 'content' as GeoTab,
    },
    {
      title: '信源地图与复测',
      count: `${data.batches.length} 个对比批次`,
      icon: BarChart3,
      tab: 'reports' as GeoTab,
    },
  ];

  return (
    <>
      <section className="card">
        <div className="section-head">
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
              <h2>
                {project.city ? `${project.city} · ` : ''}
                {project.name}
              </h2>
              <PreviewTag label="指标为跨页联动预览 · 院区直连 PostgreSQL" />
            </div>
            <p className="muted" style={{ margin: '6px 0 0' }}>
              院区：{project.clinic_name || project.brand_name} ｜ 规则包：{project.domain_pack_id} ｜ 监测医师：
              {project.doctor_names.join('、') || '未配置'}
            </p>
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button type="button" className="btn" onClick={() => onNavigate('knowledge')}>
              <Database size={15} />
              维护事实库
            </button>
            <button type="button" className="btn primary" onClick={() => onNavigate('monitor')}>
              <ScanSearch size={15} />
              前往双轨监测
            </button>
          </div>
        </div>
      </section>

      <div className="kpi-grid">
        {kpis.map((item, idx) => {
          const Icon = item.icon;
          return (
            <button
              key={item.label}
              type="button"
              className={`kpi-card accent-${idx}`}
              onClick={() => onNavigate(item.tab)}
            >
              <div className="kpi-card-head">
                <span>{item.label}</span>
                <Icon size={17} />
              </div>
              <strong>{item.value}</strong>
              <small>
                {item.foot}
                <ArrowRight size={13} />
              </small>
            </button>
          );
        })}
      </div>

      <div className="grid-2">
        <PlatformVisibilityCard observations={data.observations} />

        <section className="card">
          <div className="section-head" style={{ marginBottom: 12 }}>
            <h3>采样批次提及率趋势</h3>
            <span className="muted">同基准题集</span>
          </div>
          <div className="trend-bars">
            {data.batches.map((b, idx) => {
              const rate =
                idx === data.batches.length - 1 && validObs.length
                  ? Math.round((mentions / validObs.length) * 100)
                  : b.mention_rate;
              return (
                <div className="trend-col" key={b.id}>
                  <strong>{rate}%</strong>
                  <div className="trend-track">
                    <span style={{ height: `${rate}%` }} />
                  </div>
                  <small className="muted">批次 {idx + 1}</small>
                </div>
              );
            })}
          </div>
          <p className="muted" style={{ marginBottom: 0, marginTop: 12 }}>
            仅对同一基准题集、同一采集轨道做趋势对比；变化趋势不直接断言因果归因。
          </p>
        </section>
      </div>

      <section className="card">
        <div className="section-head" style={{ marginBottom: 14 }}>
          <h3>医美 GEO 五步闭环工作流</h3>
          <button type="button" className="link-btn" onClick={() => onNavigate('optimize')}>
            进入诊断优化 <ArrowRight size={14} />
          </button>
        </div>
        <div className="pipeline-grid">
          {stages.map((stage, idx) => {
            const Icon = stage.icon;
            return (
              <button
                key={stage.title}
                type="button"
                className="pipeline-step"
                onClick={() => onNavigate(stage.tab)}
              >
                <span className="pipeline-num">0{idx + 1}</span>
                <Icon size={18} color="var(--accent)" />
                <strong>{stage.title}</strong>
                <span className="muted">{stage.count}</span>
              </button>
            );
          })}
        </div>
      </section>

      {p0Count > 0 && (
        <div className="risk-strip">
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <ShieldAlert size={19} color="var(--danger)" />
            <span>
              <strong>发现 {p0Count} 条 P0 高危误述信号</strong>：外部回答疑似将同名生活美容门店与本院混淆，建议优先纠偏。
            </span>
          </div>
          <button type="button" className="btn primary" onClick={() => onNavigate('optimize')}>
            立即处理 P0 纠偏 <ArrowRight size={14} />
          </button>
        </div>
      )}
    </>
  );
}
