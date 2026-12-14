import { useCallback, useEffect, useState } from 'react';
import { Loader2, ScanSearch } from 'lucide-react';
import { api } from '../../../api/client';
import type {
  DiagnosisIssue,
  DiagnosisResult,
  GeoBatchItem,
  GeoProject,
  GeoQuestionItem,
  MonitorPlatformInfo,
} from '../../../api/types';
import type { GeoTab } from '../../../app/navigation';

const SEVERITY = { high: '优先处理', medium: '建议优化', low: '提示' };
const ACTION_TABS: Record<string, [GeoTab, string]> = {
  knowledge: ['knowledge', '去事实库'],
  monitor: ['monitor', '去问题监测'],
  reports: ['reports', '看对比报告'],
};
const pct = (v: number | null) => (v === null ? '—' : `${v}%`);
const when = (iso: string) => new Date(/[Z+]/.test(iso) ? iso : `${iso}Z`).toLocaleString('zh-CN', { hour12: false });

export default function DiagnosisPanel({
  project,
  questions,
  canRun,
  onNavigate,
  onOptimize,
}: {
  project: GeoProject;
  questions: GeoQuestionItem[];
  canRun: boolean;
  onNavigate: (tab: GeoTab) => void;
  onOptimize: (questionId?: string) => void;
}) {
  const [platforms, setPlatforms] = useState<MonitorPlatformInfo[]>([]);
  const [picked, setPicked] = useState<string[]>([]);
  const [scope, setScope] = useState<'high' | 'all'>('all');
  const [history, setHistory] = useState<GeoBatchItem[]>([]);
  const [batchId, setBatchId] = useState('');
  const [result, setResult] = useState<DiagnosisResult | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');

  const loadSetup = useCallback(async () => {
    try {
      const [summary, batches] = await Promise.all([api.monitorSummary(project.id), api.listBatches(project.id)]);
      setPlatforms(summary.platforms);
      setPicked(summary.platforms.filter((p) => p.configured).map((p) => p.id));
      setHistory(batches);
    } catch (err) {
      setError(err instanceof Error ? err.message : '读取诊断配置失败');
    }
  }, [project.id]);

  useEffect(() => {
    setBatchId('');
    setResult(null);
    void loadSetup();
  }, [loadSetup]);

  useEffect(() => {
    let live = true;
    api
      .diagnosis(project.id, batchId || undefined)
      .then((r) => live && setResult(r))
      .catch((err) => live && setError(err instanceof Error ? err.message : '读取诊断结果失败'));
    return () => {
      live = false;
    };
  }, [project.id, batchId, history]);

  const targets = scope === 'high' ? questions.filter((q) => q.priority === 'high') : questions;
  const calls = targets.length * picked.length;
  const noneConfigured = platforms.length > 0 && platforms.every((p) => !p.configured);

  const run = async () => {
    setRunning(true);
    setError('');
    try {
      const res = await api.runOnlineBatch(project.id, {
        platforms: picked,
        question_ids: targets.map((q) => q.id),
      });
      setHistory(await api.listBatches(project.id));
      setBatchId(res.batch.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : '诊断失败');
    } finally {
      setRunning(false);
    }
  };

  const action = (issue: DiagnosisIssue) => {
    if (issue.action === 'optimize') {
      return (
        <button type="button" className="btn" onClick={() => onOptimize(issue.question_ids[0])}>
          创建优化任务
        </button>
      );
    }
    const target = ACTION_TABS[issue.action];
    return target ? (
      <button type="button" className="btn" onClick={() => onNavigate(target[0])}>
        {target[1]}
      </button>
    ) : null;
  };

  return (
    <div className="dg">
      {error && (
        <div className="alert error" role="alert">
          {error}
        </div>
      )}

      <section className="card">
        <h3>发起品牌诊断</h3>
        <p className="muted">
          品牌：{project.brand_name}
          {project.brand_aliases.length > 0 && `（别名：${project.brand_aliases.join('、')}）`}。切换品牌请用顶部的项目选择器。
        </p>
        <div className="dg-platforms" role="group" aria-label="AI 平台">
          {platforms.map((p) => (
            <label key={p.id} className={p.configured ? '' : 'off'}>
              <input
                type="checkbox"
                disabled={!p.configured}
                checked={picked.includes(p.id)}
                onChange={() =>
                  setPicked((prev) => (prev.includes(p.id) ? prev.filter((x) => x !== p.id) : [...prev, p.id]))
                }
              />
              {p.label}
              {!p.configured && <small>未配置 Key</small>}
            </label>
          ))}
        </div>
        {noneConfigured && (
          <div className="alert">
            还没有配置任何 AI 平台的 API Key。请在项目根目录的 .env 中填写后重启后端；也可以在「问题监测」里手工导入 App 端回答。
          </div>
        )}
        <div className="dg-run">
          <select
            className="filter-select"
            aria-label="问题范围"
            value={scope}
            onChange={(e) => setScope(e.target.value as 'high' | 'all')}
          >
            <option value="all">全部问题（{questions.length}）</option>
            <option value="high">仅高优先级（{questions.filter((q) => q.priority === 'high').length}）</option>
          </select>
          <button type="button" className="btn primary" disabled={!canRun || running || calls === 0} onClick={run}>
            {running ? <Loader2 size={15} className="dg-spin" /> : <ScanSearch size={15} />}
            {running ? '正在提问，请勿离开页面' : '开始诊断'}
          </button>
          {calls > 0 && <span className="muted">将向 AI 平台提问 {calls} 次</span>}
          {!canRun && <span className="muted">你的角色只能查看诊断结果</span>}
        </div>
      </section>

      <section className="card">
        <div className="dg-head">
          <h3>诊断结果</h3>
          <select className="filter-select" aria-label="诊断历史" value={batchId} onChange={(e) => setBatchId(e.target.value)}>
            <option value="">全部历史样本</option>
            {history.map((b) => (
              <option key={b.id} value={b.id}>
                {when(b.created_at)}，{b.capture_mode === 'manual_app' ? '手工导入' : '在线诊断'}，有效 {b.valid_count}/
                {b.total_count}
              </option>
            ))}
          </select>
        </div>

        {!result ? (
          <p className="muted" role="status">
            正在读取...
          </p>
        ) : (
          <>
            <dl className="dg-metrics">
              <div>
                <dt>品牌提及率</dt>
                <dd>{pct(result.mention_rate)}</dd>
              </div>
              <div>
                <dt>提及次数</dt>
                <dd>
                  {result.mention_count}
                  <small> / {result.valid_count}</small>
                </dd>
              </div>
              <div>
                <dt>官网引用率</dt>
                <dd>{pct(result.citation_rate)}</dd>
              </div>
              <div>
                <dt>高危误述</dt>
                <dd className={result.p0_count ? 'bad' : ''}>{result.p0_count}</dd>
              </div>
            </dl>

            {result.platforms.length > 0 && (
              <ul className="dg-bars">
                {result.platforms.map((p) => (
                  <li key={p.platform}>
                    <span>{p.platform}</span>
                    <i>
                      <b style={{ width: `${p.mention_rate ?? 0}%` }} />
                    </i>
                    <strong>{pct(p.mention_rate)}</strong>
                  </li>
                ))}
              </ul>
            )}

            <h4>问题与优化建议</h4>
            {result.issues.length === 0 && <p className="muted">按当前规则没有发现问题。</p>}
            <ul className="dg-issues">
              {result.issues.map((issue) => (
                <li key={issue.code} className={issue.severity}>
                  <div>
                    <span>{SEVERITY[issue.severity]}</span>
                    <strong>{issue.title}</strong>
                    <p>{issue.evidence}</p>
                    <p>建议：{issue.suggestion}</p>
                  </div>
                  {action(issue)}
                </li>
              ))}
            </ul>
            <p className="muted">建议由固定规则根据已入库的回答得出，不是模型生成的结论。</p>
          </>
        )}
      </section>
    </div>
  );
}
