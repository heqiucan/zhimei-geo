import { useCallback, useEffect, useState } from 'react';
import {
  BarChart3,
  Bell,
  Building2,
  Calculator,
  Download,
  Printer,
  ShieldCheck,
} from 'lucide-react';
import { api } from '../../../api/client';
import type { GeoProject, ReportSummaryResponse } from '../../../api/types';
import { PlatformVisibilityCard } from '../../../shared/geoComponents';
import { PrototypeBadge, SubTabBar } from '../../../shared/geoCharts';
import { downloadTextFile } from '../../../shared/geoPreviewData';
import { useGeoStore } from '../../../shared/geoStore';
import './reports.css';

type ReportSubTab = 'summary' | 'clinics' | 'weekly_push';

export default function ReportsPage({ project }: { project: GeoProject }) {
  const { notify } = useGeoStore();
  const [subTab, setSubTab] = useState<ReportSubTab>('summary');
  const [allProjects, setAllProjects] = useState<GeoProject[]>([]);
  const [weeklyPushOn, setWeeklyPushOn] = useState(true);
  const [weeklyWebhook, setWeeklyWebhook] = useState('');
  const [report, setReport] = useState<ReportSummaryResponse | null>(null);
  const [captureMode, setCaptureMode] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  // Institution CRM ROI backfill inputs (manual, never fabricated)
  const [crmLeads, setCrmLeads] = useState('');
  const [crmVisits, setCrmVisits] = useState('');
  const [crmRevenue, setCrmRevenue] = useState('');
  const [geoCost, setGeoCost] = useState('');

  // 院区对比：逐个读取每个院区的报告；读取失败记为 null
  const [clinicReports, setClinicReports] = useState<Record<string, ReportSummaryResponse | null>>({});
  const [comparing, setComparing] = useState(false);

  useEffect(() => {
    if (subTab !== 'clinics' || allProjects.length === 0) return;
    let cancelled = false;
    setComparing(true);
    setClinicReports({});
    void Promise.all(
      allProjects.map(async (p) => {
        try {
          return [p.id, await api.reportSummary(p.id, captureMode || undefined, { from: dateFrom, to: dateTo })] as const;
        } catch {
          return [p.id, null] as const;
        }
      })
    ).then((entries) => {
      if (cancelled) return;
      setClinicReports(Object.fromEntries(entries));
      setComparing(false);
    });
    return () => {
      cancelled = true;
    };
  }, [subTab, allProjects, captureMode, dateFrom, dateTo]);

  const loadReport = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [rep, projList] = await Promise.all([
        api.reportSummary(project.id, captureMode || undefined, { from: dateFrom, to: dateTo }),
        api.listProjects(),
      ]);
      setReport(rep);
      setAllProjects(projList);
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载报告失败');
    } finally {
      setLoading(false);
    }
  }, [project.id, captureMode, dateFrom, dateTo]);

  useEffect(() => {
    void loadReport();
  }, [loadReport]);

  const revNum = Number(crmRevenue) || 0;
  const costNum = Number(geoCost) || 0;
  const roiRatio = costNum > 0 && revNum > 0 ? (revNum / costNum).toFixed(2) : null;

  const pct = (v: number | null | undefined) => (v === null || v === undefined ? '—' : `${v}%`);
  const ranked = [...(report?.sov_list || [])].sort((a, b) => (b.rate ?? -1) - (a.rate ?? -1));

  const clinicRows = allProjects
    .map((p) => ({ p, r: clinicReports[p.id] }))
    .sort((a, b) => (b.r?.mention_rate ?? -1) - (a.r?.mention_rate ?? -1));

  const exportMarkdown = async () => {
    try {
      const res = await api.exportReportMarkdown(project.id, captureMode || undefined, { from: dateFrom, to: dateTo });
      downloadTextFile(res.filename, res.content_md, 'text/markdown;charset=utf-8');
      notify('体检报告 Markdown 已生成下载。');
    } catch (err) {
      setError(err instanceof Error ? err.message : '导出失败');
    }
  };

  return (
    <div className="rp-page">
      <header className="rp-head">
        <div>
          <h2>效果报告与对比</h2>
          <p>
            {project.city} {project.clinic_name || project.brand_name}，数据来自实际采集的监测回答
          </p>
        </div>
        <div className="rp-actions no-print">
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
          <span className="rp-range">
            <input type="date" aria-label="开始日期" value={dateFrom} max={dateTo || undefined} onChange={(e) => setDateFrom(e.target.value)} />
            至
            <input type="date" aria-label="结束日期" value={dateTo} min={dateFrom || undefined} onChange={(e) => setDateTo(e.target.value)} />
            {(dateFrom || dateTo) && (
              <button
                type="button"
                className="btn"
                onClick={() => {
                  setDateFrom('');
                  setDateTo('');
                }}
              >
                清除
              </button>
            )}
          </span>
          <button type="button" className="btn" onClick={() => window.print()}>
            <Printer size={16} />
            打印 / 另存 PDF
          </button>
          <button type="button" className="btn primary" onClick={exportMarkdown}>
            <Download size={16} />
            导出报告 (.md)
          </button>
        </div>
      </header>

      <SubTabBar<ReportSubTab>
        active={subTab}
        onChange={setSubTab}
        items={[
          { id: 'summary', label: '可见度体检报告', icon: <BarChart3 size={16} /> },
          { id: 'clinics', label: '集团多院区对比', count: allProjects.length, icon: <Building2 size={16} /> },
          { id: 'weekly_push', label: '定时周报推送', icon: <Bell size={16} /> },
        ]}
      />

      {error && <div className="alert error">{error}</div>}

      {subTab === 'clinics' ? (
        <section className="card">
          <h3>院区可见度对比</h3>
          <p className="rp-sub">
            按品牌提及率排序。各院区监测的问题和样本量可能不同，请结合样本数判断。
          </p>
          {comparing ? (
            <div className="rp-empty" role="status">正在读取各院区报告...</div>
          ) : (
            <div className="table-scroll">
              <table className="table rp-clinics">
                <thead>
                  <tr>
                    <th>排名</th>
                    <th>院区</th>
                    <th>品牌提及率</th>
                    <th className="num">引用率</th>
                    <th className="num">有效样本</th>
                    <th className="num">P0 误述</th>
                  </tr>
                </thead>
                <tbody>
                  {clinicRows.map(({ p, r }, i) => (
                    <tr key={p.id} className={p.id === project.id ? 'current' : ''}>
                      <td>{r && r.mention_rate !== null ? i + 1 : '—'}</td>
                      <td>
                        <strong>{p.name}</strong>
                        {p.id === project.id && <span className="badge accent">当前院区</span>}
                        <small>
                          {p.city || '—'}，{p.clinic_name || p.brand_name}
                        </small>
                      </td>
                      <td className="rp-rate">
                        {r === null ? (
                          <span className="badge danger">读取失败</span>
                        ) : (
                          <div>
                            <span className="rp-bar">
                              <i style={{ width: `${r?.mention_rate ?? 0}%` }} />
                            </span>
                            <strong>{pct(r?.mention_rate)}</strong>
                          </div>
                        )}
                      </td>
                      <td className="num">{pct(r?.citation_rate)}</td>
                      <td className="num">{r ? r.valid_observations : '—'}</td>
                      <td className="num">
                        {r ? (
                          <span className={`badge ${r.p0_misstatement_count > 0 ? 'danger' : 'good'}`}>
                            {r.p0_misstatement_count}
                          </span>
                        ) : (
                          '—'
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ) : subTab === 'weekly_push' ? (
        <div className="rp-two rp-push">
          <section className="card">
            <h3>推送设置</h3>
            <p className="rp-sub">计划每周一 09:00 发送到企业微信或钉钉群</p>
            <PrototypeBadge line="A 线" note="尚未接通后端，设置不会保存，也不会发送" />
            <div className="field">
              <label htmlFor="rp-hook">群机器人 Webhook 地址</label>
              <input
                id="rp-hook"
                type="url"
                placeholder="https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=..."
                value={weeklyWebhook}
                onChange={(e) => setWeeklyWebhook(e.target.value)}
              />
            </div>
            <div className="rp-toggle">
              <div>
                <strong>每周自动推送</strong>
                <span>每周一 09:00 发送体检周报</span>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={weeklyPushOn}
                aria-label="切换每周自动推送"
                className={`switch-pill ${weeklyPushOn ? 'on' : ''}`}
                onClick={() => setWeeklyPushOn((v) => !v)}
              />
            </div>
            <button
              type="button"
              className="btn primary"
              onClick={() => notify('定时推送尚未接通后端，本次设置未保存。')}
            >
              保存设置
            </button>
          </section>

          <section className="card">
            <h3>周报预览</h3>
            <p className="rp-sub">用当前院区的数据生成，仅供查看版式</p>
            <div className={`rp-message ${weeklyPushOn ? '' : 'off'}`}>
              <strong>{project.clinic_name || project.brand_name} 可见度周报</strong>
              <dl>
                <dt>品牌提及率</dt>
                <dd>{pct(report?.mention_rate)}</dd>
                <dt>来源引用率</dt>
                <dd>{pct(report?.citation_rate)}</dd>
                <dt>有效样本</dt>
                <dd>{report?.valid_observations ?? '—'}</dd>
                <dt>P0 误述</dt>
                <dd>{report?.p0_misstatement_count ?? '—'}</dd>
              </dl>
              <b>引用信源前 5</b>
              {report?.citation_map.length ? (
                <ol>
                  {report.citation_map.slice(0, 5).map((c) => (
                    <li key={c.channel}>
                      {c.channel}（{c.share}%）
                    </li>
                  ))}
                </ol>
              ) : (
                <p>暂无引用数据</p>
              )}
            </div>
            {!weeklyPushOn && <p className="rp-sub">自动推送已关闭</p>}
          </section>
        </div>
      ) : loading && !report ? (
        <div className="card muted">正在聚合真实监测报告...</div>
      ) : (
        <div className="rp-stack">
          <section className="rp-kpis" aria-label="核心指标">
            <div>
              <span>品牌提及率</span>
              <strong>{pct(report?.mention_rate)}</strong>
              <small>AI 回答中提到本品牌的比例</small>
            </div>
            <div>
              <span>来源引用率</span>
              <strong>{pct(report?.citation_rate)}</strong>
              <small>回答中引用来源的比例</small>
            </div>
            <div>
              <span>有效样本</span>
              <strong>
                {report?.valid_observations ?? 0}
                <em>/ {report?.total_observations ?? 0}</em>
              </strong>
              <small>{report?.failed_observations ?? 0} 条失败，不计入分母</small>
            </div>
            <div className={report?.p0_misstatement_count ? 'alarm' : ''}>
              <span>P0 误述</span>
              <strong>{report?.p0_misstatement_count ?? '—'}</strong>
              <small>{report?.p0_misstatement_count ? '需要优先处理' : '需优先处理的错误说法'}</small>
            </div>
          </section>

          <div className="rp-two">
            <section className="card">
              <h3>竞品可见度对照</h3>
              <p className="rp-sub">同一组问题下各品牌被提及的比例，基于 {report?.valid_observations ?? 0} 个有效样本</p>
              {ranked.length === 0 ? (
                <div className="rp-empty">暂无对比数据。完成一批监测后自动生成。</div>
              ) : (
                <ol className="rp-rank">
                  {ranked.map((row, i) => (
                    <li key={row.name} className={row.is_self ? 'self' : ''}>
                      <span className="rp-pos">{row.rate === null ? '—' : i + 1}</span>
                      <span className="rp-name">
                        {row.name}
                        {row.is_self && <span className="badge accent">本品牌</span>}
                      </span>
                      <strong>{pct(row.rate)}</strong>
                      <span className="rp-bar">
                        <i style={{ width: `${row.rate ?? 0}%` }} />
                      </span>
                    </li>
                  ))}
                </ol>
              )}
            </section>

            <PlatformVisibilityCard metrics={report?.platform_breakdown || []} />
          </div>

          <section className="card">
            <h3>AI 引用信源</h3>
            <p className="rp-sub">AI 回答引用了哪些渠道，可据此安排内容投放</p>
            {!report || report.citation_map.length === 0 ? (
              <div className="rp-empty">
                当前监测证据中尚无外部引用链接。录入含链接的回答或跑联网探测后自动生成渠道排行。
              </div>
            ) : (
              <ul className="rp-sources">
                {report.citation_map.map((item) => (
                  <li key={item.channel}>
                    <div>
                      <strong>{item.channel}</strong>
                      <span>{item.platforms.join(' / ')}</span>
                    </div>
                    <span className="rp-bar">
                      <i style={{ width: `${item.share}%` }} />
                    </span>
                    <div className="rp-num">
                      <strong>{item.share}%</strong>
                      <span>{item.count} 次</span>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="card">
            <h3>复测历史</h3>
            <p className="rp-sub">每一批监测的结果，用于比较优化前后的变化</p>
            {(report?.batch_trends.length || 0) === 0 ? (
              <div className="rp-empty">尚无监测批次记录。</div>
            ) : (
              <div className="table-scroll">
                <table className="table">
                  <thead>
                    <tr>
                      <th>时间</th>
                      <th>采集轨道</th>
                      <th className="num">有效 / 全部</th>
                      <th className="num">提及率</th>
                      <th className="num">引用率</th>
                      <th className="num">P0 误述</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(report?.batch_trends || []).map((b) => (
                      <tr key={b.id}>
                        <td>{b.created_at.slice(5, 16).replace('T', ' ')}</td>
                        <td>
                          <span className={`badge ${b.capture_mode === 'manual_app' ? 'info' : ''}`}>
                            {b.capture_mode === 'manual_app' ? 'C 端人工' : '官方 API'}
                          </span>
                        </td>
                        <td className="num">{b.valid_count} / {b.total_count}</td>
                        <td className="num"><strong>{pct(b.mention_rate)}</strong></td>
                        <td className="num">{pct(b.citation_rate)}</td>
                        <td className="num">
                          <span className={`badge ${b.p0_count > 0 ? 'danger' : 'good'}`}>{b.p0_count}</span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      )}

      {subTab === 'summary' && (
        <section className="card rp-roi">
          <div className="rp-roi-main">
            <h3>
              <Calculator size={18} /> 投入产出复盘
            </h3>
            <p className="rp-sub">请按机构 CRM 的真实记录手工填写，系统不会自动估算</p>
            <div className="rp-fields">
              <div className="field">
                <label htmlFor="rp-leads">“AI 推荐来源”咨询数</label>
                <input id="rp-leads" type="number" min={0} placeholder="CRM 统计值" value={crmLeads} onChange={(e) => setCrmLeads(e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="rp-visits">AI 来源到院人数</label>
                <input id="rp-visits" type="number" min={0} placeholder="CRM 统计值" value={crmVisits} onChange={(e) => setCrmVisits(e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="rp-rev">AI 来源成交额（元）</label>
                <input id="rp-rev" type="number" min={0} placeholder="例如 84000" value={crmRevenue} onChange={(e) => setCrmRevenue(e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="rp-cost">本期 GEO 总投入（元）</label>
                <input id="rp-cost" type="number" min={0} placeholder="例如 15000" value={geoCost} onChange={(e) => setGeoCost(e.target.value)} />
              </div>
            </div>
          </div>
          <aside className="rp-roi-result" aria-live="polite">
            <span>投入产出比（CRM 口径）</span>
            <strong className={roiRatio ? 'ready' : ''}>{roiRatio ? `${roiRatio}x` : '待填写'}</strong>
            <small>成交额 ÷ 总投入</small>
          </aside>
          {report?.note && (
            <p className="rp-note">
              <ShieldCheck size={16} />
              {report.note}
            </p>
          )}
        </section>
      )}
    </div>
  );
}
