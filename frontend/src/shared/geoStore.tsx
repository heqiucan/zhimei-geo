import { createContext, useCallback, useContext, useState, type ReactNode } from 'react';
import type { GeoProject } from '../api/types';
import {
  buildPreviewBundle,
  type ChannelType,
  type KnowledgeCategory,
  type PreviewBatch,
  type PreviewDraft,
  type PreviewKnowledgeSource,
  type PreviewObservation,
  type PreviewQuestion,
  type PreviewWorkflowTask,
} from './geoPreviewData';

export interface ProjectWorkspaceData {
  sources: PreviewKnowledgeSource[];
  questions: PreviewQuestion[];
  observations: PreviewObservation[];
  batches: PreviewBatch[];
  tasks: PreviewWorkflowTask[];
  drafts: PreviewDraft[];
}

interface GeoStoreContextValue {
  getProjectData: (project: GeoProject) => ProjectWorkspaceData;
  addSource: (
    project: GeoProject,
    item: Omit<PreviewKnowledgeSource, 'id' | 'version' | 'status' | 'approved_by' | 'updated_at'>
  ) => void;
  toggleSourceApproval: (project: GeoProject, sourceId: string) => void;
  addQuestions: (project: GeoProject, items: Omit<PreviewQuestion, 'id'>[]) => void;
  addManualObservation: (
    project: GeoProject,
    payload: { question_id: string; platform: '豆包' | 'DeepSeek' | 'Kimi'; answer_text: string; url: string }
  ) => void;
  retryObservation: (project: GeoProject, observationId: string) => void;
  createTask: (project: GeoProject, questionId: string, riskLevel?: 'p0' | 'p1') => PreviewWorkflowTask;
  advanceTaskToReview: (project: GeoProject, taskId: string) => PreviewDraft | null;
  updateDraftBody: (project: GeoProject, draftId: string, channel: ChannelType, nextBody: string) => void;
  saveDraftRevision: (project: GeoProject, draftId: string, channel: ChannelType) => void;
  approveDraft: (project: GeoProject, draftId: string) => void;
  addPublication: (project: GeoProject, draftId: string, channel: ChannelType, url: string) => void;
  focusedDraftId: string;
  setFocusedDraftId: (draftId: string) => void;
  notify: (msg: string) => void;
}

const GeoStoreContext = createContext<GeoStoreContextValue | null>(null);

