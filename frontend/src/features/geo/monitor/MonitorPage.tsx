import { useState, type FormEvent } from 'react';
import {
  Bot,
  ChevronRight,
  ExternalLink,
  FileSpreadsheet,
  Plus,
  RefreshCw,
  ScanSearch,
  Search,
  ShieldAlert,
  Sparkles,
  Upload,
} from 'lucide-react';
import type { GeoProject } from '../../../api/types';
import type { GeoTab } from '../../../app/navigation';
import {
  HighlightedText,
  ModalDialog,
  PreviewTag,
  SideDrawer,
} from '../../../shared/geoComponents';
import type { PreviewObservation, PreviewQuestion } from '../../../shared/geoPreviewData';
import { useGeoStore } from '../../../shared/geoStore';

const FANOUT_SUGGESTIONS = (city: string, topic: string) => [
  { text: `${city}做${topic}哪家医疗美容医院有官方四维验真？`, intent: '品类与城市找院' as const },
  { text: `${topic}正规机构和生活美容院有什么区别？怎么查卫健委资质？`, intent: '资质核验' as const },
  { text: `${topic}和同类光电项目在作用层次、恢复期上怎么选？`, intent: '术式客观对比' as const },
  { text: `${city}做${topic}面诊前必问医生哪几个问题？禁忌症有哪些？`, intent: '避坑与口碑' as const },
];

