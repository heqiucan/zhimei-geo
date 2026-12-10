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
  GeoProject,
  KnowledgeListResponse,
  MonitorOverviewResponse,
  MonitorSummaryResponse,
  ReportSummaryResponse,
  WorkflowStatusResponse,
} from '../../../api/types';
import type { GeoTab } from '../../../app/navigation';
import { ScoreRing } from '../../../shared/geoCharts';
import { setPendingEvidenceFilter } from '../monitor/evidenceNavState';
import BrandVisibilityTrendCard, { type DateRangeDays } from './BrandVisibilityTrendCard';
import CitationSourceDonutCard from './CitationSourceDonutCard';
import CompetitionLandscapeCard from './CompetitionLandscapeCard';
import PlatformPerformanceCard from './PlatformPerformanceCard';
import './overview-dashboard.css';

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
  const [overview, setOverview] = useState<MonitorOverviewResponse | null>(null);

  const [dateRangeDays, setDateRangeDays] = useState<DateRangeDays>(30);
  const [selectedPlatform, setSelectedPlatform] = useState('全平台');
  const [selectedServiceLine, setSelectedServiceLine] = useState('');
  const [selectedIntent, setSelectedIntent] = useState('');
  const [showMeta, setShowMeta] = useState(false);

  // Static workspace metadata (loaded once per project)
  useEffect(() => {
    let active = true;
    setSelectedServiceLine('');
    setSelectedIntent('');
    setSelectedPlatform('全平台');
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

  // Server-side multi-dimensional overview aggregation (days + service_line + intent)
  useEffect(() => {
    let active = true;
    api
      .getMonitorOverview(project.id, {
        days: dateRangeDays,
        service_line: selectedServiceLine || undefined,
        intent: selectedIntent || undefined,
      })
      .then((res) => {
        if (!active) return;
        setOverview(res);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [project.id, dateRangeDays, selectedServiceLine, selectedIntent]);

  const isDemoData =
    project.clinic_name.includes('虚构') ||
    project.clinic_name.includes('演示') ||
    project.brand_name.includes('演示');

  const rangedObservations = useMemo(() => overview?.observations || [], [overview]);
  const rangedBatches = useMemo(() => overview?.batch_trends || [], [overview]);

  const serviceLineOptions = useMemo(
    () => overview?.available_service_lines || [],
    [overview]
  );

  const intentOptions = useMemo(() => {
    if (!overview) return [];
    if (selectedServiceLine) {
      const matched = overview.available_service_lines.find((s) => s.name === selectedServiceLine);
      return matched ? matched.intents : [];
    }
    return overview.available_intents;
  }, [overview, selectedServiceLine]);

  const platformNames = useMemo(() => {
    const defaults = ['DeepSeek', '智谱清言', '豆包', 'Kimi', '千问', '元宝'];
    const observed = overview?.available_platforms || [];
    const merged = Array.from(new Set([...defaults, ...observed]));
    return ['全平台', ...merged];
  }, [overview]);

  const scopedValidObs = useMemo(
    () =>
      rangedObservations.filter((o) => {
        if (o.status !== 'ok') return false;
        if (selectedPlatform !== '全平台' && o.platform !== selectedPlatform) return false;
        return true;
      }),
    [rangedObservations, selectedPlatform]
  );

  const questionCount = overview ? overview.question_count : monitor?.question_count || 0;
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
    <div className="ov-root">
      {/* 0. Retained Top Header + Filter Bar + Score CTA (compact, Image 2 style) */}
      <section className="ov-top-card">
        <div className="ov-top-row">
          <div className="ov-top-left">
            <div className="ov-title-line">
              <h2>品牌可见度总览</h2>
              <button
                type="button"
                className="btn"
                style={{ padding: '3px 9px', fontSize: 12 }}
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

            <div className="ov-filter-row">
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
                aria-label="按业务线筛选"
                value={selectedServiceLine}
                onChange={(e) => {
                  setSelectedServiceLine(e.target.value);
                  setSelectedIntent('');
                }}
              >
                <option value="">全部科室 / 业务线</option>
                {serviceLineOptions.map((sl) => (
                  <option key={sl.name} value={sl.name}>
                    {sl.name} ({sl.count})
                  </option>
                ))}
              </select>

              <select
                className="filter-select"
                aria-label="按意图筛选"
                value={selectedIntent}
                onChange={(e) => setSelectedIntent(e.target.value)}
              >
                <option value="">全部用户意图</option>
                {intentOptions.map((it) => (
                  <option key={it.name} value={it.name}>
                    {it.name} ({it.count})
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="ov-score-cta">
            <ScoreRing score={healthScore} size={46} stroke={4.5} />
            <div>
              <div
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 4,
                  fontSize: 11.5,
                  color: 'var(--text-muted)',
                }}
              >
                <span>AI 可见度体检总分</span>
                <span
                  className="metric-help-tip"
                  title="综合口径：品牌提及率 × 55% + 来源引用率 × 30% + 已审核权威事实加分 15% - 高风险误述扣分（无有效样本时显示待评估）"
                >
                  <HelpCircle size={12} />
                </span>
              </div>
              <div style={{ fontSize: 12.5, fontWeight: 600, marginTop: 1 }}>
                {primaryAction.hint}
              </div>
            </div>
            <button
              type="button"
              className="btn primary"
              onClick={() => onNavigate(primaryAction.tab)}
            >
              <Sparkles size={14} />
              {primaryAction.label}
            </button>
          </div>
        </div>

        {showMeta && (
          <div className="project-meta-drawer" style={{ marginTop: 10 }}>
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

      {/* Retained Compact 5-Card KPI Shell (Monitoring Results 3 + Actions & Risk 2) */}
      <div className="ov-kpi-shell">
        <div className="ov-kpi-group">
          <div className="ov-kpi-eyebrow">
            监测结果（近 {dateRangeDays} 天 · {selectedPlatform}
            {selectedServiceLine ? ` · ${selectedServiceLine}` : ''}
            {selectedIntent ? ` · ${selectedIntent}` : ''}）
          </div>
          <div className="ov-kpi-grid-3">
            <button
              type="button"
              className="ov-kpi-card hero"
              onClick={() => onNavigate('reports')}
            >
              <div className="ov-kpi-head">
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                  平均可见度
                  <span
                    className="metric-help-tip"
                    title="口径：有效采样回答中明确提及本院品牌或别名的样本占比（采样失败的样本已剔除分母）"
                  >
                    <HelpCircle size={12} />
                  </span>
                </span>
                <TrendingUp size={14} color="#7652E8" />
              </div>
              <div className="ov-kpi-val">
                {effectiveMentionRate === null ? '—' : `${effectiveMentionRate}%`}
              </div>
              <div className="ov-kpi-foot">
                <span>
                  {effectiveSamples === 0
                    ? '待首次采样'
                    : batchDelta !== null
                      ? `较上期 ${batchDelta >= 0 ? '+' : ''}${batchDelta}pp · ${effectiveSamples} 样本`
                      : `基于 ${effectiveSamples} 条有效样本`}
                </span>
                <ArrowRight size={11} />
              </div>
            </button>

            <button type="button" className="ov-kpi-card" onClick={() => onNavigate('reports')}>
              <div className="ov-kpi-head">
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                  竞品综合排位
                  <span
                    className="metric-help-tip"
                    title="口径：按当前时间窗口与所选 AI 平台下的品牌可见度由高到低排序"
                  >
                    <HelpCircle size={12} />
                  </span>
                </span>
                <Award size={14} color="var(--text-muted)" />
              </div>
              <div className="ov-kpi-val">
                {brandRankInfo.rank ? `第 ${brandRankInfo.rank} 名` : '—'}
              </div>
              <div className="ov-kpi-foot">
                <span>
                  {effectiveSamples === 0
                    ? `已配置 ${brandRankInfo.total} 家机构 · 待采样`
                    : `对比 ${brandRankInfo.total} 家医美机构`}
                </span>
                <ArrowRight size={11} />
              </div>
            </button>

            <button
              type="button"
              className="ov-kpi-card soft-purple"
              onClick={() => onNavigate('reports')}
            >
              <div className="ov-kpi-head">
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                  来源引用率
                  <span
                    className="metric-help-tip"
                    title="口径：有效回答中附带官网链接或外部权威媒体引用网址的样本占比"
                  >
                    <HelpCircle size={12} />
                  </span>
                </span>
                <Globe2 size={14} color="var(--text-muted)" />
              </div>
              <div className="ov-kpi-val">
                {effectiveCiteRate === null ? '—' : `${effectiveCiteRate}%`}
              </div>
              <div className="ov-kpi-foot">
                <span>
                  {effectiveSamples === 0
                    ? '待首次采样'
                    : `官网 ${officialCiteRate ?? 0}% · 第三方 ${thirdPartyCiteRate ?? 0}%`}
                </span>
                <ArrowRight size={11} />
              </div>
            </button>
          </div>
        </div>

        <div className="ov-kpi-group">
          <div className="ov-kpi-eyebrow">待办与风控</div>
          <div className="ov-kpi-grid-2">
            <button type="button" className="ov-kpi-card" onClick={() => onNavigate('content')}>
              <div className="ov-kpi-head">
                <span>待审核签发</span>
                <FileCheck2 size={14} color="var(--text-muted)" />
              </div>
              <div className="ov-kpi-val">{workflow?.pending_review_drafts ?? 0} 份</div>
              <div className="ov-kpi-foot">
                <span>累计 {workflow?.draft_count ?? 0} 份信源稿件</span>
                <ArrowRight size={11} />
              </div>
            </button>

            <button
              type="button"
              className={`ov-kpi-card ${p0Count > 0 ? 'danger' : ''}`}
              onClick={() => {
                if (effectiveSamples === 0) {
                  onNavigate('monitor');
                  return;
                }
                setPendingEvidenceFilter({
                  risk_level: 'p0',
                  platform: selectedPlatform !== '全平台' ? selectedPlatform : undefined,
                  service_line: selectedServiceLine || undefined,
                  intent: selectedIntent || undefined,
                  viewMode: 'list',
                  label: '来自总览 · 高风险 P0 误述钻取',
                });
                onNavigate('monitor_evidence');
              }}
            >
              <div className="ov-kpi-head">
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                  高风险误述
                  <span
                    className="metric-help-tip"
                    title="检测 AI 回答中将正规医美机构误述为生活美容、无执业资质或资质混淆的高危信号"
                  >
                    <HelpCircle size={12} />
                  </span>
                </span>
                <ShieldAlert
                  size={14}
                  color={
                    effectiveSamples === 0
                      ? 'var(--text-muted)'
                      : p0Count > 0
                        ? 'var(--danger)'
                        : 'var(--good)'
                  }
                />
              </div>
              <div
                className="ov-kpi-val"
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
              </div>
              <div className="ov-kpi-foot">
                <span>
                  {effectiveSamples === 0
                    ? '待首次监测，暂无法判断'
                    : p0Count > 0
                      ? '高危资质混淆 · 立即纠偏'
                      : `已检 ${effectiveSamples} 样本 · 未发现`}
                </span>
                <ArrowRight size={11} />
              </div>
            </button>
          </div>
        </div>
      </div>

      {/* Main 4-Part 2x2 Analytics Grid (Image 1 Style) */}
      <div className="ov-grid-top">
        {/* Part 1: Brand AI Visibility Trend */}
        <BrandVisibilityTrendCard
          project={project}
          batches={rangedBatches}
          observations={rangedObservations}
          dateRangeDays={dateRangeDays}
          isDemoData={isDemoData}
          onGoMonitor={() => onNavigate('monitor')}
        />

        {/* Part 2: Platform Performance Bar Chart */}
        <PlatformPerformanceCard
          observations={rangedObservations}
          platforms={platformNames}
          selectedPlatform={selectedPlatform}
          onChangePlatform={setSelectedPlatform}
          officialCiteRate={officialCiteRate}
          thirdPartyCiteRate={thirdPartyCiteRate}
          totalValidCount={effectiveSamples}
          dateRangeDays={dateRangeDays}
        />
      </div>

      <div className="ov-grid-bottom">
        {/* Part 3: Competition Landscape Table */}
        <CompetitionLandscapeCard
          project={project}
          batches={rangedBatches}
          observations={rangedObservations}
          platforms={platformNames}
          selectedPlatform={selectedPlatform}
          onChangePlatform={setSelectedPlatform}
          isDemoData={isDemoData}
          onInspectSamples={(plat) => {
            setPendingEvidenceFilter({
              platform: plat !== '全平台' ? plat : undefined,
              service_line: selectedServiceLine || undefined,
              intent: selectedIntent || undefined,
              viewMode: 'list',
              label: `来自总览 · ${plat}采样证据钻取`,
            });
            onNavigate('monitor_evidence');
          }}
          onInspectEntity={(entityName, isBrand, plat) => {
            setPendingEvidenceFilter({
              q: isBrand ? undefined : entityName,
              mentioned: isBrand ? true : undefined,
              platform: plat !== '全平台' ? plat : undefined,
              service_line: selectedServiceLine || undefined,
              intent: selectedIntent || undefined,
              viewMode: 'list',
              label: isBrand
                ? `来自总览 · 本院品牌「${entityName}」提及证据`
                : `来自总览 · 竞品「${entityName}」命中证据`,
            });
            onNavigate('monitor_evidence');
          }}
        />

        {/* Part 4: AI Citation Source Distribution Donut */}
        <CitationSourceDonutCard
          observations={scopedValidObs}
          effectiveCiteRate={effectiveCiteRate}
          onInspectCitations={(channelLabel) => {
            setPendingEvidenceFilter({
              platform: selectedPlatform !== '全平台' ? selectedPlatform : undefined,
              service_line: selectedServiceLine || undefined,
              intent: selectedIntent || undefined,
              viewMode: 'list',
              label: channelLabel
                ? `来自总览 · 引用渠道「${channelLabel}」证据`
                : '来自总览 · AI 信源引用证据',
            });
            onNavigate('monitor_evidence');
          }}
        />
      </div>

      {/* Bottom Slim Lavender Closed-Loop Bar (Image 1 bottom strip) */}
      <section className="ov-pipeline-bar" aria-label="业务闭环进度">
        <div className="ov-pipeline-left">
          <span className="ov-pipeline-title">
            <Sparkles size={14} color="#7652E8" />
            业务闭环进度
          </span>
          <div className="ov-pipeline-pills">
            {stages.map((stage, idx) => (
              <button
                key={stage.title}
                type="button"
                className="ov-stage-pill"
                onClick={() => onNavigate(stage.tab)}
              >
                <span className="ov-stage-num">0{idx + 1}</span>
                <span>{stage.title}</span>
                <span className="muted" style={{ fontSize: 11 }}>
                  {stage.count}
                </span>
              </button>
            ))}
          </div>
        </div>
        <button type="button" className="link-btn" onClick={() => onNavigate('optimize')}>
          前往诊断与优化 <ArrowRight size={13} />
        </button>
      </section>
    </div>
  );
}
