import { useEffect, useMemo, useState } from 'react';
import {
  CheckCircle2,
  Copy,
  Database,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Wand2,
} from 'lucide-react';
import { api } from '../../../api/client';
import type { GeoProject, GeoQuestionItem, KnowledgeSourceItem } from '../../../api/types';
import { PrototypeBadge } from '../../../shared/geoCharts';
import { scanMedicalTextLocal } from '../../../shared/geoPreviewData';
import { useGeoStore } from '../../../shared/geoStore';

const STUDIO_CHANNELS = [
  {
    id: 'official_web',
    label: '官网深度决策页',
    desc: '结构化 FAQ + Schema JSON-LD 友好，主攻 AI 权威引用',
    templateType: 'pdp_decision',
  },
  {
    id: 'wechat_mp',
    label: '微信公众号科普长文',
    desc: '分步科普 + 适用边界 + 广审声明，支持推入公众号草稿箱',
    templateType: 'compare_matrix',
  },
  {
    id: 'zhihu',
    label: '知乎专业问答',
    desc: '第一人称医生/机构视角客观答疑，高权重 AI 检索信源',
    templateType: 'pdp_decision',
  },
  {
    id: 'xiaohongshu',
    label: '小红书合规图文笔记',
    desc: '短段落 + 避坑清单 + 禁忌提示，自动避开极限词',
    templateType: 'risk_checklist',
  },
  {
    id: 'doctor_video',
    label: '医生短视频口播脚本',
    desc: '60 秒分镜脚本（痛点引入 → 验真演示 → 面诊提示）',
    templateType: 'risk_checklist',
  },
];

const SAFE_REWRITES: [string, string][] = [
  ['100%安全', '在规范操作与术前评估前提下安全性较高'],
  ['永久有效', '维持周期因个体皮肤代谢差异而异'],
  ['完全无痛', '痛感体验因个体耐受度而异，术前可评估表麻方案'],
  ['零风险', '需由执业医师面诊排查禁忌症以降低不良反应风险'],
  ['零恢复期', '术后可能存在短暂泛红或微肿，具体恢复周期因人而异'],
  ['根治', '有助于阶段性改善对应皮肤问题'],
  ['第一', '口碑较受关注'],
  ['顶级', '主流认证'],
  ['最强', '较受认可'],
  ['术前术后对比', '客观操作流程与适用边界说明'],
];

