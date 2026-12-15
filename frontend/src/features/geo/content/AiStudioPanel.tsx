import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  BookOpenText,
  Check,
  Copy,
  Database,
  Eraser,
  FileCheck2,
  FileWarning,
  Loader2,
  PanelRightClose,
  PanelRightOpen,
  Plus,
  RefreshCw,
  Save,
  ScanText,
  SlidersHorizontal,
  Sparkles,
  Undo2,
  Wand2,
  X,
} from 'lucide-react';
import { api } from '../../../api/client';
import type {
  GeoObservationItem,
  GeoProject,
  GeoQuestionItem,
  KnowledgeSourceItem,
  WorkflowDraftItem,
} from '../../../api/types';
import { useGeoStore } from '../../../shared/geoStore';
import ComplianceInspector from './compliance/ComplianceInspector';
import {
  analyzeCompliance,
  applyAllFixes,
  applyFinding,
  lineDiff,
  type Finding,
} from './compliance/complianceEngine';
import {
  CHANNEL_ECOSYSTEM_GROUPS,
  STUDIO_CHANNELS,
  findStudioChannel,
  type StudioChannel,
} from './compliance/channels';
import HighlightEditor, { type HighlightEditorHandle } from './compliance/HighlightEditor';
import StudioConfigDrawer, { STUDIO_CHANNEL_ICONS } from './studio/StudioConfigDrawer';
import StudioMarkdownPreview from './studio/StudioMarkdownPreview';
import FactVerificationTab from './studio/FactVerificationTab';
import './compliance/compliance.css';
import './studio/studio.css';

const SAMPLE_RISKY_COPY = `# 热玛吉五代，顶级抗衰首选

我们的热玛吉五代100%安全，零风险、零恢复期，效果永久有效！
98%的患者见证真实案例，限时免费体验，术前术后对比一目了然。

预约电话：13812345678`;

interface StudioVariantTab {
  channelId: string;
  body: string;
  draftId: string | null;
  savedBody: string | null;
  revision: number | null;
  sourceSnapshots?: {
    title: string;
    category: string;
    version: number;
    approval_number?: string;
    excerpt: string;
  }[];
}

interface PendingDiffState {
  label: string;
  before: string;
  after: string;
  replacedCount: number;
}

interface StoredStudioState {
  topic: string;
  pickedQuestionId: string;
  activeChannelId: string;
  variants: { channelId: string; body: string }[];
  savedAt: string;
}

function storageKey(projectId: string) {
  return `zhimei_geo_studio_autosave_v2:${projectId}`;
}

function buildStructurePreview(
  project: GeoProject,
  topic: string,
  channel: StudioChannel,
  selectedFacts: KnowledgeSourceItem[]
): string {
  const t = topic.trim() || `${project.brand_name} 医美科普指南`;
  const city = project.city || '本地';
  const factLines = selectedFacts
    .map((f, i) => `[${i + 1}] **${f.title}**（${f.category} · v${f.current_version}）：${f.content_text}`)
    .join('\n\n');
  const doctor = project.doctor_names?.[0] || '主诊医师';
  const disclaimer =
    '本文仅基于机构已审核公示资料作客观科普，不构成个体诊疗承诺；具体方案与恢复周期须经执业医师面诊评估确定。';

  if (channel.id === 'doctor_video') {
    return `## 60 秒医生口播分镜与字幕脚本（${doctor}）\n\n- **0-10s 开场**：很多求美者在问「${t}」，关键是到院现场核验，而不是只看宣传。\n- **10-40s 权威事实与字幕要点**：结合本院公示资质说明如下：\n\n${factLines}\n\n- **40-60s 面诊提示**：医疗美容存在个体差异，建议预约执业医师面诊评估适用边界后再决定。\n\n> ${disclaimer}`;
  }
  if (channel.id === 'xiaohongshu') {
    return `# ${t}｜${city}医美避坑核验清单\n\n面诊前先存下这几条正规核验标准：\n\n${factLines}\n\n**面诊必问 3 件事**\n1. 是否支持当场扫码核验设备机身与一次性治疗探头？\n2. 操作医师是否具备对应执业资格与主诊备案？\n3. 自身皮肤状态是否存在禁忌症？\n\n> ${disclaimer}`;
  }
  if (channel.id === 'zhihu') {
    return `# 如何客观评估「${t}」？\n\n> 适配渠道：${channel.label} ｜ 绑定事实：${selectedFacts.length} 份已审核权威档案\n\n先给结论：核验正规医疗美容机构与项目，核心看**卫健登记科目、设备官方验真记录、医师执业资质与适用边界**四项客观凭证。\n\n## 一、可公开核验的核心依据\n\n${factLines}\n\n## 二、常见误区与风险边界\n1. 不轻信绝对化效果承诺，光电/手术类项目效果与恢复周期存在个体差异；\n2. 术前应主动告知过敏史、用药史及孕期/电子植入物情况。\n\n> ${disclaimer}`;
  }
  if (channel.id === 'toutiao' || channel.id === 'open_news' || channel.id === 'press_release') {
    return `# ${t}：${city}正规医疗美容核验要点一览\n\n> 适配渠道：${channel.label}（${channel.aiHint}） ｜ 依据：${selectedFacts.length} 份已审核公示资料\n\n## 核心要点\n\n${factLines}\n\n## 机构核验 3 步流程\n1. **查执业许可**：在卫健部门公开渠道核对机构全称与核准诊疗科目；\n2. **查设备验真**：到院当场扫描仪器机身与耗材二维码确认官方授权；\n3. **查个体边界**：经注册执业医师面诊排查禁忌症后再确定方案。\n\n> ${disclaimer}`;
  }
  if (channel.id === 'medical_portal') {
    return `# ${t}（临床科普与核验参考）\n\n> 适配渠道：${channel.label} ｜ 绑定事实：${selectedFacts.length} 份已审核权威档案\n\n## 一、资质与临床规范依据\n\n${factLines}\n\n## 二、适应症与禁忌评估提示\n1. 医疗美容操作需在具备相应诊疗科目的合规医疗机构内开展；\n2. 术前评估应覆盖皮肤状态、既往治疗史、药物过敏史及禁忌人群筛查；\n3. 术后护理及恢复周期因个体代谢与皮肤屏障差异而有所不同。\n\n> ${disclaimer}`;
  }
  return `# ${t}\n\n> 适配渠道：${channel.label} ｜ 绑定事实：${selectedFacts.length} 份已审核权威档案\n\n## 一、核心事实与资质核验依据\n\n${factLines}\n\n## 二、面诊前核验建议（FAQ）\n1. **查机构资质**：通过卫健部门公开渠道核验《医疗机构执业许可证》名称与许可范围；\n2. **查设备探头**：到院现场扫描机身与耗材探头二维码，确认信息一致；\n3. **查适用边界**：主动向执业医师说明过敏史、用药史及孕期/植入物情况。\n\n> ${disclaimer}`;
}

