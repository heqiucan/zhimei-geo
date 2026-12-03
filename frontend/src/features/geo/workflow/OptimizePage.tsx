import { useCallback, useEffect, useState, type FormEvent } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  Bot,
  CheckCircle2,
  Cpu,
  Database,
  FileText,
  Layers,
  Play,
  Plus,
} from 'lucide-react';
import { api } from '../../../api/client';
import type {
  GeoProject,
  GeoQuestionItem,
  WorkflowStatusResponse,
  WorkflowTaskItem,
} from '../../../api/types';
import type { GeoTab } from '../../../app/navigation';
import { ModalDialog } from '../../../shared/geoComponents';
import { PrototypeBadge, SubTabBar } from '../../../shared/geoCharts';
import { useGeoStore } from '../../../shared/geoStore';

type OptimizeSubTab = 'tasks' | 'agents' | 'gateway';

const AGENT_SPECS = [
  {
    step: '01',
    name: 'GroundingAgent · 事实锚定',
    owner: 'B 线',
    engine: 'PostgreSQL 精确检索（后续叠加 pgvector）',
    status: '已真实落地',
    desc: '只捞取已审核且未过期的医美权威事实并冻结快照；0 条事实强制阻断，杜绝 AI 编造。',
  },
  {
    step: '02',
    name: 'DiagnosisAgent · 缺口与 P0 诊断',
    owner: 'B 线',
    engine: '确定性规则汇总（可升级 Fast 档深层归因）',
    status: '已落地 MVP',
    desc: '提取该问题最新监测样本的提及率、竞品占位与 P0 资质误述，生成优化诊断单。',
  },
  {
    step: '03',
    name: 'ContentAgent · 医美合规起草',
    owner: 'B 线',
    engine: 'Strong 档模型网关（DeepSeek / 智谱主备）',
    status: '已真调大模型',
    desc: '严格基于冻结事实快照与医美模板生成带 [1][2] 溯源标注的结构化 Markdown 初稿。',
  },
  {
    step: '04',
    name: 'ComplianceAgent · 红线与隐私护栏',
    owner: 'B 线',
    engine: '本地 0 成本规则引擎（可叠加 Fast 档句级核验）',
    status: '已真实落地',
    desc: '拦截广告法极限词、疗效承诺与手机号/身份证隐私，未通过 HTTP 422 锁定签发。',
  },
  {
    step: '05',
    name: 'HumanReview · 医务/法务终审门禁',
    owner: 'B 线',
    engine: '不可变修订链 + 审计留痕',
    status: '已真实落地',
    desc: 'AI 绝不越权代签；草稿入库双栏审校台，由人工合规员终审签发后才可分发。',
  },
];

interface OptimizePageProps {
  project: GeoProject;
  onNavigate: (tab: GeoTab) => void;
}

