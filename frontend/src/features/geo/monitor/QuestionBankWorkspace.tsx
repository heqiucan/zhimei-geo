import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  Archive,
  BarChart3,
  CheckCircle2,
  Clock,
  FileSpreadsheet,
  FolderKanban,
  GitMerge,
  Layers,
  Play,
  Plus,
  RotateCcw,
  ScanSearch,
  Search,
  Sparkles,
  Tag,
  TrendingUp,
} from 'lucide-react';
import { api } from '../../../api/client';
import type {
  GeoProject,
  GeoQuestionRowItem,
  PlatformStatusBadge,
  QuestionActivePoolType,
  QuestionFacetsResponse,
  QuestionPagedResponse,
} from '../../../api/types';
import { ScoreRing } from '../../../shared/geoCharts';
import { ModalDialog } from '../../../shared/geoComponents';
import { useGeoStore } from '../../../shared/geoStore';
import type { IntakeMode } from './QuestionIntakeModal';
import type { ActiveFilterSnapshot, ProbeScopePreset } from './ProbeLaunchModal';
import QuestionClusterDrawer from './QuestionClusterDrawer';

type PoolCardKey = 'benchmark' | 'recent' | 'candidate' | 'all_active' | 'archived';

const PLATFORM_SHORT: Record<string, string> = {
  DeepSeek: 'D',
  智谱清言: '智',
  豆包: '豆',
  Kimi: 'K',
};

const POOL_BADGE: Record<string, { label: string; tone: string }> = {
  benchmark: { label: '核心基准', tone: 'accent' },
  active: { label: '常规监测', tone: 'good' },
  candidate: { label: '候选池', tone: 'muted' },
  archived: { label: '已归档', tone: 'muted' },
};

const QUERY_TYPE_BADGE: Record<string, { label: string; tone: string }> = {
  generic: { label: '泛品类', tone: 'muted' },
  brand: { label: '本院品牌', tone: 'good' },
  competitor: { label: '竞品词', tone: 'warn' },
  cross_city: { label: '异城词', tone: 'danger' },
  noise: { label: '噪声词', tone: 'danger' },
};

function renderPlatformChip(b: PlatformStatusBadge) {
  const short = PLATFORM_SHORT[b.platform] || b.platform.slice(0, 1);
  if (b.status === 'pending') {
    return (
      <span key={b.platform} className="mw-plat-chip pending" title={`${b.platform}：尚未采样`}>
        {short} —
      </span>
    );
  }
  if (b.status !== 'ok') {
    return (
      <span
        key={b.platform}
        className="mw-plat-chip failed"
        title={`${b.platform}：采样失败 (${b.error_code || 'ERROR'})`}
      >
        {short} 失败
      </span>
    );
  }
  if (b.risk_level === 'p0') {
    return (
      <span key={b.platform} className="mw-plat-chip ok-p0" title={`${b.platform}：P0 权威事实冲突`}>
        {short} P0误述
      </span>
    );
  }
  if (b.mentioned) {
    return (
      <span
        key={b.platform}
        className="mw-plat-chip ok-good"
        title={`${b.platform}：已提及${b.brand_rank ? ` 第${b.brand_rank}位` : ''}${b.official_cited ? ' · 官网直引' : ''}`}
      >
        {short} {b.brand_rank ? `#${b.brand_rank}` : '提及'}
      </span>
    );
  }
  return (
    <span key={b.platform} className="mw-plat-chip ok-miss" title={`${b.platform}：已采样，未提及本院`}>
      {short} 未提
    </span>
  );
}

