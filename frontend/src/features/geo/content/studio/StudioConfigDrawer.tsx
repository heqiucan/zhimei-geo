import { useMemo, useState } from 'react';
import {
  AlertTriangle,
  Check,
  Database,
  Eye,
  FileWarning,
  Globe,
  HelpCircle,
  Heart,
  Loader2,
  MessageSquare,
  Newspaper,
  Search,
  Sparkles,
  Stethoscope,
  Video,
  Wand2,
  X,
  type LucideIcon,
} from 'lucide-react';
import type { GeoObservationItem, GeoQuestionItem, KnowledgeSourceItem } from '../../../../api/types';
import { CHANNEL_ECOSYSTEM_GROUPS, STUDIO_CHANNELS } from '../compliance/channels';

export const STUDIO_CHANNEL_ICONS: Record<string, LucideIcon> = {
  official_web: Globe,
  wechat_oa: MessageSquare,
  wechat_mp: MessageSquare,
  toutiao: Newspaper,
  zhihu: HelpCircle,
  medical_portal: Stethoscope,
  open_news: Newspaper,
  press_release: Newspaper,
  xiaohongshu: Heart,
  doctor_video: Video,
};

type QuestionQuickFilter = 'all' | 'benchmark' | 'high' | 'free';

export default function StudioConfigDrawer({
  open,
  onClose,
  topic,
  onTopicChange,
  questions,
  pickedQuestionId,
  onSelectQuestion,
  questionObs,
  loadingObs,
  channelId,
  onSelectChannel,
  facts,
  loadingRefs,
  pickedFactIds,
  onToggleFact,
  onPickAllFacts,
  onClearFacts,
  canRunRealModel,
  generatingReal,
  onRunRealModelDraft,
  onGeneratePreview,
}: {
  open: boolean;
  onClose: () => void;
  topic: string;
  onTopicChange: (next: string) => void;
  questions: GeoQuestionItem[];
  pickedQuestionId: string;
  onSelectQuestion: (qId: string, text?: string) => void;
  questionObs: GeoObservationItem[];
  loadingObs: boolean;
  channelId: string;
  onSelectChannel: (id: string) => void;
  facts: KnowledgeSourceItem[];
  loadingRefs: boolean;
  pickedFactIds: string[];
  onToggleFact: (id: string) => void;
  onPickAllFacts: () => void;
  onClearFacts: () => void;
  canRunRealModel: boolean;
  generatingReal: boolean;
  onRunRealModelDraft: () => void;
  onGeneratePreview: () => void;
}) {
  const [qSearch, setQSearch] = useState('');
  const [qFilter, setQFilter] = useState<QuestionQuickFilter>('all');
  const [factSearch, setFactSearch] = useState('');
  const [factCategory, setFactCategory] = useState('all');
  const [previewFactId, setPreviewFactId] = useState<string | null>(null);

  const filteredQuestions = useMemo(() => {
    if (qFilter === 'free') return [];
    const kw = qSearch.trim().toLowerCase();
    return questions
      .filter((q) => {
        if (qFilter === 'benchmark' && q.pool !== 'benchmark') return false;
        if (qFilter === 'high' && q.priority !== 'high') return false;
        if (kw && !q.text.toLowerCase().includes(kw) && !(q.intent || '').toLowerCase().includes(kw)) {
          return false;
        }
        return true;
      })
      .slice(0, 40);
  }, [questions, qFilter, qSearch]);

  const factCategories = useMemo(
    () => Array.from(new Set(facts.map((f) => f.category).filter(Boolean))),
    [facts]
  );

  const filteredFacts = useMemo(() => {
    const kw = factSearch.trim().toLowerCase();
    return facts.filter((f) => {
      if (factCategory !== 'all' && f.category !== factCategory) return false;
      if (
        kw &&
        !f.title.toLowerCase().includes(kw) &&
        !(f.approval_number || '').toLowerCase().includes(kw) &&
        !(f.content_text || '').toLowerCase().includes(kw)
      ) {
        return false;
      }
      return true;
    });
  }, [facts, factCategory, factSearch]);

  const obsInsight = useMemo(() => {
    const okObs = questionObs.filter((o) => o.status === 'ok');
    if (okObs.length === 0) return null;
    const latestByPlatform = new Map<string, GeoObservationItem>();
    for (const o of okObs) {
      if (!latestByPlatform.has(o.platform)) latestByPlatform.set(o.platform, o);
    }
    const entries = Array.from(latestByPlatform.values());
    const missed = entries.filter((o) => !o.mentioned).map((o) => o.platform);
    const p0s = entries.filter((o) => o.risk_level === 'p0');
    const domainSet = new Set<string>();
    for (const o of entries) {
      for (const c of o.citations || []) {
        if (c.domain) domainSet.add(c.domain);
      }
    }
    return {
      platformCount: entries.length,
      missed,
      p0Count: p0s.length,
      p0Reason: p0s[0]?.inaccurate_reason || '',
      topDomains: Array.from(domainSet).slice(0, 4),
    };
  }, [questionObs]);

  if (!open) return null;

  return (
    <div className="st-drawer-backdrop" role="presentation" onClick={onClose}>
      <div
        className="st-drawer"
        role="dialog"
        aria-modal="true"
        aria-label="创作配置与素材抽屉"
        onClick={(e) => e.stopPropagation()}
      >
        <header className="st-drawer-head">
          <div>
            <h3>创作配置与素材</h3>
            <p className="cp-dim">选题、多 AI 生态渠道与权威事实都在这里配置，关闭后立即回到宽屏大画布。</p>
          </div>
          <button type="button" className="cp-btn ghost icon" aria-label="关闭配置抽屉" onClick={onClose}>
            <X size={16} />
          </button>
        </header>

        <div className="st-drawer-body cp-scroll">
          {/* Step 1: 选题与监测缺口 */}
          <section className="st-drawer-sec">
            <div className="cp-step-title">
              <span className={`cp-step-no ${topic.trim() ? 'done' : ''}`}>
                {topic.trim() ? <Check size={12} strokeWidth={3} /> : 1}
              </span>
              选题与监测问题
            </div>

            <textarea
              className="cp-input"
              rows={2}
              value={topic}
              onChange={(e) => onTopicChange(e.target.value)}
              placeholder="输入医美品项、资质纠偏或科普选题…"
            />

            <div className="st-chip-bar" role="tablist" aria-label="监测问题筛选">
              {(
                [
                  ['all', `全部问题 (${questions.length})`],
                  ['benchmark', '核心基准池'],
                  ['high', '高优先'],
                  ['free', '纯自由选题'],
                ] as [QuestionQuickFilter, string][]
              ).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  className={`st-chip ${qFilter === id ? 'active' : ''}`}
                  onClick={() => {
                    setQFilter(id);
                    if (id === 'free') onSelectQuestion('');
                  }}
                >
                  {label}
                </button>
              ))}
            </div>

            {qFilter !== 'free' && questions.length > 0 && (
              <>
                <label className="st-search-box">
                  <Search size={13} />
                  <input
                    value={qSearch}
                    onChange={(e) => setQSearch(e.target.value)}
                    placeholder="按关键词或意图检索监测问题…"
                  />
                  {qSearch && (
                    <button type="button" className="cp-link" onClick={() => setQSearch('')}>
                      清空
                    </button>
                  )}
                </label>

                <div className="st-q-list" role="listbox" aria-label="监测问题列表">
                  {filteredQuestions.length === 0 ? (
                    <div className="cp-empty">没有匹配的监测问题，可直接改用上方自由选题。</div>
                  ) : (
                    filteredQuestions.map((q) => {
                      const active = pickedQuestionId === q.id;
                      return (
                        <button
                          key={q.id}
                          type="button"
                          role="option"
                          aria-selected={active}
                          className={`st-q-item ${active ? 'active' : ''}`}
                          onClick={() => onSelectQuestion(q.id, q.text)}
                        >
                          <span className="st-q-text">{q.text}</span>
                          <span className="st-q-meta">
                            {q.pool === 'benchmark' && <b className="cp-tag good">核心池</b>}
                            {q.priority === 'high' && <b className="cp-tag warn">高优先</b>}
                            <em>{q.intent}</em>
                          </span>
                        </button>
                      );
                    })
                  )}
                </div>
              </>
            )}

            {pickedQuestionId && (
              <div className="st-insight-card">
                <div className="st-insight-head">
                  <strong>监测诊断参考（实时拉取自本院监测样本）</strong>
                  {loadingObs && <Loader2 size={12} className="cp-spin" />}
                </div>
                {loadingObs ? (
                  <span className="cp-dim">正在读取该题最近各平台监测记录…</span>
                ) : obsInsight ? (
                  <div className="st-insight-lines">
                    <span>
                      已覆盖 {obsInsight.platformCount} 个平台：
                      {obsInsight.missed.length > 0
                        ? `未提及平台（${obsInsight.missed.join('、')}）`
                        : '全部已提及'}
                      {obsInsight.p0Count > 0 ? ` · 发现 ${obsInsight.p0Count} 条 P0 误述` : ''}
                    </span>
                    {obsInsight.p0Reason && (
                      <span className="st-insight-warn">
                        <AlertTriangle size={12} />
                        误述摘要：{obsInsight.p0Reason}
                      </span>
                    )}
                    {obsInsight.topDomains.length > 0 && (
                      <span className="cp-dim">
                        实测高频引用域名：{obsInsight.topDomains.join(' · ')}
                      </span>
                    )}
                  </div>
                ) : (
                  <span className="cp-dim">该问题尚无有效监测样本，将按医美客观信源结构起草。</span>
                )}
              </div>
            )}

            {!pickedQuestionId && (
              <span className="cp-hint">
                未关联监测问题时，可在大画布使用「快速结构预览」或自由编辑；调用当前后端「AI 起草并入库」需选中 1 条已入库监测问题。
              </span>
            )}
          </section>

          {/* Step 2: 4大生态多AI渠道 */}
          <section className="st-drawer-sec">
            <div className="cp-step-title">
              <span className="cp-step-no done">
                <Check size={12} strokeWidth={3} />
              </span>
              多 AI 生态发布渠道
            </div>
            <div className="st-eco-groups">
              {CHANNEL_ECOSYSTEM_GROUPS.map((group) => {
                const groupChannels = STUDIO_CHANNELS.filter((c) => c.ecosystem === group.id);
                return (
                  <div key={group.id} className="st-eco-group">
                    <div className="st-eco-head">
                      <strong>{group.label}</strong>
                      <span className="cp-dim">{group.hint}</span>
                    </div>
                    <div className="st-eco-grid" role="radiogroup" aria-label={group.label}>
                      {groupChannels.map((ch) => {
                        const Icon = STUDIO_CHANNEL_ICONS[ch.id] || Globe;
                        const selected = channelId === ch.id;
                        return (
                          <button
                            key={ch.id}
                            type="button"
                            role="radio"
                            aria-checked={selected}
                            className={`st-ch-pill ${selected ? 'selected' : ''}`}
                            title={ch.desc}
                            onClick={() => onSelectChannel(ch.id)}
                          >
                            <Icon size={13} />
                            <span className="st-ch-name">{ch.short}</span>
                            <em className="st-ch-ai">{ch.aiHint}</em>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                );
              })}
            </div>
          </section>

          {/* Step 3: 绑定权威事实（带检索与原文预览） */}
          <section className="st-drawer-sec">
            <div className="cp-step-title">
              <span className={`cp-step-no ${pickedFactIds.length > 0 ? 'done' : 'todo'}`}>
                {pickedFactIds.length > 0 ? <Check size={12} strokeWidth={3} /> : 3}
              </span>
              绑定已审核权威事实
              <span className="cp-step-aside">
                <span className="cp-dim">
                  {pickedFactIds.length}/{facts.length}
                </span>
                <button type="button" className="cp-link" onClick={onPickAllFacts}>
                  全选
                </button>
                <button type="button" className="cp-link" onClick={onClearFacts}>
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
                <span>当前项目尚无已审核事实。请先到「权威事实库」审核签发，否则禁止起草。</span>
              </div>
            ) : (
              <>
                <div className="st-fact-tools">
                  <label className="st-search-box">
                    <Search size={13} />
                    <input
                      value={factSearch}
                      onChange={(e) => setFactSearch(e.target.value)}
                      placeholder="搜索事实标题、广审号或正文…"
                    />
                  </label>
                  {factCategories.length > 1 && (
                    <div className="st-chip-bar">
                      <button
                        type="button"
                        className={`st-chip ${factCategory === 'all' ? 'active' : ''}`}
                        onClick={() => setFactCategory('all')}
                      >
                        全部
                      </button>
                      {factCategories.map((cat) => (
                        <button
                          key={cat}
                          type="button"
                          className={`st-chip ${factCategory === cat ? 'active' : ''}`}
                          onClick={() => setFactCategory(cat)}
                        >
                          {cat}
                        </button>
                      ))}
                    </div>
                  )}
                </div>

                <div className="cp-fact-list st-fact-drawer-list">
                  {filteredFacts.map((f) => {
                    const checked = pickedFactIds.includes(f.id);
                    const expanded = previewFactId === f.id;
                    return (
                      <div key={f.id} className={`st-fact-row ${checked ? 'on' : ''}`}>
                        <div className="st-fact-top">
                          <label className="st-fact-check">
                            <input type="checkbox" checked={checked} onChange={() => onToggleFact(f.id)} />
                            <span className="cp-fact-body">
                              <strong>{f.title}</strong>
                              <em>
                                {f.category} · v{f.current_version}
                                {f.approval_number && <b className="cp-tag good">广审 {f.approval_number}</b>}
                                {f.expiry_state === 'expiring_soon' && <b className="cp-tag warn">即将到期</b>}
                                {f.expiry_state === 'expired' && <b className="cp-tag danger">已过期</b>}
                              </em>
                            </span>
                          </label>
                          <button
                            type="button"
                            className={`cp-btn ghost icon ${expanded ? 'active' : ''}`}
                            title={expanded ? '收起原文' : '预览事实原文'}
                            aria-label={expanded ? '收起原文' : '预览事实原文'}
                            onClick={() => setPreviewFactId(expanded ? null : f.id)}
                          >
                            <Eye size={14} />
                          </button>
                        </div>
                        {expanded && (
                          <div className="st-fact-preview">
                            <div className="cp-dim">
                              <Database size={11} style={{ verticalAlign: '-1px', marginRight: 4 }} />
                              {f.approval_number ? `批准文号：${f.approval_number}` : '无广审文号'}
                              {f.expires_at ? ` · 有效期至 ${f.expires_at.slice(0, 10)}` : ''}
                            </div>
                            <p>{f.content_text}</p>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
                <span className="cp-hint">
                  提示：勾选子集立即用于「快速结构预览」与右侧「事实核验」；当前后端模型起草接口会自动锚定本院全部有效已审核事实（后端升级后将支持按子集精准传参）。
                </span>
              </>
            )}
          </section>
        </div>

        <footer className="st-drawer-foot">
          <button
            type="button"
            className="cp-btn"
            disabled={pickedFactIds.length === 0}
            onClick={() => {
              onGeneratePreview();
              onClose();
            }}
          >
            <Wand2 size={14} />
            生成结构预览
          </button>
          <button
            type="button"
            className="cp-btn primary"
            disabled={!canRunRealModel}
            onClick={() => {
              onClose();
              onRunRealModelDraft();
            }}
          >
            {generatingReal ? <Loader2 size={14} className="cp-spin" /> : <Sparkles size={14} />}
            {generatingReal ? '模型起草中…' : 'AI 起草到画布'}
          </button>
        </footer>
      </div>
    </div>
  );
}