export default function AiStudioPanel({
  project,
  onDraftCreated,
}: {
  project: GeoProject;
  onDraftCreated: (draftId: string) => void;
}) {
  const { notify } = useGeoStore();
  const editorRef = useRef<HighlightEditorHandle>(null);

  const [facts, setFacts] = useState<KnowledgeSourceItem[]>([]);
  const [questions, setQuestions] = useState<GeoQuestionItem[]>([]);
  const [recentDrafts, setRecentDrafts] = useState<WorkflowDraftItem[]>([]);
  const [loadingRefs, setLoadingRefs] = useState(true);
  const [loadError, setLoadError] = useState('');

  const [pickedFactIds, setPickedFactIds] = useState<string[]>([]);
  const [pickedQuestionId, setPickedQuestionId] = useState('');
  const [topic, setTopic] = useState(
    `${project.city || ''}${project.brand_name || ''} 医美项目如何核验机构与设备资质？`
  );
  const [questionObs, setQuestionObs] = useState<GeoObservationItem[]>([]);
  const [loadingObs, setLoadingObs] = useState(false);

  const [variants, setVariants] = useState<StudioVariantTab[]>([
    { channelId: 'official_web', body: '', draftId: null, savedBody: null, revision: null },
  ]);
  const [activeChannelId, setActiveChannelId] = useState('official_web');
  const [viewMode, setViewMode] = useState<'edit' | 'preview'>('edit');
  const [inspectorOpen, setInspectorOpen] = useState(true);
  const [inspectorTab, setInspectorTab] = useState<'compliance' | 'facts'>('compliance');
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [deriveMenuOpen, setDeriveMenuOpen] = useState(false);
  const [draftsMenuOpen, setDraftsMenuOpen] = useState(false);

  const [generatingReal, setGeneratingReal] = useState(false);
  const [savingRevision, setSavingRevision] = useState(false);
  const [activeFindingId, setActiveFindingId] = useState<string | null>(null);
  const [pendingDiff, setPendingDiff] = useState<PendingDiffState | null>(null);
  const [undoStack, setUndoStack] = useState<string[]>([]);
  const [copied, setCopied] = useState(false);
  const [autosaveTime, setAutosaveTime] = useState('');
  const [backendScan, setBackendScan] = useState<{
    status: 'idle' | 'scanning' | 'passed' | 'blocked' | 'error';
    blockCount?: number;
    message?: string;
  }>({ status: 'idle' });

  const loadWorkspaceRefs = useCallback(async () => {
    setLoadingRefs(true);
    setLoadError('');
    try {
      const [kbRes, qRes, dRes] = await Promise.all([
        api.listKnowledgeSources(project.id),
        api.listQuestions(project.id),
        api.listWorkflowDrafts(project.id).catch(() => [] as WorkflowDraftItem[]),
      ]);
      const approved = kbRes.items.filter((s) => s.status === 'approved');
      setFacts(approved);
      setPickedFactIds(approved.map((s) => s.id));
      setQuestions(qRes);
      setRecentDrafts(dRes);

      // Restore local autosave for this project if present
      let restored = false;
      try {
        const raw = localStorage.getItem(storageKey(project.id));
        if (raw) {
          const parsed = JSON.parse(raw) as StoredStudioState;
          if (parsed && Array.isArray(parsed.variants) && parsed.variants.length > 0) {
            setVariants(
              parsed.variants.map((v) => ({
                channelId: v.channelId,
                body: v.body || '',
                draftId: null,
                savedBody: null,
                revision: null,
              }))
            );
            setActiveChannelId(parsed.activeChannelId || parsed.variants[0].channelId);
            if (parsed.topic) setTopic(parsed.topic);
            if (parsed.pickedQuestionId && qRes.some((q) => q.id === parsed.pickedQuestionId)) {
              setPickedQuestionId(parsed.pickedQuestionId);
            } else if (qRes[0]) {
              setPickedQuestionId(qRes[0].id);
            }
            if (parsed.savedAt) setAutosaveTime(parsed.savedAt);
            restored = true;
          }
        }
      } catch {
        // Ignore broken local storage payload
      }

      if (!restored) {
        setVariants([
          { channelId: 'official_web', body: '', draftId: null, savedBody: null, revision: null },
        ]);
        setActiveChannelId('official_web');
        setTopic(`${project.city || ''}${project.brand_name || ''} 医美项目如何核验机构与设备资质？`);
        setPickedQuestionId(qRes[0]?.id || '');
        setAutosaveTime('');
      }
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : '加载事实库或监测问题失败，请检查后端连接。');
    } finally {
      setLoadingRefs(false);
    }
  }, [project.id, project.city, project.brand_name]);

  useEffect(() => {
    void loadWorkspaceRefs();
  }, [loadWorkspaceRefs]);

  // Fetch real monitoring observations for the selected question
  useEffect(() => {
    if (!pickedQuestionId) {
      setQuestionObs([]);
      return;
    }
    let active = true;
    setLoadingObs(true);
    api
      .listQuestionObservations(project.id, pickedQuestionId, 20)
      .then((rows) => {
        if (active) setQuestionObs(rows);
      })
      .catch(() => {
        if (active) setQuestionObs([]);
      })
      .finally(() => {
        if (active) setLoadingObs(false);
      });
    return () => {
      active = false;
    };
  }, [project.id, pickedQuestionId]);

  const activeVariant =
    variants.find((v) => v.channelId === activeChannelId) || variants[0];
  const draftText = activeVariant?.body || '';
  const activeChannel = findStudioChannel(activeVariant?.channelId || 'official_web');
  const selectedFacts = useMemo(
    () => facts.filter((f) => pickedFactIds.includes(f.id)),
    [facts, pickedFactIds]
  );

  // Persist local autosave on text / topic / tab changes
  useEffect(() => {
    if (loadingRefs) return;
    const hasAnyContent = variants.some((v) => v.body.trim().length > 0);
    if (!hasAnyContent) return;
    const timer = window.setTimeout(() => {
      try {
        const now = new Date();
        const hh = String(now.getHours()).padStart(2, '0');
        const mm = String(now.getMinutes()).padStart(2, '0');
        const savedAt = `${hh}:${mm}`;
        const payload: StoredStudioState = {
          topic,
          pickedQuestionId,
          activeChannelId,
          variants: variants.map((v) => ({ channelId: v.channelId, body: v.body })),
          savedAt,
        };
        localStorage.setItem(storageKey(project.id), JSON.stringify(payload));
        setAutosaveTime(savedAt);
      } catch {
        // Ignore quota errors
      }
    }, 600);
    return () => window.clearTimeout(timer);
  }, [loadingRefs, project.id, topic, pickedQuestionId, activeChannelId, variants]);

  // Local real-time compliance analysis (for instant editor wavy underlines)
  const effectiveFactCount =
    activeVariant?.sourceSnapshots && activeVariant.sourceSnapshots.length > 0
      ? activeVariant.sourceSnapshots.length
      : selectedFacts.length;

  const analysis = useMemo(
    () => analyzeCompliance(draftText, { boundFactCount: effectiveFactCount }),
    [draftText, effectiveFactCount]
  );

  // Debounced real backend guardrail scan
  useEffect(() => {
    if (!draftText.trim()) {
      setBackendScan({ status: 'idle' });
      return;
    }
    let cancelled = false;
    setBackendScan({ status: 'scanning' });
    const timer = window.setTimeout(() => {
      api
        .complianceTryScan(project.id, draftText)
        .then((res) => {
          if (cancelled) return;
          setBackendScan(
            res.passed
              ? { status: 'passed', blockCount: 0 }
              : { status: 'blocked', blockCount: res.block_count }
          );
        })
        .catch(() => {
          if (cancelled) return;
          setBackendScan({
            status: 'error',
            message: '后端护栏复核暂不可达（当前仅本地扫描）',
          });
        });
    }, 550);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [project.id, draftText]);

  const updateActiveBody = (nextBody: string, pushUndo = false) => {
    if (pushUndo && nextBody !== draftText) {
      setUndoStack((prev) => [...prev.slice(-19), draftText]);
    }
    setVariants((prev) =>
      prev.map((v) => (v.channelId === activeVariant.channelId ? { ...v, body: nextBody } : v))
    );
  };

  const handleUndo = () => {
    if (undoStack.length === 0) return;
    const prevBody = undoStack[undoStack.length - 1];
    setUndoStack((prev) => prev.slice(0, -1));
    setPendingDiff(null);
    updateActiveBody(prevBody, false);
    notify('已撤销上一次画布修改。');
  };

  const handleSelectChannel = (chId: string) => {
    setVariants((prev) => {
      if (prev.some((v) => v.channelId === chId)) return prev;
      // Replace untouched empty single tab, otherwise add/select tab
      if (prev.length === 1 && !prev[0].body.trim() && !prev[0].draftId) {
        return [{ ...prev[0], channelId: chId }];
      }
      return [...prev, { channelId: chId, body: '', draftId: null, savedBody: null, revision: null }];
    });
    setActiveChannelId(chId);
    setPendingDiff(null);
  };

  const handleDeriveChannel = (chId: string) => {
    setDeriveMenuOpen(false);
    const ch = findStudioChannel(chId);
    const exists = variants.some((v) => v.channelId === chId);
    if (!exists) {
      const prefilled =
        selectedFacts.length > 0 ? buildStructurePreview(project, topic, ch, selectedFacts) : '';
      setVariants((prev) => [
        ...prev,
        { channelId: chId, body: prefilled, draftId: null, savedBody: null, revision: null },
      ]);
      notify(`已新增「${ch.short}」渠道画布（复用当前 ${selectedFacts.length} 份已审事实）。`);
    }
    setActiveChannelId(chId);
    setPendingDiff(null);
  };

  const handleCloseVariant = (chId: string) => {
    if (variants.length <= 1) return;
    const remaining = variants.filter((v) => v.channelId !== chId);
    setVariants(remaining);
    if (activeChannelId === chId) {
      setActiveChannelId(remaining[0].channelId);
    }
    setPendingDiff(null);
  };

  const handleGeneratePreview = () => {
    if (selectedFacts.length === 0) {
      notify('合规红线：请先点上方「修改配置」勾选至少 1 份已审核事实。');
      setDrawerOpen(true);
      return;
    }
    const body = buildStructurePreview(project, topic, activeChannel, selectedFacts);
    setPendingDiff(null);
    setViewMode('edit');
    updateActiveBody(body, Boolean(draftText.trim()));
    notify(`已基于 ${selectedFacts.length} 份已审事实在画布生成「${activeChannel.label}」结构预览。`);
  };

  const handleRunRealModelDraft = async () => {
    if (selectedFacts.length === 0) {
      notify('请先勾选至少 1 份已审核权威事实，再调用模型起草。');
      setDrawerOpen(true);
      return;
    }
    if (!pickedQuestionId) {
      notify('当前后端起草需关联 1 条已入库监测问题，请在「修改配置」中选择。');
      setDrawerOpen(true);
      return;
    }
    setGeneratingReal(true);
    setPendingDiff(null);
    setViewMode('edit');
    try {
      const task = await api.createWorkflowTask(project.id, {
        question_id: pickedQuestionId,
        template_type: activeChannel.templateType,
        channel: activeChannel.backendChannel,
      });
      const res = await api.runWorkflowTask(project.id, task.id, {
        template_type: activeChannel.templateType,
        channel: activeChannel.backendChannel,
      });
      const created = res.draft;
      setUndoStack((prev) => (draftText.trim() ? [...prev.slice(-19), draftText] : prev));
      setVariants((prev) =>
        prev.map((v) =>
          v.channelId === activeVariant.channelId
            ? {
                ...v,
                body: created.body_md,
                draftId: created.id,
                savedBody: created.body_md,
                revision: created.current_revision,
                sourceSnapshots: created.source_snapshots,
              }
            : v
        )
      );
      setRecentDrafts((prev) => [created, ...prev.filter((d) => d.id !== created.id)]);
      notify(`模型已起草并落库 v${created.current_revision}，留在画布精修，满意后再点「送交终审」。`);
    } catch (err) {
      notify(err instanceof Error ? err.message : '调用模型网关失败');
    } finally {
      setGeneratingReal(false);
    }
  };

  const handleLoadRecentDraft = (d: WorkflowDraftItem) => {
    setDraftsMenuOpen(false);
    const ch = findStudioChannel(d.channel);
    setVariants((prev) => {
      const nextTab: StudioVariantTab = {
        channelId: ch.id,
        body: d.body_md,
        draftId: d.id,
        savedBody: d.body_md,
        revision: d.current_revision,
        sourceSnapshots: d.source_snapshots,
      };
      const exists = prev.some((v) => v.channelId === ch.id);
      return exists ? prev.map((v) => (v.channelId === ch.id ? nextTab : v)) : [...prev, nextTab];
    });
    setActiveChannelId(ch.id);
    setTopic(d.title);
    if (d.question_id) setPickedQuestionId(d.question_id);
    setPendingDiff(null);
    setUndoStack([]);
    setViewMode('edit');
    notify(`已载入草稿「${d.title}」（v${d.current_revision}）到大画布。`);
  };

  const handleSaveRevision = async (): Promise<WorkflowDraftItem | null> => {
    if (!activeVariant.draftId) {
      notify('当前为画布本地草稿（已自动暂存浏览器）；如需进入后端版本链，请先点击「AI 起草正文」入库。');
      return null;
    }
    if (!draftText.trim()) return null;
    setSavingRevision(true);
    try {
      const updated = await api.createDraftRevision(project.id, activeVariant.draftId, {
        body_md: draftText,
        channel: activeChannel.backendChannel,
      });
      setVariants((prev) =>
        prev.map((v) =>
          v.channelId === activeVariant.channelId
            ? {
                ...v,
                body: updated.body_md,
                savedBody: updated.body_md,
                revision: updated.current_revision,
                sourceSnapshots: updated.source_snapshots,
              }
            : v
        )
      );
      setRecentDrafts((prev) => prev.map((d) => (d.id === updated.id ? updated : d)));
      notify(`已保存不可变修订版 v${updated.current_revision}。`);
      return updated;
    } catch (err) {
      notify(err instanceof Error ? err.message : '保存修订版失败');
      return null;
    } finally {
      setSavingRevision(false);
    }
  };

  const handleSendToReview = async () => {
    if (!activeVariant.draftId) {
      notify('当前画布尚未绑定后端草稿；请先点「AI 起草正文」入库，或从右上角「最近草稿」载入后送审。');
      return;
    }
    const isDirty = activeVariant.savedBody !== null && draftText !== activeVariant.savedBody;
    if (isDirty) {
      const saved = await handleSaveRevision();
      if (!saved) return;
    }
    onDraftCreated(activeVariant.draftId);
  };

  const handleSelectFinding = (f: Finding) => {
    setViewMode('edit');
    setActiveFindingId(f.id);
    window.requestAnimationFrame(() => {
      editorRef.current?.focusRange(f.start, f.end);
    });
  };

  const handlePreviewOneFix = (f: Finding) => {
    const next = applyFinding(draftText, f);
    if (next === draftText) return;
    setPendingDiff({
      label: `规则改写预览：将「${f.matched}」${f.suggestion ? `改为「${f.suggestion}」` : '删除'}`,
      before: draftText,
      after: next,
      replacedCount: 1,
    });
    setActiveFindingId(null);
  };

  const handlePreviewAllFixes = () => {
    const { text, replaced } = applyAllFixes(draftText);
    if (!replaced || text === draftText) {
      notify('没有可自动规则改写的红线表述，请手工调整。');
      return;
    }
    setPendingDiff({
      label: `批量规则改写预览（${replaced} 处红线，请核对语义后采纳；后续将接后端 AI 语义改写）`,
      before: draftText,
      after: text,
      replacedCount: replaced,
    });
  };

  const handleAcceptDiff = () => {
    if (!pendingDiff) return;
    updateActiveBody(pendingDiff.after, true);
    notify(`已采纳 ${pendingDiff.replacedCount} 处改写，可随时点击「撤销」恢复。`);
    setPendingDiff(null);
  };

  const handleCopy = () => {
    navigator.clipboard?.writeText(draftText).catch(() => {});
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  const handleClearCanvas = () => {
    if (!draftText) return;
    setPendingDiff(null);
    updateActiveBody('', true);
    try {
      localStorage.removeItem(storageKey(project.id));
      setAutosaveTime('');
    } catch {
      // ignore
    }
  };

  const canReal = !generatingReal && selectedFacts.length > 0 && !!pickedQuestionId;
  const isDirtyPersisted =
    Boolean(activeVariant.draftId) &&
    activeVariant.savedBody !== null &&
    draftText !== activeVariant.savedBody;

  const diffPreviewLines = useMemo(() => {
    if (!pendingDiff) return [];
    return lineDiff(pendingDiff.before, pendingDiff.after).filter((l) => l.type !== 'same');
  }, [pendingDiff]);

  const obsBadgeSummary = useMemo(() => {
    const ok = questionObs.filter((o) => o.status === 'ok');
    if (ok.length === 0) return null;
    const p0 = ok.some((o) => o.risk_level === 'p0');
    const missed = ok.some((o) => !o.mentioned);
    if (p0) return { label: '含 P0 误述', tone: 'danger' as const };
    if (missed) return { label: '存在未提及平台', tone: 'warn' as const };
    return { label: '已有监测基线', tone: 'good' as const };
  }, [questionObs]);

  const availableDeriveChannels = STUDIO_CHANNELS.filter(
    (c) => !variants.some((v) => v.channelId === c.id)
  );

  return (
    <div className="cp-root studio is-workspace st-root">
      {/* 极简单行页头：把纵向空间全部让给下方大画布 */}
      <header className="cp-page-head st-page-head">
        <div className="st-title-inline">
          <h2>AI 合规创作台</h2>
          <span className="cp-dim">宽屏大画布 · 基于已审事实起草，边写边扫医疗广告红线</span>
        </div>

        <div className="st-head-actions">
          <span className={`cp-pill ${facts.length > 0 ? 'good' : 'warn'}`}>
            <Database size={12} />
            {facts.length} 份已审事实
          </span>

          {autosaveTime && <span className="cp-dim st-autosave-tag">已暂存 {autosaveTime}</span>}

          {/* 最近草稿快捷下拉 */}
          <div className="st-popover-anchor">
            <button
              type="button"
              className="cp-btn"
              onClick={() => {
                setDraftsMenuOpen((v) => !v);
                setDeriveMenuOpen(false);
              }}
            >
              最近草稿 ({recentDrafts.length})
            </button>
            {draftsMenuOpen && (
              <div className="st-dropdown-menu" role="menu">
                <div className="st-dropdown-head">
                  <strong>已入库草稿</strong>
                  <button type="button" className="cp-btn ghost icon" onClick={() => setDraftsMenuOpen(false)}>
                    <X size={13} />
                  </button>
                </div>
                {recentDrafts.length === 0 ? (
                  <div className="cp-empty">暂无已入库草稿，点击画布「AI 起草正文」即可生成。</div>
                ) : (
                  <div className="st-dropdown-list cp-scroll">
                    {recentDrafts.slice(0, 12).map((d) => (
                      <button
                        key={d.id}
                        type="button"
                        className="st-dropdown-item"
                        onClick={() => handleLoadRecentDraft(d)}
                      >
                        <strong>{d.title}</strong>
                        <span className="cp-dim">
                          {findStudioChannel(d.channel).short} · v{d.current_revision} · {d.status}
                        </span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>

          <button
            type="button"
            className="cp-btn"
            title={inspectorOpen ? '收起右侧双检栏，画布拉满 100%' : '展开右侧双检栏'}
            onClick={() => setInspectorOpen((v) => !v)}
          >
            {inspectorOpen ? <PanelRightClose size={14} /> : <PanelRightOpen size={14} />}
            {inspectorOpen ? '画布全宽' : '展开双检'}
          </button>
        </div>
      </header>

      {loadError && (
        <div className="cp-callout danger st-error-bar">
          <AlertCircle size={15} />
          <span style={{ flex: 1 }}>{loadError}</span>
          <button type="button" className="cp-btn sm" onClick={() => void loadWorkspaceRefs()}>
            <RefreshCw size={12} />
            重试
          </button>
        </div>
      )}

      {/* 方案 A 双栏主舞台：75% 超大主角画布（收起右栏即 100%）+ 25% 极简双检 */}
      <div className={`st-stage ${inspectorOpen ? '' : 'canvas-full'}`}>
        {/* ── 超大主角画布 ── */}
        <section className="cp-panel cp-canvas st-hero-canvas" aria-label="内容创作大画布">
          {/* 行 1：极薄配置摘要条（点开滑出抽屉，平时完全不占左侧面积） */}
          <div className="st-config-strip">
            <div className="st-config-summary">
              <span className="st-strip-label">选题</span>
              <strong className="st-strip-topic" title={topic}>
                {topic.trim() || '未填写选题'}
              </strong>
              <span className="st-strip-sep">｜</span>
              <span className="st-strip-item">
                {activeChannel.label}
                <em>{activeChannel.aiHint}</em>
              </span>
              <span className="st-strip-sep">｜</span>
              <span className="st-strip-item">
                已绑 <b>{selectedFacts.length}</b>/{facts.length} 份事实
              </span>
              {obsBadgeSummary && (
                <span className={`cp-tag ${obsBadgeSummary.tone}`}>{obsBadgeSummary.label}</span>
              )}
              {activeVariant.draftId && (
                <span className="cp-tag good">
                  已入库 v{activeVariant.revision}
                  {isDirtyPersisted ? ' · 有未保存修改' : ''}
                </span>
              )}
            </div>
            <button
              type="button"
              className="cp-btn st-config-trigger"
              onClick={() => setDrawerOpen(true)}
            >
              <SlidersHorizontal size={13} />
              修改选题 / 渠道 / 事实
            </button>
          </div>

          {/* 行 2：多渠道派生标签 + 编辑/预览切换 + 撤销/保存/送交终审 */}
          <div className="cp-toolbar st-canvas-toolbar">
            <div className="st-variant-strip" role="tablist" aria-label="多渠道画布标签">
              {variants.map((v, idx) => {
                const ch = findStudioChannel(v.channelId);
                const Icon = STUDIO_CHANNEL_ICONS[ch.id] || BookOpenText;
                const isActive = v.channelId === activeVariant.channelId;
                return (
                  <div
                    key={v.channelId}
                    className={`st-variant-tab ${isActive ? 'active' : ''}`}
                    role="tab"
                    aria-selected={isActive}
                  >
                    <button
                      type="button"
                      className="st-variant-btn"
                      onClick={() => {
                        setActiveChannelId(v.channelId);
                        setPendingDiff(null);
                      }}
                    >
                      <Icon size={13} />
                      <span>
                        {ch.short}
                        {idx === 0 ? ' · 母稿' : ''}
                      </span>
                    </button>
                    {variants.length > 1 && (
                      <button
                        type="button"
                        className="st-variant-close"
                        aria-label={`关闭 ${ch.short} 标签`}
                        onClick={() => handleCloseVariant(v.channelId)}
                      >
                        <X size={11} />
                      </button>
                    )}
                  </div>
                );
              })}

              {availableDeriveChannels.length > 0 && (
                <div className="st-popover-anchor">
                  <button
                    type="button"
                    className="st-derive-btn"
                    onClick={() => {
                      setDeriveMenuOpen((v) => !v);
                      setDraftsMenuOpen(false);
                    }}
                  >
                    <Plus size={12} />
                    派生渠道
                  </button>
                  {deriveMenuOpen && (
                    <div className="st-dropdown-menu st-derive-menu" role="menu">
                      <div className="st-dropdown-head">
                        <strong>派生多 AI 生态渠道画布</strong>
                        <button
                          type="button"
                          className="cp-btn ghost icon"
                          onClick={() => setDeriveMenuOpen(false)}
                        >
                          <X size={13} />
                        </button>
                      </div>
                      <div className="st-derive-groups cp-scroll">
                        {CHANNEL_ECOSYSTEM_GROUPS.map((g) => {
                          const items = availableDeriveChannels.filter((c) => c.ecosystem === g.id);
                          if (items.length === 0) return null;
                          return (
                            <div key={g.id} className="st-derive-group">
                              <div className="cp-dim">{g.label}</div>
                              <div className="st-derive-pills">
                                {items.map((ch) => (
                                  <button
                                    key={ch.id}
                                    type="button"
                                    className="st-ch-pill"
                                    onClick={() => handleDeriveChannel(ch.id)}
                                  >
                                    <span>{ch.short}</span>
                                    <em className="st-ch-ai">{ch.aiHint}</em>
                                  </button>
                                ))}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>

            <div className="cp-toolbar-right st-toolbar-actions">
              <div className="cp-seg" role="tablist" aria-label="视图模式">
                <button
                  type="button"
                  role="tab"
                  aria-selected={viewMode === 'edit'}
                  className={viewMode === 'edit' ? 'active' : ''}
                  onClick={() => setViewMode('edit')}
                >
                  编辑
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={viewMode === 'preview'}
                  className={viewMode === 'preview' ? 'active' : ''}
                  onClick={() => setViewMode('preview')}
                >
                  预览
                </button>
              </div>

              <button
                type="button"
                className="cp-btn ghost icon"
                title="撤销上一步"
                aria-label="撤销上一步"
                disabled={undoStack.length === 0}
                onClick={handleUndo}
              >
                <Undo2 size={14} />
              </button>
              <button
                type="button"
                className="cp-btn ghost"
                onClick={() => {
                  setViewMode('edit');
                  setPendingDiff(null);
                  updateActiveBody(SAMPLE_RISKY_COPY, Boolean(draftText.trim()));
                }}
              >
                <FileWarning size={13} />
                违规示例
              </button>
              <button
                type="button"
                className="cp-btn ghost icon"
                title="清空画布"
                aria-label="清空画布"
                disabled={!draftText}
                onClick={handleClearCanvas}
              >
                <Eraser size={14} />
              </button>
              <button type="button" className="cp-btn" disabled={!draftText} onClick={handleCopy}>
                {copied ? <Check size={13} /> : <Copy size={13} />}
                {copied ? '已复制' : '复制'}
              </button>
              {activeVariant.draftId && (
                <button
                  type="button"
                  className="cp-btn"
                  disabled={savingRevision || !isDirtyPersisted}
                  onClick={() => void handleSaveRevision()}
                >
                  {savingRevision ? <Loader2 size={13} className="cp-spin" /> : <Save size={13} />}
                  保存修订
                </button>
              )}
              {draftText.trim() && (
                <button
                  type="button"
                  className="cp-btn primary"
                  disabled={generatingReal || savingRevision}
                  onClick={() => {
                    if (activeVariant.draftId) {
                      void handleSendToReview();
                    } else {
                      void handleRunRealModelDraft();
                    }
                  }}
                >
                  {generatingReal ? (
                    <Loader2 size={13} className="cp-spin" />
                  ) : activeVariant.draftId ? (
                    <FileCheck2 size={13} />
                  ) : (
                    <Sparkles size={13} />
                  )}
                  {generatingReal
                    ? '模型起草中…'
                    : activeVariant.draftId
                      ? '送交终审'
                      : 'AI 起草入库'}
                </button>
              )}
            </div>
          </div>

          {/* 嵌入式改写 Diff 确认条（改写前肉眼可见红删绿增，支持采纳/放弃） */}
          {pendingDiff && (
            <div className="st-diff-banner">
              <div className="st-diff-banner-head">
                <strong>{pendingDiff.label}</strong>
                <div className="st-diff-banner-btns">
                  <button type="button" className="cp-btn primary sm" onClick={handleAcceptDiff}>
                    <Check size={12} />
                    采纳改写
                  </button>
                  <button
                    type="button"
                    className="cp-btn sm"
                    onClick={() => setPendingDiff(null)}
                  >
                    放弃
                  </button>
                </div>
              </div>
              <div className="st-diff-lines">
                {diffPreviewLines.slice(0, 8).map((line, idx) => (
                  <div key={idx} className={`cp-diff-line ${line.type}`}>
                    <span>{line.type === 'add' ? '+' : '−'}</span>
                    <code>{line.text || ' '}</code>
                  </div>
                ))}
                {diffPreviewLines.length > 8 && (
                  <div className="cp-dim" style={{ padding: '4px 12px' }}>
                    …其余 {diffPreviewLines.length - 8} 行变更将在采纳后生效
                  </div>
                )}
              </div>
            </div>
          )}

          {/* 生成中柔和提示条（留在画布原地，直观不跳转） */}
          {generatingReal && (
            <div className="st-generating-bar">
              <Loader2 size={14} className="cp-spin" />
              <span>
                正在调用模型网关按「{activeChannel.label}」起草正文并运行后端合规扫描，完成后将直接呈现在此大画布上…
              </span>
            </div>
          )}

          {/* ── 核心超大画布主体（完整保留你的纯净白底空态引导！） ── */}
          {viewMode === 'preview' ? (
            <StudioMarkdownPreview
              text={draftText}
              channel={activeChannel}
              boundFacts={selectedFacts}
              snapshotFacts={activeVariant.sourceSnapshots}
            />
          ) : (
            <HighlightEditor
              ref={editorRef}
              value={draftText}
              findings={analysis.findings}
              activeFindingId={activeFindingId}
              onChange={(next) => {
                setPendingDiff(null);
                updateActiveBody(next, false);
              }}
              minHeight={540}
              emptyState={
                <div className="cp-empty-editor st-hero-empty">
                  <span className="cp-empty-editor-ic st-hero-empty-ic">
                    <ScanText size={30} />
                  </span>
                  <strong>开始创作，或粘贴旧文案做合规体检</strong>
                  <p>
                    AI 起草的内容将直接在这张大画布上呈现；红线词会实时高亮，点击右侧风险项可定位原文并预览合规改写。
                  </p>
                  <div className="cp-empty-editor-actions">
                    <button
                      type="button"
                      className="cp-btn primary lg"
                      disabled={!canReal}
                      onClick={() => void handleRunRealModelDraft()}
                    >
                      {generatingReal ? (
                        <Loader2 size={15} className="cp-spin" />
                      ) : (
                        <Sparkles size={15} />
                      )}
                      {generatingReal ? '模型起草中…' : 'AI 起草正文'}
                    </button>
                    <button
                      type="button"
                      className="cp-btn lg"
                      disabled={selectedFacts.length === 0}
                      onClick={handleGeneratePreview}
                    >
                      <Wand2 size={14} />
                      快速结构预览
                    </button>
                    <button
                      type="button"
                      className="cp-btn lg"
                      onClick={() => updateActiveBody(SAMPLE_RISKY_COPY, false)}
                    >
                      <FileWarning size={14} />
                      载入违规示例
                    </button>
                  </div>
                  <span className="cp-hint">
                    {loadingRefs
                      ? '正在加载权威事实与监测问题…'
                      : selectedFacts.length === 0
                        ? '请先点上方「修改选题 / 渠道 / 事实」绑定至少 1 份已审核事实。'
                        : !pickedQuestionId
                          ? `已就绪 ${selectedFacts.length} 份已审核事实 · 点「快速结构预览」或直接输入/粘贴文案；若需 AI 起草入库请在上方配置中关联监测问题。`
                          : `已就绪 ${selectedFacts.length} 份已审核事实 · ${activeChannel.label}（点击空白处可直接输入或粘贴旧文案）`}
                  </span>
                </div>
              }
            />
          )}

          {/* 底部状态栏 */}
          <div className="cp-statusbar">
            <span className={`cp-dot ${analysis.grade}`} />
            <span className="cp-statusbar-msg">
              {analysis.grade === 'empty'
                ? '等待内容'
                : backendScan.status === 'blocked'
                  ? `后端护栏拦截 ${backendScan.blockCount ?? 0} 处红线/隐私，修正后方可签发。`
                  : analysis.passed
                    ? activeVariant.draftId
                      ? '本地与后端护栏均通过（0 红线），可点击右上角「送交终审」。'
                      : '本地扫描通过（0 红线）；当前为画布本地稿，点「AI 起草入库」可进入终审台。'
                    : `本地扫描发现 ${analysis.blocks.length} 处红线，签发前必须修正。`}
            </span>
            {analysis.grade !== 'empty' && (
              <span className="cp-dim cp-statusbar-end">
                {analysis.stats.chars} 字 · {analysis.stats.paragraphs} 段 · 引用 {analysis.stats.citations} 条事实
              </span>
            )}
          </div>
        </section>

        {/* ── 右侧极简双检栏（可一键收起，清单默认折叠为 1 行） ── */}
        {inspectorOpen && (
          <aside className="cp-panel cp-side st-inspector-rail" aria-label="双检与核验面板">
            <div className="cp-tabs st-rail-tabs" role="tablist">
              <button
                type="button"
                role="tab"
                aria-selected={inspectorTab === 'compliance'}
                className={inspectorTab === 'compliance' ? 'active' : ''}
                onClick={() => setInspectorTab('compliance')}
              >
                合规安检
                {analysis.findings.length > 0 && (
                  <span className="cp-count">{analysis.findings.length}</span>
                )}
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={inspectorTab === 'facts'}
                className={inspectorTab === 'facts' ? 'active' : ''}
                onClick={() => setInspectorTab('facts')}
              >
                事实核验
                <span className="cp-count">{effectiveFactCount}</span>
              </button>
              <span className="cp-live st-rail-live">
                <i />
                实时
              </span>
            </div>

            <div className="cp-scroll">
              {inspectorTab === 'compliance' ? (
                <ComplianceInspector
                  analysis={analysis}
                  activeId={activeFindingId}
                  onSelect={handleSelectFinding}
                  onApply={handlePreviewOneFix}
                  onApplyAll={handlePreviewAllFixes}
                  defaultChecklistCollapsed={true}
                  backendScanBadge={backendScan}
                />
              ) : (
                <FactVerificationTab
                  text={draftText}
                  boundFacts={selectedFacts}
                  snapshotFacts={activeVariant.sourceSnapshots}
                />
              )}
            </div>
          </aside>
        )}
      </div>

      {/* 滑出式创作配置抽屉（选题检索 + 诊断提示 + 4生态9渠道 + 事实预览） */}
      <StudioConfigDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        topic={topic}
        onTopicChange={setTopic}
        questions={questions}
        pickedQuestionId={pickedQuestionId}
        onSelectQuestion={(qId, text) => {
          setPickedQuestionId(qId);
          if (text) setTopic(text);
        }}
        questionObs={questionObs}
        loadingObs={loadingObs}
        channelId={activeChannel.id}
        onSelectChannel={handleSelectChannel}
        facts={facts}
        loadingRefs={loadingRefs}
        pickedFactIds={pickedFactIds}
        onToggleFact={(id) =>
          setPickedFactIds((prev) =>
            prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
          )
        }
        onPickAllFacts={() => setPickedFactIds(facts.map((f) => f.id))}
        onClearFacts={() => setPickedFactIds([])}
        canRunRealModel={canReal}
        generatingReal={generatingReal}
        onRunRealModelDraft={() => void handleRunRealModelDraft()}
        onGeneratePreview={handleGeneratePreview}
      />
    </div>
  );
}
