import { useEffect, useMemo, useState } from 'react';
import {
  ArrowRight,
  Award,
  BarChart3,
  Bot,
  ChevronDown,
  ChevronUp,
  Database,
  FileCheck2,
  Globe2,
  HelpCircle,
  ScanSearch,
  ShieldAlert,
  Sparkles,
  TrendingUp,
} from 'lucide-react';
import { api } from '../../../api/client';
import type {
  GeoObservationItem,
  GeoProject,
  KnowledgeListResponse,
  MonitorSummaryResponse,
  ReportSummaryResponse,
  WorkflowStatusResponse,
} from '../../../api/types';
import type { GeoTab } from '../../../app/navigation';
import { ScoreRing } from '../../../shared/geoCharts';
import BrandVisibilityTrendCard, { type DateRangeDays } from './BrandVisibilityTrendCard';
import CompetitionLandscapeCard from './CompetitionLandscapeCard';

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
  const [observations, setObservations] = useState<GeoObservationItem[]>([]);

  const [dateRangeDays, setDateRangeDays] = useState<DateRangeDays>(30);
  const [selectedPlatform, setSelectedPlatform] = useState('全平台');
  const [selectedTopic, setSelectedTopic] = useState('全部医美话题');
  const [showMeta, setShowMeta] = useState(false);

  useEffect(() => {
    let active = true;
    Promise.all([
      api.listKnowledgeSources(project.id),
      api.monitorSummary(project.id),
      api.reportSummary(project.id),
      api.workflowStatus(project.id),
      api.listObservations(project.id),
    ])
      .then(([k, m, r, w, obs]) => {
        if (!active) return;
        setKb(k);
        setMonitor(m);
        setReport(r);
        setWorkflow(w);
        setObservations(obs);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [project.id]);

  const isDemoData =
    project.clinic_name.includes('虚构') ||
    project.clinic_name.includes('演示') ||
    project.brand_name.includes('演示');

  // Filter real batches and observations by the single global time selector (7 / 30 / 90 days)
  const rangedObservations = useMemo(() => {
    const cutoff = Date.now() - dateRangeDays * 24 * 60 * 60 * 1000;
    return observations.filter((o) => {
      const ts = new Date(o.created_at).getTime();
      return Number.isNaN(ts) || ts >= cutoff;
    });
  }, [observations, dateRangeDays]);

  const rangedBatches = useMemo(() => {
    const cutoff = Date.now() - dateRangeDays * 24 * 60 * 60 * 1000;
    return (report?.batch_trends || []).filter((b) => {
      const ts = new Date(b.created_at).getTime();
      return Number.isNaN(ts) || ts >= cutoff;
    });
  }, [report, dateRangeDays]);

  const platformNames = useMemo(() => {
    const defaults = ['DeepSeek', '智谱清言', '豆包', 'Kimi'];
    const observed = rangedObservations.map((o) => o.platform);
    const merged = Array.from(new Set([...defaults, ...observed]));
    return ['全平台', ...merged];
  }, [rangedObservations]);

  const scopedValidObs = useMemo(
    () =>
      rangedObservations.filter((o) => {
        if (o.status !== 'ok') return false;
        if (selectedPlatform !== '全平台' && o.platform !== selectedPlatform) return false;
        return true;
      }),
    [rangedObservations, selectedPlatform]
  );

  const questionCount = monitor?.question_count || 0;
  const effectiveSamples = scopedValidObs.length;
  const effectiveMentionRate =
    effectiveSamples > 0
      ? Number(
          ((scopedValidObs.filter((o) => o.mentioned).length / effectiveSamples) * 100).toFixed(1)
        )
      : null;
  const effectiveCiteRate =
    effectiveSamples > 0
      ? Number(((scopedValidObs.filter((o) => o.cited).length / effectiveSamples) * 100).toFixed(1))
      : null;
  const officialCiteRate =
    effectiveSamples > 0
      ? Number(
          (
            (scopedValidObs.filter(
              (o) => Boolean(o.official_cited) || o.citations.some((c) => c.is_official)
            ).length /
              effectiveSamples) *
            100
          ).toFixed(1)
        )
      : null;
  const thirdPartyCiteRate =
    effectiveSamples > 0
      ? Number(
          (
            (scopedValidObs.filter(
              (o) => Boolean(o.third_party_cited) || o.citations.some((c) => !c.is_official)
            ).length /
              effectiveSamples) *
            100
          ).toFixed(1)
        )
      : null;

  const p0Count = scopedValidObs.filter((o) => o.risk_level === 'p0').length;
  const approvedFacts = kb?.counts.approved || 0;

  // Composite GEO Visibility Health Score (0-100) derived strictly from real DB metrics
  const healthScore = useMemo(() => {
    if (effectiveMentionRate === null) return null;
    const citePart = effectiveCiteRate ?? 0;
    const factBonus = approvedFacts > 0 ? 15 : 0;
    const p0Penalty = Math.min(25, p0Count * 12);
    return Math.max(
      0,
      Math.min(100, Math.round(effectiveMentionRate * 0.55 + citePart * 0.3 + factBonus - p0Penalty))
    );
  }, [effectiveMentionRate, effectiveCiteRate, approvedFacts, p0Count]);

  // Real batch-over-batch delta inside current window
  const batchDelta = useMemo(() => {
    const valid = rangedBatches
      .filter((b) => b.valid_count > 0 && b.mention_rate !== null)
      .sort((a, b) => new Date(a.created_at).getTime() - new Date(b.created_at).getTime());
    if (valid.length < 2) return null;
    const prev = valid[valid.length - 2].mention_rate || 0;
    const curr = valid[valid.length - 1].mention_rate || 0;
    return Number((curr - prev).toFixed(1));
  }, [rangedBatches]);

  // Brand rank across scoped valid observations
  const brandRankInfo = useMemo(() => {
    if (effectiveSamples === 0) return { rank: null as number | null, total: 1 + project.competitors.length };
    const comps = new Set<string>(project.competitors);
    scopedValidObs.forEach((o) => o.competitors_found.forEach((c) => comps.add(c)));
    comps.delete(project.brand_name);
    const brandHits = scopedValidObs.filter((o) => o.mentioned).length;
    const rows = [
      { name: project.brand_name, isBrand: true, hits: brandHits },
      ...Array.from(comps).map((name) => ({
        name,
        isBrand: false,
        hits: scopedValidObs.filter((o) => o.competitors_found.includes(name)).length,
      })),
    ].sort((a, b) => (b.hits !== a.hits ? b.hits - a.hits : a.isBrand ? -1 : 1));
    const idx = rows.findIndex((r) => r.isBrand);
    return { rank: idx >= 0 ? idx + 1 : null, total: rows.length };
  }, [effectiveSamples, scopedValidObs, project.brand_name, project.competitors]);

  // Dynamic primary CTA strictly aligned with current project readiness state
  const primaryAction = useMemo(() => {
    if (questionCount === 0) {
      return {
        label: '配置监测问题',
        hint: '请先添加或导入医美目标问题',
        tab: 'monitor' as GeoTab,
      };
    }
    if (effectiveSamples === 0) {
      return {
        label: '开始首次监测',
        hint: `已就绪 ${questionCount} 题，等待首次采样`,
        tab: 'monitor' as GeoTab,
      };
    }
    if (p0Count > 0) {
      return {
        label: '处理高风险误述',
        hint: `检测到 ${p0Count} 条高风险误述待纠偏`,
        tab: 'optimize' as GeoTab,
      };
    }
    return {
      label: '查看诊断与优化',
      hint:
        healthScore !== null && healthScore >= 75
          ? '可见度良好 · 可继续巩固高权重信源'
          : '有提升空间 · 建议生成合规信源内容',
      tab: 'optimize' as GeoTab,
    };
  }, [questionCount, effectiveSamples, p0Count, healthScore]);

  const stages = [
    {
      title: '权威事实底座',
      count: `${approvedFacts} / ${kb?.counts.total || 0} 份已审核`,
      icon: Database,
      tab: 'knowledge' as GeoTab,
    },
    {
      title: '双轨监测 & 巡检',
      count: `${questionCount} 题 · ${monitor?.batch_count || 0} 批次`,
      icon: ScanSearch,
      tab: 'monitor' as GeoTab,
    },
    {
      title: '诊断与优化',
      count: workflow?.blocked_task_count
        ? `${workflow.task_count} 任务 (${workflow.blocked_task_count} 阻断)`
        : `${workflow?.task_count || 0} 个任务`,
      icon: Bot,
      tab: 'optimize' as GeoTab,
    },
    {
      title: '内容审校与发布',
      count: `${workflow?.pending_review_drafts || 0} 份待签发`,
      icon: FileCheck2,
      tab: 'content' as GeoTab,
    },
    {
      title: '效果报告与对比',
      count: `${report?.citation_map.length || 0} 类信源域名`,
      icon: BarChart3,
      tab: 'reports' as GeoTab,
    },
  ];

  return (
    <>
      {/* Top Unified Header + Single Global Filter Bar + State-Driven CTA */}
      <section className="card">
        <div className="section-head">
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
              <h2>品牌可见度总览</h2>
              <button
                type="button"
                className="btn"
                style={{ padding: '4px 10px', fontSize: 12 }}
                aria-expanded={showMeta}
                onClick={() => setShowMeta((v) => !v)}
              >
                项目资料
                {showMeta ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
              </button>
              {isDemoData && (
                <span className="ga-scope">
                  <span className="ga-status-tag">
                    <span className="ga-status-dot demo" />
                    演示空间
                  </span>
                </span>
              )}
            </div>

            <div className="filter-bar" style={{ marginTop: 12 }}>
              <div className="ga-scope">
                <div className="ga-segmented" role="group" aria-label="全局统计时间范围">
                  {([7, 30, 90] as DateRangeDays[]).map((days) => (
                    <button
                      key={days}
                      type="button"
                      className={`ga-seg-btn subtle ${dateRangeDays === days ? 'active' : ''}`}
                      onClick={() => setDateRangeDays(days)}
                    >
                      近 {days} 天
                    </button>
                  ))}
                </div>
              </div>

              <select
                className="filter-select"
                aria-label="按 AI 平台筛选"
                value={selectedPlatform}
                onChange={(e) => setSelectedPlatform(e.target.value)}
              >
                {platformNames.map((p) => (
                  <option key={p} value={p}>
                    {p === '全平台' ? '全部 AI 平台' : p}
                  </option>
                ))}
              </select>

              <select
                className="filter-select"
                aria-label="按医美话题筛选"
                value={selectedTopic}
                onChange={(e) => setSelectedTopic(e.target.value)}
              >
                <option value="全部医美话题">全部医美话题</option>
                <option value="热玛吉抗衰">热玛吉抗衰</option>
                <option value="资质核验">机构/医生资质核验</option>
                <option value="术式对比">光电术式客观对比</option>
              </select>
            </div>
          </div>

          <div className="score-cta-box">
            <ScoreRing score={healthScore} size={54} stroke={5} />
            <div>
              <div style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 12, color: 'var(--text-muted)' }}>
                <span>AI 可见度体检总分</span>
                <span
                  className="metric-help-tip"
                  title="综合口径：品牌提及率 × 55% + 来源引用率 × 30% + 已审核权威事实加分 15% - 高风险误述扣分（无有效样本时显示待评估）"
                >
                  <HelpCircle size={13} />
                </span>
              </div>
              <div style={{ fontSize: 13, fontWeight: 600, marginTop: 2 }}>
                {primaryAction.hint}
              </div>
            </div>
            <button
              type="button"
              className="btn primary"
              onClick={() => onNavigate(primaryAction.tab)}
            >
              <Sparkles size={15} />
              {primaryAction.label}
            </button>
          </div>
        </div>

        {showMeta && (
          <div className="project-meta-drawer">
            <div>
              <div className="muted">院区与品牌</div>
              <strong>{project.clinic_name || project.brand_name}</strong>
            </div>
            <div>
              <div className="muted">监测主诊医师</div>
              <strong>{project.doctor_names.join('、') || '未配置'}</strong>
            </div>
            <div>
              <div className="muted">官方认证域名</div>
              <strong>{project.official_domains.join('、') || '未配置'}</strong>
            </div>
            <div>
              <div className="muted">同城对比竞品</div>
              <strong>{project.competitors.join('、') || '未配置'}</strong>
            </div>
          </div>
        )}
      </section>

      {/* Clean Semantic Split: Monitoring Results (3) vs Actions & Risk (2) */}
      <div className="kpi-group-shell">
        <div className="kpi-group-box">
          <div className="kpi-group-eyebrow">监测结果（近 {dateRangeDays} 天 · {selectedPlatform}）</div>
          <div className="kpi-subgrid-3">
            <button
              type="button"
              className="kpi-card kpi-card-hero"
              onClick={() => onNavigate('reports')}
            >
              <div className="kpi-card-head">
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                  平均可见度
                  <span
                    className="metric-help-tip"
                    title="口径：有效采样回答中明确提及本院品牌或别名的样本占比（采样失败的样本已剔除分母）"
                  >
                    <HelpCircle size={13} />
                  </span>
                </span>
                <TrendingUp size={15} color="var(--accent)" />
              </div>
              <strong>{effectiveMentionRate === null ? '—' : `${effectiveMentionRate}%`}</strong>
              <small>
                {effectiveSamples === 0
                  ? '待首次采样'
                  : batchDelta !== null
                    ? `较上期 ${batchDelta >= 0 ? '+' : ''}${batchDelta}pp · ${effectiveSamples} 条样本`
                    : `基于 ${effectiveSamples} 条有效样本`}
                <ArrowRight size={12} />
              </small>
            </button>

            <button type="button" className="kpi-card" onClick={() => onNavigate('reports')}>
              <div className="kpi-card-head">
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                  竞品综合排位
                  <span
                    className="metric-help-tip"
                    title="口径：按当前时间窗口与所选 AI 平台下的品牌可见度由高到低排序"
                  >
                    <HelpCircle size={13} />
                  </span>
                </span>
                <Award size={15} color="var(--text-muted)" />
              </div>
              <strong>{brandRankInfo.rank ? `第 ${brandRankInfo.rank} 名` : '—'}</strong>
              <small>
                {effectiveSamples === 0
                  ? `已配置 ${brandRankInfo.total} 家机构 · 待采样`
                  : `对比 ${brandRankInfo.total} 家医美机构`}
                <ArrowRight size={12} />
              </small>
            </button>

            <button type="button" className="kpi-card" onClick={() => onNavigate('reports')}>
              <div className="kpi-card-head">
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                  来源引用率
                  <span
                    className="metric-help-tip"
                    title="口径：有效回答中附带官网链接或外部权威媒体引用网址的样本占比"
                  >
                    <HelpCircle size={13} />
                  </span>
                </span>
                <Globe2 size={15} color="var(--text-muted)" />
              </div>
              <strong>{effectiveCiteRate === null ? '—' : `${effectiveCiteRate}%`}</strong>
              <small>
                {effectiveSamples === 0
                  ? '待首次采样'
                  : `官网直引 ${officialCiteRate ?? 0}% · 第三方 ${thirdPartyCiteRate ?? 0}%`}
                <ArrowRight size={12} />
              </small>
            </button>
          </div>
        </div>

        <div className="kpi-group-box">
          <div className="kpi-group-eyebrow">待办与风控</div>
          <div className="kpi-subgrid-2">
            <button type="button" className="kpi-card" onClick={() => onNavigate('content')}>
              <div className="kpi-card-head">
                <span>待审核签发</span>
                <FileCheck2 size={15} color="var(--text-muted)" />
              </div>
              <strong>{workflow?.pending_review_drafts ?? 0} 份</strong>
              <small>
                累计 {workflow?.draft_count ?? 0} 份信源稿件
                <ArrowRight size={12} />
              </small>
            </button>

            <button
              type="button"
              className={`kpi-card ${p0Count > 0 ? 'kpi-card-danger' : ''}`}
              onClick={() => onNavigate(effectiveSamples === 0 ? 'monitor' : 'monitor_evidence')}
            >
              <div className="kpi-card-head">
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                  高风险误述
                  <span
                    className="metric-help-tip"
                    title="检测 AI 回答中将正规医美机构误述为生活美容、无执业资质或资质混淆的高危信号"
                  >
                    <HelpCircle size={13} />
                  </span>
                </span>
                <ShieldAlert
                  size={15}
                  color={
                    effectiveSamples === 0
                      ? 'var(--text-muted)'
                      : p0Count > 0
                        ? 'var(--danger)'
                        : 'var(--good)'
                  }
                />
              </div>
              <strong
                style={{
                  color:
                    effectiveSamples === 0
                      ? 'var(--text-muted)'
                      : p0Count > 0
                        ? 'var(--danger)'
                        : 'var(--good)',
                }}
              >
                {effectiveSamples === 0 ? '—' : `${p0Count} 条`}
              </strong>
              <small>
                {effectiveSamples === 0
                  ? '待首次监测，暂无法判断'
                  : p0Count > 0
                    ? '高危资质混淆 · 立即纠偏'
                    : `已检 ${effectiveSamples} 样本 · 未发现`}
                <ArrowRight size={12} />
              </small>
            </button>
          </div>
        </div>
      </div>

      {/* Module 1: Refined Brand AI Visibility Trend Analytics Card (full chart grid always visible) */}
      <BrandVisibilityTrendCard
        project={project}
        batches={rangedBatches}
        observations={rangedObservations}
        dateRangeDays={dateRangeDays}
        isDemoData={isDemoData}
        onGoMonitor={() => onNavigate('monitor')}
      />

      {/* Module 2: Refined Competition Landscape Comparison Card */}
      <CompetitionLandscapeCard
        project={project}
        batches={rangedBatches}
        observations={rangedObservations}
        platforms={platformNames}
        selectedPlatform={selectedPlatform}
        onChangePlatform={setSelectedPlatform}
        isDemoData={isDemoData}
        onInspectSamples={() => onNavigate('monitor_evidence')}
      />

      {/* Closed-Loop Workflow Quick Strip */}
      <section className="card">
        <div className="section-head" style={{ marginBottom: 14 }}>
          <h3>业务闭环进度</h3>
          <button type="button" className="link-btn" onClick={() => onNavigate('optimize')}>
            前往诊断与优化 <ArrowRight size={14} />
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
    </>
  );
}
