import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  ChevronRight,
  Globe2,
  ListFilter,
  RefreshCw,
  ScanSearch,
  Search,
  Table2,
  Upload,
  X,
} from 'lucide-react';
import { api } from '../../../api/client';
import type {
  CitationMapItem,
  EvidenceMatrixResponse,
  FailureGroupItem,
  GeoBatchItem,
  GeoProject,
  ObservationsPagedResponse,
  PlatformStatusBadge,
} from '../../../api/types';
import type { GeoTab } from '../../../app/navigation';
import { useGeoStore } from '../../../shared/geoStore';
import EvidenceCompareDrawer from './EvidenceCompareDrawer';
import { consumePendingEvidenceFilter } from './evidenceNavState';

type EvidenceViewMode = 'matrix' | 'list' | 'citations';
const CORE_PLATFORMS = ['DeepSeek', '智谱清言', '豆包', 'Kimi', '千问', '元宝'];

function formatDateTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
}

function renderMatrixCell(badge?: PlatformStatusBadge) {
  if (!badge || badge.status === 'pending') {
    return <span className="mw-pill muted" style={{ opacity: 0.65 }}>未采样</span>;
  }
  if (badge.status !== 'ok') {
    return (
      <span className="mw-pill warn" title={badge.error_code}>
        {badge.error_code === 'KEY_NOT_CONFIGURED' ? 'Key未配置' : `失败(${badge.error_code || 'ERR'})`}
      </span>
    );
  }
  if (badge.risk_level === 'p0') {
    return <span className="mw-pill danger">P0 事实冲突</span>;
  }
  if (badge.mentioned) {
    const rankStr = badge.brand_rank ? `第${badge.brand_rank}位` : '提及';
    const deltaStr =
      badge.rank_delta && badge.rank_delta > 0
        ? ` ↑${badge.rank_delta}`
        : badge.rank_delta && badge.rank_delta < 0
          ? ` ↓${Math.abs(badge.rank_delta)}`
          : '';
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 3, alignItems: 'flex-start' }}>
        <span className="mw-pill good">
          {rankStr}
          {deltaStr}
          {badge.official_cited ? ' · 官网直引' : badge.cited ? ' · 第三方' : ''}
        </span>
      </div>
    );
  }
  return <span className="mw-pill muted">未提及</span>;
}

