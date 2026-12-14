import { useEffect, useMemo, useRef, useState } from 'react';
import {
  BookOpenText,
  Check,
  Copy,
  Database,
  Eraser,
  FileWarning,
  Globe,
  HelpCircle,
  MessageSquare,
  Sparkles,
  Video,
  Wand2,
  Heart,
  Loader2,
  ScanText,
  type LucideIcon,
} from 'lucide-react';
import { api } from '../../../api/client';
import type { GeoProject, GeoQuestionItem, KnowledgeSourceItem } from '../../../api/types';
import { useGeoStore } from '../../../shared/geoStore';
import ComplianceInspector from './compliance/ComplianceInspector';
import {
  analyzeCompliance,
  applyAllFixes,
  applyFinding,
  type Finding,
} from './compliance/complianceEngine';
import { STUDIO_CHANNELS } from './compliance/channels';
import HighlightEditor, { type HighlightEditorHandle } from './compliance/HighlightEditor';
import './compliance/compliance.css';

const CHANNEL_ICONS: Record<string, LucideIcon> = {
  official_web: Globe,
  wechat_mp: MessageSquare,
  zhihu: HelpCircle,
  xiaohongshu: Heart,
  doctor_video: Video,
};

const SAMPLE_RISKY_COPY = `# 热玛吉五代，顶级抗衰首选

我们的热玛吉五代100%安全，零风险、零恢复期，效果永久有效！
98%的患者见证真实案例，限时免费体验，术前术后对比一目了然。

预约电话：13812345678`;