export default function OptimizePage({ project, onNavigate }: OptimizePageProps) {
  const { setFocusedDraftId, notify } = useGeoStore();
  const [subTab, setSubTab] = useState<OptimizeSubTab>('tasks');
  const [tasks, setTasks] = useState<WorkflowTaskItem[]>([]);
  const [questions, setQuestions] = useState<GeoQuestionItem[]>([]);
  const [statusInfo, setStatusInfo] = useState<WorkflowStatusResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [showCreate, setShowCreate] = useState(false);
  const [questionId, setQuestionId] = useState('');
  const [templateType, setTemplateType] = useState('pdp_decision');
  const [channel, setChannel] = useState('official_web');
  const [runningTaskId, setRunningTaskId] = useState('');
  const [creating, setCreating] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [tList, qList, wStatus] = await Promise.all([
        api.listWorkflowTasks(project.id),
        api.listQuestions(project.id),
        api.workflowStatus(project.id),
      ]);
      setTasks(tList);
      setQuestions(qList);
      setStatusInfo(wStatus);
      setQuestionId((prev) => (prev && qList.some((q) => q.id === prev) ? prev : qList[0]?.id || ''));
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载优化任务失败');
    } finally {
      setLoading(false);
    }
  }, [project.id]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleCreateTask = async (e: FormEvent) => {
    e.preventDefault();
    if (!questionId) return;
    setCreating(true);
    setError('');
    try {
      const created = await api.createWorkflowTask(project.id, {
        question_id: questionId,
        template_type: templateType,
        channel,
      });
      setShowCreate(false);
      notify(
        created.status === 'blocked_missing_facts'
          ? '任务已创建，但当前项目缺少已审核医美事实，已按红线阻断！'
          : '优化任务已创建并落库 PostgreSQL。'
      );
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : '创建优化任务失败');
    } finally {
      setCreating(false);
    }
  };

  const handleRunTask = async (task: WorkflowTaskItem) => {
    setRunningTaskId(task.id);
    setError('');
    try {
      const res = await api.runWorkflowTask(project.id, task.id, {
        template_type: templateType,
        channel,
      });
      setFocusedDraftId(res.draft.id);
      notify('五步优化流水线执行完成，草稿与医美护栏报告已落库 PostgreSQL！');
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : '执行流水线失败');
      await loadAll();
    } finally {
      setRunningTaskId('');
    }
  };

  const openDraftInReview = (draftId: string | null) => {
    if (draftId) setFocusedDraftId(draftId);
    onNavigate('content');
  };

  return (
    <>
      <section className="card">
        <div className="section-head" style={{ marginBottom: 14 }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
              <h2>诊断与优化</h2>
              <span className="badge good">事实锚定 · 分级模型网关</span>
            </div>
            <p className="muted" style={{ margin: '6px 0 0' }}>
              无已审核权威事实时强制阻断（禁止编造）；真实调用 DeepSeek/智谱模型网关并记录完整步骤事件与 Token 账单。
            </p>
          </div>
          <button
            type="button"
            className="btn primary"
            disabled={questions.length === 0}
            onClick={() => setShowCreate(true)}
          >
            <Plus size={15} />
            新建优化任务
          </button>
        </div>

        <SubTabBar<OptimizeSubTab>
          active={subTab}
          onChange={setSubTab}
          items={[
            { id: 'tasks', label: '诊断任务队列', count: tasks.length, icon: <Bot size={14} /> },
            { id: 'agents', label: '五步 Agent 能力矩阵', count: 5, icon: <Layers size={14} /> },
            { id: 'gateway', label: '模型路由与额度', icon: <Cpu size={14} /> },
          ]}
        />
      </section>

      {error && (
        <div className="alert error" role="alert">
          {error}
        </div>
      )}

      {subTab === 'agents' ? (
        <section className="card">
          <div className="section-head" style={{ marginBottom: 14 }}>
            <div>
              <h3>医美 GEO 五步确定性多智能体编排说明</h3>
              <span className="muted">拒绝黑盒 Agent 互聊：每一步强类型约束、写库留痕，支持断点审计与分级用模</span>
            </div>
            <PrototypeBadge line="B 线" note="SSE 流式进度条 · B 线后续增强" />
          </div>
          <div className="channel-card-grid">
            {AGENT_SPECS.map((ag) => (
              <div key={ag.step} className="channel-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <span className="badge accent">Step {ag.step}</span>
                  <span className="badge good">{ag.status}</span>
                </div>
                <strong style={{ fontSize: 15 }}>{ag.name}</strong>
                <span className="muted" style={{ lineHeight: 1.55 }}>{ag.desc}</span>
                <div className="muted" style={{ fontSize: 12, marginTop: 'auto' }}>
                  驱动方式：{ag.engine} · 归属 {ag.owner}
                </div>
              </div>
            ))}
          </div>
        </section>
      ) : subTab === 'gateway' ? (
        <section className="card">
          <div className="section-head" style={{ marginBottom: 14 }}>
            <div>
              <h3>统一分级模型网关与主备容灾状态（实库读取）</h3>
              <span className="muted">Fast 档负责高频诊断/护栏核验，Strong 档负责核心合规起草；支持自动主备降级与月度 Token 熔断</span>
            </div>
          </div>
          <div className="grid-2">
            {(statusInfo?.model_routes || []).map((r) => (
              <div key={r.tier} className="channel-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <strong>{r.tier === 'fast' ? 'Fast 档（高频轻量）' : 'Strong 档（深度起草）'}</strong>
                  <span className="badge accent">{r.tier.toUpperCase()}</span>
                </div>
                <div className="muted">主模型：{r.primary}</div>
                <div className="muted">备用容灾：{r.fallback || '未配置（可在 .env 中补全实现主备自动切换）'}</div>
                <div className="chip-row" style={{ marginTop: 4 }}>
                  {Object.entries(r.live_keys_configured).map(([k, ok]) => (
                    <span key={k} className={`badge ${ok ? 'good' : ''}`}>
                      {k}：{ok ? 'Key 已就绪' : '未配置'}
                    </span>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </section>
      ) : loading && tasks.length === 0 ? (
        <div className="card muted">正在加载多智能体任务队列...</div>
      ) : tasks.length === 0 ? (
        <section className="card" style={{ textAlign: 'center', padding: 28 }}>
          <Bot size={28} color="var(--accent)" />
          <h3 style={{ margin: '10px 0 6px' }}>当前项目还没有优化任务</h3>
          <p className="muted" style={{ margin: '0 0 14px' }}>
            {questions.length === 0
              ? '请先前往「问题监测」添加医美目标问题，再从监测证据或此处发起五步优化任务。'
              : '点击右上角“新建优化任务”，或从「问题监测」证据抽屉一键转入。'}
          </p>
          {questions.length > 0 && (
            <button type="button" className="btn primary" onClick={() => setShowCreate(true)}>
              <Plus size={15} />
              创建第一个优化任务
            </button>
          )}
        </section>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {tasks.map((task) => (
            <article key={task.id} className="card" style={{ background: 'var(--surface-elevated)', padding: 18 }}>
              <div className="section-head" style={{ marginBottom: 8 }}>
                <strong>{task.question_text}</strong>
                <span
                  className={`badge ${
                    task.status === 'completed' || task.status === 'awaiting_review'
                      ? 'good'
                      : task.status === 'blocked_missing_facts' || task.status === 'failed'
                        ? 'danger'
                        : 'accent'
                  }`}
                >
                  {task.status === 'blocked_missing_facts'
                    ? '缺少已审事实 · 已阻断'
                    : task.status === 'awaiting_review'
                      ? '待法务终审'
                      : task.status === 'completed'
                        ? '已终审完成'
                        : task.status === 'failed'
                          ? '执行失败（可重试）'
                          : '就绪 · 等待执行'}
                </span>
              </div>

              {task.missing_facts.length > 0 && (
                <div className="alert error" style={{ marginBottom: 12 }}>
                  <strong>事实缺口阻断（禁止 AI 编造）：</strong>
                  {task.missing_facts.map((m, idx) => (
                    <div key={idx}>• {m}</div>
                  ))}
                </div>
              )}

              <ol className="step-timeline">
                {task.events.map((ev) => (
                  <li
                    key={ev.id}
                    className={`step-item ${
                      ev.status === 'done'
                        ? 'done'
                        : ev.status === 'blocked' || ev.status === 'failed'
                          ? 'blocked'
                          : 'current'
                    }`}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <strong>Step {ev.step_index} · {ev.agent_name}</strong>
                      {ev.status === 'done' && <CheckCircle2 size={14} color="var(--good)" />}
                      {(ev.status === 'blocked' || ev.status === 'failed') && (
                        <AlertTriangle size={14} color="var(--danger)" />
                      )}
                    </div>
                    <span style={{ lineHeight: 1.45 }}>{ev.summary}</span>
                  </li>
                ))}
              </ol>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, flexWrap: 'wrap' }}>
                {task.status === 'blocked_missing_facts' && (
                  <button type="button" className="btn" onClick={() => onNavigate('knowledge')}>
                    <Database size={14} />
                    去权威事实库补审
                  </button>
                )}
                {task.draft_id ? (
                  <button
                    type="button"
                    className="btn primary"
                    onClick={() => openDraftInReview(task.draft_id)}
                  >
                    <FileText size={14} />
                    进入双栏合规审校台
                    <ArrowRight size={14} />
                  </button>
                ) : (
                  <button
                    type="button"
                    className="btn primary"
                    disabled={runningTaskId === task.id}
                    onClick={() => handleRunTask(task)}
                  >
                    <Play size={14} />
                    {runningTaskId === task.id
                      ? '正在调用模型起草与护栏扫描...'
                      : '执行五步起草与合规检查'}
                  </button>
                )}
              </div>
            </article>
          ))}
        </div>
      )}

      {showCreate && (
        <ModalDialog title="创建多智能体 GEO 优化任务" onClose={() => setShowCreate(false)}>
          <form onSubmit={handleCreateTask} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div className="field">
              <label>选择目标监测问题 *</label>
              <select value={questionId} onChange={(e) => setQuestionId(e.target.value)}>
                {questions.map((q) => (
                  <option key={q.id} value={q.id}>{q.text}</option>
                ))}
              </select>
            </div>
            <div className="grid-2">
              <div className="field">
                <label>医美四层内容模板</label>
                <select value={templateType} onChange={(e) => setTemplateType(e.target.value)}>
                  <option value="pdp_decision">品项/院区决策页 (Layer 2)</option>
                  <option value="tech_matrix">术式/仪器客观横评矩阵 (Layer 3)</option>
                  <option value="city_checklist">城市选型与验真清单 (Layer 3)</option>
                  <option value="zhihu_qa">知乎客观专业答疑体 (Layer 4)</option>
                  <option value="doctor_video_brief">医生口播字幕 Brief (Layer 4)</option>
                </select>
              </div>
              <div className="field">
                <label>目标发布渠道</label>
                <select value={channel} onChange={(e) => setChannel(e.target.value)}>
                  <option value="official_web">机构官网</option>
                  <option value="wechat_oa">微信公众号</option>
                  <option value="zhihu">知乎问答</option>
                  <option value="douyin_toutiao">抖音/头条字幕</option>
                </select>
              </div>
            </div>
            <button type="submit" className="btn primary" disabled={creating}>
              {creating ? '创建中...' : '创建任务并执行事实锚定检查'}
            </button>
          </form>
        </ModalDialog>
      )}
    </>
  );
}
