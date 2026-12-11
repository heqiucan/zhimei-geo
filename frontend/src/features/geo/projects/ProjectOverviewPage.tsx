import { useEffect, useMemo, useState } from 'react';
import {
  Activity,
  AlertTriangle,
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
  RefreshCw,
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

const ANALYSIS_VERSION_LABELS: Record<string, string> = {
  legacy_v1: '原始采集口径 (v1)',
  rules_v2: '消歧重算口径 (rules_v2)',
};

export default function ProjectOverviewPage({
  project,
  onNavigate,
}: ProjectOverviewPageProps) {
  const [kb, setKb] = useState<KnowledgeListResponse | null>(null);
  const [monitor, setMonitor] = useState<MonitorSummaryResponse | null>(null);
  const [report, setReport] = useState<ReportSummaryResponse | null>(null);
  const [workflow, setWorkflow] = useState<WorkflowStatusResponse | null>(null);
  const [overview, setOverview] = useState<MonitorOverviewResponse | null>(null);
  const [overviewError, setOverviewError] = useState<string | null>(null);
  const [metaError, setMetaError] = useState<string | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);

  const [dateRangeDays, setDateRangeDays] = useState<DateRangeDays>(30);
  const [selectedPlatform, setSelectedPlatform] = useState('全平台');
  const [selectedServiceLine, setSelectedServiceLine] = useState('');
  const [selectedIntent, setSelectedIntent] = useState('');
  const [selectedPool, setSelectedPool] = useState('');
  const [selectedAnalysisVersion, setSelectedAnalysisVersion] = useState('');
  const [showMeta, setShowMeta] = useState(false);

  // Static workspace metadata (loaded once per project)
  useEffect(() => {
    let active = true;
    setSelectedServiceLine('');
    setSelectedIntent('');
    setSelectedPlatform('全平台');
    setSelectedPool('');
    setSelectedAnalysisVersion('');
    setMetaError(null);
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
      .catch((err: unknown) => {
        if (!active) return;
        setMetaError(err instanceof Error ? err.message : '加载工作区概览元数据失败');
      });
    return () => {
      active = false;
    };
  }, [project.id, reloadNonce]);

  // Single backend source of truth: push days + service_line + intent + platform + pool + analysis_version
  useEffect(() => {
    let active = true;
    setOverviewError(null);
    api
      .getMonitorOverview(project.id, {
        days: dateRangeDays,
        service_line: selectedServiceLine || undefined,
        intent: selectedIntent || undefined,
        platform: selectedPlatform !== '全平台' ? selectedPlatform : undefined,
        pool: selectedPool || undefined,
        analysis_version: selectedAnalysisVersion || undefined,
      })
      .then((res) => {
        if (!active) return;
        setOverview(res);
      })
      .catch((err: unknown) => {
        if (!active) return;
        setOverviewError(err instanceof Error ? err.message : '加载监测总览数据失败，请稍后重试');
      });
    return () => {
      active = false;
    };
  }, [
    project.id,
    dateRangeDays,
    selectedServiceLine,
    selectedIntent,
    selectedPlatform,
    selectedPool,
    selectedAnalysisVersion,
    reloadNonce,
  ]);

  const isDemoData = Boolean(overview?.is_demo_project);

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

  const availableVersions = useMemo(
    () => overview?.available_analysis_versions || ['legacy_v1'],
    [overview]
  );

  const scopedValidObs = useMemo(
    () => rangedObservations.filter((o) => o.status === 'ok'),
    [rangedObservations]
  );

  // All KPI figures come strictly from backend snapshot cross-section (P1-01 / P1-04 / P1-05 / P1-09)
  const questionCount = overview ? overview.question_count : monitor?.question_count || 0;
  const snapshotPairs = overview?.snapshot_pair_count ?? 0;
  const expectedPairs = overview?.expected_pair_count ?? 0;
  const validSamples = overview?.valid_sample_count ?? 0;
  const failedSamples = overview?.failed_sample_count ?? 0;
  const failureRate = overview?.failure_rate ?? null;
  const coverageRate = overview?.sampling_coverage_rate ?? null;
  const missingPlatforms = overview?.missing_platforms || [];

  const effectiveMentionRate = overview?.mention_rate ?? null;
  const ambiguousMentionCount = overview?.ambiguous_mention_count ?? 0;
  const effectiveCiteRate = overview?.citation_rate ?? null;
  const officialCiteRate = overview?.official_citation_rate ?? null;
  const thirdPartyCiteRate = overview?.third_party_citation_rate ?? null;
  const officialOnlyCiteRate = overview?.official_only_citation_rate ?? null;
  const mixedCiteRate = overview?.mixed_citation_rate ?? null;
  const thirdPartyOnlyCiteRate = overview?.third_party_only_citation_rate ?? null;
  const providerCiteRate = overview?.provider_citation_rate ?? null;
  const inlineUrlCiteRate = overview?.inline_url_citation_rate ?? null;

  const avgBrandRank = overview?.avg_brand_rank ?? null;
  const top1RankRate = overview?.top1_rank_rate ?? null;
  const top3RankRate = overview?.top3_rank_rate ?? null;
  const rankedSampleCount = overview?.ranked_sample_count ?? 0;
  const mentionVolumeRank = overview?.mention_volume_rank ?? null;
  const mentionVolumeTotal =
    overview?.mention_volume_total_entities ?? 1 + project.competitors.length;

  const p0Count = overview?.p0_count ?? 0;
  const p0ConfirmedCount = overview?.p0_confirmed_count ?? 0;
  const p0PendingCount = overview?.p0_pending_count ?? 0;
  const approvedFacts = overview ? overview.approved_fact_count : kb?.counts.approved || 0;
  const activeAnalysisVersion = overview?.analysis_version || 'legacy_v1';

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

  // Dynamic primary CTA strictly aligned with real project readiness & risk state (no fabricated healthScore)
  const primaryAction = useMemo(() => {
    if (questionCount === 0) {
      return {
        label: '配置监测问题',
        hint: '请先添加或导入医美目标问题',
        tab: 'monitor' as GeoTab,
      };
    }
    if (snapshotPairs === 0) {
      return {
        label: '开始首次监测',
        hint: `已就绪 ${questionCount} 题，等待首次采样`,
        tab: 'monitor' as GeoTab,
      };
    }
    if (p0Count > 0) {
      return {
        label: '处理高风险误述',
        hint: `截面发现 ${p0Count} 条 P0 事实冲突（已确认 ${p0ConfirmedCount} · 待复核 ${p0PendingCount}）`,
        tab: 'optimize' as GeoTab,
      };
    }
    if (snapshotPairs < 5) {
      return {
        label: '补齐采样覆盖',
        hint: `当前仅 ${snapshotPairs} 组题×平台截面，样本量偏小`,
        tab: 'monitor' as GeoTab,
      };
    }
    return {
      label: '查看诊断与优化',
      hint: `截面覆盖 ${snapshotPairs}/${expectedPairs} 题×平台 · 失败率 ${failureRate ?? 0}%`,
      tab: 'optimize' as GeoTab,
    };
  }, [questionCount, snapshotPairs, expectedPairs, failureRate, p0Count, p0ConfirmedCount, p0PendingCount]);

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

              <select
                className="filter-select"
                aria-label="按问题池筛选"
                value={selectedPool}
                onChange={(e) => setSelectedPool(e.target.value)}
              >
                <option value="">全部问题池</option>
                <option value="benchmark">核心基准池</option>
                <option value="active">常规监测池</option>
                <option value="candidate">候选待筛池</option>
              </select>

              {availableVersions.length > 1 && (
                <select
                  className="filter-select"
                  aria-label="切换分析规则版本"
                  value={selectedAnalysisVersion || activeAnalysisVersion}
                  onChange={(e) => setSelectedAnalysisVersion(e.target.value)}
                >
                  {availableVersions.map((ver) => (
                    <option key={ver} value={ver}>
                      {ANALYSIS_VERSION_LABELS[ver] || ver}
                    </option>
                  ))}
                </select>
              )}
            </div>
          </div>

          <div className="ov-score-cta">
            <div>
              <div
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 6,
                  fontSize: 11.5,
                  color: 'var(--text-muted)',
                }}
              >
                <span>
                  口径：{ANALYSIS_VERSION_LABELS[activeAnalysisVersion] || activeAnalysisVersion}
                </span>
                <span
                  className="metric-help-tip"
                  title={`所有指标均由后端按「(问题 × 平台) 最新有效截面」统一计算（metric_version: ${overview?.metric_version || 'overview_snapshot_v2'}）。离线重算口径仅重新解释既有原文，不代表平台复测变化。`}
                >
                  <HelpCircle size={12} />
                </span>
              </div>
              <div style={{ fontSize: 12.5, fontWeight: 600, marginTop: 2 }}>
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

        {(overviewError || metaError) && (
          <div
            role="alert"
            style={{
              marginTop: 10,
              padding: '8px 12px',
              borderRadius: 10,
              border: '1px solid rgba(225, 29, 72, 0.3)',
              background: 'rgba(225, 29, 72, 0.07)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 10,
              fontSize: 12.5,
              color: 'var(--danger)',
            }}
          >
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
              <AlertTriangle size={14} />
              {overviewError || metaError}
            </span>
            <button
              type="button"
              className="btn"
              style={{ padding: '3px 10px', fontSize: 12 }}
              onClick={() => setReloadNonce((n) => n + 1)}
            >
              <RefreshCw size={12} />
              重试
            </button>
          </div>
        )}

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

      {/* 5 Transparent Core KPI Cards (100% Backend Snapshot Cross-Section) */}
      <div className="ov-kpi-shell">
        <div className="ov-kpi-group">
          <div className="ov-kpi-eyebrow">
            监测结果（近 {dateRangeDays} 天 · {selectedPlatform}
            {selectedServiceLine ? ` · ${selectedServiceLine}` : ''}
            {selectedIntent ? ` · ${selectedIntent}` : ''}
            {selectedPool ? ` · ${selectedPool}` : ''} · 截面去重口径）
          </div>
          <div className="ov-kpi-grid-3">
            <button
              type="button"
              className="ov-kpi-card hero"
              onClick={() => onNavigate('reports')}
            >
              <div className="ov-kpi-head">
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                  品牌提及率
                  <span
                    className="metric-help-tip"
                    title="口径：按 (问题 × 平台) 取时间窗内最新一条有效回答作为截面分母，统计经消歧确认提及本院品牌或别名的占比（同一题反复跑多次不会拉高权重；同名异地待确认样本单独标出）"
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
                  {snapshotPairs === 0
                    ? '待首次采样'
                    : ambiguousMentionCount > 0
                      ? `${snapshotPairs} 截面 · ${ambiguousMentionCount} 条同名待确认`
                      : batchDelta !== null
                        ? `较上批 ${batchDelta >= 0 ? '+' : ''}${batchDelta}pp · ${snapshotPairs} 截面`
                        : `基于 ${snapshotPairs} 组题×平台截面`}
                </span>
                <ArrowRight size={11} />
              </div>
            </button>

            <button type="button" className="ov-kpi-card" onClick={() => onNavigate('reports')}>
              <div className="ov-kpi-head">
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                  AI 推荐位次
                  <span
                    className="metric-help-tip"
                    title="口径：仅统计 AI 回答中出现明确推荐位次（如清单排序/首推）的样本均值与首推/前三占比；与下方「提及热度排位（按命中次数）」明确分离，避免概念混用"
                  >
                    <HelpCircle size={12} />
                  </span>
                </span>
                <Award size={14} color="var(--text-muted)" />
              </div>
              <div className="ov-kpi-val">
                {avgBrandRank !== null ? `均第 ${avgBrandRank} 位` : '—'}
              </div>
              <div className="ov-kpi-foot">
                <span>
                  {snapshotPairs === 0
                    ? `已配置 ${mentionVolumeTotal} 家机构 · 待采样`
                    : rankedSampleCount > 0
                      ? `首推 ${top1RankRate ?? 0}% · 前三 ${top3RankRate ?? 0}%`
                      : mentionVolumeRank !== null
                        ? `暂无明确排序 · 提及热度第 ${mentionVolumeRank}/${mentionVolumeTotal}`
                        : `已检 ${snapshotPairs} 截面 · 暂无排序`}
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
                  有效引用率
                  <span
                    className="metric-help-tip"
                    title={`互斥拆解：仅官网 ${officialOnlyCiteRate ?? 0}% + 混合(官+三方) ${mixedCiteRate ?? 0}% + 仅第三方 ${thirdPartyOnlyCiteRate ?? 0}%（三项之和严格 ≤ 引用率，绝不超过 100%）。来源区分：平台原生搜索引用 ${providerCiteRate ?? 0}% · 正文内联链接 ${inlineUrlCiteRate ?? 0}%`}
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
                  {snapshotPairs === 0
                    ? '待首次采样'
                    : `仅官 ${officialOnlyCiteRate ?? 0}% · 混 ${mixedCiteRate ?? 0}% · 三方 ${thirdPartyOnlyCiteRate ?? 0}%`}
                </span>
                <ArrowRight size={11} />
              </div>
            </button>
          </div>
        </div>

        <div className="ov-kpi-group">
          <div className="ov-kpi-eyebrow">采样质量与风控</div>
          <div className="ov-kpi-grid-2">
            <button type="button" className="ov-kpi-card" onClick={() => onNavigate('monitor')}>
              <div className="ov-kpi-head">
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                  采样覆盖率
                  <span
                    className="metric-help-tip"
                    title={`口径：实际获得有效回答的 (问题 × 平台) 截面数 / 应采截面数（${snapshotPairs}/${expectedPairs}）。有效样本 ${validSamples} 条，失败 ${failedSamples} 条（失败率 ${failureRate ?? 0}%）。${missingPlatforms.length > 0 ? `当前缺采平台：${missingPlatforms.join('、')}` : '全部监测平台均有有效样本'}`}
                  >
                    <HelpCircle size={12} />
                  </span>
                </span>
                <Activity size={14} color="var(--text-muted)" />
              </div>
              <div className="ov-kpi-val">
                {coverageRate === null ? '—' : `${coverageRate}%`}
              </div>
              <div className="ov-kpi-foot">
                <span>
                  {expectedPairs === 0
                    ? '尚未配置活跃问题'
                    : `截面 ${snapshotPairs}/${expectedPairs} · 失败率 ${failureRate ?? 0}%`}
                </span>
                <ArrowRight size={11} />
              </div>
            </button>

            <button
              type="button"
              className={`ov-kpi-card ${p0Count > 0 ? 'danger' : ''}`}
              onClick={() => {
                if (snapshotPairs === 0) {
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
                  事实冲突 (P0)
                  <span
                    className="metric-help-tip"
                    title="按分句作用域识别针对本院品牌的高危资质混淆/事实冲突，区分「人工已确认」与「规则待复核」，避免跨分句误报竞品负面"
                  >
                    <HelpCircle size={12} />
                  </span>
                </span>
                <ShieldAlert
                  size={14}
                  color={
                    snapshotPairs === 0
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
                    snapshotPairs === 0
                      ? 'var(--text-muted)'
                      : p0Count > 0
                        ? 'var(--danger)'
                        : 'var(--good)',
                }}
              >
                {snapshotPairs === 0 ? '—' : `${p0Count} 条`}
              </div>
              <div className="ov-kpi-foot">
                <span>
                  {snapshotPairs === 0
                    ? '待首次监测，暂无法判断'
                    : p0Count > 0
                      ? `已确认 ${p0ConfirmedCount} · 待复核 ${p0PendingCount}`
                      : `已检 ${snapshotPairs} 截面 · 未发现`}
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
          platformMetrics={overview?.platform_metrics}
          platforms={platformNames}
          selectedPlatform={selectedPlatform}
          onChangePlatform={setSelectedPlatform}
          officialCiteRate={officialCiteRate}
          thirdPartyCiteRate={thirdPartyCiteRate}
          totalValidCount={validSamples}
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
