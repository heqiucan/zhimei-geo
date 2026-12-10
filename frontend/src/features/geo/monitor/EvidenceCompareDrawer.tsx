import { useEffect, useMemo, useState } from 'react';
import {
  ExternalLink,
  Globe2,
  RefreshCw,
  ShieldAlert,
  Sparkles,
} from 'lucide-react';
import { api } from '../../../api/client';
import type { GeoObservationItem, GeoProject } from '../../../api/types';
import type { GeoTab } from '../../../app/navigation';
import { HighlightedText, SideDrawer } from '../../../shared/geoComponents';
import { useGeoStore } from '../../../shared/geoStore';

const CORE_PLATFORMS = ['DeepSeek', '智谱清言', '豆包', 'Kimi', '千问', '元宝'];

function formatTime(iso: string): string {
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

export default function EvidenceCompareDrawer({
  project,
  questionId,
  questionText,
  initialObservationId,
  initialPlatform,
  onClose,
  onRetried,
  onNavigate,
}: {
  project: GeoProject;
  questionId: string;
  questionText: string;
  initialObservationId?: string;
  initialPlatform?: string;
  onClose: () => void;
  onRetried: () => void;
  onNavigate: (tab: GeoTab) => void;
}) {
  const { notify } = useGeoStore();
  const [observations, setObservations] = useState<GeoObservationItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [retrying, setRetrying] = useState(false);
  const [error, setError] = useState('');
  const [activePlatform, setActivePlatform] = useState(initialPlatform || 'DeepSeek');
  const [activeObsId, setActiveObsId] = useState(initialObservationId || '');

  const loadHistory = async () => {
    setLoading(true);
    setError('');
    try {
      const rows = await api.listQuestionObservations(project.id, questionId, 80);
      setObservations(rows);
      if (initialObservationId) {
        const found = rows.find((r) => r.id === initialObservationId);
        if (found) {
          setActivePlatform(found.platform);
          setActiveObsId(found.id);
          return;
        }
      }
      const preferredPlat =
        initialPlatform && rows.some((r) => r.platform === initialPlatform)
          ? initialPlatform
          : rows.find((r) => r.status === 'ok' && r.risk_level === 'p0')?.platform ||
            rows.find((r) => r.status === 'ok')?.platform ||
            rows[0]?.platform ||
            'DeepSeek';
      setActivePlatform(preferredPlat);
      const firstForPlat = rows.find((r) => r.platform === preferredPlat);
      setActiveObsId(firstForPlat?.id || '');
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载该题历史回答失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadHistory();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project.id, questionId]);

  const byPlatform = useMemo(() => {
    const map: Record<string, GeoObservationItem[]> = {};
    for (const o of observations) {
      if (!map[o.platform]) map[o.platform] = [];
      map[o.platform].push(o);
    }
    return map;
  }, [observations]);

  const platformTabs = useMemo(() => {
    const extra = Object.keys(byPlatform).filter((p) => !CORE_PLATFORMS.includes(p));
    return [...CORE_PLATFORMS, ...extra];
  }, [byPlatform]);

  const platformHistory = byPlatform[activePlatform] || [];
  const currentObs =
    platformHistory.find((o) => o.id === activeObsId) || platformHistory[0] || null;

  const handleSingleRetry = async (obsId: string) => {
    setRetrying(true);
    setError('');
    try {
      await api.retryObservation(project.id, obsId);
      notify('已重新发起单条重试并刷新快照');
      onRetried();
      await loadHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : '单条重试失败');
    } finally {
      setRetrying(false);
    }
  };

  return (
    <SideDrawer
      title="多平台回答横评与历史快照"
      subtitle={questionText}
      onClose={onClose}
    >
      {loading && <div className="muted">正在加载多平台历史回答原文…</div>}
      {error && (
        <div className="error-box" style={{ marginBottom: 12 }}>
          {error}
        </div>
      )}

      {!loading && (
        <div className="stack">
          {/* Platform Switcher Tabs */}
          <div className="mw-drawer-tabs">
            {platformTabs.map((plat) => {
              const list = byPlatform[plat] || [];
              const latest = list[0];
              const isActive = activePlatform === plat;
              const isP0 = latest?.status === 'ok' && latest?.risk_level === 'p0';
              return (
                <button
                  key={plat}
                  type="button"
                  className={`mw-drawer-tab ${isActive ? 'active' : ''} ${isP0 ? 'p0' : ''}`}
                  onClick={() => {
                    setActivePlatform(plat);
                    setActiveObsId(list[0]?.id || '');
                  }}
                >
                  <span>{plat}</span>
                  {latest ? (
                    latest.status !== 'ok' ? (
                      <span className="mw-pill warn" style={{ fontSize: 10 }}>失败</span>
                    ) : isP0 ? (
                      <span className="mw-pill danger" style={{ fontSize: 10 }}>P0</span>
                    ) : latest.brand_rank ? (
                      <span className="mw-pill good" style={{ fontSize: 10 }}>#{latest.brand_rank}</span>
                    ) : latest.mentioned ? (
                      <span className="mw-pill accent" style={{ fontSize: 10 }}>提及</span>
                    ) : (
                      <span className="mw-pill muted" style={{ fontSize: 10 }}>未提</span>
                    )
                  ) : (
                    <span className="muted" style={{ fontSize: 10.5 }}>—</span>
                  )}
                </button>
              );
            })}
          </div>

          {!currentObs ? (
            <div
              style={{
                padding: '28px 16px',
                borderRadius: 12,
                border: '1px dashed var(--border)',
                textAlign: 'center',
              }}
              className="muted"
            >
              「{activePlatform}」尚未采样该问题，可切换到其他平台标签对比或发起在线监测。
            </div>
          ) : (
            <>
              {/* Historical Round Switcher */}
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 10,
                  flexWrap: 'wrap',
                  padding: '8px 10px',
                  borderRadius: 10,
                  background: 'var(--surface-elevated)',
                  border: '1px solid var(--border)',
                  fontSize: 12,
                }}
              >
                <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                  <span className="muted">历史轮次 ({platformHistory.length})：</span>
                  <select
                    className="mw-select"
                    style={{ height: 28, fontSize: 12 }}
                    value={currentObs.id}
                    onChange={(e) => setActiveObsId(e.target.value)}
                  >
                    {platformHistory.map((item, idx) => (
                      <option key={item.id} value={item.id}>
                        {idx === 0 ? '最新 · ' : ''}
                        {formatTime(item.created_at)} ·{' '}
                        {item.status !== 'ok'
                          ? `失败(${item.error_code})`
                          : item.brand_rank
                            ? `第${item.brand_rank}位`
                            : item.mentioned
                              ? '提及'
                              : '未提及'}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="muted">
                  {currentObs.capture_mode === 'manual_app' ? 'C 端实测录入' : '官方 API'} ·{' '}
                  {currentObs.model_version || '默认模型'}
                </div>
              </div>

              {/* Status & Fact Check Alert */}
              {currentObs.status !== 'ok' ? (
                <div className="mw-fail-banner">
                  <div>
                    <strong>采样失败：{currentObs.error_code || 'UNKNOWN_ERROR'}</strong>
                    <div className="muted" style={{ fontSize: 12, marginTop: 3 }}>
                      {currentObs.answer_text}（已自动剔除可见度分母，不扣月额度）
                    </div>
                  </div>
                  <button
                    type="button"
                    className="btn"
                    disabled={retrying}
                    onClick={() => handleSingleRetry(currentObs.id)}
                  >
                    <RefreshCw size={13} />
                    {retrying ? '重试中…' : '单条重试'}
                  </button>
                </div>
              ) : (
                <>
                  {/* Key parsed badges */}
                  <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                    {currentObs.mentioned ? (
                      <span className="mw-pill good">
                        我方已提及{currentObs.brand_rank ? ` · 第 ${currentObs.brand_rank} 位` : ''}
                      </span>
                    ) : (
                      <span className="mw-pill muted">我方未提及</span>
                    )}
                    {currentObs.official_cited && (
                      <span className="mw-pill good">官网直引</span>
                    )}
                    {currentObs.third_party_cited && (
                      <span className="mw-pill accent">第三方信源引用</span>
                    )}
                    {currentObs.competitors_found.length > 0 && (
                      <span className="mw-pill warn">
                        出现竞品：
                        {currentObs.competitors_found
                          .map((c) => {
                            const r = currentObs.competitor_ranks?.[c];
                            return r ? `${c}(#${r})` : c;
                          })
                          .join('、')}
                      </span>
                    )}
                  </div>

                  {/* P0 / Inaccurate Fact-Check Box */}
                  {(currentObs.risk_level === 'p0' || currentObs.inaccurate_flag) && (
                    <div
                      style={{
                        padding: '10px 12px',
                        borderRadius: 10,
                        border: '1px solid rgba(220, 38, 38, 0.35)',
                        background: 'var(--danger-soft)',
                        fontSize: 12.5,
                      }}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 700, color: 'var(--danger)' }}>
                        <ShieldAlert size={15} />
                        {currentObs.risk_level === 'p0' ? 'P0 权威事实冲突 / 资质误述' : '疑似信息偏差'}
                      </div>
                      <div style={{ marginTop: 4 }}>{currentObs.inaccurate_reason || '命中医美事实核查规则'}</div>
                      {currentObs.matched_fact_ids && currentObs.matched_fact_ids.length > 0 && (
                        <div className="muted" style={{ fontSize: 11.5, marginTop: 4 }}>
                          比对权威事实档案 ID：{currentObs.matched_fact_ids.join('、')}
                          {currentObs.fact_check?.model_reviewed ? ' · 已通过低成本模型二次复核' : ' · 本地零成本规则命中'}
                        </div>
                      )}
                    </div>
                  )}

                  {/* Answer Fulltext with Brand/Competitor Highlight */}
                  <div
                    style={{
                      padding: '12px 14px',
                      borderRadius: 12,
                      border: '1px solid var(--border)',
                      background: 'var(--bg)',
                      fontSize: 13,
                      lineHeight: 1.7,
                      whiteSpace: 'pre-wrap',
                      maxHeight: 320,
                      overflowY: 'auto',
                    }}
                  >
                    <HighlightedText
                      text={currentObs.answer_text}
                      brandTerms={[project.brand_name, project.clinic_name, ...(project.brand_aliases || [])]}
                      riskTerms={[...(project.competitors || []), '无资质', '未授权', '生活美容']}
                    />
                  </div>

                  {/* Citations */}
                  <div>
                    <div style={{ fontSize: 12.5, fontWeight: 600, marginBottom: 6, display: 'flex', alignItems: 'center', gap: 6 }}>
                      <Globe2 size={14} color="var(--accent)" />
                      AI 引用来源 ({currentObs.citations.length})
                    </div>
                    {currentObs.citations.length === 0 ? (
                      <div className="muted" style={{ fontSize: 12 }}>本条回答未附带可解析引用链接。</div>
                    ) : (
                      <div className="stack" style={{ gap: 6 }}>
                        {currentObs.citations.map((c, idx) => (
                          <a
                            key={`${c.url}-${idx}`}
                            href={c.url}
                            target="_blank"
                            rel="noreferrer"
                            style={{
                              display: 'flex',
                              alignItems: 'center',
                              justifyContent: 'space-between',
                              gap: 8,
                              padding: '7px 10px',
                              borderRadius: 8,
                              border: '1px solid var(--border)',
                              background: 'var(--surface-elevated)',
                              textDecoration: 'none',
                              color: 'var(--text)',
                              fontSize: 12,
                            }}
                          >
                            <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                              <span className={`mw-pill ${c.is_official ? 'good' : 'muted'}`} style={{ marginRight: 6, fontSize: 10.5 }}>
                                {c.is_official ? '本院官网' : c.channel_label || '第三方'}
                              </span>
                              {c.domain || c.url}
                            </span>
                            <ExternalLink size={12} style={{ flexShrink: 0 }} />
                          </a>
                        ))}
                      </div>
                    )}
                  </div>
                </>
              )}
            </>
          )}

          {/* Footer CTA to 5-step optimization */}
          <div style={{ paddingTop: 10, borderTop: '1px solid var(--border)', display: 'flex', justifyContent: 'flex-end' }}>
            <button
              type="button"
              className="btn primary"
              onClick={() => {
                onClose();
                onNavigate('optimize');
              }}
            >
              <Sparkles size={14} />
              转入五步合规优化
            </button>
          </div>
        </div>
      )}
    </SideDrawer>
  );
}