export function GeoStoreProvider({
  notify,
  children,
}: {
  notify: (msg: string) => void;
  children: ReactNode;
}) {
  const [byProject, setByProject] = useState<Record<string, ProjectWorkspaceData>>({});
  const [focusedDraftId, setFocusedDraftId] = useState('');

  const ensureData = useCallback(
    (project: GeoProject, state: Record<string, ProjectWorkspaceData>): ProjectWorkspaceData => {
      if (state[project.id]) return state[project.id];
      const built = buildPreviewBundle(project);
      return {
        sources: built.sources,
        questions: built.questions,
        observations: built.observations,
        batches: built.batches,
        tasks: built.tasks,
        drafts: built.drafts,
      };
    },
    []
  );

  const getProjectData = useCallback(
    (project: GeoProject): ProjectWorkspaceData => ensureData(project, byProject),
    [byProject, ensureData]
  );

  const mutate = useCallback(
    (project: GeoProject, updater: (current: ProjectWorkspaceData) => ProjectWorkspaceData) => {
      setByProject((prev) => {
        const current = ensureData(project, prev);
        return { ...prev, [project.id]: updater(current) };
      });
    },
    [ensureData]
  );

  const addSource: GeoStoreContextValue['addSource'] = useCallback(
    (project, item) => {
      mutate(project, (cur) => ({
        ...cur,
        sources: [
          {
            ...item,
            id: `kbs-${Date.now()}`,
            version: 1,
            status: 'draft',
            approved_by: '待合规审核',
            updated_at: '刚刚录入',
          },
          ...cur.sources,
        ],
      }));
      notify('已新增医美事实草稿（待合规审核后可用于内容生成）。');
    },
    [mutate, notify]
  );

  const toggleSourceApproval = useCallback(
    (project: GeoProject, sourceId: string) => {
      let unlockedCount = 0;
      mutate(project, (cur) => {
        const nextSources = cur.sources.map((s): PreviewKnowledgeSource => {
          if (s.id !== sourceId) return s;
          if (s.status === 'draft') {
            return {
              ...s,
              status: 'approved',
              approved_by: '集团管理员（当前）',
              updated_at: '刚刚签发',
            };
          }
          return {
            ...s,
            status: 'draft',
            version: s.version + 1,
            approved_by: '已撤回重审',
            updated_at: '刚刚撤回',
          };
        });

        const boundaryApproved = nextSources.some(
          (s) => s.category === ('项目适用边界与禁忌症' as KnowledgeCategory) && s.status === 'approved'
        );

        const nextTasks = cur.tasks.map((t): PreviewWorkflowTask => {
          if (t.status === 'blocked_missing_facts' && boundaryApproved) {
            unlockedCount += 1;
            return {
              ...t,
              status: 'running',
              missing_facts: [],
              updated_at: '事实补齐 · 已自动解除阻断',
              steps: t.steps.map((st, idx) =>
                idx === 0
                  ? { ...st, status: 'done', summary: '已冻结刚审核通过的适用边界与禁忌症事实快照' }
                  : idx === 1
                    ? { ...st, status: 'current', summary: '事实已齐备，可点击“执行起草与合规检查”继续' }
                    : st
              ),
            };
          }
          return t;
        });

        return { ...cur, sources: nextSources, tasks: nextTasks };
      });
      notify(
        unlockedCount > 0
          ? `资料已审核通过，并自动解除了诊断优化中 ${unlockedCount} 个被阻断的任务！`
          : '事实资料审核状态已更新（跨页实时同步）。'
      );
    },
    [mutate, notify]
  );

  const addQuestions = useCallback(
    (project: GeoProject, items: Omit<PreviewQuestion, 'id'>[]) => {
      if (!items.length) return;
      mutate(project, (cur) => ({
        ...cur,
        questions: [
          ...items.map((item, idx) => ({ ...item, id: `q-${Date.now()}-${idx}` })),
          ...cur.questions,
        ],
      }));
      notify(`已添加 ${items.length} 条目标监测问题。`);
    },
    [mutate, notify]
  );

  const addManualObservation: GeoStoreContextValue['addManualObservation'] = useCallback(
    (project, payload) => {
      const brandHit =
        payload.answer_text.includes(project.brand_name) ||
        project.brand_aliases.some((a) => payload.answer_text.includes(a));
      const cited = Boolean(payload.url.trim());
      const nextObs: PreviewObservation = {
        id: `obs-manual-${Date.now()}`,
        batch_id: 'bat-3',
        question_id: payload.question_id,
        platform: payload.platform,
        capture_mode: 'manual_app',
        web_search_enabled: true,
        status: 'ok',
        mentioned: brandHit,
        cited,
        competitors_found: project.competitors.filter((c) => payload.answer_text.includes(c)),
        risk_level: brandHit ? 'none' : 'p1',
        inaccurate_flag: false,
        inaccurate_reason: brandHit ? '' : 'C 端真实回答未提及本品牌，已同步到优化队列。',
        answer_text: payload.answer_text.trim(),
        citations: cited
          ? [
              {
                domain: payload.url.replace(/^https?:\/\//, '').split('/')[0] || 'external',
                channel_label: 'C 端录入引用',
                url: payload.url.trim(),
                is_official: project.official_domains.some((d) => payload.url.includes(d)),
              },
            ]
          : [],
        created_at: '刚刚录入',
      };
      mutate(project, (cur) => ({
        ...cur,
        observations: [nextObs, ...cur.observations],
      }));
      notify('已录入 C 端真实回答，项目总览与效果报告指标已实时同步。');
    },
    [mutate, notify]
  );

  const retryObservation = useCallback(
    (project: GeoProject, observationId: string) => {
      mutate(project, (cur) => ({
        ...cur,
        observations: cur.observations.map((obs) =>
          obs.id !== observationId
            ? obs
            : {
                ...obs,
                status: 'ok',
                error_code: '',
                mentioned: true,
                cited: false,
                risk_level: 'p1',
                inaccurate_reason: '重试采样成功：已提及品牌，但尚未提供官方信源引用。',
                answer_text: `重试采集完成（预览）：${project.brand_name}在${project.city || '本地'}开展常规光电评估，价格需按方案与发数面诊确认，建议现场核验仪器授权。`,
                created_at: '刚刚重试成功',
              }
        ),
      }));
      notify('单条失败样本重试完成，已纳入有效样本分母并同步更新总览与报告。');
    },
    [mutate, notify]
  );

  const createTask = useCallback(
    (project: GeoProject, questionId: string, riskLevel: 'p0' | 'p1' = 'p1'): PreviewWorkflowTask => {
      const current = getProjectData(project);
      const q = current.questions.find((item) => item.id === questionId);
      const approvedSources = current.sources.filter(
        (s) => s.status === 'approved' || s.status === 'expiring_soon'
      );
      const task: PreviewWorkflowTask = {
        id: `tsk-${Date.now()}`,
        question_id: questionId,
        question_text: q?.text || '新增优化目标问题',
        risk_level: riskLevel,
        issue_type: riskLevel === 'p0' ? 'P0 高危误述纠偏' : 'P1 覆盖缺口补齐',
        status: approvedSources.length ? 'running' : 'blocked_missing_facts',
        missing_facts: approvedSources.length ? [] : ['当前项目缺少已审核通过的医美事实资料'],
        updated_at: '刚刚创建',
        steps: [
          {
            agent: 'GroundingAgent',
            label: '1. 事实锚定',
            status: approvedSources.length ? 'done' : 'blocked',
            summary: approvedSources.length
              ? `已冻结 ${approvedSources.length} 份已审核医美事实快照`
              : '未找到已审核事实，强制阻断',
          },
          {
            agent: 'DiagnosisAgent',
            label: '2. 回答诊断',
            status: approvedSources.length ? 'current' : 'pending',
            summary: approvedSources.length ? '已就绪，点击“推进生成审校稿”继续' : '待补资料',
          },
          { agent: 'ContentAgent', label: '3. 四层起草', status: 'pending', summary: '待执行' },
          { agent: 'ComplianceAgent', label: '4. 医美护栏', status: 'pending', summary: '待执行' },
          { agent: 'HumanReview', label: '5. 人工签发', status: 'pending', summary: '待执行' },
        ],
      };
      mutate(project, (cur) => ({ ...cur, tasks: [task, ...cur.tasks] }));
      notify('已创建优化任务。');
      return task;
    },
    [getProjectData, mutate, notify]
  );

  const advanceTaskToReview = useCallback(
    (project: GeoProject, taskId: string): PreviewDraft | null => {
      const cur = getProjectData(project);
      const task = cur.tasks.find((t) => t.id === taskId);
      if (!task || task.status === 'blocked_missing_facts') return null;

      const approved = cur.sources.filter(
        (s) => s.status === 'approved' || s.status === 'expiring_soon'
      );
      const newDraft: PreviewDraft = {
        id: `drf-${Date.now()}`,
        question_id: task.question_id,
        title: `${project.clinic_name || project.brand_name} · ${task.question_text.slice(0, 22)}客观指南`,
        template_label: '术式/仪器客观横评矩阵 (Layer 3)',
        status: 'in_review',
        revision: 1,
        channel_bodies: {
          official_web: `# ${task.question_text}\n\n## 一、客观对比矩阵（基于已审核事实）\n| 对比维度 | 热玛吉五代 | 超声炮 |\n|---|---|---|\n| 能量原理 | 单极射频 | 聚焦超声 |\n| 常见评估关注点 | 皮肤紧致度评估 | 筋膜层轮廓评估 |\n| 敏感肌前提 | 需先由执业医师评估皮肤屏障状态 | 活动性皮炎/过敏期不适合操作 |\n\n## 二、适用边界与禁忌\n- 孕期哺乳期、体内植入心脏起搏器、治疗区存在活动性皮肤感染者不建议操作。\n- 所有方案与恢复期存在个体差异，以面诊评估为准。`,
          wechat_oa: `【${project.city || ''}院区科普】针对“${task.question_text}”，本文从能量原理、适用边界与禁忌症三个维度做了客观梳理，建议敏感肌先做皮肤屏障面诊评估。`,
          zhihu: `回答“${task.question_text}”先说结论：两者能量原理不同，没有谁绝对更好，关键看皮肤松弛层次与屏障耐受度，活动性敏感期不建议直接操作强能量光电。`,
          douyin_toutiao: `【60 秒医生科普口播 Brief】\n- 开头：总有人问热玛吉和超声炮怎么选，别听营销词，看懂适用边界就行。\n- 中段：射频侧重真皮紧致，聚焦超声侧重层次支撑；敏感肌必须先面诊评估屏障。\n- 结尾：正规机构先验真，个体方案听医生。`,
        },
        source_snapshots: approved.slice(0, 3).map((s) => ({
          title: s.title,
          version: s.version,
          category: s.category,
          excerpt: s.content_text,
        })),
        publications: [],
        audit_trail: [
          { actor: 'ContentAgent (Strong档)', action: `基于 ${approved.length} 份已审核事实起草 v1`, time: '刚刚' },
          { actor: 'ComplianceAgent (本地红线规则)', action: '0 拦截通过，已转入人工审校台', time: '刚刚' },
        ],
      };

      mutate(project, (state) => ({
        ...state,
        drafts: [newDraft, ...state.drafts],
        tasks: state.tasks.map((t) =>
          t.id !== taskId
            ? t
            : {
                ...t,
                status: 'awaiting_review',
                draft_id: newDraft.id,
                updated_at: '刚刚完成起草与护栏检查',
                steps: [
                  t.steps[0],
                  { agent: 'DiagnosisAgent', label: '2. 回答诊断', status: 'done', summary: '已完成多平台回答差距分析', tokens: 540 },
                  { agent: 'ContentAgent', label: '3. 四层起草', status: 'done', summary: '已按 Layer 3 模板生成 4 渠道合规稿件', tokens: 1620 },
                  { agent: 'ComplianceAgent', label: '4. 医美护栏', status: 'done', summary: '红线词 0 命中 · 隐私脱敏 0 命中' },
                  { agent: 'HumanReview', label: '5. 人工签发', status: 'current', summary: '已生成草稿，待合规员终审签发' },
                ],
              }
        ),
      }));
      setFocusedDraftId(newDraft.id);
      notify('任务已推进至“待人工终审”，新合规草稿已同步到内容管理台！');
      return newDraft;
    },
    [getProjectData, mutate, notify]
  );

  const updateDraftBody = useCallback(
    (project: GeoProject, draftId: string, channel: ChannelType, nextBody: string) => {
      mutate(project, (cur) => ({
        ...cur,
        drafts: cur.drafts.map((d) =>
          d.id !== draftId
            ? d
            : { ...d, channel_bodies: { ...d.channel_bodies, [channel]: nextBody } }
        ),
      }));
    },
    [mutate]
  );

  const saveDraftRevision = useCallback(
    (project: GeoProject, draftId: string, channel: ChannelType) => {
      mutate(project, (cur) => ({
        ...cur,
        drafts: cur.drafts.map((d) =>
          d.id !== draftId
            ? d
            : {
                ...d,
                revision: d.revision + 1,
                status: 'in_review',
                previous_bodies: {
                  ...d.previous_bodies,
                  [channel]: d.previous_bodies?.[channel] || d.channel_bodies[channel],
                },
                audit_trail: [
                  ...d.audit_trail,
                  { actor: '当前审校员', action: `保存修订版本 v${d.revision + 1}`, time: '刚刚' },
                ],
              }
        ),
      }));
      notify('已保存为新修订版本（历史版本快照已保留，可查看 Diff）。');
    },
    [mutate, notify]
  );

  const approveDraft = useCallback(
    (project: GeoProject, draftId: string) => {
      mutate(project, (cur) => ({
        ...cur,
        drafts: cur.drafts.map((d) =>
          d.id !== draftId
            ? d
            : {
                ...d,
                status: 'approved',
                audit_trail: [
                  ...d.audit_trail,
                  { actor: '当前审校员', action: '通过医美合规红线校验并终审签发', time: '刚刚' },
                ],
              }
        ),
        tasks: cur.tasks.map((t) =>
          t.draft_id !== draftId
            ? t
            : {
                ...t,
                steps: t.steps.map((st, idx) =>
                  idx === 4 ? { ...st, status: 'done', summary: '已通过合规终审签发' } : st
                ),
              }
        ),
      }));
      notify('内容已终审签发！总览待审核计数与审计留痕已同步更新。');
    },
    [mutate, notify]
  );

  const addPublication = useCallback(
    (project: GeoProject, draftId: string, channel: ChannelType, url: string) => {
      mutate(project, (cur) => ({
        ...cur,
        drafts: cur.drafts.map((d) =>
          d.id !== draftId
            ? d
            : {
                ...d,
                status: 'published',
                publications: [
                  ...d.publications,
                  { id: `pub-${Date.now()}`, channel, url: url.trim(), published_at: '刚刚登记' },
                ],
              }
        ),
      }));
      notify('已登记外部发布 URL（待下一复测周期核验外部收录变化）。');
    },
    [mutate, notify]
  );

  return (
    <GeoStoreContext.Provider
      value={{
        getProjectData,
        addSource,
        toggleSourceApproval,
        addQuestions,
        addManualObservation,
        retryObservation,
        createTask,
        advanceTaskToReview,
        updateDraftBody,
        saveDraftRevision,
        approveDraft,
        addPublication,
        focusedDraftId,
        setFocusedDraftId,
        notify,
      }}
    >
      {children}
    </GeoStoreContext.Provider>
  );
}

export function useGeoStore() {
  const ctx = useContext(GeoStoreContext);
  if (!ctx) throw new Error('useGeoStore must be used inside GeoStoreProvider');
  return ctx;
}
