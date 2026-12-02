import { useMemo, useState } from 'react';
import { Calculator, Download, Globe2, Printer, ShieldCheck } from 'lucide-react';
import type { GeoProject } from '../../../api/types';
import { PlatformVisibilityCard, PreviewTag } from '../../../shared/geoComponents';
import { downloadTextFile } from '../../../shared/geoPreviewData';
import { useGeoStore } from '../../../shared/geoStore';

export default function ReportsPage({ project }: { project: GeoProject }) {
  const { getProjectData, notify } = useGeoStore();
  const data = getProjectData(project);

  const [crmLeads, setCrmLeads] = useState('18');
  const [crmVisits, setCrmVisits] = useState('7');
  const [crmRevenue, setCrmRevenue] = useState('84000');
  const [geoCost, setGeoCost] = useState('15000');

  const validObs = data.observations.filter((o) => o.status === 'ok');
  const mentions = validObs.filter((o) => o.mentioned).length;
  const citations = validObs.filter((o) => o.cited).length;
  const p0Count = validObs.filter((o) => o.risk_level === 'p0').length;
  const mentionRate = validObs.length ? Math.round((mentions / validObs.length) * 100) : null;
  const citeRate = validObs.length ? Math.round((citations / validObs.length) * 100) : null;

  // Dynamically aggregate AI citation source map from live/preview observations
  const citationMap = useMemo(() => {
    const counts = new Map<string, { label: string; count: number; platforms: Set<string> }>();
    for (const obs of validObs) {
      for (const c of obs.citations) {
        const key = `${c.channel_label} (${c.domain})`;
        const cur = counts.get(key) || { label: key, count: 0, platforms: new Set<string>() };
        cur.count += 1;
        cur.platforms.add(obs.platform);
        counts.set(key, cur);
      }
    }
    const total = Array.from(counts.values()).reduce((s, x) => s + x.count, 0) || 1;
    return Array.from(counts.values())
      .sort((a, b) => b.count - a.count)
      .map((item) => ({
        channel: item.label,
        count: item.count,
        share: Math.round((item.count / total) * 100),
        platforms: Array.from(item.platforms).join(' / '),
      }));
  }, [validObs]);

  // Dynamically compute competitor SOV from observations
  const sovList = useMemo(() => {
    const denom = validObs.length || 1;
    const rows = [
      {
        name: `${project.brand_name}（我方）`,
        rate: validObs.length ? Math.round((mentions / denom) * 100) : 0,
        isSelf: true,
      },
      ...project.competitors.map((comp) => {
        const hit = validObs.filter((o) => o.competitors_found.includes(comp)).length;
        return {
          name: comp,
          rate: validObs.length ? Math.round((hit / denom) * 100) : 0,
          isSelf: false,
        };
      }),
    ];
    return rows.sort((a, b) => b.rate - a.rate);
  }, [validObs, mentions, project]);

  const revNum = Number(crmRevenue) || 0;
  const costNum = Number(geoCost) || 0;
  const roiRatio = costNum > 0 && revNum > 0 ? (revNum / costNum).toFixed(2) : null;

  const exportMarkdownReport = () => {
    const lines = [
      `# ${project.name} · 医美 AI 认知与可见性体检报告`,
      '',
      '> 说明：当前为前端联动预览报告；失败样本已剔除分母，ROI 为机构 CRM 手工回填口径。',
      '',
      `- 所属城市/院区：${project.city || '未填'} / ${project.clinic_name || project.brand_name}`,
      `- 最新批次有效样本：${validObs.length} / ${data.observations.length}`,
      `- 品牌提及率：${mentionRate === null ? '—' : `${mentionRate}%`} ｜ 来源引用率：${citeRate === null ? '—' : `${citeRate}%`} ｜ P0 疑似误述：${p0Count} 条`,
      '',
      '## AI 引用信源地图（渠道投放指导）',
      ...citationMap.map((c) => `- ${c.channel}：占比 ${c.share}%（高频平台：${c.platforms}）`),
      '',
      '## 机构 CRM 回填 GEO ROI（手工回填口径）',
      `- AI 来源咨询：${crmLeads} ｜ 到院：${crmVisits} ｜ 到院成交：¥${revNum.toLocaleString()} ｜ 总投入：¥${costNum.toLocaleString()}`,
      `- 可归因 ROI：${roiRatio ? `${roiRatio}x` : '暂不可计算'}`,
    ].join('\n');
    downloadTextFile(`${project.brand_name}-医美GEO体检报告.md`, lines, 'text/markdown;charset=utf-8');
    notify('体检报告 Markdown 已开始下载。');
  };

  return (
    <>
      <section className="card">
        <div className="section-head">
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
              <h2>可见性体检报告与 AI 引用信源地图</h2>
              <PreviewTag label="A 线 · 随问题监测实时聚合" />
            </div>
            <p className="muted" style={{ margin: '6px 0 0' }}>
              {project.city} · {project.clinic_name || project.brand_name} ｜ 有效样本 {validObs.length}/{data.observations.length} · 品牌提及率 {mentionRate === null ? '—' : `${mentionRate}%`}
            </p>
          </div>
          <div className="no-print" style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button type="button" className="btn" onClick={() => window.print()}>
              <Printer size={15} />
              白底打印 / 另存 PDF
            </button>
            <button type="button" className="btn primary" onClick={exportMarkdownReport}>
              <Download size={15} />
              导出体检报告 (.md)
            </button>
          </div>
        </div>
      </section>

      <div className="grid-2">
        <PlatformVisibilityCard observations={data.observations} />

        <section className="card">
          <div className="section-head" style={{ marginBottom: 14 }}>
            <h3>AI 引用信源地图（Layer 4 渠道投放指南）</h3>
            <Globe2 size={16} color="var(--accent)" />
          </div>
          <div className="bar-list">
            {citationMap.map((item) => (
              <div key={item.channel} style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                <div className="section-head" style={{ fontSize: 13 }}>
                  <strong>{item.channel}</strong>
                  <span className="muted">
                    {item.platforms} · <strong>{item.share}%</strong>
                  </span>
                </div>
                <div className="bar-track">
                  <span className="bar-fill brand" style={{ width: `${item.share}%` }} />
                </div>
              </div>
            ))}
          </div>
          <p className="muted" style={{ marginBottom: 0, marginTop: 14 }}>
            数据来源于所有有效回答的引用域名聚合，直接指导市场部将合规内容投向高引平台。
          </p>
        </section>
      </div>

      <div className="grid-2">
        <section className="card">
          <div className="section-head" style={{ marginBottom: 14 }}>
            <h3>同题集竞品可见性对照（Share of Voice）</h3>
            <span className="muted">基于 {validObs.length} 个有效样本</span>
          </div>
          <div className="bar-list">
            {sovList.map((row) => (
              <div key={row.name} style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                <div className="section-head" style={{ fontSize: 13 }}>
                  <strong>{row.name}</strong>
                  <strong>{row.rate}%</strong>
                </div>
                <div className="bar-track">
                  <span
                    className={`bar-fill ${row.isSelf ? '' : 'competitor'}`}
                    style={{ width: `${row.rate}%` }}
                  />
                </div>
              </div>
            ))}
          </div>
        </section>

        <section className="card">
          <div className="section-head" style={{ marginBottom: 12 }}>
            <h3>多批次复测历史对比</h3>
            <span className="muted">同基准题集</span>
          </div>
          <div className="table-scroll">
            <table className="table">
              <thead>
                <tr>
                  <th>批次</th>
                  <th>时间</th>
                  <th>有效/全部</th>
                  <th>提及率</th>
                  <th>引用率</th>
                  <th>P0误述</th>
                </tr>
              </thead>
              <tbody>
                {data.batches.map((b, idx) => {
                  const isLatest = idx === data.batches.length - 1;
                  return (
                    <tr key={b.id}>
                      <td>{b.label}</td>
                      <td className="muted">{b.created_at}</td>
                      <td>
                        {isLatest ? `${validObs.length}/${data.observations.length}` : `${b.valid_count}/${b.total_count}`}
                      </td>
                      <td>
                        <strong>
                          {isLatest ? (mentionRate === null ? '—' : `${mentionRate}%`) : `${b.mention_rate}%`}
                        </strong>
                      </td>
                      <td>{isLatest ? (citeRate === null ? '—' : `${citeRate}%`) : `${b.citation_rate}%`}</td>
                      <td>
                        <span className={`badge ${(isLatest ? p0Count : b.p0_count) > 0 ? 'danger' : 'good'}`}>
                          {isLatest ? p0Count : b.p0_count}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      </div>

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
            <input type="number" min={0} value={crmLeads} onChange={(e) => setCrmLeads(e.target.value)} />
          </div>
          <div className="field">
            <label>AI 来源实际到院人数</label>
            <input type="number" min={0} value={crmVisits} onChange={(e) => setCrmVisits(e.target.value)} />
          </div>
          <div className="field">
            <label>AI 来源到院成交额（元）</label>
            <input type="number" min={0} value={crmRevenue} onChange={(e) => setCrmRevenue(e.target.value)} />
          </div>
          <div className="field">
            <label>本期 GEO 软件与内容总投入（元）</label>
            <input type="number" min={0} value={geoCost} onChange={(e) => setGeoCost(e.target.value)} />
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
          <span className="muted">
            归因边界说明：外部 AI 平台不回传成交数据，品牌提及不等于获客，发布登记不等于收录；上述 ROI 仅依据机构自行录入的 CRM 咨询/到院来源统计计算。
          </span>
        </div>
      </section>
    </>
  );
}
