import { useEffect, useState } from 'react';
import { AlertTriangle, ArrowUpRight, CheckCircle2, ExternalLink, Sparkles } from 'lucide-react';
import { api } from '../../../api/client';
import type {
  GeoProject,
  KnowledgeMisstatementItem,
  KnowledgeMisstatementResponse,
  KnowledgeSourceItem,
  UserProfile,
} from '../../../api/types';
import { SideDrawer } from '../../../shared/geoComponents';
import { useGeoStore } from '../../../shared/geoStore';
import { setPendingEvidenceFilter } from '../monitor/evidenceNavState';

interface KnowledgeMisstatementsDrawerProps {
  project: GeoProject;
  source: KnowledgeSourceItem;
  userRole: UserProfile['role'];
  onClose: () => void;
}

const PLATFORM_LABELS: Record<string, string> = {
  deepseek: 'DeepSeek',
  doubao: '豆包',
  kimi: 'Kimi',
  zhipu: '智谱清言',
  qwen: '千问',
  yuanbao: '元宝',
};

function formatDateTime(iso: string): string {
  if (!iso) return '—';
  return new Date(iso).toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export default function KnowledgeMisstatementsDrawer({
  project,
  source,
  userRole,
  onClose,
}: KnowledgeMisstatementsDrawerProps) {
  const { notify } = useGeoStore();
  const [data, setData] = useState<KnowledgeMisstatementResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [creatingForQid, setCreatingForQid] = useState<string | null>(null);
  const [createdTasks, setCreatedTasks] = useState<Record<string, string>>({});

  const canCreateTask = userRole !== 'viewer';

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError('');
    api
      .listKnowledgeMisstatements(project.id, source.id, 50)
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : '加载事实误述反查失败');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [project.id, source.id]);

  const jumpToEvidence = (item: KnowledgeMisstatementItem) => {
    setPendingEvidenceFilter({
      question_id: item.question_id,
      batch_id: item.batch_id,
      platform: item.platform,
      risk_level: item.risk_level,
      viewMode: 'list',
      label: `来自权威事实库 · 误述反查：${source.title}`,
    });
    onClose();
    window.location.hash = `#/monitor_evidence?project=${encodeURIComponent(project.id)}`;
  };

  const enqueueDiagnosis = async (item: KnowledgeMisstatementItem) => {
    setCreatingForQid(item.question_id);
    setError('');
    try {
      const task = await api.createWorkflowTask(project.id, {
        question_id: item.question_id,
      });
      setCreatedTasks((prev) => ({ ...prev, [item.question_id]: task.id }));
      notify('已将该误述问题转入「诊断与优化」任务队列，可通知同事或立即前往生成纠偏内容。');
    } catch (err) {
      setError(err instanceof Error ? err.message : '转入诊断优化队列失败');
    } finally {
      setCreatingForQid(null);
    }
  };

  const jumpToOptimize = () => {
    onClose();
    window.location.hash = `#/optimize?project=${encodeURIComponent(project.id)}`;
  };

  return (
    <SideDrawer
      title={`事实误述反查 · ${source.title}`}
      subtitle={`${source.category} · v${source.current_version} ｜ 基于监测证据 matched_fact_ids 反向追溯`}
      onClose={onClose}
    >
      {error && (
        <div className="alert error" role="alert">
          {error}
        </div>
      )}

      {loading ? (
        <div className="muted" style={{ padding: 12 }}>
          正在检索关联该权威事实的 AI 回答证据...
        </div>
      ) : !data || data.total_count === 0 ? (
        <div className="card" style={{ background: 'var(--surface-elevated)', padding: 20, textAlign: 'center' }}>
          <CheckCircle2 size={28} color="var(--good, #16a34a)" />
          <h4 style={{ margin: '10px 0 6px' }}>近期暂无针对该事实的 AI 误述记录</h4>
          <p className="muted" style={{ margin: 0, lineHeight: 1.6 }}>
            当监测探针捕获到 AI 回答与本条已审核事实冲突（如否认机构资质、仪器授权或主诊医师归属）时，系统将自动在此关联并高亮预警。
          </p>
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div className="alert" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
            <span>
              共关联 <strong>{data.total_count}</strong> 条 AI 误述回答
              {data.p0_count > 0 ? (
                <>
                  ，其中 <strong style={{ color: 'var(--danger, #dc2626)' }}>{data.p0_count} 条 P0 高危误述</strong>
                </>
              ) : null}
            </span>
            <span className="muted" style={{ fontSize: 12 }}>
              可一键定位原回答或转入诊断优化
            </span>
          </div>

          {data.items.map((item) => {
            const taskId = createdTasks[item.question_id];
            return (
              <article
                key={item.observation_id}
                className="card"
                style={{ background: 'var(--surface-elevated)', padding: 14, display: 'flex', flexDirection: 'column', gap: 8 }}
              >
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                    <span className={`badge ${item.risk_level === 'p0' ? 'danger' : 'warn'}`}>
                      <AlertTriangle size={12} />
                      {item.risk_level === 'p0' ? 'P0 高危误述' : 'P1 表述偏差'}
                    </span>
                    <span className="badge">{PLATFORM_LABELS[item.platform] || item.platform}</span>
                    {item.model_reviewed && <span className="badge good">模型复核确认</span>}
                  </div>
                  <span className="muted" style={{ fontSize: 12 }}>
                    {formatDateTime(item.created_at)}
                  </span>
                </div>

                <div>
                  <div style={{ fontWeight: 600, fontSize: 14 }}>{item.question_text}</div>
                  <div className="muted" style={{ fontSize: 12, marginTop: 2 }}>
                    {item.service_line} · {item.intent}
                  </div>
                </div>

                <div className="alert error" style={{ margin: 0, padding: '8px 10px', fontSize: 12 }}>
                  <strong>冲突判定：</strong>
                  {item.inaccurate_reason}
                </div>

                <p
                  style={{
                    margin: 0,
                    fontSize: 12.5,
                    lineHeight: 1.6,
                    color: 'var(--text-secondary)',
                    whiteSpace: 'pre-wrap',
                  }}
                >
                  {item.answer_excerpt}
                </p>

                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 4 }}>
                  <button type="button" className="btn" onClick={() => jumpToEvidence(item)}>
                    <ExternalLink size={14} />
                    查看回答证据
                  </button>
                  {canCreateTask && !taskId && (
                    <button
                      type="button"
                      className="btn primary"
                      disabled={creatingForQid === item.question_id}
                      onClick={() => enqueueDiagnosis(item)}
                    >
                      <Sparkles size={14} />
                      {creatingForQid === item.question_id ? '转入队列中...' : '转入诊断优化队列'}
                    </button>
                  )}
                  {taskId && (
                    <button type="button" className="btn" onClick={jumpToOptimize}>
                      <ArrowUpRight size={14} />
                      已入队 · 前往诊断优化
                    </button>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}
    </SideDrawer>
  );
}