export default function QuestionBankWorkspace({
  project,
  refreshToken,
  recentHighlight,
  onClearRecentHighlight,
  onOpenIntake,
  onOpenProbe,
  onOpenEvidenceForQuestion,
  onServiceLinesLoaded,
}: {
  project: GeoProject;
  refreshToken: number;
  recentHighlight?: { sourceBatch: string; createdCount: number; attachedCount: number; createdIds: string[] } | null;
  onClearRecentHighlight: () => void;
  onOpenIntake: (mode: IntakeMode) => void;
  onOpenProbe: (opts: {
    selectedIds?: string[];
    filter?: ActiveFilterSnapshot;
    defaultScope?: ProbeScopePreset;
  }) => void;
  onOpenEvidenceForQuestion: (questionId: string) => void;
  onServiceLinesLoaded?: (lines: string[]) => void;
}) {
  const { notify } = useGeoStore();

  const [facets, setFacets] = useState<QuestionFacetsResponse | null>(null);
  const [paged, setPaged] = useState<QuestionPagedResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [busyAction, setBusyAction] = useState(false);
  const [error, setError] = useState('');

  // Active filters
  const [poolCard, setPoolCard] = useState<PoolCardKey>('all_active');
  const [healthFilter, setHealthFilter] = useState<'' | 'cross_city' | 'duplicate' | 'noise' | 'competitor'>('');
  const [serviceLine, setServiceLine] = useState('');
  const [intent, setIntent] = useState('');
  const [sourceBatch, setSourceBatch] = useState('');
  const [queryType, setQueryType] = useState('');
  const [obsStatus, setObsStatus] = useState('');
  const [searchInput, setSearchInput] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [onlyCanonical, setOnlyCanonical] = useState(true);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);

  // Selection & drawers/modals
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [drawerQuestionId, setDrawerQuestionId] = useState<string | null>(null);
  const [showCategoryModal, setShowCategoryModal] = useState(false);
  const [catServiceLine, setCatServiceLine] = useState('');
  const [catIntent, setCatIntent] = useState('');
  const [catPriority, setCatPriority] = useState<'' | 'high' | 'medium' | 'low'>('');
  const [catBatch, setCatBatch] = useState('');
  const [showMergeModal, setShowMergeModal] = useState(false);
  const [mergeCanonicalId, setMergeCanonicalId] = useState('');
  const [mergeClusterName, setMergeClusterName] = useState('');

  // Jump automatically to recent batch right after intake commit
  useEffect(() => {
    if (recentHighlight) {
      setPoolCard('recent');
      setHealthFilter('');
      setServiceLine('');
      setIntent('');
      setQueryType('');
      setObsStatus('');
      setSourceBatch(recentHighlight.sourceBatch || '');
      setPage(1);
    }
  }, [recentHighlight]);

  // Debounce search box (280ms)
  useEffect(() => {
    const t = setTimeout(() => {
      setDebouncedSearch(searchInput.trim());
      setPage(1);
    }, 280);
    return () => clearTimeout(t);
  }, [searchInput]);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const apiPool =
        poolCard === 'recent'
          ? 'all_active'
          : poolCard === 'benchmark'
            ? 'benchmark'
            : poolCard === 'candidate'
              ? 'candidate'
              : poolCard === 'archived'
                ? 'archived'
                : 'all_active';

      const [fRes, pRes] = await Promise.all([
        api.getQuestionFacets(project.id),
        api.listQuestionsPaged(project.id, {
          pool: healthFilter ? 'all_active' : apiPool,
          recent_days: poolCard === 'recent' && !healthFilter ? 7 : undefined,
          health_filter: healthFilter || undefined,
          service_line: serviceLine || undefined,
          intent: intent || undefined,
          source_batch: sourceBatch || undefined,
          query_type: queryType || undefined,
          obs_status: obsStatus || undefined,
          q: debouncedSearch || undefined,
          only_canonical: onlyCanonical,
          sort: poolCard === 'recent' ? 'newest' : 'smart',
          page,
          page_size: pageSize,
        }),
      ]);
      setFacets(fRes);
      setPaged(pRes);
      onServiceLinesLoaded?.(fRes.service_lines.map((s) => s.name));
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载问题库失败');
    } finally {
      setLoading(false);
    }
  }, [
    project.id,
    poolCard,
    healthFilter,
    serviceLine,
    intent,
    sourceBatch,
    queryType,
    obsStatus,
    debouncedSearch,
    onlyCanonical,
    page,
    pageSize,
    onServiceLinesLoaded,
  ]);

  useEffect(() => {
    void loadData();
  }, [loadData, refreshToken]);

  // Reset selection when page or filter changes
  useEffect(() => {
    setSelectedIds([]);
  }, [poolCard, healthFilter, serviceLine, intent, sourceBatch, queryType, obsStatus, debouncedSearch, page, pageSize]);

  // Cascading intent options based on selected serviceLine
  const intentOptions = useMemo(() => {
    if (!facets) return [];
    if (serviceLine) {
      const matched = facets.service_lines.find((s) => s.name === serviceLine);
      return matched ? matched.intents : [];
    }
    return facets.intents;
  }, [facets, serviceLine]);

  const rows: GeoQuestionRowItem[] = paged?.items || [];
  const totalRows = paged?.total || 0;
  const totalPages = Math.max(1, Math.ceil(totalRows / pageSize));

  const allOnPageSelected = rows.length > 0 && rows.every((r) => selectedIds.includes(r.id));

  const toggleSelectAll = () => {
    if (allOnPageSelected) {
      setSelectedIds([]);
    } else {
      setSelectedIds(rows.map((r) => r.id));
    }
  };

  const toggleSelectRow = (id: string) => {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  };

  const handleSelectPoolCard = (key: PoolCardKey) => {
    setPoolCard(key);
    setHealthFilter('');
    if (key !== 'recent') {
      setSourceBatch('');
      onClearRecentHighlight();
    }
    setPage(1);
  };

  const handleSelectHealth = (hf: 'cross_city' | 'duplicate' | 'noise' | 'competitor') => {
    setHealthFilter((prev) => (prev === hf ? '' : hf));
    setPoolCard('all_active');
    setPage(1);
  };

  const runBatchAction = async (
    action: 'move_pool' | 'update_category' | 'merge_cluster' | 'archive' | 'restore' | 'auto_cluster_duplicates',
    extra?: {
      pool?: QuestionActivePoolType;
      service_line?: string;
      intent?: string;
      priority?: 'high' | 'medium' | 'low';
      source_batch?: string;
      canonical_question_id?: string;
      cluster_name?: string;
    }
  ) => {
    setBusyAction(true);
    setError('');
    try {
      const res = await api.batchActionQuestions(project.id, {
        question_ids: action === 'auto_cluster_duplicates' ? [] : selectedIds,
        action,
        ...extra,
      });
      notify(res.message);
      setSelectedIds([]);
      setShowCategoryModal(false);
      setShowMergeModal(false);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : '批量操作失败');
    } finally {
      setBusyAction(false);
    }
  };

  const currentFilterLabel = useMemo(() => {
    const parts: string[] = [];
    if (poolCard === 'benchmark') parts.push('核心基准池');
    else if (poolCard === 'recent') parts.push('最近7天新增');
    else if (poolCard === 'candidate') parts.push('候选待筛池');
    else if (poolCard === 'archived') parts.push('已归档');
    if (serviceLine) parts.push(serviceLine);
    if (intent) parts.push(intent);
    if (sourceBatch) parts.push(`专题:${sourceBatch}`);
    if (queryType) parts.push(QUERY_TYPE_BADGE[queryType]?.label || queryType);
    if (debouncedSearch) parts.push(`"${debouncedSearch}"`);
    return parts.length ? parts.join(' / ') : '当前筛选题集';
  }, [poolCard, serviceLine, intent, sourceBatch, queryType, debouncedSearch]);

  const currentFilterSnapshot: ActiveFilterSnapshot = {
    label: currentFilterLabel,
    pool: poolCard === 'recent' ? 'all_active' : poolCard,
    service_line: serviceLine || undefined,
    intent: intent || undefined,
    source_batch: sourceBatch || undefined,
    query_type: queryType || undefined,
    q: debouncedSearch || undefined,
    recent_days: poolCard === 'recent' ? 7 : undefined,
  };

  const health = facets?.health;
  const hasHealthIssues =
    (health?.cross_city_count || 0) +
      (health?.duplicate_stem_groups || 0) +
      (health?.noise_count || 0) >
    0;

  return (
    <div className="mw-shell">
      {/* Refined Ambient Hero Header + 5 Clickable Pool KPI Cards + Quota Card */}
      <section className="mw-hero">
        <div className="mw-hero-top">
          <div>
            <div className="mw-hero-title-row">
              <h2 className="mw-hero-title">问题库与可见度得分</h2>
              <span className="badge good">双轨监测已就绪</span>
            </div>
            <div className="mw-hero-sub">
              基于多平台观测数据分层治理监测题集 · 同义碎词自动归簇折叠，稳住总览大盘口径与月额度预算
            </div>
          </div>

          <div className="mw-hero-actions">
            <button type="button" className="btn" onClick={() => onOpenIntake('manual')}>
              <Plus size={14} />
              手动加题
            </button>
            <button type="button" className="btn" onClick={() => onOpenIntake('csv')}>
              <FileSpreadsheet size={14} />
              批量导入
            </button>
            <button type="button" className="btn" onClick={() => onOpenIntake('fanout')}>
              <Sparkles size={14} />
              Intent 扇出扩题
            </button>
            <button
              type="button"
              className="btn primary"
              onClick={() => onOpenProbe({ defaultScope: 'benchmark', filter: currentFilterSnapshot })}
            >
              <ScanSearch size={14} />
              发起在线监测
            </button>
          </div>
        </div>

        {/* 5 Clickable Pool Cards (directly switch view — zero duplicate tab strip!) + 1 Monthly Quota Card */}
        <div className="mw-kpi-strip" role="tablist" aria-label="问题监测池切换">
          <button
            type="button"
            role="tab"
            aria-selected={poolCard === 'benchmark' && !healthFilter}
            className={`mw-pool-card ${poolCard === 'benchmark' && !healthFilter ? 'active' : ''}`}
            onClick={() => handleSelectPoolCard('benchmark')}
          >
            <div className="mw-pool-card-head">
              <span>核心基准池</span>
              <BarChart3 size={14} />
            </div>
            <div className="mw-pool-card-val">
              <span>{facets?.benchmark_count ?? '—'}</span>
              <span className="mw-pool-card-meta">固定口径</span>
            </div>
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={poolCard === 'recent' && !healthFilter}
            className={`mw-pool-card ${poolCard === 'recent' && !healthFilter ? 'active' : ''}`}
            onClick={() => handleSelectPoolCard('recent')}
          >
            <div className="mw-pool-card-head">
              <span>最近新增 (7天)</span>
              <span className="mw-dot-pulse" />
            </div>
            <div className="mw-pool-card-val">
              <span>{facets?.recent_7d_count ?? '—'}</span>
              <span className="mw-pool-card-meta">即加即测</span>
            </div>
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={poolCard === 'candidate' && !healthFilter}
            className={`mw-pool-card ${poolCard === 'candidate' && !healthFilter ? 'active' : ''}`}
            onClick={() => handleSelectPoolCard('candidate')}
          >
            <div className="mw-pool-card-head">
              <span>候选待筛池</span>
              <Clock size={14} />
            </div>
            <div className="mw-pool-card-val">
              <span>{facets?.candidate_count ?? '—'}</span>
              <span className="mw-pool-card-meta">不拉爆巡检</span>
            </div>
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={poolCard === 'all_active' && !healthFilter}
            className={`mw-pool-card ${poolCard === 'all_active' && !healthFilter ? 'active' : ''}`}
            onClick={() => handleSelectPoolCard('all_active')}
          >
            <div className="mw-pool-card-head">
              <span>全部活跃</span>
              <Layers size={14} />
            </div>
            <div className="mw-pool-card-val">
              <span>{facets?.canonical_active_count ?? '—'}</span>
              <span className="mw-pool-card-meta">
                {facets?.variant_active_count ? `+${facets.variant_active_count} 变体` : '标准问法'}
              </span>
            </div>
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={poolCard === 'archived' && !healthFilter}
            className={`mw-pool-card ${poolCard === 'archived' && !healthFilter ? 'active' : ''}`}
            onClick={() => handleSelectPoolCard('archived')}
          >
            <div className="mw-pool-card-head">
              <span>已归档</span>
              <Archive size={14} />
            </div>
            <div className="mw-pool-card-val">
              <span>{facets?.archived_count ?? '—'}</span>
              <span className="mw-pool-card-meta">保留证据</span>
            </div>
          </button>

          <div className="mw-quota-card">
            <div className="mw-pool-card-head">
              <span>月余额度</span>
              <TrendingUp size={14} color="var(--accent)" />
            </div>
            <div className="mw-pool-card-val" style={{ fontSize: 20 }}>
              <span>{facets ? facets.quota.remaining.toLocaleString() : '—'}</span>
              <span className="mw-pool-card-meta">
                剩 {facets ? `${facets.quota.remaining_pct}%` : '—'}
              </span>
            </div>
            <div className="mw-quota-track">
              <div
                className="mw-quota-fill"
                style={{ width: `${Math.min(100, facets?.quota.remaining_pct ?? 100)}%` }}
              />
            </div>
          </div>
        </div>
      </section>

      {error && <div className="error-box">{error}</div>}

      {/* Unified Full-Width Workspace Card (zero double sidebar!) */}
      <section className="mw-card">
        {/* Highlight Banner Immediately After Adding/Importing Questions */}
        {recentHighlight && (
          <div className="mw-recent-banner">
            <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
              <CheckCircle2 size={16} color="var(--good)" />
              <span>
                已定位到刚入库的专题 <strong>「{recentHighlight.sourceBatch || '最近新增'}」</strong>
                （新增 {recentHighlight.createdCount} 条标准问法
                {recentHighlight.attachedCount ? `，归并 ${recentHighlight.attachedCount} 条同义变体` : ''}）
              </span>
            </div>
            <div style={{ display: 'inline-flex', gap: 8, alignItems: 'center' }}>
              <button
                type="button"
                className="btn primary"
                style={{ height: 30, fontSize: 12 }}
                onClick={() =>
                  onOpenProbe({
                    selectedIds: recentHighlight.createdIds,
                    defaultScope: 'selected',
                  })
                }
              >
                <Play size={12} />
                仅测这批新题 ({recentHighlight.createdCount} 题)
              </button>
              <button type="button" className="mw-text-btn" onClick={onClearRecentHighlight}>
                关闭提示
              </button>
            </div>
          </div>
        )}

        {/* Slim Health-Check Notice Bar (automatically hidden when 0 anomalies) */}
        {hasHealthIssues && (
          <div className="mw-health-bar">
            <div className="mw-health-left">
              <AlertTriangle size={15} color="var(--warn)" />
              <strong style={{ color: 'var(--text)' }}>题库体检待处理：</strong>
              {(health?.cross_city_count || 0) > 0 && (
                <button
                  type="button"
                  className={`mw-health-pill danger ${healthFilter === 'cross_city' ? 'active' : ''}`}
                  onClick={() => handleSelectHealth('cross_city')}
                >
                  异城错位词 ({health?.cross_city_count})
                </button>
              )}
              {(health?.duplicate_stem_groups || 0) > 0 && (
                <button
                  type="button"
                  className={`mw-health-pill ${healthFilter === 'duplicate' ? 'active' : ''}`}
                  onClick={() => handleSelectHealth('duplicate')}
                >
                  疑似同义重复 ({health?.duplicate_stem_groups} 组 · {health?.duplicate_question_count} 题)
                </button>
              )}
              {(health?.noise_count || 0) > 0 && (
                <button
                  type="button"
                  className={`mw-health-pill danger ${healthFilter === 'noise' ? 'active' : ''}`}
                  onClick={() => handleSelectHealth('noise')}
                >
                  噪声词 ({health?.noise_count})
                </button>
              )}
              {healthFilter && (
                <button
                  type="button"
                  className="mw-text-btn"
                  onClick={() => setHealthFilter('')}
                >
                  清除体检筛选
                </button>
              )}
            </div>
            {(health?.duplicate_stem_groups || 0) > 0 && (
              <button
                type="button"
                className="btn"
                style={{ height: 28, fontSize: 12 }}
                disabled={busyAction}
                onClick={() => runBatchAction('auto_cluster_duplicates')}
              >
                <GitMerge size={13} />
                一键自动归并同义词 ({health?.duplicate_stem_groups} 组)
              </button>
            )}
          </div>
        )}

        {/* Single-Row Cascading Filter Toolbar */}
        <div className="mw-filter-bar">
          <select
            className="mw-select"
            aria-label="按业务线筛选"
            value={serviceLine}
            onChange={(e) => {
              setServiceLine(e.target.value);
              setIntent('');
              setPage(1);
            }}
          >
            <option value="">全部业务线 ({facets?.canonical_active_count ?? 0})</option>
            {(facets?.service_lines || []).map((sl) => (
              <option key={sl.name} value={sl.name}>
                {sl.name} ({sl.count})
              </option>
            ))}
          </select>

          <select
            className="mw-select"
            aria-label="按意图筛选"
            value={intent}
            onChange={(e) => {
              setIntent(e.target.value);
              setPage(1);
            }}
          >
            <option value="">全部意图</option>
            {intentOptions.map((it) => (
              <option key={it.name} value={it.name}>
                {it.name} ({it.count})
              </option>
            ))}
          </select>

          <select
            className="mw-select"
            aria-label="按专题批次筛选"
            value={sourceBatch}
            onChange={(e) => {
              setSourceBatch(e.target.value);
              setPage(1);
            }}
          >
            <option value="">全部专题 / 批次</option>
            {(facets?.source_batches || []).map((sb) => (
              <option key={sb.name} value={sb.name}>
                {sb.name} ({sb.count})
              </option>
            ))}
          </select>

          <select
            className="mw-select"
            aria-label="按词性筛选"
            value={queryType}
            onChange={(e) => {
              setQueryType(e.target.value);
              setPage(1);
            }}
          >
            <option value="">全部词性</option>
            <option value="generic">行业泛品类 ({facets?.query_types?.generic || 0})</option>
            <option value="brand">本院品牌词 ({facets?.query_types?.brand || 0})</option>
            <option value="competitor">竞品词 ({facets?.query_types?.competitor || 0})</option>
            <option value="cross_city">异城词 ({facets?.query_types?.cross_city || 0})</option>
            <option value="noise">噪声词 ({facets?.query_types?.noise || 0})</option>
          </select>

          <select
            className="mw-select"
            aria-label="按采样状态筛选"
            value={obsStatus}
            onChange={(e) => {
              setObsStatus(e.target.value);
              setPage(1);
            }}
          >
            <option value="">全部状态</option>
            <option value="p0">有 P0 风险</option>
            <option value="sampled">已有有效样本</option>
            <option value="unsampled">待采样</option>
          </select>

          <div className="mw-search-wrap">
            <Search size={14} className="mw-search-icon" />
            <input
              className="mw-search-input"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder="搜索标准问法、同义变体或专题…"
            />
          </div>

          <label className="mw-toggle-label" title="开启后折叠已归簇的同义变体，搜索仍可命中变体">
            <input
              type="checkbox"
              checked={onlyCanonical}
              onChange={(e) => {
                setOnlyCanonical(e.target.checked);
                setPage(1);
              }}
            />
            仅看标准问法
          </label>

          {poolCard !== 'archived' && (
            <button
              type="button"
              className="btn"
              style={{ height: 34, fontSize: 12.5, borderColor: 'var(--border-strong)', color: 'var(--accent)' }}
              onClick={() =>
                onOpenProbe({
                  filter: currentFilterSnapshot,
                  defaultScope: 'current_filter',
                })
              }
            >
              <Play size={12} />
              仅测当前筛选 ({totalRows})
            </button>
          )}
        </div>

        {/* Full-Width 6-Column Data Table */}
        <div className="mw-table-wrap">
          <table className="mw-table">
            <thead>
              <tr>
                <th style={{ width: 42 }}>
                  <input
                    type="checkbox"
                    aria-label="全选本页"
                    checked={allOnPageSelected}
                    onChange={toggleSelectAll}
                  />
                </th>
                <th style={{ width: 68 }}>得分</th>
                <th>标准问法与同义簇</th>
                <th style={{ width: 170 }}>池子 / 词性</th>
                <th style={{ width: 255 }}>4平台最新战况 (D · 智 · 豆 · K)</th>
                <th style={{ width: 112 }}>操作</th>
              </tr>
            </thead>
            <tbody>
              {loading && (
                <tr>
                  <td colSpan={6} className="muted" style={{ textAlign: 'center', padding: 36 }}>
                    正在从 PostgreSQL 分页加载监测问题…
                  </td>
                </tr>
              )}
              {!loading && rows.length === 0 && (
                <tr>
                  <td colSpan={6} className="muted" style={{ textAlign: 'center', padding: 40 }}>
                    当前筛选条件下没有匹配的监测问题。可切换顶部监测池卡片，或点击右上角新增/导入问题。
                  </td>
                </tr>
              )}
              {!loading &&
                rows.map((row) => {
                  const checked = selectedIds.includes(row.id);
                  const poolMeta = POOL_BADGE[row.pool] || POOL_BADGE.candidate;
                  const qtMeta = QUERY_TYPE_BADGE[row.query_type] || QUERY_TYPE_BADGE.generic;
                  return (
                    <tr key={row.id} className={checked ? 'selected' : ''}>
                      <td>
                        <input
                          type="checkbox"
                          checked={checked}
                          aria-label={`选择 ${row.text}`}
                          onChange={() => toggleSelectRow(row.id)}
                        />
                      </td>
                      <td>
                        <ScoreRing score={row.visibility_score} size={40} />
                      </td>
                      <td>
                        <div className="mw-q-title-row">
                          <span className="mw-q-title">{row.text}</span>
                          {row.variant_count > 0 && (
                            <button
                              type="button"
                              className="mw-pill accent"
                              style={{ cursor: 'pointer' }}
                              onClick={() => setDrawerQuestionId(row.id)}
                              title="点击查看或管理折叠的同义变体"
                            >
                              +{row.variant_count} 变体
                            </button>
                          )}
                          {!row.is_canonical && (
                            <span className="mw-pill muted">同义变体</span>
                          )}
                        </div>
                        <div className="mw-q-sub">
                          <span>{row.service_line || '综合医美'}</span>
                          <span>·</span>
                          <span>{row.intent}</span>
                          {row.source_batch && (
                            <>
                              <span>·</span>
                              <span style={{ color: 'var(--accent)' }}>专题：{row.source_batch}</span>
                            </>
                          )}
                          {row.query_type === 'cross_city' && row.city && row.city !== project.city && (
                            <>
                              <span>·</span>
                              <span style={{ color: 'var(--danger)' }}>识别城市：{row.city}</span>
                            </>
                          )}
                        </div>
                      </td>
                      <td>
                        <div style={{ display: 'flex', gap: 5, flexWrap: 'wrap' }}>
                          <span className={`mw-pill ${poolMeta.tone}`}>{poolMeta.label}</span>
                          <span className={`mw-pill ${qtMeta.tone}`}>{qtMeta.label}</span>
                        </div>
                      </td>
                      <td>
                        {row.valid_obs_count === 0 && row.failed_obs_count === 0 ? (
                          <div className="mw-plat-row">
                            <span className="mw-plat-chip pending">D</span>
                            <span className="mw-plat-chip pending">智</span>
                            <span className="mw-plat-chip pending">豆</span>
                            <span className="mw-plat-chip pending">K</span>
                            <span className="muted" style={{ fontSize: 11.5 }}>未采样</span>
                          </div>
                        ) : (
                          <div className="mw-plat-row">
                            {row.platform_statuses.slice(0, 4).map(renderPlatformChip)}
                          </div>
                        )}
                      </td>
                      <td>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                          <button
                            type="button"
                            className="mw-text-btn"
                            onClick={() => setDrawerQuestionId(row.id)}
                          >
                            管理
                          </button>
                          <span className="muted">|</span>
                          <button
                            type="button"
                            className="mw-text-btn"
                            onClick={() => onOpenEvidenceForQuestion(row.id)}
                          >
                            证据
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
            </tbody>
          </table>
        </div>

        {/* Floating Lavender Batch Action Bar */}
        {selectedIds.length > 0 && (
          <div className="mw-batch-bar">
            <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8, fontWeight: 700, fontSize: 13 }}>
              <CheckCircle2 size={16} color="var(--accent)" />
              已勾选 {selectedIds.length} 题
              <button type="button" className="mw-text-btn" onClick={() => setSelectedIds([])}>
                取消全选
              </button>
            </div>
            <div className="mw-batch-actions">
              {poolCard === 'archived' ? (
                <button
                  type="button"
                  className="btn"
                  disabled={busyAction}
                  onClick={() => runBatchAction('restore', { pool: 'candidate' })}
                >
                  <RotateCcw size={13} />
                  恢复到候选池
                </button>
              ) : (
                <>
                  <button
                    type="button"
                    className="btn"
                    disabled={busyAction}
                    onClick={() => runBatchAction('move_pool', { pool: 'benchmark' })}
                  >
                    <TrendingUp size={13} />
                    晋升核心基准
                  </button>
                  <button
                    type="button"
                    className="btn"
                    disabled={busyAction}
                    onClick={() => runBatchAction('move_pool', { pool: 'candidate' })}
                  >
                    移入候选池
                  </button>
                  {selectedIds.length >= 2 && (
                    <button
                      type="button"
                      className="btn"
                      disabled={busyAction}
                      onClick={() => {
                        setMergeCanonicalId(selectedIds[0]);
                        setMergeClusterName('');
                        setShowMergeModal(true);
                      }}
                    >
                      <GitMerge size={13} />
                      合并为同一话题簇
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn"
                    disabled={busyAction}
                    onClick={() => {
                      setCatServiceLine('');
                      setCatIntent('');
                      setCatPriority('');
                      setCatBatch('');
                      setShowCategoryModal(true);
                    }}
                  >
                    <Tag size={13} />
                    调整分类 / 优先级 / 专题
                  </button>
                  <button
                    type="button"
                    className="btn"
                    disabled={busyAction}
                    onClick={() => runBatchAction('archive')}
                  >
                    <Archive size={13} />
                    批量归档
                  </button>
                  <button
                    type="button"
                    className="btn primary"
                    onClick={() =>
                      onOpenProbe({
                        selectedIds,
                        defaultScope: 'selected',
                      })
                    }
                  >
                    <Play size={13} />
                    仅测所选 ({selectedIds.length} 题)
                  </button>
                </>
              )}
            </div>
          </div>
        )}

        {/* Pagination Footer */}
        <div className="mw-pagination">
          <div>
            当前展示第 {totalRows === 0 ? 0 : (page - 1) * pageSize + 1}–
            {Math.min(page * pageSize, totalRows)} 条，共 <strong>{totalRows}</strong> 条
            {(paged?.collapsed_variant_count || 0) > 0 && (
              <span>（已自动折叠 {paged?.collapsed_variant_count} 条同义变体）</span>
            )}
          </div>
          <div className="mw-page-btns">
            <button
              type="button"
              className="mw-page-btn"
              disabled={page <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
            >
              上一页
            </button>
            <span style={{ padding: '0 6px', fontWeight: 600 }}>
              {page} / {totalPages}
            </span>
            <button
              type="button"
              className="mw-page-btn"
              disabled={page >= totalPages}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
            >
              下一页
            </button>
            <select
              className="mw-select"
              style={{ height: 30, marginLeft: 6 }}
              value={pageSize}
              onChange={(e) => {
                setPageSize(Number(e.target.value));
                setPage(1);
              }}
            >
              <option value={10}>10 条/页</option>
              <option value={20}>20 条/页</option>
              <option value={50}>50 条/页</option>
              <option value={100}>100 条/页</option>
            </select>
          </div>
        </div>
      </section>

      {/* Single Question & Cluster Drawer */}
      {drawerQuestionId && (
        <QuestionClusterDrawer
          project={project}
          questionId={drawerQuestionId}
          existingServiceLines={(facets?.service_lines || []).map((s) => s.name)}
          onClose={() => setDrawerQuestionId(null)}
          onChanged={() => void loadData()}
          onOpenEvidence={(qid) => {
            setDrawerQuestionId(null);
            onOpenEvidenceForQuestion(qid);
          }}
        />
      )}

      {/* Batch Update Category / Priority / Topic Modal */}
      {showCategoryModal && (
        <ModalDialog
          title={`批量调整分类、优先级与专题（已选 ${selectedIds.length} 题）`}
          subtitle="留空的字段将保持原值不变；支持输入新业务线名称自动扩展分类"
          onClose={() => setShowCategoryModal(false)}
        >
          <div className="stack">
            <div className="field">
              <label>业务线</label>
              <input
                list="batch-cat-sl"
                value={catServiceLine}
                onChange={(e) => setCatServiceLine(e.target.value)}
                placeholder="留空不修改，或输入新业务线如：口腔美容"
              />
              <datalist id="batch-cat-sl">
                {(facets?.service_lines || []).map((sl) => (
                  <option key={sl.name} value={sl.name} />
                ))}
              </datalist>
            </div>
            <div className="grid-2">
              <div className="field">
                <label>意图分类</label>
                <input
                  value={catIntent}
                  onChange={(e) => setCatIntent(e.target.value)}
                  placeholder="留空不修改，如：价格与费用构成"
                />
              </div>
              <div className="field">
                <label>优先级</label>
                <select
                  value={catPriority}
                  onChange={(e) => setCatPriority(e.target.value as '' | 'high' | 'medium' | 'low')}
                >
                  <option value="">不修改优先级</option>
                  <option value="high">高优先级</option>
                  <option value="medium">中优先级</option>
                  <option value="low">低优先级</option>
                </select>
              </div>
            </div>
            <div className="field">
              <label>专题 / 批次标签</label>
              <input
                value={catBatch}
                onChange={(e) => setCatBatch(e.target.value)}
                placeholder="留空不修改，如：双12热玛吉专项"
              />
            </div>
            <div className="form-actions" style={{ justifyContent: 'flex-end' }}>
              <button type="button" className="btn" onClick={() => setShowCategoryModal(false)}>
                取消
              </button>
              <button
                type="button"
                className="btn primary"
                disabled={busyAction}
                onClick={() =>
                  runBatchAction('update_category', {
                    service_line: catServiceLine.trim() || undefined,
                    intent: catIntent.trim() || undefined,
                    priority: catPriority || undefined,
                    source_batch: catBatch.trim() ? catBatch.trim() : undefined,
                  })
                }
              >
                <FolderKanban size={14} />
                确认批量更新
              </button>
            </div>
          </div>
        </ModalDialog>
      )}

      {/* Merge Into One Topic Cluster Modal */}
      {showMergeModal && (
        <ModalDialog
          title={`合并为同一话题簇（已选 ${selectedIds.length} 题）`}
          subtitle="选择 1 条作为标准代表问法（负责发给 AI 探测），其余自动折叠为同义变体语料，不重复花钱测"
          onClose={() => setShowMergeModal(false)}
        >
          <div className="stack">
            <div className="field">
              <label>选择主代表问法</label>
              <select
                value={mergeCanonicalId}
                onChange={(e) => setMergeCanonicalId(e.target.value)}
              >
                {rows
                  .filter((r) => selectedIds.includes(r.id))
                  .map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.text}
                    </option>
                  ))}
              </select>
            </div>
            <div className="field">
              <label>话题簇名称（可选）</label>
              <input
                value={mergeClusterName}
                onChange={(e) => setMergeClusterName(e.target.value)}
                placeholder="例如：眼部整形 · 双眼皮价格咨询"
              />
            </div>
            <div className="form-actions" style={{ justifyContent: 'flex-end' }}>
              <button type="button" className="btn" onClick={() => setShowMergeModal(false)}>
                取消
              </button>
              <button
                type="button"
                className="btn primary"
                disabled={busyAction}
                onClick={() =>
                  runBatchAction('merge_cluster', {
                    canonical_question_id: mergeCanonicalId,
                    cluster_name: mergeClusterName.trim() || undefined,
                  })
                }
              >
                <GitMerge size={14} />
                确认合并归簇
              </button>
            </div>
          </div>
        </ModalDialog>
      )}
    </div>
  );
}