export default function MonitorPage({
  project,
  onNavigate,
}: {
  project: GeoProject;
  onNavigate: (tab: GeoTab) => void;
}) {
  const {
    getProjectData,
    addQuestions,
    addManualObservation,
    retryObservation,
    createTask,
    notify,
  } = useGeoStore();
  const data = getProjectData(project);

  const [search, setSearch] = useState('');
  const [selectedQuestionId, setSelectedQuestionId] = useState('');
  const [platform, setPlatform] = useState('全部平台');
  const [captureMode, setCaptureMode] = useState('全部轨道');
  const [statusFilter, setStatusFilter] = useState('全部状态');
  const [selectedObsId, setSelectedObsId] = useState('');

  const [showAddQuestion, setShowAddQuestion] = useState(false);
  const [showFanout, setShowFanout] = useState(false);
  const [showCsvImport, setShowCsvImport] = useState(false);
  const [showProbeConfirm, setShowProbeConfirm] = useState(false);
  const [showManualImport, setShowManualImport] = useState(false);

  // Add question form
  const [newQText, setNewQText] = useState('');
  const [newQIntent, setNewQIntent] = useState<PreviewQuestion['intent']>('品类与城市找院');
  const [newQPriority, setNewQPriority] = useState<PreviewQuestion['priority']>('高');

  // Fan-out modal
  const [fanoutTopic, setFanoutTopic] = useState('热玛吉五代');
  const [fanoutPicked, setFanoutPicked] = useState<Record<number, boolean>>({
    0: true,
    1: true,
    2: true,
    3: false,
  });

  // CSV paste import
  const [csvText, setCsvText] = useState(
    `${project.city || '上海'}超声炮官方授权机构怎么查？,资质核验,高\n敏感肌做完光电抗衰一般几天恢复？,避坑与口碑,中`
  );

  // Manual App Import drawer
  const [impQuestionId, setImpQuestionId] = useState(data.questions[0]?.id || '');
  const [impPlatform, setImpPlatform] = useState<'豆包' | 'DeepSeek' | 'Kimi'>('豆包');
  const [impAnswer, setImpAnswer] = useState('');
  const [impUrl, setImpUrl] = useState('');

  const selectedObs = data.observations.find((o) => o.id === selectedObsId) || null;

  const filteredObs = data.observations.filter((row) => {
    const q = data.questions.find((item) => item.id === row.question_id);
    if (selectedQuestionId && row.question_id !== selectedQuestionId) return false;
    if (search && q && !q.text.includes(search)) return false;
    if (platform !== '全部平台' && row.platform !== platform) return false;
    if (captureMode === '官方 API' && row.capture_mode !== 'api_auto') return false;
    if (captureMode === 'C 端人工' && row.capture_mode !== 'manual_app') return false;
    if (statusFilter === 'P0 误述' && row.risk_level !== 'p0') return false;
    if (statusFilter === '未提及' && !(row.status === 'ok' && !row.mentioned)) return false;
    if (statusFilter === '采样失败' && row.status !== 'failed') return false;
    return true;
  });

  const handleAddQuestion = (e: FormEvent) => {
    e.preventDefault();
    if (!newQText.trim()) return;
    addQuestions(project, [
      {
        text: newQText.trim(),
        city: project.city || '上海',
        service_line: '抗衰光电',
        intent: newQIntent,
        priority: newQPriority,
        source_type: 'manual',
      },
    ]);
    setNewQText('');
    setShowAddQuestion(false);
  };

  const handleApplyFanout = () => {
    const candidates = FANOUT_SUGGESTIONS(project.city || '上海', fanoutTopic);
    const added = candidates
      .filter((_, idx) => fanoutPicked[idx])
      .map((item) => ({
        text: item.text,
        city: project.city || '上海',
        service_line: fanoutTopic,
        intent: item.intent,
        priority: '高' as const,
        source_type: 'fanout' as const,
      }));
    addQuestions(project, added);
    setShowFanout(false);
  };

  const handleCsvImport = (e: FormEvent) => {
    e.preventDefault();
    const lines = csvText
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter(Boolean);
    const parsed = lines.map((line) => {
      const [text, intentRaw, priorityRaw] = line.split(/[，,]/).map((s) => s.trim());
      const intent: PreviewQuestion['intent'] =
        intentRaw === '资质核验' || intentRaw === '术式客观对比' || intentRaw === '避坑与口碑'
          ? intentRaw
          : '品类与城市找院';
      const priority: PreviewQuestion['priority'] =
        priorityRaw === '高' || priorityRaw === '低' ? priorityRaw : '中';
      return {
        text,
        city: project.city || '上海',
        service_line: '抗衰光电',
        intent,
        priority,
        source_type: 'csv' as const,
      };
    });
    addQuestions(project, parsed.filter((x) => x.text));
    setShowCsvImport(false);
  };

  const handleManualImport = (e: FormEvent) => {
    e.preventDefault();
    if (!impAnswer.trim()) return;
    addManualObservation(project, {
      question_id: impQuestionId || data.questions[0].id,
      platform: impPlatform,
      answer_text: impAnswer,
      url: impUrl,
    });
    setImpAnswer('');
    setImpUrl('');
    setShowManualImport(false);
  };

  const sendToOptimize = (obs: PreviewObservation) => {
    createTask(project, obs.question_id, obs.risk_level === 'p0' ? 'p0' : 'p1');
    setSelectedObsId('');
    onNavigate('optimize');
  };

  const estimatedQuota = data.questions.length * 3;
  const brandTerms = [project.brand_name, project.clinic_name, ...project.brand_aliases, ...project.doctor_names];
  const riskTerms = ['生活美容会所', '暂无法确认', ...project.competitors];

  return (
    <>
      <section className="card">
        <div className="section-head" style={{ marginBottom: 14 }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
              <h2>目标问题库与双轨监测</h2>
              <PreviewTag label="A 线 · 支持双轨录入与实时联动" />
            </div>
            <p className="muted" style={{ margin: '6px 0 0' }}>
              当前 {data.questions.length} 个医美目标问题 · 强制区分「官方联网 API」与「C 端 App 人工导入」口径
            </p>
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button type="button" className="btn" onClick={() => setShowAddQuestion(true)}>
              <Plus size={15} />
              手动加题
            </button>
            <button type="button" className="btn" onClick={() => setShowCsvImport(true)}>
              <FileSpreadsheet size={15} />
              批量导入
            </button>
            <button type="button" className="btn" onClick={() => setShowFanout(true)}>
              <Sparkles size={15} />
              Intent 扇出扩题
            </button>
            <button type="button" className="btn" onClick={() => setShowManualImport(true)}>
              <Upload size={15} />
              导入 C 端真实回答
            </button>
            <button type="button" className="btn primary" onClick={() => setShowProbeConfirm(true)}>
              <ScanSearch size={15} />
              发起在线监测
            </button>
          </div>
        </div>

        <div className="chip-row" style={{ marginBottom: 14 }}>
          <button
            type="button"
            className={`chip ${selectedQuestionId === '' ? 'active' : ''}`}
            onClick={() => setSelectedQuestionId('')}
          >
            全部问题 ({data.questions.length})
          </button>
          {data.questions.map((q) => (
            <button
              key={q.id}
              type="button"
              className={`chip ${selectedQuestionId === q.id ? 'active' : ''}`}
              onClick={() => setSelectedQuestionId((prev) => (prev === q.id ? '' : q.id))}
            >
              <strong style={{ color: q.priority === '高' ? 'var(--accent)' : 'var(--text-muted)' }}>
                {q.priority}
              </strong>
              <span>{q.intent}</span>
              <span>{q.text.length > 18 ? `${q.text.slice(0, 18)}…` : q.text}</span>
            </button>
          ))}
        </div>

        <div className="filter-bar" style={{ marginBottom: 14 }}>
          <label className="search-box">
            <Search size={15} color="var(--text-muted)" />
            <input
              aria-label="搜索监测问题"
              placeholder="按问题关键词筛选..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </label>
          <select className="filter-select" value={platform} onChange={(e) => setPlatform(e.target.value)}>
            <option>全部平台</option>
            <option>豆包</option>
            <option>DeepSeek</option>
            <option>Kimi</option>
          </select>
          <select className="filter-select" value={captureMode} onChange={(e) => setCaptureMode(e.target.value)}>
            <option>全部轨道</option>
            <option>官方 API</option>
            <option>C 端人工</option>
          </select>
          <select className="filter-select" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
            <option>全部状态</option>
            <option>P0 误述</option>
            <option>未提及</option>
            <option>采样失败</option>
          </select>
        </div>

        <div className="table-scroll">
          <table className="table">
            <thead>
              <tr>
                <th>问题 / 意图</th>
                <th>平台与轨道</th>
                <th>品牌提及</th>
                <th>来源引用</th>
                <th>竞品出现</th>
                <th>风险诊断</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {filteredObs.map((row) => {
                const q = data.questions.find((item) => item.id === row.question_id);
                return (
                  <tr key={row.id}>
                    <td>
                      <strong>{q?.text || row.question_id}</strong>
                      <div className="muted">{q?.city} · {q?.intent}</div>
                    </td>
                    <td>
                      <div>{row.platform}</div>
                      <span className={`badge ${row.capture_mode === 'manual_app' ? 'info' : ''}`}>
                        {row.capture_mode === 'manual_app' ? 'C 端人工' : '官方 API'}
                      </span>
                    </td>
                    <td>
                      {row.status === 'failed' ? (
                        '—'
                      ) : row.mentioned ? (
                        <span className="badge good">已提及</span>
                      ) : (
                        <span className="badge">未提及</span>
                      )}
                    </td>
                    <td>
                      {row.status === 'failed'
                        ? '—'
                        : row.cited
                          ? `${row.citations.length} 条引用`
                          : '无引用'}
                    </td>
                    <td className="muted">
                      {row.competitors_found.length ? row.competitors_found.join('、') : '—'}
                    </td>
                    <td>
                      {row.status === 'failed' ? (
                        <span className="badge warn">采样失败（剔除分母）</span>
                      ) : row.risk_level === 'p0' ? (
                        <span className="badge danger">P0 疑似误述</span>
                      ) : row.risk_level === 'p1' ? (
                        <span className="badge warn">覆盖缺口</span>
                      ) : (
                        <span className="badge good">正常观察</span>
                      )}
                    </td>
                    <td>
                      {row.status === 'failed' ? (
                        <button
                          type="button"
                          className="btn"
                          onClick={() => retryObservation(project, row.id)}
                        >
                          <RefreshCw size={14} />
                          单条重试
                        </button>
                      ) : (
                        <button
                          type="button"
                          className="btn"
                          onClick={() => setSelectedObsId(row.id)}
                        >
                          查看证据
                          <ChevronRight size={14} />
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {filteredObs.length === 0 && (
            <div className="muted" style={{ padding: '20px 12px', textAlign: 'center' }}>
              当前筛选条件下暂无监测记录，可点击上方“全部问题”重置筛选。
            </div>
          )}
        </div>
      </section>

      {selectedObs && (
        <SideDrawer
          title="原始回答证据与实体高亮解析"
          subtitle={`${selectedObs.platform} · ${selectedObs.capture_mode === 'manual_app' ? 'C 端 App 人工采集' : '官方联网 API'} · ${selectedObs.created_at}`}
          onClose={() => setSelectedObsId('')}
        >
          {selectedObs.risk_level === 'p0' && (
            <div className="risk-strip">
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <ShieldAlert size={18} color="var(--danger)" />
                <span>
                  <strong>P0 高危误述预警</strong>：{selectedObs.inaccurate_reason}
                </span>
              </div>
              <button
                type="button"
                className="btn"
                onClick={() => notify('企微/钉钉高危预警推送将在 Sprint 2 接入 Webhook。')}
              >
                推送企微预警
              </button>
            </div>
          )}

          <div>
            <div className="muted" style={{ marginBottom: 6 }}>原始提问</div>
            <strong>{data.questions.find((q) => q.id === selectedObs.question_id)?.text}</strong>
          </div>

          <div>
            <div className="section-head" style={{ marginBottom: 6 }}>
              <span className="muted">平台原始回答（绿=我方实体 · 红=竞品/误述信号）</span>
            </div>
            <blockquote className="evidence-quote">
              <HighlightedText
                text={selectedObs.answer_text}
                brandTerms={brandTerms}
                riskTerms={riskTerms}
              />
            </blockquote>
          </div>

          <div>
            <div className="muted" style={{ marginBottom: 6 }}>抽取的引用信源</div>
            {selectedObs.citations.length ? (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {selectedObs.citations.map((c, idx) => (
                  <div
                    key={idx}
                    className="alert"
                    style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}
                  >
                    <div>
                      <strong>{c.channel_label}</strong> · <code>{c.domain}</code>
                      <div className="muted">{c.url}</div>
                    </div>
                    <span className={`badge ${c.is_official ? 'good' : ''}`}>
                      {c.is_official ? '官方域名' : '第三方信源'}
                      <ExternalLink size={12} />
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <div className="muted">本条回答未提供外部引用链接。</div>
            )}
          </div>

          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
            <button type="button" className="btn primary" onClick={() => sendToOptimize(selectedObs)}>
              <Bot size={15} />
              一键转入诊断优化队列
            </button>
          </div>
        </SideDrawer>
      )}

      {showAddQuestion && (
        <ModalDialog title="添加医美目标问题" onClose={() => setShowAddQuestion(false)}>
          <form onSubmit={handleAddQuestion} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div className="field">
              <label>目标问题 *</label>
              <input
                required
                value={newQText}
                onChange={(e) => setNewQText(e.target.value)}
                placeholder={`例如：${project.city || '上海'}做热玛吉正规医院怎么查资质？`}
              />
            </div>
            <div className="grid-2">
              <div className="field">
                <label>医美意图分类</label>
                <select
                  value={newQIntent}
                  onChange={(e) => setNewQIntent(e.target.value as PreviewQuestion['intent'])}
                >
                  <option>品类与城市找院</option>
                  <option>资质核验</option>
                  <option>术式客观对比</option>
                  <option>避坑与口碑</option>
                </select>
              </div>
              <div className="field">
                <label>优先级</label>
                <select
                  value={newQPriority}
                  onChange={(e) => setNewQPriority(e.target.value as PreviewQuestion['priority'])}
                >
                  <option>高</option>
                  <option>中</option>
                  <option>低</option>
                </select>
              </div>
            </div>
            <button type="submit" className="btn primary">保存目标问题</button>
          </form>
        </ModalDialog>
      )}

      {showCsvImport && (
        <ModalDialog
          title="批量导入医美目标问题（CSV / 逐行粘贴）"
          subtitle="每行格式：问题文本,意图分类,优先级（意图与优先级可省略）"
          onClose={() => setShowCsvImport(false)}
        >
          <form onSubmit={handleCsvImport} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div className="field">
              <label>批量问题文本</label>
              <textarea rows={7} value={csvText} onChange={(e) => setCsvText(e.target.value)} />
            </div>
            <button type="submit" className="btn primary">解析并批量入库</button>
          </form>
        </ModalDialog>
      )}

      {showFanout && (
        <ModalDialog
          title="Intent Agent · 医美问题扇出扩题（Query Fan-out）"
          subtitle="输入核心品项，按国内医美四大高意向意图自动发散候选问题"
          onClose={() => setShowFanout(false)}
        >
          <div className="field">
            <label>核心品项关键词（自动结合城市：{project.city || '上海'}）</label>
            <input value={fanoutTopic} onChange={(e) => setFanoutTopic(e.target.value)} />
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {FANOUT_SUGGESTIONS(project.city || '上海', fanoutTopic).map((item, idx) => (
              <label key={idx} className="alert" style={{ display: 'flex', gap: 10, alignItems: 'flex-start', cursor: 'pointer' }}>
                <input
                  type="checkbox"
                  checked={Boolean(fanoutPicked[idx])}
                  onChange={(e) => setFanoutPicked((p) => ({ ...p, [idx]: e.target.checked }))}
                />
                <div>
                  <span className="badge accent" style={{ marginBottom: 4 }}>{item.intent}</span>
                  <div>{item.text}</div>
                </div>
              </label>
            ))}
          </div>
          <button type="button" className="btn primary" onClick={handleApplyFanout}>
            <Sparkles size={15} />
            将勾选问题加入监测库
          </button>
        </ModalDialog>
      )}

      {showProbeConfirm && (
        <ModalDialog
          title="发起在线双轨监测 · 额度预估确认"
          subtitle="防止批量误点消耗企业 API 额度，启动前强制确认"
          onClose={() => setShowProbeConfirm(false)}
        >
          <div className="alert">
            <div>目标问题数：<strong>{data.questions.length} 题</strong></div>
            <div>监测平台：<strong>豆包、DeepSeek、Kimi（3 平台官方联网 API）</strong></div>
            <div>预计消耗本月监测额度：<strong>{estimatedQuota} 条</strong></div>
            <div className="muted" style={{ marginTop: 6 }}>
              异常熔断保护：单平台连续报错 10 次自动暂停；失败样本不计入分母且支持单条重试。
            </div>
          </div>
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10 }}>
            <button type="button" className="btn" onClick={() => setShowProbeConfirm(false)}>取消</button>
            <button
              type="button"
              className="btn primary"
              onClick={() => {
                setShowProbeConfirm(false);
                notify(`预览确认成功（预估 ${estimatedQuota} 条）。真实官方联网 API 探测将在 Sprint 1 接入。`);
              }}
            >
              确认发起监测（预览）
            </button>
          </div>
        </ModalDialog>
      )}

      {showManualImport && (
        <SideDrawer
          title="导入 C 端 App 真实回答（轨道 B）"
          subtitle="粘贴手机豆包 / DeepSeek / Kimi 的真实回答，实时更新总览与报告"
          onClose={() => setShowManualImport(false)}
        >
          <form onSubmit={handleManualImport} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div className="field">
              <label>关联目标问题</label>
              <select value={impQuestionId} onChange={(e) => setImpQuestionId(e.target.value)}>
                {data.questions.map((q) => (
                  <option key={q.id} value={q.id}>{q.text}</option>
                ))}
              </select>
            </div>
            <div className="field">
              <label>来源平台（手机/网页 C 端）</label>
              <select
                value={impPlatform}
                onChange={(e) => setImpPlatform(e.target.value as '豆包' | 'DeepSeek' | 'Kimi')}
              >
                <option>豆包</option>
                <option>DeepSeek</option>
                <option>Kimi</option>
              </select>
            </div>
            <div className="field">
              <label>C 端原始回答全文 *</label>
              <textarea
                required
                rows={7}
                value={impAnswer}
                onChange={(e) => setImpAnswer(e.target.value)}
                placeholder="请粘贴你在手机 App 里实际看到的 AI 回答全文..."
              />
            </div>
            <div className="field">
              <label>回答附带的引用链接（可选）</label>
              <input
                value={impUrl}
                onChange={(e) => setImpUrl(e.target.value)}
                placeholder="https://www.zhihu.com/question/..."
              />
            </div>
            <button type="submit" className="btn primary">保存并自动解析入表</button>
          </form>
        </SideDrawer>
      )}
    </>
  );
}