export default function AiStudioPanel({
  project,
  canWrite,
  onDraftCreated,
}: {
  project: GeoProject;
  canWrite: boolean;
  onDraftCreated: (draftId: string) => void;
}) {
  const { notify } = useGeoStore();
  const editorRef = useRef<HighlightEditorHandle>(null);

  const [facts, setFacts] = useState<KnowledgeSourceItem[]>([]);
  const [questions, setQuestions] = useState<GeoQuestionItem[]>([]);
  const [loadingRefs, setLoadingRefs] = useState(true);
  const [pickedFactIds, setPickedFactIds] = useState<string[]>([]);
  const [pickedQuestionId, setPickedQuestionId] = useState('');
  const [topic, setTopic] = useState(`${project.city || ''}${project.brand_name || ''} 医美项目如何核验机构与设备资质？`);
  const [channelId, setChannelId] = useState('official_web');
  const [draftText, setDraftText] = useState('');
  const [generatingReal, setGeneratingReal] = useState(false);
  const [activeFindingId, setActiveFindingId] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [saving, setSaving] = useState(false);
  // 同一选题/渠道/事实组合重复保存时，写入同一篇稿件的新版本
  const [saved, setSaved] = useState<{ id: string; key: string } | null>(null);

  useEffect(() => {
    let active = true;
    setLoadingRefs(true);
    Promise.all([api.listKnowledgeSources(project.id), api.listQuestions(project.id)])
      .then(([kbRes, qRes]) => {
        if (!active) return;
        const approved = kbRes.items.filter((s) => s.status === 'approved');
        setFacts(approved);
        setPickedFactIds(approved.map((s) => s.id));
        setQuestions(qRes);
        if (qRes[0]) setPickedQuestionId(qRes[0].id);
      })
      .catch(() => {})
      .finally(() => active && setLoadingRefs(false));
    return () => {
      active = false;
    };
  }, [project.id]);

  const channel = STUDIO_CHANNELS.find((c) => c.id === channelId) || STUDIO_CHANNELS[0];
  const selectedFacts = facts.filter((f) => pickedFactIds.includes(f.id));
  const analysis = useMemo(
    () => analyzeCompliance(draftText, { boundFactCount: selectedFacts.length }),
    [draftText, selectedFacts.length]
  );

  const toggleFact = (id: string) =>
    setPickedFactIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));

  const handleGeneratePreview = () => {
    if (selectedFacts.length === 0) {
      notify('合规红线：请先至少勾选 1 份已审核的权威事实资料。');
      return;
    }
    const t = topic.trim() || `${project.brand_name} 医美科普指南`;
    const city = project.city || '本地';
    const factLines = selectedFacts
      .map((f, i) => `[${i + 1}] **${f.title}**（${f.category} · v${f.current_version}）：${f.content_text}`)
      .join('\n\n');
    const doctor = project.doctor_names?.[0] || '主诊医师';
    const disclaimer = '本文仅基于机构已审核公示资料作客观科普，不构成个体诊疗承诺；具体方案与恢复周期须经执业医师面诊评估确定。';

    let body: string;
    if (channelId === 'doctor_video') {
      body = `## 60 秒医生口播分镜脚本（${doctor}）\n\n- **0-10s 开场**：很多求美者在问「${t}」，关键是到院现场核验，而不是只听宣传。\n- **10-40s 权威事实**：结合本院公示资质说明如下：\n\n${factLines}\n\n- **40-60s 面诊提示**：医疗美容存在个体差异，建议预约执业医师面诊评估适用边界后再决定。\n\n> ${disclaimer}`;
    } else if (channelId === 'xiaohongshu') {
      body = `# ${t}｜${city}医美核验清单\n\n面诊前先存下这几条正规核验标准：\n\n${factLines}\n\n**面诊必问清单**\n1. 是否支持当场扫码核验设备机身与治疗探头？\n2. 操作医师是否具备对应执业资格？\n3. 自身皮肤状态是否存在禁忌症？\n\n> ${disclaimer}`;
    } else {
      body = `# ${t}\n\n> 适配渠道：${channel.label} ｜ 绑定事实：${selectedFacts.length} 份已审核权威档案\n\n## 一、核心事实与资质核验依据\n\n${factLines}\n\n## 二、面诊前核验建议\n1. **查机构资质**：通过卫健部门公开渠道核验《医疗机构执业许可证》名称与许可范围；\n2. **查设备探头**：到院现场扫描机身与耗材探头二维码，确认信息一致；\n3. **查适用边界**：主动向执业医师说明过敏史、用药史及孕期/植入物情况。\n\n> ${disclaimer}`;
    }
    setDraftText(body);
    notify(`已基于 ${selectedFacts.length} 份已审事实生成「${channel.label}」结构稿。`);
  };

  const handleRunRealModelDraft = async () => {
    if (!pickedQuestionId) {
      notify('请先选择一个已入库监测问题，再调用模型网关起草。');
      return;
    }
    setGeneratingReal(true);
    try {
      const task = await api.createWorkflowTask(project.id, {
        question_id: pickedQuestionId,
        template_type: channel.templateType,
        channel: channel.id,
      });
      const res = await api.runWorkflowTask(project.id, task.id, {
        template_type: channel.templateType,
        channel: channel.id,
      });
      setDraftText(res.draft.body_md);
      notify('模型网关已起草并落库，正在进入双栏合规终审。');
      onDraftCreated(res.draft.id);
    } catch (err) {
      notify(err instanceof Error ? err.message : '调用模型网关失败');
    } finally {
      setGeneratingReal(false);
    }
  };

  const saveKey = [pickedQuestionId, channelId, ...pickedFactIds].join('|');
  const canSave = canWrite && !saving && !!pickedQuestionId && draftText.trim().length >= 10;

  const handleSave = async (submit: boolean) => {
    setSaving(true);
    const heading = draftText.match(/^#+\s*(.+)$/m)?.[1];
    const title = (heading || topic || project.brand_name).trim().slice(0, 200);
    try {
      const draft =
        saved && saved.key === saveKey
          ? await api.createDraftRevision(project.id, saved.id, { body_md: draftText, title, submit })
          : await api.createDraft(project.id, {
              question_id: pickedQuestionId,
              title,
              body_md: draftText,
              template_type: channel.templateType,
              channel: channel.id,
              source_ids: pickedFactIds,
              submit,
            });
      setSaved({ id: draft.id, key: saveKey });
      notify(submit ? '已提交审核。' : '草稿已保存。');
      if (submit) onDraftCreated(draft.id);
    } catch (err) {
      notify(err instanceof Error ? err.message : '保存失败');
    } finally {
      setSaving(false);
    }
  };

  const handleSelectFinding = (f: Finding) => {
    setActiveFindingId(f.id);
    editorRef.current?.focusRange(f.start, f.end);
  };

  const handleApplyOne = (f: Finding) => {
    setDraftText((t) => applyFinding(t, f));
    setActiveFindingId(null);
  };

  const handleApplyAll = () => {
    const { text, replaced } = applyAllFixes(draftText);
    setDraftText(text);
    notify(replaced ? `已合规改写 ${replaced} 处红线表述。` : '没有可自动改写的红线表述。');
  };

  const handleCopy = () => {
    navigator.clipboard?.writeText(draftText).catch(() => {});
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  const canReal = canWrite && !generatingReal && selectedFacts.length > 0 && !!pickedQuestionId;
  const ChannelIcon = CHANNEL_ICONS[channel.id] || BookOpenText;
  const stepDone = {
    topic: topic.trim().length > 0,
    channel: true,
    facts: selectedFacts.length > 0,
  };

  return (
    <div className="cp-root studio is-workspace">
      <header className="cp-page-head">
        <div>
          <h2>AI 合规创作台</h2>
          <p>基于已审核的事实资料起草，边写边检查医疗广告红线。</p>
        </div>
        <div className="cp-head-badges">
          <span className={`cp-pill ${facts.length > 0 ? 'good' : 'warn'}`}>
            <Database size={12} />
            {facts.length} 份已审事实可用
          </span>
          <span className="cp-pill">
            <MessageSquare size={12} />
            {questions.length} 个监测问题
          </span>
        </div>
      </header>

      <div className="cp-studio">
        {/* ── 左：创作简报 ── */}
        <aside className="cp-panel cp-brief" aria-label="创作简报">
          <div className="cp-panel-head">
            <strong>创作简报</strong>
            <span className="cp-dim">
              {Object.values(stepDone).filter(Boolean).length}/3 步就绪
            </span>
          </div>

          <div className="cp-scroll">
            <section className="cp-step">
              <div className="cp-step-title">
                <span className={`cp-step-no ${stepDone.topic ? 'done' : ''}`}>
                  {stepDone.topic ? <Check size={12} strokeWidth={3} /> : 1}
                </span>
                选题
              </div>
              <textarea
                className="cp-input"
                rows={3}
                value={topic}
                onChange={(e) => setTopic(e.target.value)}
                placeholder="输入医美品项、资质纠偏或科普选题…"
              />
              {questions.length > 0 && (
                <select
                  className="cp-input"
                  aria-label="关联监测问题"
                  value={pickedQuestionId}
                  onChange={(e) => {
                    setPickedQuestionId(e.target.value);
                    const q = questions.find((x) => x.id === e.target.value);
                    if (q) setTopic(q.text);
                  }}
                >
                  {questions.map((q) => (
                    <option key={q.id} value={q.id}>
                      [{q.intent}] {q.text}
                    </option>
                  ))}
                </select>
              )}
              <span className="cp-hint">起草和保存稿件都需要关联一个监测问题。</span>
            </section>

            <section className="cp-step">
              <div className="cp-step-title">
                <span className="cp-step-no done">
                  <Check size={12} strokeWidth={3} />
                </span>
                分发渠道
              </div>
              <div className="cp-channel-list" role="radiogroup" aria-label="分发渠道">
                {STUDIO_CHANNELS.map((ch) => {
                  const Icon = CHANNEL_ICONS[ch.id] || BookOpenText;
                  const on = channelId === ch.id;
                  return (
                    <button
                      key={ch.id}
                      type="button"
                      role="radio"
                      aria-checked={on}
                      className={`cp-channel ${on ? 'selected' : ''}`}
                      onClick={() => setChannelId(ch.id)}
                    >
                      <span className="cp-channel-ic">
                        <Icon size={15} />
                      </span>
                      <span className="cp-channel-txt">
                        <strong>{ch.label}</strong>
                        <em>{ch.desc}</em>
                      </span>
                      <span className="cp-radio" aria-hidden="true" />
                    </button>
                  );
                })}
              </div>
            </section>

            <section className="cp-step">
              <div className="cp-step-title">
                <span className={`cp-step-no ${stepDone.facts ? 'done' : 'todo'}`}>
                  {stepDone.facts ? <Check size={12} strokeWidth={3} /> : 3}
                </span>
                绑定权威事实
                <span className="cp-step-aside">
                  <span className="cp-dim">
                    {selectedFacts.length}/{facts.length}
                  </span>
                  <button type="button" className="cp-link" onClick={() => setPickedFactIds(facts.map((f) => f.id))}>
                    全选
                  </button>
                  <button type="button" className="cp-link" onClick={() => setPickedFactIds([])}>
                    清空
                  </button>
                </span>
              </div>
              {loadingRefs ? (
                <>
                  <div className="cp-skeleton" />
                  <div className="cp-skeleton" />
                </>
              ) : facts.length === 0 ? (
                <div className="cp-callout danger">
                  <FileWarning size={15} />
                  <span>当前项目尚无已审核事实。请先到「权威事实库」审核签发，否则禁止 AI 创作。</span>
                </div>
              ) : (
                <div className="cp-fact-list">
                  {facts.map((f) => (
                    <label key={f.id} className={`cp-fact ${pickedFactIds.includes(f.id) ? 'on' : ''}`}>
                      <input type="checkbox" checked={pickedFactIds.includes(f.id)} onChange={() => toggleFact(f.id)} />
                      <span className="cp-fact-body">
                        <strong>{f.title}</strong>
                        <em>
                          {f.category} · v{f.current_version}
                          {f.expiry_state === 'expiring_soon' && <b className="cp-tag warn">即将到期</b>}
                        </em>
                      </span>
                    </label>
                  ))}
                </div>
              )}
            </section>
          </div>

          <div className="cp-brief-actions">
            <button type="button" className="cp-btn primary block lg" disabled={!canReal} onClick={handleRunRealModelDraft}>
              {generatingReal ? <Loader2 size={15} className="cp-spin" /> : <Sparkles size={15} />}
              {generatingReal ? '模型起草中…' : 'AI 起草并入库'}
            </button>
            <button type="button" className="cp-btn block" disabled={selectedFacts.length === 0} onClick={handleGeneratePreview}>
              <Wand2 size={14} />
              快速结构预览
            </button>
          </div>
        </aside>

        {/* ── 中：编辑器 ── */}
        <section className="cp-panel cp-canvas" aria-label="内容编辑">
          <div className="cp-toolbar">
            <div className="cp-toolbar-left" title={channel.label}>
              <span className="cp-channel-badge">
                <ChannelIcon size={13} />
                {channel.short}
              </span>
              <span className="cp-dim cp-nowrap">
                {analysis.stats.chars} 字 · {analysis.stats.paragraphs} 段
              </span>
            </div>
            <div className="cp-toolbar-right">
              <button type="button" className="cp-btn ghost" onClick={() => setDraftText(SAMPLE_RISKY_COPY)}>
                <FileWarning size={13} />
                违规示例
              </button>
              <button
                type="button"
                className="cp-btn ghost icon"
                aria-label="清空内容"
                title="清空内容"
                disabled={!draftText}
                onClick={() => {
                  setDraftText('');
                  setSaved(null);
                }}
              >
                <Eraser size={14} />
              </button>
              <button type="button" className="cp-btn" disabled={!draftText} onClick={handleCopy}>
                {copied ? <Check size={13} /> : <Copy size={13} />}
                {copied ? '已复制' : '复制'}
              </button>
              <button type="button" className="cp-btn" disabled={!canSave} onClick={() => void handleSave(false)}>
                保存草稿
              </button>
              <button type="button" className="cp-btn primary" disabled={!canSave} onClick={() => void handleSave(true)}>
                提交审核
              </button>
            </div>
          </div>

          <HighlightEditor
            ref={editorRef}
            value={draftText}
            findings={analysis.findings}
            activeFindingId={activeFindingId}
            onChange={setDraftText}
            minHeight={460}
            emptyState={
              <div className="cp-empty-editor">
                <span className="cp-empty-editor-ic">
                  <ScanText size={26} />
                </span>
                <strong>开始创作，或粘贴旧文案做合规体检</strong>
                <p>红线词会实时高亮；点击右侧风险项可定位到原文，并一键改写为合规表述。</p>
                <div className="cp-empty-editor-actions">
                  <button type="button" className="cp-btn primary" disabled={selectedFacts.length === 0} onClick={handleGeneratePreview}>
                    <Wand2 size={14} />
                    快速结构预览
                  </button>
                  <button type="button" className="cp-btn" onClick={() => setDraftText(SAMPLE_RISKY_COPY)}>
                    <FileWarning size={14} />
                    载入违规示例
                  </button>
                </div>
                {selectedFacts.length === 0 && !loadingRefs && (
                  <span className="cp-hint">需先在左侧绑定至少 1 份已审核事实，才能生成结构稿。</span>
                )}
              </div>
            }
          />

          <div className="cp-statusbar">
            <span className={`cp-dot ${analysis.grade}`} />
            <span className="cp-statusbar-msg">
              {analysis.grade === 'empty'
                ? '等待内容'
                : analysis.passed
                  ? '本地扫描通过：0 红线。保存后进入「内容审校与发布」。'
                  : `本地扫描发现 ${analysis.blocks.length} 处红线，签发前必须修正。`}
            </span>
            {analysis.grade !== 'empty' && (
              <span className="cp-dim cp-statusbar-end">
                {analysis.findings.length} 项风险 · 引用 {analysis.stats.citations} 条事实
              </span>
            )}
          </div>
        </section>

        {/* ── 右：合规检查器 ── */}
        <aside className="cp-panel cp-side" aria-label="合规检查器">
          <div className="cp-panel-head">
            <strong>合规检查器</strong>
            <span className="cp-live">
              <i />
              实时扫描
            </span>
          </div>
          <div className="cp-scroll">
            <ComplianceInspector
              analysis={analysis}
              activeId={activeFindingId}
              onSelect={handleSelectFinding}
              onApply={handleApplyOne}
              onApplyAll={handleApplyAll}
            />
          </div>
        </aside>
      </div>
    </div>
  );
}
