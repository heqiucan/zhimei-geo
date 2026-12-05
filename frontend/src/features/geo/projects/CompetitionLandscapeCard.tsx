import { useMemo } from 'react';
import { ArrowUpRight } from 'lucide-react';
import type { BatchTrendItem, GeoObservationItem, GeoProject } from '../../../api/types';

interface CompetitionLandscapeCardProps {
  project: GeoProject;
  batches: BatchTrendItem[];
  observations: GeoObservationItem[];
  platforms: string[];
  selectedPlatform: string;
  onChangePlatform: (platform: string) => void;
  isDemoData: boolean;
  onInspectSamples: (platform: string) => void;
}

interface CompetitionRow {
  rank: number;
  name: string;
  isBrand: boolean;
  visibilityPct: number;
  deltaPp: number | null;
  firstPickPct: number | null;
  top3Pct: number | null;
  hitCount: number;
}

export default function CompetitionLandscapeCard({
  project,
  batches,
  observations,
  platforms,
  selectedPlatform,
  onChangePlatform,
  isDemoData,
  onInspectSamples,
}: CompetitionLandscapeCardProps) {
  const platformValidObs = useMemo(() => {
    return observations.filter((o) => {
      if (o.status !== 'ok') return false;
      if (selectedPlatform !== '全平台' && o.platform !== selectedPlatform) return false;
      return true;
    });
  }, [observations, selectedPlatform]);

  // Chronological batch IDs that contain valid observations under current platform filter
  const orderedBatchIds = useMemo(() => {
    const batchTime = new Map<string, number>();
    batches.forEach((b) => batchTime.set(b.id, new Date(b.created_at).getTime()));
    const byBatch = new Map<string, GeoObservationItem[]>();
    platformValidObs.forEach((o) => {
      const list = byBatch.get(o.batch_id) || [];
      list.push(o);
      byBatch.set(o.batch_id, list);
    });
    const ids = Array.from(byBatch.keys()).sort((a, b) => {
      const ta = batchTime.get(a) ?? new Date(byBatch.get(a)?.[0]?.created_at || 0).getTime();
      const tb = batchTime.get(b) ?? new Date(byBatch.get(b)?.[0]?.created_at || 0).getTime();
      return ta - tb;
    });
    return { ids, byBatch };
  }, [batches, platformValidObs]);

  const rows = useMemo<CompetitionRow[]>(() => {
    const totalValid = platformValidObs.length;
    if (totalValid === 0) return [];

    // Deduplicated entity list: brand + configured competitors + discovered competitors
    const compNames = new Set<string>(project.competitors);
    platformValidObs.forEach((o) => o.competitors_found.forEach((c) => compNames.add(c)));
    compNames.delete(project.brand_name);

    const hasTwoBatches = orderedBatchIds.ids.length >= 2;
    const prevBatchObs = hasTwoBatches
      ? orderedBatchIds.byBatch.get(orderedBatchIds.ids[orderedBatchIds.ids.length - 2]) || []
      : [];
    const currBatchObs = hasTwoBatches
      ? orderedBatchIds.byBatch.get(orderedBatchIds.ids[orderedBatchIds.ids.length - 1]) || []
      : [];

    const calcRate = (list: GeoObservationItem[], name: string, isBrand: boolean): number => {
      if (list.length === 0) return 0;
      const hits = isBrand
        ? list.filter((o) => o.mentioned).length
        : list.filter((o) => o.competitors_found.includes(name)).length;
      return Number(((hits / list.length) * 100).toFixed(1));
    };

    const hasRankData = platformValidObs.some(
      (o) =>
        (typeof o.brand_rank === 'number' && o.brand_rank > 0) ||
        Object.keys(o.competitor_ranks || {}).length > 0
    );

    const entities = [
      { name: project.brand_name, isBrand: true },
      ...Array.from(compNames).map((name) => ({ name, isBrand: false })),
    ];

    const computed = entities.map((entity) => {
      const hitCount = entity.isBrand
        ? platformValidObs.filter((o) => o.mentioned).length
        : platformValidObs.filter((o) => o.competitors_found.includes(entity.name)).length;
      const visibilityPct = Number(((hitCount / totalValid) * 100).toFixed(1));

      let deltaPp: number | null = null;
      if (hasTwoBatches && prevBatchObs.length > 0 && currBatchObs.length > 0) {
        const prevPct = calcRate(prevBatchObs, entity.name, entity.isBrand);
        const currPct = calcRate(currBatchObs, entity.name, entity.isBrand);
        deltaPp = Number((currPct - prevPct).toFixed(1));
      }

      let firstPickPct: number | null = null;
      let top3Pct: number | null = null;
      if (hasRankData) {
        const rankOf = (o: GeoObservationItem): number | null => {
          if (entity.isBrand) {
            return typeof o.brand_rank === 'number' && o.brand_rank > 0 ? o.brand_rank : null;
          }
          const compRank = o.competitor_ranks?.[entity.name];
          return typeof compRank === 'number' && compRank > 0 ? compRank : null;
        };
        const firstPickHits = platformValidObs.filter((o) => rankOf(o) === 1).length;
        const top3Hits = platformValidObs.filter((o) => {
          const r = rankOf(o);
          return r !== null && r >= 1 && r <= 3;
        }).length;
        firstPickPct = Number(((firstPickHits / totalValid) * 100).toFixed(1));
        top3Pct = Number(((top3Hits / totalValid) * 100).toFixed(1));
      }

      return {
        name: entity.name,
        isBrand: entity.isBrand,
        visibilityPct,
        deltaPp,
        firstPickPct,
        top3Pct,
        hitCount,
      };
    });

    return computed
      .sort((a, b) => {
        if (b.visibilityPct !== a.visibilityPct) return b.visibilityPct - a.visibilityPct;
        if (b.hitCount !== a.hitCount) return b.hitCount - a.hitCount;
        if (a.isBrand !== b.isBrand) return a.isBrand ? -1 : 1;
        return a.name.localeCompare(b.name, 'zh-CN');
      })
      .map((item, idx) => ({
        ...item,
        rank: idx + 1,
      }));
  }, [platformValidObs, project.brand_name, project.competitors, orderedBatchIds]);

  const statusBadge = useMemo(() => {
    if (platformValidObs.length === 0) {
      return { label: '暂无样本', tone: 'empty' as const };
    }
    if (orderedBatchIds.ids.length < 2) {
      return { label: '样本不足', tone: 'warn' as const };
    }
    if (isDemoData) {
      return { label: '演示数据', tone: 'demo' as const };
    }
    return { label: '真实数据', tone: 'real' as const };
  }, [platformValidObs.length, orderedBatchIds.ids.length, isDemoData]);

  return (
    <section className="ga-scope ga-card">
      {/* 1. Module Header */}
      <div className="ga-header">
        <div>
          <h3 className="ga-title">竞争格局对比</h3>
          <p className="ga-subtitle">
            对比品牌与竞争机构在不同 AI 平台下的可见度及竞争表现
          </p>
        </div>

        <div className="ga-controls">
          <span className="ga-status-tag">
            <span className={`ga-status-dot ${statusBadge.tone}`} />
            {statusBadge.label}
          </span>

          <div className="ga-segmented" role="tablist" aria-label="AI 平台切换">
            {platforms.map((p) => (
              <button
                key={p}
                type="button"
                role="tab"
                aria-selected={selectedPlatform === p}
                className={`ga-seg-btn ${selectedPlatform === p ? 'active' : ''}`}
                onClick={() => onChangePlatform(p)}
              >
                {p}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* 2. Competition Table or Clean Empty State */}
      {rows.length === 0 ? (
        <div className="ga-empty-box">
          <strong>暂无有效样本</strong>
          <span style={{ fontSize: 13 }}>
            {selectedPlatform === '全平台'
              ? '当前时间周期内暂无有效监测样本，请先在「问题监测」执行探测或导入 C 端真实回答。'
              : `「${selectedPlatform}」在当前时间周期内暂无有效监测样本（失败样本已剔除分母）。`}
          </span>
          <button
            type="button"
            className="btn"
            style={{ marginTop: 6 }}
            onClick={() => onInspectSamples(selectedPlatform)}
          >
            前往问题监测采数
            <ArrowUpRight size={13} />
          </button>
        </div>
      ) : (
        <>
          <div className="ga-table-wrap">
            <table className="ga-table">
              <thead>
                <tr>
                  <th className="ga-col-left" style={{ width: 64 }}>排名</th>
                  <th className="ga-col-left" style={{ minWidth: 200 }}>品牌 / 机构</th>
                  <th className="ga-col-num" style={{ minWidth: 185 }}>AI 可见度</th>
                  <th className="ga-col-num" style={{ width: 108 }}>较上期</th>
                  <th className="ga-col-num" style={{ width: 100 }}>首推占比</th>
                  <th className="ga-col-num" style={{ width: 100 }}>前 3 占比</th>
                  <th className="ga-col-num" style={{ width: 104 }}>命中样本</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => {
                  const deltaClass =
                    row.deltaPp === null
                      ? 'ga-delta-flat'
                      : row.deltaPp > 0
                        ? 'ga-delta-up'
                        : row.deltaPp < 0
                          ? 'ga-delta-down'
                          : 'ga-delta-flat';
                  return (
                    <tr key={row.name} className={row.isBrand ? 'is-brand' : ''}>
                      <td className="ga-col-left">
                        <span className={`ga-rank-num ${row.rank === 1 ? 'top' : ''}`}>
                          {row.rank}
                        </span>
                      </td>
                      <td className="ga-col-left">
                        <div className="ga-brand-cell">
                          <span style={{ fontWeight: row.isBrand ? 600 : 500 }}>{row.name}</span>
                          {row.isBrand && <span className="ga-brand-pill">当前品牌</span>}
                        </div>
                      </td>
                      <td className="ga-col-num">
                        <div className="ga-vis-cell">
                          <div className="ga-vis-track" aria-hidden="true">
                            <span
                              className={`ga-vis-fill ${row.isBrand ? '' : 'comp'}`}
                              style={{ width: `${Math.max(0, Math.min(100, row.visibilityPct))}%` }}
                            />
                          </div>
                          <span className={`ga-vis-pct ${row.visibilityPct === 0 ? 'zero' : ''}`}>
                            {row.visibilityPct}%
                          </span>
                        </div>
                      </td>
                      <td className="ga-col-num">
                        <span className={deltaClass}>
                          {row.deltaPp === null
                            ? '—'
                            : `${row.deltaPp > 0 ? '+' : ''}${row.deltaPp}pp`}
                        </span>
                      </td>
                      <td
                        className="ga-col-num"
                        style={{
                          color: row.firstPickPct === null ? 'var(--ga-muted)' : 'var(--ga-text)',
                          fontWeight: row.firstPickPct !== null && row.firstPickPct > 0 ? 600 : 400,
                        }}
                      >
                        {row.firstPickPct === null ? '—' : `${row.firstPickPct}%`}
                      </td>
                      <td
                        className="ga-col-num"
                        style={{
                          color: row.top3Pct === null ? 'var(--ga-muted)' : 'var(--ga-text)',
                          fontWeight: row.top3Pct !== null && row.top3Pct > 0 ? 600 : 400,
                        }}
                      >
                        {row.top3Pct === null ? '—' : `${row.top3Pct}%`}
                      </td>
                      <td className="ga-col-num">
                        <button
                          type="button"
                          className="ga-sample-btn"
                          title="前往问题监测查看对应采样证据"
                          onClick={() => onInspectSamples(selectedPlatform)}
                        >
                          <span>{row.hitCount}</span>
                          <ArrowUpRight size={12} style={{ opacity: 0.65 }} />
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="ga-table-foot">
            <span>
              当前统计口径：{selectedPlatform} · 共 {platformValidObs.length} 条有效样本（{orderedBatchIds.ids.length} 个批次）
            </span>
            <span>
              {rows.some((r) => r.firstPickPct !== null)
                ? orderedBatchIds.ids.length < 2
                  ? '首推 / 前 3 占比已按回答真实推荐位次计算；较上期（pp）需至少 2 个有效批次'
                  : '首推 / 前 3 占比基于回答编号列表与出场顺位真实解析（负面否定语境不计入推荐位次）'
                : '当前历史样本未含位次字段（仅显示 — 不虚构）；发起新监测或导入新回答后自动计算首推 / 前 3 占比'}
            </span>
          </div>
        </>
      )}
    </section>
  );
}
