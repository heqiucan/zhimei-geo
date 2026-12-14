import { useMemo } from 'react';
import { ArrowRight, ArrowUpRight, HelpCircle } from 'lucide-react';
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
  onInspectEntity?: (entityName: string, isBrand: boolean, platform: string) => void;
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

const ENTITY_BADGE_STYLES = [
  { bg: 'rgba(118, 82, 232, 0.14)', fg: '#6D4AFF' },
  { bg: 'rgba(16, 185, 129, 0.14)', fg: '#059669' },
  { bg: 'rgba(56, 189, 248, 0.16)', fg: '#0284C7' },
  { bg: 'rgba(244, 63, 94, 0.13)', fg: '#E11D48' },
  { bg: 'rgba(245, 158, 11, 0.15)', fg: '#D97706' },
];

export default function CompetitionLandscapeCard({
  project,
  batches,
  observations,
  platforms,
  selectedPlatform,
  onChangePlatform,
  isDemoData,
  onInspectSamples,
  onInspectEntity,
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
    <section className="ga-scope ov-card">
      {/* 1. Module Header (Image 1 Recent Transactions style) */}
      <div className="ov-card-head">
        <div className="ov-card-title-wrap">
          <h3 className="ov-card-title">竞争格局对比</h3>
          <span
            className="metric-help-tip"
            title="对比本院与竞品在所选 AI 平台下的可见度、较上期变化及推荐位次；点击机构名或样本数可直达回答证据"
          >
            <HelpCircle size={13} />
          </span>
        </div>

        <div className="ga-controls" style={{ gap: 6 }}>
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
                style={{ padding: '3px 8px', fontSize: 11.5 }}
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
        <div className="ga-empty-box" style={{ flex: 1, justifyContent: 'center' }}>
          <strong>暂无有效样本</strong>
          <span style={{ fontSize: 12.5 }}>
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
          <div className="ov-table-wrap">
            <table className="ov-table">
              <thead>
                <tr>
                  <th>品牌 / 机构</th>
                  <th>AI 可见度</th>
                  <th>较上期</th>
                  <th>首推占比</th>
                  <th>前 3 占比</th>
                  <th>命中样本</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row, idx) => {
                  const badgeStyle = row.isBrand
                    ? ENTITY_BADGE_STYLES[0]
                    : ENTITY_BADGE_STYLES[(idx % (ENTITY_BADGE_STYLES.length - 1)) + 1];
                  const initial = row.isBrand ? '本' : (row.name.trim()[0] || '竞');
                  const deltaTone =
                    row.deltaPp === null
                      ? 'neutral'
                      : row.deltaPp > 0
                        ? 'up'
                        : row.deltaPp < 0
                          ? 'down'
                          : 'neutral';
                  return (
                    <tr key={row.name} className={row.isBrand ? 'is-brand' : ''}>
                      <td>
                        <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                          <span
                            className="ov-entity-badge"
                            style={{ background: badgeStyle.bg, color: badgeStyle.fg }}
                            title={`当前排名第 ${row.rank} 名`}
                          >
                            {initial}
                          </span>
                          <button
                            type="button"
                            className="ga-sample-btn"
                            style={{
                              padding: '1px 3px',
                              border: 'none',
                              background: 'transparent',
                              fontWeight: row.isBrand ? 600 : 500,
                              color: 'var(--text)',
                            }}
                            title={`点击带筛选查看「${row.name}」对应回答与信源记录`}
                            onClick={() =>
                              onInspectEntity
                                ? onInspectEntity(row.name, row.isBrand, selectedPlatform)
                                : onInspectSamples(selectedPlatform)
                            }
                          >
                            <span>{row.name}</span>
                            <ArrowUpRight size={12} style={{ opacity: 0.55 }} />
                          </button>
                          {row.isBrand && <span className="ga-brand-pill">本院</span>}
                        </div>
                      </td>
                      <td>
                        <strong style={{ color: row.isBrand ? '#7652E8' : 'var(--text)' }}>
                          {row.visibilityPct}%
                        </strong>
                      </td>
                      <td>
                        <span className={`ov-delta-chip ${deltaTone}`}>
                          {row.deltaPp === null
                            ? '—'
                            : `${row.deltaPp > 0 ? '+' : ''}${row.deltaPp}pp`}
                        </span>
                      </td>
                      <td
                        style={{
                          color: row.firstPickPct === null ? 'var(--text-muted)' : 'var(--text)',
                          fontWeight: row.firstPickPct !== null && row.firstPickPct > 0 ? 600 : 400,
                        }}
                      >
                        {row.firstPickPct === null ? '—' : `${row.firstPickPct}%`}
                      </td>
                      <td
                        style={{
                          color: row.top3Pct === null ? 'var(--text-muted)' : 'var(--text)',
                          fontWeight: row.top3Pct !== null && row.top3Pct > 0 ? 600 : 400,
                        }}
                      >
                        {row.top3Pct === null ? '—' : `${row.top3Pct}%`}
                      </td>
                      <td>
                        <button
                          type="button"
                          className="ga-sample-btn"
                          title={`前往回答与信源记录查看「${row.name}」命中样本`}
                          onClick={() =>
                            onInspectEntity
                              ? onInspectEntity(row.name, row.isBrand, selectedPlatform)
                              : onInspectSamples(selectedPlatform)
                          }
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

          <div className="ov-table-footer-link">
            <button type="button" onClick={() => onInspectSamples(selectedPlatform)}>
              <span>查看全部回答证据（{platformValidObs.length} 条有效样本）</span>
              <ArrowRight size={13} />
            </button>
          </div>
        </>
      )}
    </section>
  );
}