export default function EvidenceWorkspace({
  project,
  batches,
  refreshToken,
  focusQuestionId,
  focusBatchId,
  onClearFocusQuestion,
  onOpenProbe,
  onOpenManualImport,
  onRetryBatch,
  onNavigate,
}: {
  project: GeoProject;
  batches: GeoBatchItem[];
  refreshToken: number;
  focusQuestionId?: string;
  focusBatchId?: string;
  onClearFocusQuestion: () => void;
  onOpenProbe: () => void;
  onOpenManualImport: () => void;
  onRetryBatch: (batchId: string) => Promise<void>;
  onNavigate: (tab: GeoTab) => void;
}) {
  const { notify } = useGeoStore();

  const [initialDrilldown] = useState(() => consumePendingEvidenceFilter());
  const [viewMode, setViewMode] = useState<EvidenceViewMode>(initialDrilldown?.viewMode || 'matrix');
  const [batchFilter, setBatchFilter] = useState(focusBatchId || initialDrilldown?.batch_id || '');
  const [platformFilter, setPlatformFilter] = useState(initialDrilldown?.platform || '');
  const [captureFilter, setCaptureFilter] = useState('');
  const [riskFilter, setRiskFilter] = useState(initialDrilldown?.risk_level || '');
  const [statusFilter, setStatusFilter] = useState(
    initialDrilldown?.risk_level || initialDrilldown?.mentioned !== undefined || initialDrilldown?.q ? 'ok' : ''
  );
  const [serviceLineFilter, setServiceLineFilter] = useState(initialDrilldown?.service_line || '');
  const [intentFilter, setIntentFilter] = useState(initialDrilldown?.intent || '');
  const [mentionedFilter, setMentionedFilter] = useState<boolean | undefined>(initialDrilldown?.mentioned);
  const [drilldownLabel, setDrilldownLabel] = useState(initialDrilldown?.label || '');
  const [searchInput, setSearchInput] = useState(initialDrilldown?.q || '');
  const [debouncedSearch, setDebouncedSearch] = useState(initialDrilldown?.q || '');
  const [excludeFailedInList, setExcludeFailedInList] = useState(true);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);

  const [matrix, setMatrix] = useState<EvidenceMatrixResponse | null>(null);
  const [pagedObs, setPagedObs] = useState<ObservationsPagedResponse | null>(null);
  const [citations, setCitations] = useState<CitationMapItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [retryingBatchId, setRetryingBatchId] = useState<string | null>(null);
  const [retryingObsId, setRetryingObsId] = useState<string | null>(null);
  const [error, setError] = useState('');

  // Focused question title for compact banner
  const [focusedQuestionText, setFocusedQuestionText] = useState('');

  // Right slide-over comparison drawer
  const [drawerTarget, setDrawerTarget] = useState<{
    questionId: string;
    questionText: string;
    observationId?: string;
    platform?: string;
  } | null>(null);

  useEffect(() => {
    if (focusBatchId) {
      setBatchFilter(focusBatchId);
      setPage(1);
    }
  }, [focusBatchId]);

  useEffect(() => {
    if (!focusQuestionId) {
      setFocusedQuestionText('');
      return;
    }
    api
      .getQuestionDetail(project.id, focusQuestionId)
      .then((res) => setFocusedQuestionText(res.question.text))
      .catch(() => setFocusedQuestionText(focusQuestionId));
  }, [project.id, focusQuestionId]);

  useEffect(() => {
    const t = setTimeout(() => {
      setDebouncedSearch(searchInput.trim());
      setPage(1);
    }, 280);
    return () => clearTimeout(t);
  }, [searchInput]);

  const serverPage = viewMode === 'citations' ? 1 : page;
  const serverPageSize = viewMode === 'citations' ? 10 : pageSize;

  const loadData = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      if (viewMode === 'matrix') {
        const res = await api.listEvidenceMatrix(project.id, {
          batch_id: batchFilter || undefined,
          platform: platformFilter || undefined,
          capture_mode: captureFilter || undefined,
          risk_level: riskFilter || undefined,
          status: statusFilter || undefined,
          question_id: focusQuestionId || undefined,
          service_line: serviceLineFilter || undefined,
          intent: intentFilter || undefined,
          q: debouncedSearch || undefined,
          page: serverPage,
          page_size: serverPageSize,
        });
        setMatrix(res);
      } else if (viewMode === 'list') {
        const res = await api.listObservationsPaged(project.id, {
          batch_id: batchFilter || undefined,
          platform: platformFilter || undefined,
          capture_mode: captureFilter || undefined,
          risk_level: riskFilter || undefined,
          status: statusFilter || undefined,
          mentioned: mentionedFilter,
          question_id: focusQuestionId || undefined,
          service_line: serviceLineFilter || undefined,
          intent: intentFilter || undefined,
          q: debouncedSearch || undefined,
          exclude_failed: !statusFilter && excludeFailedInList,
          page: serverPage,
          page_size: serverPageSize,
        });
        setPagedObs(res);
      } else {
        const rep = await api.reportSummary(project.id);
        setCitations(rep.citation_map || []);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载回答与信源证据失败');
    } finally {
      setLoading(false);
    }
  }, [
    project.id,
    viewMode,
    batchFilter,
    platformFilter,
    captureFilter,
    riskFilter,
    statusFilter,
    mentionedFilter,
    focusQuestionId,
    serviceLineFilter,
    intentFilter,
    debouncedSearch,
    excludeFailedInList,
    serverPage,
    serverPageSize,
  ]);

  useEffect(() => {
    void loadData();
  }, [loadData, refreshToken]);

  const failureGroups: FailureGroupItem[] =
    viewMode === 'matrix'
      ? matrix?.failure_groups || []
      : viewMode === 'list'
        ? pagedObs?.failure_groups || []
        : [];

  const totalFailedInBanner = failureGroups.reduce((acc, g) => acc + g.count, 0);
  const topRetryableBatchId = failureGroups[0]?.batch_id || batches.find((b) => b.failed_count > 0)?.id || '';

  const handleRetryGroup = async (bid: string) => {
    setRetryingBatchId(bid);
    try {
      await onRetryBatch(bid);
    } finally {
      setRetryingBatchId(null);
    }
  };

  const handleExpandFailureGroup = (grp: FailureGroupItem) => {
    setBatchFilter(grp.batch_id);
    setPlatformFilter(grp.platform);
    setStatusFilter('failed');
    setExcludeFailedInList(false);
    setViewMode('list');
    setPage(1);
  };

  const handleSingleRetry = async (obsId: string) => {
    setRetryingObsId(obsId);
    try {
      await api.retryObservation(project.id, obsId);
      notify('已完成单条重试并更新快照');
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : '单条重试失败');
    } finally {
      setRetryingObsId(null);
    }
  };

  const totalRows =
    viewMode === 'matrix' ? matrix?.total || 0 : viewMode === 'list' ? pagedObs?.total || 0 : citations.length;
  const totalPages = Math.max(1, Math.ceil(totalRows / pageSize));
  const safePage = Math.min(page, totalPages);
  const pagedCitations = useMemo(
    () => citations.slice((safePage - 1) * pageSize, safePage * pageSize),
    [citations, safePage, pageSize]
  );

  return (
    <div className="mw-shell">
      {/* Refined Ambient Hero Header */}
      <section className="mw-hero">
        <div className="mw-hero-top">
          <div>
            <div className="mw-hero-title-row">
              <h2 className="mw-hero-title">回答与信源记录</h2>
              <span className="badge good">双轨监测已就绪</span>
            </div>
            <div className="mw-hero-sub">
              {matrix?.summary ? (
                <>
                  当前 {matrix.summary.total_observations} 条落库监测证据（有效 {matrix.summary.valid_observations} · 失败 {matrix.summary.failed_observations}）
                  · 官网直引 {matrix.summary.official_cited_rate !== null ? `${matrix.summary.official_cited_rate}%` : '—'}
                  · 第三方引用 {matrix.summary.third_party_cited_rate !== null ? `${matrix.summary.third_party_cited_rate}%` : '—'}
                </>
              ) : (
                '按题横向对比 4 大 AI 平台最新表现，或切换批次明细流水排查异常与引用信源'
              )}
            </div>
          </div>

          <div className="mw-hero-actions">
            {totalFailedInBanner > 0 && topRetryableBatchId && (
              <button
                type="button"
                className="btn"
                disabled={retryingBatchId === topRetryableBatchId}
                onClick={() => handleRetryGroup(topRetryableBatchId)}
              >
                <RefreshCw size={14} />
                {retryingBatchId ? '正在重试…' : `一键重试失败 (${totalFailedInBanner})`}
              </button>
            )}
            <button type="button" className="btn" onClick={onOpenManualImport}>
              <Upload size={14} />
              导入 C 端真实回答
            </button>
            <button type="button" className="btn primary" onClick={onOpenProbe}>
              <ScanSearch size={14} />
              发起在线监测
            </button>
          </div>
        </div>

        {/* View Mode Switcher Pills */}
        <div className="mw-view-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={viewMode === 'matrix'}
            className={`mw-view-tab ${viewMode === 'matrix' ? 'active' : ''}`}
            onClick={() => {
              setViewMode('matrix');
              setPage(1);
            }}
          >
            <Table2 size={14} />
            按题多平台横评{matrix ? ` (${matrix.summary.distinct_questions} 题)` : ''}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={viewMode === 'list'}
            className={`mw-view-tab ${viewMode === 'list' ? 'active' : ''}`}
            onClick={() => {
              setViewMode('list');
              setPage(1);
            }}
          >
            <ListFilter size={14} />
            按批次明细流水{pagedObs ? ` (${pagedObs.valid_total + pagedObs.failed_total})` : ''}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={viewMode === 'citations'}
            className={`mw-view-tab ${viewMode === 'citations' ? 'active' : ''}`}
            onClick={() => {
              setViewMode('citations');
              setPage(1);
            }}
          >
            <Globe2 size={14} />
            AI 引用信源追踪{citations.length > 0 ? ` (${citations.length})` : ''}
          </button>
        </div>
      </section>

      {error && <div className="error-box">{error}</div>}

      {/* Compact Drilldown Context Banner (from Overview high-risk P0 / competitor / service_line jump) */}
      {(drilldownLabel || serviceLineFilter || intentFilter || mentionedFilter !== undefined) && (
        <div
          className="mw-recent-banner"
          style={{ borderRadius: 12, border: '1px solid var(--border-strong)' }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <strong>{drilldownLabel || '跨页钻取筛选中'}</strong>
            {serviceLineFilter && <span className="mw-pill accent">业务线：{serviceLineFilter}</span>}
            {intentFilter && <span className="mw-pill accent">意图：{intentFilter}</span>}
            {platformFilter && <span className="mw-pill accent">平台：{platformFilter}</span>}
            {riskFilter && <span className="mw-pill danger">风险：{riskFilter.toUpperCase()}</span>}
            {mentionedFilter === true && <span className="mw-pill good">仅本院提及</span>}
            {debouncedSearch && <span className="mw-pill warn">关键词：{debouncedSearch}</span>}
          </div>
          <button
            type="button"
            className="btn"
            style={{ height: 28, fontSize: 12 }}
            onClick={() => {
              setDrilldownLabel('');
              setServiceLineFilter('');
              setIntentFilter('');
              setMentionedFilter(undefined);
              setRiskFilter('');
              setPlatformFilter('');
              setStatusFilter('');
              setSearchInput('');
              setDebouncedSearch('');
              setPage(1);
            }}
          >
            <X size={13} />
            清除钻取筛选
          </button>
        </div>
      )}

      {/* Compact Focus Banner (ONLY when drilled down from a single question — NEVER 797 chips!) */}
      {focusQuestionId && (
        <div className="mw-recent-banner" style={{ borderRadius: 12, border: '1px solid var(--border-strong)' }}>
          <div>
            当前聚焦单个问题：<strong>{focusedQuestionText || focusQuestionId}</strong>
          </div>
          <button
            type="button"
            className="btn"
            style={{ height: 28, fontSize: 12 }}
            onClick={() => {
              onClearFocusQuestion();
              setPage(1);
            }}
          >
            <X size={13} />
            查看全部问题证据
          </button>
        </div>
      )}

      {/* Collapsible Failure Summary Banner(s) */}
      {viewMode !== 'citations' && failureGroups.length > 0 && (
        <div className="stack" style={{ gap: 8 }}>
          {failureGroups.slice(0, 3).map((grp) => (
            <div key={`${grp.batch_id}-${grp.platform}-${grp.error_code}`} className="mw-fail-banner">
              <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <AlertTriangle size={16} color="var(--warn)" />
                <span>
                  <strong>异常采样已自动折叠：</strong>
                  {grp.platform} 共 <strong>{grp.count}</strong> 条因 <code>{grp.error_code}</code> 失败
                  （已剔除可见度分母，不扣月额度）
                </span>
              </div>
              <div style={{ display: 'inline-flex', gap: 8, flexWrap: 'wrap' }}>
                <button
                  type="button"
                  className="btn"
                  style={{ height: 30, fontSize: 12 }}
                  onClick={() => handleExpandFailureGroup(grp)}
                >
                  展开 {grp.count} 条失败明细
                </button>
                <button
                  type="button"
                  className="btn primary"
                  style={{ height: 30, fontSize: 12 }}
                  disabled={retryingBatchId === grp.batch_id}
                  onClick={() => handleRetryGroup(grp.batch_id)}
                >
                  <RefreshCw size={12} />
                  {retryingBatchId === grp.batch_id ? '重试中…' : `一键重试失败 (${grp.count})`}
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Main Unified Workspace Card */}
      <section className="mw-card">
        {/* Compact Filter Bar (No 797 chips above!) */}
        {viewMode !== 'citations' && (
          <div className="mw-filter-bar">
            <select
              className="mw-select"
              aria-label="按批次筛选"
              value={batchFilter}
              onChange={(e) => {
                setBatchFilter(e.target.value);
                setPage(1);
              }}
            >
              <option value="">全部监测批次 ({batches.length})</option>
              {batches.slice(0, 30).map((b) => (
                <option key={b.id} value={b.id}>
                  {formatDateTime(b.created_at)} · {b.platforms.join('/')} ({b.valid_count}成/{b.failed_count}败)
                </option>
              ))}
            </select>

            <select
              className="mw-select"
              aria-label="按平台筛选"
              value={platformFilter}
              onChange={(e) => {
                setPlatformFilter(e.target.value);
                setPage(1);
              }}
            >
              <option value="">全部平台</option>
              {CORE_PLATFORMS.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>

            <select
              className="mw-select"
              aria-label="按轨道筛选"
              value={captureFilter}
              onChange={(e) => {
                setCaptureFilter(e.target.value);
                setPage(1);
              }}
            >
              <option value="">全部轨道</option>
              <option value="api_auto">官方 API 自动探测</option>
              <option value="manual_app">C 端人工录入</option>
            </select>

            <select
              className="mw-select"
              aria-label="按风险筛选"
              value={riskFilter}
              onChange={(e) => {
                setRiskFilter(e.target.value);
                setPage(1);
              }}
            >
              <option value="">全部风险</option>
              <option value="p0">仅看 P0 冲突</option>
              <option value="p1">仅看 P1 提醒</option>
              <option value="none">无风险</option>
            </select>

            <select
              className="mw-select"
              aria-label="按状态筛选"
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setPage(1);
              }}
            >
              <option value="">全部状态</option>
              <option value="ok">仅看有效成功</option>
              <option value="failed">仅看采样失败</option>
            </select>

            <div className="mw-search-wrap">
              <Search size={14} className="mw-search-icon" />
              <input
                className="mw-search-input"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="按问题、回答原文或错误码筛选…"
              />
            </div>

            {viewMode === 'list' && !statusFilter && (
              <label className="mw-toggle-label">
                <input
                  type="checkbox"
                  checked={excludeFailedInList}
                  onChange={(e) => {
                    setExcludeFailedInList(e.target.checked);
                    setPage(1);
                  }}
                />
                隐藏已折叠失败样本
              </label>
            )}
          </div>
        )}

        {/* VIEW 1: 6-Platform Comparison Matrix */}
        {viewMode === 'matrix' && (
          <div className="mw-table-wrap">
            <table className="mw-table">
              <thead>
                <tr>
                  <th>问题 / 业务线与意图</th>
                  {CORE_PLATFORMS.map((plat) => (
                    <th key={plat} style={{ width: 132 }}>{plat}</th>
                  ))}
                  <th style={{ width: 92 }}>操作</th>
                </tr>
              </thead>
              <tbody>
                {loading && (
                  <tr>
                    <td colSpan={CORE_PLATFORMS.length + 2} className="muted" style={{ textAlign: 'center', padding: 36 }}>
                      正在聚合多平台回答横评矩阵…
                    </td>
                  </tr>
                )}
                {!loading && (matrix?.items.length || 0) === 0 && (
                  <tr>
                    <td colSpan={CORE_PLATFORMS.length + 2} className="muted" style={{ textAlign: 'center', padding: 40 }}>
                      {totalFailedInBanner > 0
                        ? '当前暂无有效成功样本（全部失败记录已在上方自动折叠，配好 Key 后点击「一键重试失败」即可补采）。'
                        : '暂无落库回答证据，点击右上角「发起在线监测」或「导入 C 端真实回答」。'}
                    </td>
                  </tr>
                )}
                {!loading &&
                  (matrix?.items || []).map((row) => (
                    <tr
                      key={row.question_id}
                      style={{ cursor: 'pointer' }}
                      onClick={() =>
                        setDrawerTarget({
                          questionId: row.question_id,
                          questionText: row.question_text,
                        })
                      }
                    >
                      <td>
                        <div className="mw-q-title">{row.question_text}</div>
                        <div className="mw-q-sub">
                          <span>{row.service_line || '综合医美'}</span>
                          <span>·</span>
                          <span>{row.intent}</span>
                          <span>·</span>
                          <span>有效 {row.valid_count} 条</span>
                          {row.p0_count > 0 && (
                            <span style={{ color: 'var(--danger)', fontWeight: 600 }}>
                              · P0 冲突 {row.p0_count}
                            </span>
                          )}
                        </div>
                      </td>
                      {CORE_PLATFORMS.map((plat) => (
                        <td key={plat}>{renderMatrixCell(row.platforms[plat])}</td>
                      ))}
                      <td>
                        <button
                          type="button"
                          className="mw-text-btn"
                          style={{ display: 'inline-flex', alignItems: 'center', gap: 2 }}
                          onClick={(e) => {
                            e.stopPropagation();
                            setDrawerTarget({
                              questionId: row.question_id,
                              questionText: row.question_text,
                            });
                          }}
                        >
                          横评
                          <ChevronRight size={13} />
                        </button>
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        )}

        {/* VIEW 2: Paginated Batch Observation Log */}
        {viewMode === 'list' && (
          <div className="mw-table-wrap">
            <table className="mw-table">
              <thead>
                <tr>
                  <th>问题 / 意图</th>
                  <th style={{ width: 120 }}>平台与轨道</th>
                  <th style={{ width: 135 }}>品牌提及与顺位</th>
                  <th style={{ width: 130 }}>来源引用</th>
                  <th style={{ width: 165 }}>风险与事实核查</th>
                  <th style={{ width: 108 }}>操作</th>
                </tr>
              </thead>
              <tbody>
                {loading && (
                  <tr>
                    <td colSpan={6} className="muted" style={{ textAlign: 'center', padding: 36 }}>
                      正在加载批次观测流水…
                    </td>
                  </tr>
                )}
                {!loading && (pagedObs?.items.length || 0) === 0 && (
                  <tr>
                    <td colSpan={6} className="muted" style={{ textAlign: 'center', padding: 40 }}>
                      当前筛选下暂无观测明细（若上方有折叠的失败样本，可取消勾选「隐藏已折叠失败样本」或点击横幅展开）。
                    </td>
                  </tr>
                )}
                {!loading &&
                  (pagedObs?.items || []).map((obs) => (
                    <tr
                      key={obs.id}
                      style={{ cursor: 'pointer' }}
                      onClick={() =>
                        setDrawerTarget({
                          questionId: obs.question_id,
                          questionText: obs.question_text,
                          observationId: obs.id,
                          platform: obs.platform,
                        })
                      }
                    >
                      <td>
                        <div className="mw-q-title">{obs.question_text}</div>
                        <div className="mw-q-sub">
                          <span>{obs.question_city || project.city || '本地'}</span>
                          <span>·</span>
                          <span>{obs.question_intent}</span>
                          <span>·</span>
                          <span>{formatDateTime(obs.created_at)}</span>
                        </div>
                      </td>
                      <td>
                        <div style={{ fontWeight: 600 }}>{obs.platform}</div>
                        <div className="muted" style={{ fontSize: 11.5 }}>
                          {obs.capture_mode === 'manual_app' ? 'C 端实测' : '官方 API'}
                        </div>
                      </td>
                      <td>
                        {obs.status !== 'ok' ? (
                          <span className="muted">—</span>
                        ) : obs.mentioned ? (
                          <span className="mw-pill good">
                            已提及{obs.brand_rank ? ` · 第${obs.brand_rank}位` : ''}
                          </span>
                        ) : (
                          <span className="mw-pill muted">未提及</span>
                        )}
                      </td>
                      <td>
                        {obs.status !== 'ok' ? (
                          <span className="muted">—</span>
                        ) : obs.official_cited ? (
                          <span className="mw-pill good">官网直引</span>
                        ) : obs.third_party_cited ? (
                          <span className="mw-pill accent">第三方引用</span>
                        ) : (
                          <span className="muted">无引用</span>
                        )}
                      </td>
                      <td>
                        {obs.status !== 'ok' ? (
                          <span className="mw-pill warn">失败 ({obs.error_code})</span>
                        ) : obs.risk_level === 'p0' ? (
                          <span className="mw-pill danger">P0 权威事实冲突</span>
                        ) : obs.risk_level === 'p1' ? (
                          <span className="mw-pill warn">P1 提示</span>
                        ) : (
                          <span className="mw-pill good">核查通过</span>
                        )}
                      </td>
                      <td onClick={(e) => e.stopPropagation()}>
                        {obs.status !== 'ok' ? (
                          <button
                            type="button"
                            className="btn"
                            style={{ height: 28, fontSize: 12 }}
                            disabled={retryingObsId === obs.id}
                            onClick={() => handleSingleRetry(obs.id)}
                          >
                            <RefreshCw size={12} />
                            单条重试
                          </button>
                        ) : (
                          <button
                            type="button"
                            className="mw-text-btn"
                            onClick={() =>
                              setDrawerTarget({
                                questionId: obs.question_id,
                                questionText: obs.question_text,
                                observationId: obs.id,
                                platform: obs.platform,
                              })
                            }
                          >
                            看全文 &gt;
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        )}

        {/* VIEW 3: AI Citation Source Tracking */}
        {viewMode === 'citations' && (
          <div className="mw-table-wrap">
            <table className="mw-table">
              <thead>
                <tr>
                  <th>域名 / 来源渠道</th>
                  <th>信源属性</th>
                  <th>引用次数</th>
                  <th>占比</th>
                  <th>引用平台</th>
                </tr>
              </thead>
              <tbody>
                {loading && (
                  <tr>
                    <td colSpan={5} className="muted" style={{ textAlign: 'center', padding: 36 }}>
                      正在聚合 AI 引用信源地图…
                    </td>
                  </tr>
                )}
                {!loading && citations.length === 0 && (
                  <tr>
                    <td colSpan={5} className="muted" style={{ textAlign: 'center', padding: 40 }}>
                      当前暂无提取到的 AI 引用来源链接（待有效联网监测落库后自动统计官网直引与第三方渠道占比）。
                    </td>
                  </tr>
                )}
                {!loading &&
                  pagedCitations.map((c, idx) => (
                    <tr key={`${c.domain}-${(safePage - 1) * pageSize + idx}`}>
                      <td>
                        <div className="mw-q-title">{c.domain}</div>
                        <div className="mw-q-sub">{c.channel}</div>
                      </td>
                      <td>
                        <span className={`mw-pill ${c.is_official ? 'good' : 'accent'}`}>
                          {c.is_official ? '本院官网直引' : '第三方信源'}
                        </span>
                      </td>
                      <td><strong>{c.count}</strong></td>
                      <td>{c.share}%</td>
                      <td>{c.platforms.join('、')}</td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination Footer */}
        <div className="mw-pagination">
          <div>
            共 <strong>{totalRows}</strong>{' '}
            {viewMode === 'matrix'
              ? '道已采样问题'
              : viewMode === 'list'
                ? '条观测记录'
                : '个引用信源'}
          </div>
          <div className="mw-page-btns">
            <button
              type="button"
              className="mw-page-btn"
              disabled={safePage <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
            >
              上一页
            </button>
            <span style={{ padding: '0 6px', fontWeight: 600 }}>
              {safePage} / {totalPages}
            </span>
            <button
              type="button"
              className="mw-page-btn"
              disabled={safePage >= totalPages}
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

      {/* Right Slide-Over Comparison Drawer */}
      {drawerTarget && (
        <EvidenceCompareDrawer
          project={project}
          questionId={drawerTarget.questionId}
          questionText={drawerTarget.questionText}
          initialObservationId={drawerTarget.observationId}
          initialPlatform={drawerTarget.platform}
          onClose={() => setDrawerTarget(null)}
          onRetried={() => void loadData()}
          onNavigate={onNavigate}
        />
      )}
    </div>
  );
}