export default function AiStudioPanel({
  project,
  onDraftCreated,
}: {
  project: GeoProject;
  onDraftCreated: (draftId: string) => void;
}) {
  const { notify } = useGeoStore();
  const [facts, setFacts] = useState<KnowledgeSourceItem[]>([]);
  const [questions, setQuestions] = useState<GeoQuestionItem[]>([]);
  const [pickedFactIds, setPickedFactIds] = useState<string[]>([]);
  const [pickedQuestionId, setPickedQuestionId] = useState('');
  const [customTopic, setCustomTopic] = useState(
    `${project.city || '上海'}热玛吉五代如何核验机构与探头四维验真？`
  );
  const [channelId, setChannelId] = useState('official_web');
  const [draftText, setDraftText] = useState('');
  const [generatingReal, setGeneratingReal] = useState(false);

  useEffect(() => {
    let active = true;
    Promise.all([api.listKnowledgeSources(project.id), api.listQuestions(project.id)])
      .then(([kbRes, qRes]) => {
        if (!active) return;
        const approved = kbRes.items.filter((s) => s.status === 'approved');
        setFacts(approved);
        setPickedFactIds(approved.map((s) => s.id));
        setQuestions(qRes);
        if (qRes[0]) setPickedQuestionId(qRes[0].id);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [project.id]);

  const activeChannel =
    STUDIO_CHANNELS.find((c) => c.id === channelId) || STUDIO_CHANNELS[0];
  const selectedFacts = facts.filter((f) => pickedFactIds.includes(f.id));
  const guardrail = useMemo(() => scanMedicalTextLocal(draftText), [draftText]);

  const toggleFact = (id: string) => {
    setPickedFactIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  };

  const handleGeneratePreview = () => {
    if (selectedFacts.length === 0) {
      notify('合规红线：请先至少勾选 1 份已审核的权威事实资料！');
      return;
    }
    const topic = customTopic.trim() || `${project.brand_name} 医美科普指南`;
    const factLines = selectedFacts
      .map((f, idx) => `[${idx + 1}] **${f.title}**（${f.category} · v${f.current_version}）：${f.content_text}`)
      .join('\n\n');

    const channelHeader =
      channelId === 'doctor_video'
        ? `## 🎬 60 秒医生口播分镜脚本（${project.doctor_names[0] || '主诊医师'}）\n\n- **0-10s 痛点开场**：很多求美者问「${topic}」，其实最关键的是到院现场验真，而不是只听口头宣传。\n- **10-40s 权威事实拆解**：结合本院公示资质说明如下：\n\n${factLines}\n\n- **40-60s 客观面诊提示**：医疗美容存在个体差异，建议提前预约执业医师面诊评估适用边界后再决定。`
        : channelId === 'xiaohongshu'
          ? `# ${topic}｜上海医美避坑核验清单 ✨\n\n姐妹们面诊前一定先存下这 3 条正规核验标准，别再只看探店宣传啦：\n\n${factLines}\n\n📌 **面诊必问清单**\n1. 是否支持当场扫码核验设备机身与治疗探头？\n2. 操作医师是否具备对应执业资格？\n3. 自身皮肤状态是否存在禁忌症？\n\n> 温馨提示：医疗美容效果及恢复周期因人而异，具体方案请以执业医师现场面诊评估为准。`
          : `# ${topic}\n\n> 适配渠道：**${activeChannel.label}** ｜ 绑定事实源：**${selectedFacts.length} 份已审核权威档案**\n\n## 一、核心事实与资质核验依据\n\n${factLines}\n\n## 二、消费者面诊前核验建议\n1. **查机构资质**：通过卫健部门公开渠道核验《医疗机构执业许可证》名称与许可范围；\n2. **查设备探头**：到院现场亲手扫描机身与独立耗材探头二维码，确认四维验真信息一致；\n3. **查适用边界**：主动向执业医师说明过敏史、用药史及孕期/植入物情况。\n\n> 免责声明：本文仅基于机构已审核公示资料作客观科普，不构成个体诊疗承诺；具体方案与恢复周期须经执业医师面诊评估确定。`;

    setDraftText(channelHeader);
    notify(`已基于 ${selectedFacts.length} 份真实已审事实生成「${activeChannel.label}」结构稿。`);
  };

  const handleRunRealModelDraft = async () => {
    if (!pickedQuestionId) {
      notify('请先选择一个已入库监测问题，再调用后端真实模型网关起草。');
      return;
    }
    setGeneratingReal(true);
    try {
      const task = await api.createWorkflowTask(project.id, {
        question_id: pickedQuestionId,
        template_type: activeChannel.templateType,
        channel: activeChannel.id,
      });
      const res = await api.runWorkflowTask(project.id, task.id, {
        template_type: activeChannel.templateType,
        channel: activeChannel.id,
      });
      setDraftText(res.draft.body_md);
      notify('已调用真实模型网关生成并落库 PostgreSQL，可直接进入双栏合规终审！');
      onDraftCreated(res.draft.id);
    } catch (err) {
      notify(err instanceof Error ? err.message : '调用真实模型网关失败');
    } finally {
      setGeneratingReal(false);
    }
  };

  const handleAutoFixCompliance = () => {
    if (!draftText.trim()) return;
    let next = draftText;
    let replaced = 0;
    SAFE_REWRITES.forEach(([bad, safe]) => {
      if (next.includes(bad)) {
        next = next.split(bad).join(safe);
        replaced += 1;
      }
    });
    setDraftText(next);
    notify(
      replaced > 0
        ? `已自动合规改写 ${replaced} 处医美红线违禁表达。`
        : '当前正文未命中本地违禁词，无需降危改写。'
    );
  };

  return (
    <div className="studio-grid">
      {/* Left Configuration Column */}
      <section className="card" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <div className="section-head">
          <div>
            <h3>AI 合规内容创作台</h3>
            <span className="muted">锚定权威事实库 · 一稿适配 5 大医美高权重渠道</span>
          </div>
          <PrototypeBadge line="B 线" note="创作台已联动真实事实库" />
        </div>

        <div className="field">
          <label>创作主题 / 目标问题（支持主动输入）</label>
          <textarea
            rows={2}
            value={customTopic}
            onChange={(e) => setCustomTopic(e.target.value)}
            placeholder="输入想写的医美品项、资质纠偏或科普选题..."
          />
        </div>

        {questions.length > 0 && (
          <div className="field">
            <label>或直接关联监测问题库（用于调用真实模型网关落库）</label>
            <select
              value={pickedQuestionId}
              onChange={(e) => {
                setPickedQuestionId(e.target.value);
                const found = questions.find((q) => q.id === e.target.value);
                if (found) setCustomTopic(found.text);
              }}
            >
              {questions.map((q) => (
                <option key={q.id} value={q.id}>
                  [{q.intent}] {q.text}
                </option>
              ))}
            </select>
          </div>
        )}

        <div className="field">
          <label>选择分发渠道模板（一稿多渠道改写）</label>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            {STUDIO_CHANNELS.map((ch) => (
              <button
                key={ch.id}
                type="button"
                className={`channel-card ${channelId === ch.id ? 'selected' : ''}`}
                style={{ padding: '10px 12px', textAlign: 'left', gap: 4, cursor: 'pointer' }}
                onClick={() => setChannelId(ch.id)}
              >
                <strong style={{ fontSize: 13 }}>{ch.label}</strong>
                <span className="muted" style={{ fontSize: 12 }}>{ch.desc}</span>
              </button>
            ))}
          </div>
        </div>

        <div className="field">
          <label>
            <Database size={13} style={{ verticalAlign: '-2px', marginRight: 4 }} />
            绑定已审核医美权威事实（{selectedFacts.length} / {facts.length} 份已勾选）
          </label>
          {facts.length === 0 ? (
            <div className="alert error">
              当前项目尚无已审核事实资料，请先前往「权威事实库」审核签发，否则禁止 AI 创作。
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              {facts.map((f) => (
                <label
                  key={f.id}
                  style={{
                    display: 'flex',
                    alignItems: 'flex-start',
                    gap: 8,
                    padding: '8px 10px',
                    borderRadius: 8,
                    border: '1px solid var(--border)',
                    background: 'var(--bg)',
                    fontSize: 12,
                    cursor: 'pointer',
                  }}
                >
                  <input
                    type="checkbox"
                    checked={pickedFactIds.includes(f.id)}
                    onChange={() => toggleFact(f.id)}
                  />
                  <span>
                    <strong>{f.title}</strong>
                    <div className="muted">{f.category} · v{f.current_version}</div>
                  </span>
                </label>
              ))}
            </div>
          )}
        </div>

        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button
            type="button"
            className="btn"
            style={{ flex: 1, justifyContent: 'center' }}
            disabled={selectedFacts.length === 0}
            onClick={handleGeneratePreview}
          >
            <Wand2 size={15} />
            快速生成结构预览
          </button>
          <button
            type="button"
            className="btn primary"
            style={{ flex: 1, justifyContent: 'center' }}
            disabled={generatingReal || selectedFacts.length === 0 || !pickedQuestionId}
            onClick={handleRunRealModelDraft}
          >
            <Sparkles size={15} />
            {generatingReal ? '模型起草中...' : '调用真实 AI 起草入库'}
          </button>
        </div>
      </section>

      {/* Right Live Compliance Preview & Editor */}
      <section className="card" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <div className="section-head">
          <div>
            <h3>实时合规编辑与降危改写</h3>
            <span className="muted">适配模板：{activeChannel.label}</span>
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button
              type="button"
              className="btn"
              disabled={!draftText.trim()}
              onClick={handleAutoFixCompliance}
            >
              <ShieldCheck size={14} />
              一键医美合规改写
            </button>
            <button
              type="button"
              className="btn"
              disabled={!draftText.trim()}
              onClick={() => {
                navigator.clipboard?.writeText(draftText).catch(() => {});
                notify('已复制当前创作稿件到剪贴板。');
              }}
            >
              <Copy size={14} />
              复制成品
            </button>
          </div>
        </div>

        <div
          style={{
            padding: '10px 12px',
            borderRadius: 10,
            border: '1px solid var(--border)',
            background: guardrail.passed ? 'var(--good-soft)' : 'var(--danger-soft)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 10,
            flexWrap: 'wrap',
          }}
        >
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 13 }}>
            {guardrail.passed ? (
              <>
                <CheckCircle2 size={15} color="var(--good)" />
                <strong>医美广告红线 & 患者隐私实时检测：0 拦截</strong>
              </>
            ) : (
              <>
                <ShieldAlert size={15} color="var(--danger)" />
                <strong>
                  检测到 {guardrail.findings.length} 项医美红线词（
                  {guardrail.findings.map((f) => f.matched).join('、')}）
                </strong>
              </>
            )}
          </span>
          <span className="muted">本地 0 成本实时扫描</span>
        </div>

        <textarea
          rows={18}
          value={draftText}
          onChange={(e) => setDraftText(e.target.value)}
          placeholder="点击左侧「快速生成结构预览」或「调用真实 AI 起草入库」生成绑定权威事实的合规医美内容；也可以直接在这里粘贴旧文案做合规扫描与改写（试试输入“永久有效”或“100%安全”查看实时拦截与一键改写效果）..."
          style={{
            width: '100%',
            padding: 14,
            borderRadius: 10,
            border: '1px solid var(--border)',
            background: 'var(--bg)',
            lineHeight: 1.65,
            fontFamily: 'inherit',
          }}
        />
      </section>
    </div>
  );
}
