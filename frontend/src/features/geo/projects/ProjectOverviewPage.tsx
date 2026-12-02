import { useEffect, useState } from 'react';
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
import { api } from '../../../api/client';
import type {
  GeoProject,
  KnowledgeListResponse,
  MonitorSummaryResponse,
  ReportSummaryResponse,
  WorkflowStatusResponse,
} from '../../../api/types';
import type { GeoTab } from '../../../app/navigation';
import { PlatformVisibilityCard } from '../../../shared/geoComponents';

interface ProjectOverviewPageProps {
  project: GeoProject;
  onNavigate: (tab: GeoTab) => void;
}

export default function ProjectOverviewPage({
  project,
  onNavigate,
}: ProjectOverviewPageProps) {
  const [kb, setKb] = useState<KnowledgeListResponse | null>(null);
  const [monitor, setMonitor] = useState<MonitorSummaryResponse | null>(null);
  const [report, setReport] = useState<ReportSummaryResponse | null>(null);
  const [workflow, setWorkflow] = useState<WorkflowStatusResponse | null>(null);

  useEffect(() => {
    let active = true;
    Promise.all([
      api.listKnowledgeSources(project.id),
      api.monitorSummary(project.id),
      api.reportSummary(project.id),
      api.workflowStatus(project.id),
    ])
      .then(([k, m, r, w]) => {
        if (!active) return;
        setKb(k);
        setMonitor(m);
        setReport(r);
        setWorkflow(w);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [project.id]);

  const mentionPct =
    report && report.mention_rate !== null ? `${report.mention_rate}%` : '—';
  const citePct =
    report && report.citation_rate !== null ? `${report.citation_rate}%` : '—';
  const p0Count = report?.p0_misstatement_count || 0;
  const failedCount = report?.failed_observations || 0;

  const kpis = [
    {
      label: '品牌提及率',
      value: mentionPct,
      foot: `${report?.valid_observations || 0} 个有效样本`,
      icon: MessageSquare,
      tab: 'monitor' as GeoTab,
    },
    {
      label: '来源引用率',
      value: citePct,
      foot: `${report?.citation_map.length || 0} 类外部/官方信源`,
      icon: Globe2,
      tab: 'reports' as GeoTab,
    },
    {
      label: '高危信号 / 失败',
      value: String(p0Count + failedCount),
      foot: `${p0Count} 条 P0 误述 · ${failedCount} 条失败`,
      icon: ShieldAlert,
      tab: 'optimize' as GeoTab,
    },
    {
      label: '内容待审核签发',
      value: String(workflow?.pending_review_drafts || 0),
      foot: `共 ${workflow?.draft_count || 0} 份合规信源产物`,
      icon: FileCheck2,
      tab: 'content' as GeoTab,
    },
  ];

  const stages = [
    {
      title: '权威事实底座',
      count: `${kb?.counts.approved || 0} / ${kb?.counts.total || 0} 份已审核`,
      icon: Database,
      tab: 'knowledge' as GeoTab,
    },
    {
      title: '双轨问题监测',
      count: `${monitor?.question_count || 0} 题 · ${monitor?.batch_count || 0} 批次`,
      icon: ScanSearch,
      tab: 'monitor' as GeoTab,
    },
    {
      title: '多智能体诊断优化',
      count: workflow?.blocked_task_count
        ? `${workflow.task_count} 任务 (${workflow.blocked_task_count} 缺资料阻断)`
        : `${workflow?.task_count || 0} 个优化任务`,
      icon: Bot,
      tab: 'optimize' as GeoTab,
    },
    {
      title: '医美合规审校台',
      count: `${workflow?.pending_review_drafts || 0} 份待法务签发`,
      icon: FileCheck2,
      tab: 'content' as GeoTab,
    },
    {
      title: '信源地图与复测',
      count: `${report?.batch_trends.length || 0} 个对比批次`,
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
              <span className="badge good">全模块已接入 PostgreSQL 真实数据</span>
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
        <PlatformVisibilityCard metrics={report?.platform_breakdown || []} />

        <section className="card">
          <div className="section-head" style={{ marginBottom: 12 }}>
            <h3>采样批次提及率趋势</h3>
            <span className="muted">真实落库批次</span>
          </div>
          {!report || report.batch_trends.length === 0 ? (
            <div className="muted" style={{ padding: '24px 0' }}>
              尚无采样批次。前往「问题监测」添加问题并执行探测或导入 C 端真实回答后自动生成趋势。
            </div>
          ) : (
            <div className="trend-bars">
              {report.batch_trends.slice(-6).map((b, idx) => (
                <div className="trend-col" key={b.id}>
                  <strong>{b.mention_rate === null ? '—' : `${b.mention_rate}%`}</strong>
                  <div className="trend-track">
                    <span style={{ height: `${b.mention_rate ?? 0}%` }} />
                  </div>
                  <small className="muted">批次 {idx + 1}</small>
                </div>
              ))}
            </div>
          )}
          <p className="muted" style={{ marginBottom: 0, marginTop: 12 }}>
            统计纪律：无有效样本时显示“—”，不补填 0%；趋势不直接断言因果归因。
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
              <strong>发现 {p0Count} 条 P0 高危误述信号</strong>：建议立即查看原始回答证据并创建纠偏任务。
            </span>
          </div>
          <button type="button" className="btn primary" onClick={() => onNavigate('monitor')}>
            查看 P0 证据 <ArrowRight size={14} />
          </button>
        </div>
      )}
    </>
  );
}
