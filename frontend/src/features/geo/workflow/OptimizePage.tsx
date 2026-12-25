import { useCallback, useEffect, useState, type FormEvent } from 'react';
import {
  Bot,
  Cpu,
  Layers,
  Plus,
  ScanSearch,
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
import { SubTabBar } from '../../../shared/geoCharts';
import { useGeoStore } from '../../../shared/geoStore';
import AgentStudio from './AgentStudio';
import GatewayPanel from './GatewayPanel';
import DiagnosisTaskQueue from './DiagnosisTaskQueue';
import DiagnosisPanel from './DiagnosisPanel';
import './optimize.css';
type OptimizeSubTab = 'diagnosis' | 'tasks' | 'agents' | 'gateway';

interface OptimizePageProps {
  project: GeoProject;
  canRun: boolean;
  onNavigate: (tab: GeoTab) => void;
}

export default function OptimizePage({ project, canRun, onNavigate }: OptimizePageProps) {
  const { setFocusedDraftId, notify } = useGeoStore();
  const [subTab, setSubTab] = useState<OptimizeSubTab>('diagnosis');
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
    <div className="opt-page">
      <header className="opt-head">
        <div>
          <h2>诊断与优化</h2>
          <p className="muted">针对监测到的问题生成合规内容。没有已审核的事实时，任务会自动阻断，不会编造。</p>
        </div>
        <button
          type="button"
          className="btn primary"
          disabled={!canRun || questions.length === 0}
          onClick={() => setShowCreate(true)}
        >
          <Plus size={15} />
          新建优化任务
        </button>
      </header>

        <SubTabBar<OptimizeSubTab>
          active={subTab}
          onChange={setSubTab}
          items={[
            { id: 'diagnosis', label: '品牌诊断', icon: <ScanSearch size={14} /> },
            { id: 'tasks', label: '优化任务队列', count: tasks.length, icon: <Bot size={14} /> },
            { id: 'agents', label: 'Agent 团队', count: 5, icon: <Layers size={14} /> },
            { id: 'gateway', label: '模型网关与额度', icon: <Cpu size={14} /> },
          ]}
        />

      {error && (
        <div className="alert error" role="alert">
          {error}
        </div>
      )}

      {subTab === 'diagnosis' ? (
        <DiagnosisPanel
          project={project}
          questions={questions}
          canRun={canRun}
          onNavigate={onNavigate}
          onOptimize={(id) => {
            if (!canRun) return notify('你的角色不能创建优化任务。');
            if (id) setQuestionId(id);
            setShowCreate(true);
          }}
        />
      ) : subTab === 'agents' ? (
        <AgentStudio
          project={project}
          questions={questions}
          modelRoutes={statusInfo?.model_routes}
          onNavigate={onNavigate}
          onCreateTask={() => setSubTab('tasks')}
        />
      ) : subTab === 'gateway' ? (
        <GatewayPanel project={project} />
      ) : (
        <DiagnosisTaskQueue
          tasks={tasks}
          loading={loading}
          questionCount={questions.length}
          runningTaskId={runningTaskId}
          onCreate={() => setShowCreate(true)}
          onRun={handleRunTask}
          onOpenDraft={openDraftInReview}
          onNavigate={onNavigate}
        />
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
    </div>
  );
}
