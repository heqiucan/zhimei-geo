import {
  AlertTriangle,
  ArrowRight,
  Bot,
  CheckCircle2,
  Database,
  FileText,
  Play,
  ShieldAlert,
} from 'lucide-react';
import type { GeoProject } from '../../../api/types';
import type { GeoTab } from '../../../app/navigation';
import { PreviewTag } from '../../../shared/geoComponents';
import type { PreviewWorkflowTask } from '../../../shared/geoPreviewData';
import { useGeoStore } from '../../../shared/geoStore';

interface OptimizePageProps {
  project: GeoProject;
  onNavigate: (tab: GeoTab) => void;
}

export default function OptimizePage({ project, onNavigate }: OptimizePageProps) {
  const {
    getProjectData,
    createTask,
    advanceTaskToReview,
    setFocusedDraftId,
  } = useGeoStore();
  const { tasks, questions } = getProjectData(project);

  const p0Tasks = tasks.filter((t) => t.risk_level === 'p0');
  const p1Tasks = tasks.filter((t) => t.risk_level !== 'p0');

  const openDraftInReview = (draftId?: string) => {
    if (draftId) setFocusedDraftId(draftId);
    onNavigate('content');
  };

  const renderTaskCard = (task: PreviewWorkflowTask) => (
    <article key={task.id} className="card" style={{ background: 'var(--surface-elevated)', padding: 18 }}>
      <div className="section-head" style={{ marginBottom: 8 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          <span className={`badge ${task.risk_level === 'p0' ? 'danger' : 'warn'}`}>
            {task.risk_level === 'p0' ? 'P0 高危优先' : 'P1 覆盖缺口'}
          </span>
          <strong>{task.question_text}</strong>
        </div>
        <span
          className={`badge ${
            task.status === 'awaiting_review'
              ? 'good'
              : task.status === 'blocked_missing_facts'
                ? 'danger'
                : 'accent'
          }`}
        >
          {task.status === 'awaiting_review'
            ? '待人工终审'
            : task.status === 'blocked_missing_facts'
              ? '缺少事实 · 已阻断'
              : '就绪 · 可推进起草'}
        </span>
      </div>

      <div className="muted" style={{ marginBottom: 8 }}>
        诊断类型：{task.issue_type} · 更新于 {task.updated_at}
      </div>

      <ol className="step-timeline">
        {task.steps.map((step) => (
          <li key={step.label} className={`step-item ${step.status}`}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <strong>{step.label}</strong>
              {step.status === 'done' && <CheckCircle2 size={14} color="var(--good)" />}
              {step.status === 'blocked' && <AlertTriangle size={14} color="var(--danger)" />}
            </div>
            <span className="muted">{step.agent}</span>
            <span style={{ lineHeight: 1.45 }}>{step.summary}</span>
            {step.tokens && <span className="muted">消耗：{step.tokens} tokens</span>}
          </li>
        ))}
      </ol>

      {task.missing_facts.length > 0 && (
        <div className="alert error" style={{ marginBottom: 12 }}>
          <strong>事实缺口阻断（禁止 AI 编造）：</strong>
          {task.missing_facts.map((item, idx) => (
            <div key={idx}>• {item}</div>
          ))}
        </div>
      )}

      <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
        {task.status === 'blocked_missing_facts' ? (
          <button type="button" className="btn primary" onClick={() => onNavigate('knowledge')}>
            <Database size={14} />
            去权威事实库审核补齐
            <ArrowRight size={14} />
          </button>
        ) : task.status === 'awaiting_review' ? (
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
            onClick={() => advanceTaskToReview(project, task.id)}
          >
            <Play size={14} />
            执行起草与合规检查（生成审校稿）
          </button>
        )}
      </div>
    </article>
  );

  return (
    <>
      <section className="card">
        <div className="section-head">
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
              <h2>诊断队列与多智能体协同面板</h2>
              <PreviewTag label="B 线 · 与事实库/内容台实时联动" />
            </div>
            <p className="muted" style={{ margin: '6px 0 0' }}>
              去“权威事实库”审核通过缺失资料后，下方被阻断任务会自动解锁，可点击推进直接生成合规草稿。
            </p>
          </div>
          <button
            type="button"
            className="btn primary"
            onClick={() => createTask(project, questions[questions.length - 1]?.id || 'q4', 'p1')}
          >
            <Bot size={15} />
            新建一条优化任务
          </button>
        </div>
      </section>

      <section className="card">
        <div className="section-head" style={{ marginBottom: 14 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <ShieldAlert size={18} color="var(--danger)" />
            <h3>P0 高危误述 / 李鬼混淆纠偏队列（{p0Tasks.length}）</h3>
          </div>
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {p0Tasks.map(renderTaskCard)}
        </div>
      </section>

      <section className="card">
        <div className="section-head" style={{ marginBottom: 14 }}>
          <h3>P1 覆盖缺口与对比矩阵优化队列（{p1Tasks.length}）</h3>
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {p1Tasks.map(renderTaskCard)}
        </div>
      </section>
    </>
  );
}
