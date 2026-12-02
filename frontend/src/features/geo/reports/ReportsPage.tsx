import { useCallback, useEffect, useState } from 'react';
import { Calculator, Download, Globe2, Printer, ShieldCheck } from 'lucide-react';
import { api } from '../../../api/client';
import type { GeoProject, ReportSummaryResponse } from '../../../api/types';
import { PlatformVisibilityCard } from '../../../shared/geoComponents';
import { downloadTextFile } from '../../../shared/geoPreviewData';
import { useGeoStore } from '../../../shared/geoStore';

export default function ReportsPage({ project }: { project: GeoProject }) {
  const { notify } = useGeoStore();
  const [report, setReport] = useState<ReportSummaryResponse | null>(null);
  const [captureMode, setCaptureMode] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  // Institution CRM ROI backfill inputs (manual, never fabricated)
  const [crmLeads, setCrmLeads] = useState('');
  const [crmVisits, setCrmVisits] = useState('');
  const [crmRevenue, setCrmRevenue] = useState('');
  const [geoCost, setGeoCost] = useState('');

  const loadReport = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      setReport(await api.reportSummary(project.id, captureMode || undefined));
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载报告失败');
    } finally {
      setLoading(false);
    }
  }, [project.id, captureMode]);

  useEffect(() => {
    void loadReport();
  }, [loadReport]);

  const revNum = Number(crmRevenue) || 0;
  const costNum = Number(geoCost) || 0;
  const roiRatio = costNum > 0 && revNum > 0 ? (revNum / costNum).toFixed(2) : null;

  const exportMarkdown = async () => {
    try {
      const res = await api.exportReportMarkdown(project.id, captureMode || undefined);
      downloadTextFile(res.filename, res.content_md, 'text/markdown;charset=utf-8');
      notify('体检报告 Markdown 已生成下载。');
    } catch (err) {
      setError(err instanceof Error ? err.message : '导出失败');
    }
  };

  return (
    <>
      <section className="card">
        <div className="section-head">
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
              <h2>可见性体检报告与 AI 引用信源地图</h2>
              <span className="badge good">PostgreSQL 真实监测数据聚合</span>
            </div>
            <p className="muted" style={{ margin: '6px 0 0' }}>
              {project.city} · {project.clinic_name || project.brand_name} ｜ 有效样本{' '}
              {report?.valid_observations ?? 0}/{report?.total_observations ?? 0} · 品牌提及率{' '}
              {report && report.mention_rate !== null ? `${report.mention_rate}%` : '—'}
            </p>
          </div>
          <div className="no-print" style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <select
              className="filter-select"
              aria-label="按采集轨道筛选口径"
              value={captureMode}
              onChange={(e) => setCaptureMode(e.target.value)}
            >
              <option value="">全部采集轨道</option>
              <option value="api_auto">仅官方 API 轨道</option>
              <option value="manual_app">仅 C 端 App 人工轨道</option>
            </select>
            <button type="button" className="btn" onClick={() => window.print()}>
              <Printer size={15} />
              白底打印 / 另存 PDF
            </button>
            <button type="button" className="btn primary" onClick={exportMarkdown}>
              <Download size={15} />
              导出体检报告 (.md)
            </button>
          </div>
        </div>
      </section>

      {error && <div className="alert error">{error}</div>}
      {loading && !report ? (
        <div className="card muted">正在聚合真实监测报告...</div>
      ) : (
        <>
          <div className="grid-2">
            <PlatformVisibilityCard metrics={report?.platform_breakdown || []} />

            <section className="card">
              <div className="section-head" style={{ marginBottom: 14 }}>
                <h3>AI 引用信源地图（Layer 4 渠道投放指南）</h3>
                <Globe2 size={16} color="var(--accent)" />
              </div>
              {!report || report.citation_map.length === 0 ? (
                <div className="muted" style={{ padding: '18px 0' }}>
                  当前监测证据中尚无外部引用链接。录入含链接的回答或跑联网探测后自动生成渠道排行。
                </div>
              ) : (
                <div className="bar-list">
                  {report.citation_map.map((item) => (
                    <div key={item.channel} style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                      <div className="section-head" style={{ fontSize: 13 }}>
                        <strong>{item.channel}</strong>
                        <span className="muted">
                          {item.platforms.join(' / ')} · <strong>{item.share}%</strong> ({item.count}次)
                        </span>
                      </div>
                      <div className="bar-track">
                        <span className="bar-fill brand" style={{ width: `${item.share}%` }} />
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>

          <div className="grid-2">
            <section className="card">
              <div className="section-head" style={{ marginBottom: 14 }}>
                <h3>同题集竞品可见性对照（Share of Voice）</h3>
                <span className="muted">基于 {report?.valid_observations ?? 0} 个有效样本</span>
              </div>
              <div className="bar-list">
                {(report?.sov_list || []).map((row) => (
                  <div key={row.name} style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                    <div className="section-head" style={{ fontSize: 13 }}>
                      <strong>{row.name}</strong>
                      <strong>{row.rate === null ? '—' : `${row.rate}%`}</strong>
                    </div>
                    <div className="bar-track">
                      <span
                        className={`bar-fill ${row.is_self ? '' : 'competitor'}`}
                        style={{ width: `${row.rate ?? 0}%` }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            </section>

            <section className="card">
              <div className="section-head" style={{ marginBottom: 12 }}>
                <h3>多批次复测历史对比</h3>
                <span className="muted">真实落库批次</span>
              </div>
              <div className="table-scroll">
                <table className="table">
                  <thead>
                    <tr>
                      <th>轨道</th>
                      <th>时间</th>
                      <th>有效/全部</th>
                      <th>提及率</th>
                      <th>引用率</th>
                      <th>P0误述</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(report?.batch_trends || []).map((b) => (
                      <tr key={b.id}>
                        <td>
                          <span className={`badge ${b.capture_mode === 'manual_app' ? 'info' : ''}`}>
                            {b.capture_mode === 'manual_app' ? 'C 端人工' : '官方 API'}
                          </span>
                        </td>
                        <td className="muted">{b.created_at.slice(5, 16).replace('T', ' ')}</td>
                        <td>{b.valid_count}/{b.total_count}</td>
                        <td><strong>{b.mention_rate === null ? '—' : `${b.mention_rate}%`}</strong></td>
                        <td>{b.citation_rate === null ? '—' : `${b.citation_rate}%`}</td>
                        <td>
                          <span className={`badge ${b.p0_count > 0 ? 'danger' : 'good'}`}>
                            {b.p0_count}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {(report?.batch_trends.length || 0) === 0 && (
                  <div className="muted" style={{ padding: 16, textAlign: 'center' }}>尚无监测批次记录。</div>
                )}
              </div>
            </section>
          </div>
        </>
      )}

      <section className="card">
        <div className="section-head" style={{ marginBottom: 14 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Calculator size={17} color="var(--accent)" />
            <h3>机构 CRM 转化与 GEO ROI 复盘卡（手工回填口径）</h3>
          </div>
          <span className="badge info">数据来源：机构 CRM 回填 · 绝不自动编造</span>
        </div>

        <div className="grid-3" style={{ marginBottom: 14 }}>
          <div className="field">
            <label>标注“AI 推荐来源”咨询数</label>
            <input type="number" min={0} placeholder="填 CRM 真实统计" value={crmLeads} onChange={(e) => setCrmLeads(e.target.value)} />
          </div>
          <div className="field">
            <label>AI 来源实际到院人数</label>
            <input type="number" min={0} placeholder="填 CRM 真实统计" value={crmVisits} onChange={(e) => setCrmVisits(e.target.value)} />
          </div>
          <div className="field">
            <label>AI 来源到院成交额（元）</label>
            <input type="number" min={0} placeholder="例如：84000" value={crmRevenue} onChange={(e) => setCrmRevenue(e.target.value)} />
          </div>
          <div className="field">
            <label>本期 GEO 软件与内容总投入（元）</label>
            <input type="number" min={0} placeholder="例如：15000" value={geoCost} onChange={(e) => setGeoCost(e.target.value)} />
          </div>
          <div className="card" style={{ background: 'var(--surface-elevated)', padding: 14 }}>
            <div className="muted">可归因 GEO ROI（CRM 口径）</div>
            <strong style={{ fontSize: 26, color: 'var(--good)' }}>
              {roiRatio ? `${roiRatio}x` : '暂不可计算'}
            </strong>
          </div>
        </div>

        <div className="alert" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <ShieldCheck size={16} color="var(--good)" />
          <span className="muted">{report?.note}</span>
        </div>
      </section>
    </>
  );
}
