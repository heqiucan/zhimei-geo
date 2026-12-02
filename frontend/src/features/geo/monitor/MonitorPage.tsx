import { useCallback, useEffect, useState, type FormEvent } from 'react';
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
import { api } from '../../../api/client';
import type {
  GeoObservationItem,
  GeoProject,
  GeoQuestionItem,
  MonitorPlatformInfo,
} from '../../../api/types';
import type { GeoTab } from '../../../app/navigation';
import { HighlightedText, ModalDialog, SideDrawer } from '../../../shared/geoComponents';
import { useGeoStore } from '../../../shared/geoStore';

export default function MonitorPage({
  project,
  onNavigate,
  onQuotaChanged,
}: {
  project: GeoProject;
  onNavigate: (tab: GeoTab) => void;
  onQuotaChanged: () => void;
}) {
  const { notify } = useGeoStore();
  const [questions, setQuestions] = useState<GeoQuestionItem[]>([]);
  const [observations, setObservations] = useState<GeoObservationItem[]>([]);
  const [platforms, setPlatforms] = useState<MonitorPlatformInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [search, setSearch] = useState('');
  const [selectedQuestionId, setSelectedQuestionId] = useState('');
  const [platformFilter, setPlatformFilter] = useState('');
  const [captureFilter, setCaptureFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [selectedObs, setSelectedObs] = useState<GeoObservationItem | null>(null);

  const [showAddQuestion, setShowAddQuestion] = useState(false);
  const [showCsvImport, setShowCsvImport] = useState(false);
  const [showFanout, setShowFanout] = useState(false);
  const [showProbeConfirm, setShowProbeConfirm] = useState(false);
  const [showManualImport, setShowManualImport] = useState(false);

  // Add single question
  const [newQText, setNewQText] = useState('');
  const [newQIntent, setNewQIntent] = useState('品类与城市找院');
  const [newQPriority, setNewQPriority] = useState<'high' | 'medium' | 'low'>('high');

  // CSV paste
  const [csvText, setCsvText] = useState(
    `${project.city || '上海'}热玛吉正规医疗美容医院有哪些？,品类与城市找院,high\n${project.brand_name}在${project.city || '上海'}正规吗？有官方仪器授权吗？,资质核验,high`
  );

  // Fan-out
  const [fanoutTopic, setFanoutTopic] = useState('热玛吉五代');
  const [fanoutCandidates, setFanoutCandidates] = useState<
    { text: string; city: string; service_line: string; intent: string; priority: 'high' | 'medium' | 'low'; source_type: 'fanout' }[]
  >([]);
  const [fanoutPicked, setFanoutPicked] = useState<Record<number, boolean>>({});

  // Online probe platforms
  const [selectedPlatforms, setSelectedPlatforms] = useState<string[]>(['zhipu']);
  const [probing, setProbing] = useState(false);

  // Manual C-end app import
  const [impQuestionId, setImpQuestionId] = useState('');
  const [impPlatform, setImpPlatform] = useState('豆包');
  const [impAnswer, setImpAnswer] = useState('');
  const [impUrl, setImpUrl] = useState('');
  const [saving, setSaving] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [summary, qList, obsList] = await Promise.all([
        api.monitorSummary(project.id),
        api.listQuestions(project.id),
        api.listObservations(project.id),
      ]);
      setPlatforms(summary.platforms);
      setQuestions(qList);
      setObservations(obsList);
      setImpQuestionId((prev) => (prev && qList.some((q) => q.id === prev) ? prev : qList[0]?.id || ''));
      const configured = summary.platforms.filter((p) => p.configured).map((p) => p.id);
      if (configured.length) {
        setSelectedPlatforms((prev) => (prev.length ? prev : [configured[0]]));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载监测数据失败');
    } finally {
      setLoading(false);
    }
  }, [project.id]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const filteredObs = observations.filter((row) => {
    if (selectedQuestionId && row.question_id !== selectedQuestionId) return false;
    if (search && !row.question_text.includes(search) && !row.answer_text.includes(search)) return false;
    if (platformFilter && row.platform !== platformFilter) return false;
    if (captureFilter && row.capture_mode !== captureFilter) return false;
    if (statusFilter === 'p0' && row.risk_level !== 'p0') return false;
    if (statusFilter === 'unmentioned' && !(row.status === 'ok' && !row.mentioned)) return false;
    if (statusFilter === 'failed' && row.status !== 'failed') return false;
    return true;
  });

  const handleAddQuestion = async (e: FormEvent) => {
    e.preventDefault();
    if (!newQText.trim()) return;
    setSaving(true);
    setError('');
    try {
      await api.createQuestions(project.id, [
        {
          text: newQText.trim(),
          city: project.city || '',
          intent: newQIntent,
          priority: newQPriority,
          source_type: 'manual',
        },
      ]);
      setNewQText('');
      setShowAddQuestion(false);
      notify('已添加目标问题并落库 PostgreSQL。');
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : '添加问题失败');
    } finally {
      setSaving(false);
    }
  };

  const handleCsvImport = async (e: FormEvent) => {
    e.preventDefault();
    const lines = csvText
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter(Boolean);
    const items = lines
      .map((line) => {
        const [text, intentRaw, priorityRaw] = line.split(/[，,]/).map((s) => s.trim());
        const priority: 'high' | 'medium' | 'low' =
          priorityRaw === 'low' || priorityRaw === '低'
            ? 'low'
            : priorityRaw === 'medium' || priorityRaw === '中'
              ? 'medium'
              : 'high';
        return {
          text,
          city: project.city || '',
          intent: intentRaw || '品类与城市找院',
          priority,
          source_type: 'csv' as const,
        };
      })
      .filter((x) => x.text);
    if (!items.length) return;
    setSaving(true);
    setError('');
    try {
      const created = await api.createQuestions(project.id, items);
      setShowCsvImport(false);
      notify(`已批量导入 ${created.length} 个医美目标问题到 PostgreSQL。`);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : '批量导入失败');
    } finally {
      setSaving(false);
    }
  };

  const openFanoutModal = async () => {
    setShowFanout(true);
    try {
      const cands = await api.fanoutPreview(project.id, { topic: fanoutTopic, city: project.city });
      setFanoutCandidates(cands);
      const initPicked: Record<number, boolean> = {};
      cands.forEach((_, idx) => {
        initPicked[idx] = true;
      });
      setFanoutPicked(initPicked);
    } catch (err) {
      setError(err instanceof Error ? err.message : '扩题失败');
    }
  };

  const refreshFanout = async () => {
    try {
      const cands = await api.fanoutPreview(project.id, { topic: fanoutTopic, city: project.city });
      setFanoutCandidates(cands);
      const initPicked: Record<number, boolean> = {};
      cands.forEach((_, idx) => {
        initPicked[idx] = true;
      });
      setFanoutPicked(initPicked);
    } catch (err) {
      setError(err instanceof Error ? err.message : '扩题失败');
    }
  };

  const applyFanout = async () => {
    const picked = fanoutCandidates.filter((_, idx) => fanoutPicked[idx]);
    if (!picked.length) return;
    setSaving(true);
    setError('');
    try {
      const created = await api.createQuestions(project.id, picked);
      setShowFanout(false);
      notify(`已将 ${created.length} 个扇出候选问题写入数据库。`);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : '入库失败');
    } finally {
      setSaving(false);
    }
  };

  const handleRunOnlineBatch = async () => {
    if (!selectedPlatforms.length) return;
    setProbing(true);
    setError('');
    try {
      const res = await api.runOnlineBatch(project.id, {
        platforms: selectedPlatforms,
        question_ids: selectedQuestionId ? [selectedQuestionId] : [],
      });
      setShowProbeConfirm(false);
      notify(
        `在线监测完成：有效 ${res.batch.valid_count} 条，失败 ${res.batch.failed_count} 条（失败样本已剔除分母）。`
      );
      onQuotaChanged();
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : '在线监测执行失败');
    } finally {
      setProbing(false);
    }
  };

  const handleManualImport = async (e: FormEvent) => {
    e.preventDefault();
    if (!impQuestionId || !impAnswer.trim()) return;
    setSaving(true);
    setError('');
    try {
      await api.importManualObservation(project.id, {
        question_id: impQuestionId,
        platform: impPlatform,
        answer_text: impAnswer.trim(),
        citation_urls: impUrl.trim() ? [impUrl.trim()] : [],
      });
      setImpAnswer('');
      setImpUrl('');
      setShowManualImport(false);
      notify('已录入 C 端真实回答并完成本地确定性解析，已落库 PostgreSQL。');
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : '录入失败');
    } finally {
      setSaving(false);
    }
  };

  const handleRetry = async (obs: GeoObservationItem) => {
    setError('');
    try {
      const res = await api.retryObservation(project.id, obs.id);
      notify(`单条重试完成，新状态：${res.status === 'ok' ? '成功' : res.error_code}`);
      onQuotaChanged();
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : '重试失败');
    }
  };

  const handleSendToOptimize = async (obs: GeoObservationItem) => {
    try {
      await api.createWorkflowTask(project.id, { question_id: obs.question_id });
      setSelectedObs(null);
      notify('已创建优化任务并写入数据库，正在前往诊断优化页。');
      onNavigate('optimize');
    } catch (err) {
      setError(err instanceof Error ? err.message : '创建优化任务失败');
    }
  };

  const plannedCount = (selectedQuestionId ? 1 : questions.length) * selectedPlatforms.length;
  const brandTerms = [project.brand_name, project.clinic_name, ...project.brand_aliases, ...project.doctor_names];
  const riskTerms = ['生活美容会所', '暂无法确认', '无医疗资质', ...project.competitors];

  return (
    <>
      <section className="card">
        <div className="section-head" style={{ marginBottom: 14 }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
              <h2>目标问题库与双轨监测</h2>
              <span className="badge good">已接入 PostgreSQL + 真实双轨探针</span>
            </div>
            <p className="muted" style={{ margin: '6px 0 0' }}>
              当前 {questions.length} 个医美目标问题 · {observations.length} 条真实落库监测证据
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
            <button type="button" className="btn" onClick={openFanoutModal}>
              <Sparkles size={15} />
              Intent 扇出扩题
            </button>
            <button
              type="button"
              className="btn"
              disabled={questions.length === 0}
              onClick={() => setShowManualImport(true)}
            >
              <Upload size={15} />
              导入 C 端真实回答
            </button>
            <button
              type="button"
              className="btn primary"
              disabled={questions.length === 0}
              onClick={() => setShowProbeConfirm(true)}
            >
              <ScanSearch size={15} />
              发起在线监测
            </button>
          </div>
        </div>

        {error && (
          <div className="alert error" role="alert" style={{ marginBottom: 14 }}>
            {error}
          </div>
        )}

        <div className="chip-row" style={{ marginBottom: 14 }}>
          <button
            type="button"
            className={`chip ${selectedQuestionId === '' ? 'active' : ''}`}
            onClick={() => setSelectedQuestionId('')}
          >
            全部问题 ({questions.length})
          </button>
          {questions.map((q) => (
            <button
              key={q.id}
              type="button"
              className={`chip ${selectedQuestionId === q.id ? 'active' : ''}`}
              onClick={() => setSelectedQuestionId((prev) => (prev === q.id ? '' : q.id))}
            >
              <strong style={{ color: q.priority === 'high' ? 'var(--accent)' : 'var(--text-muted)' }}>
                {q.priority === 'high' ? '高' : q.priority === 'medium' ? '中' : '低'}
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
              aria-label="搜索监测记录"
              placeholder="按问题或回答关键词筛选..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </label>
          <select className="filter-select" value={platformFilter} onChange={(e) => setPlatformFilter(e.target.value)}>
            <option value="">全部平台</option>
            <option value="智谱清言">智谱清言</option>
            <option value="DeepSeek">DeepSeek</option>
            <option value="豆包">豆包</option>
            <option value="Kimi">Kimi</option>
          </select>
          <select className="filter-select" value={captureFilter} onChange={(e) => setCaptureFilter(e.target.value)}>
            <option value="">全部轨道</option>
            <option value="api_auto">官方 API</option>
            <option value="manual_app">C 端人工</option>
          </select>
          <select className="filter-select" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
            <option value="">全部状态</option>
            <option value="p0">P0 误述</option>
            <option value="unmentioned">未提及</option>
            <option value="failed">采样失败</option>
          </select>
        </div>

        {loading && !questions.length && !observations.length ? (
          <div className="muted" style={{ padding: 20 }}>正在加载监测数据...</div>
        ) : (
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
                {filteredObs.map((row) => (
                  <tr key={row.id}>
                    <td>
                      <strong>{row.question_text}</strong>
                      <div className="muted">{row.question_city} · {row.question_intent}</div>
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
                        <span className="badge warn">失败 ({row.error_code})</span>
                      ) : row.risk_level === 'p0' ? (
                        <span className="badge danger">P0 疑似误述</span>
                      ) : row.risk_level === 'p1' ? (
                        <span className="badge warn">缺口 / 无引用</span>
                      ) : (
                        <span className="badge good">正常观察</span>
                      )}
                    </td>
                    <td>
                      {row.status === 'failed' ? (
                        <button type="button" className="btn" onClick={() => handleRetry(row)}>
                          <RefreshCw size={14} />
                          单条重试
                        </button>
                      ) : (
                        <button type="button" className="btn" onClick={() => setSelectedObs(row)}>
                          查看证据
                          <ChevronRight size={14} />
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {filteredObs.length === 0 && (
              <div className="muted" style={{ padding: '24px 12px', textAlign: 'center' }}>
                {questions.length === 0
                  ? '请先点击上方“手动加题 / Intent 扇出扩题”建立医美问题库。'
                  : '尚无匹配的监测证据，可点击“发起在线监测”或“导入 C 端真实回答”。'}
              </div>
            )}
          </div>
        )}
      </section>

      {selectedObs && (
        <SideDrawer
          title="原始回答证据与规则解析"
          subtitle={`${selectedObs.platform} · ${selectedObs.capture_mode === 'manual_app' ? 'C 端 App 人工采集' : '官方 API'} · ${selectedObs.model_version}`}
          onClose={() => setSelectedObs(null)}
        >
          {selectedObs.risk_level === 'p0' && (
            <div className="risk-strip">
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <ShieldAlert size={18} color="var(--danger)" />
                <span>
                  <strong>P0 高危误述预警</strong>：{selectedObs.inaccurate_reason}
                </span>
              </div>
            </div>
          )}

          <div>
            <div className="muted" style={{ marginBottom: 6 }}>原始提问</div>
            <strong>{selectedObs.question_text}</strong>
          </div>

          <div>
            <div className="muted" style={{ marginBottom: 6 }}>平台原始回答（绿=我方实体 · 红=竞品/风险信号）</div>
            <blockquote className="evidence-quote">
              <HighlightedText text={selectedObs.answer_text} brandTerms={brandTerms} riskTerms={riskTerms} />
            </blockquote>
          </div>

          <div>
            <div className="muted" style={{ marginBottom: 6 }}>抽取的引用信源</div>
            {selectedObs.citations.length ? (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {selectedObs.citations.map((c, idx) => (
                  <div key={idx} className="alert" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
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

          <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
            <button type="button" className="btn primary" onClick={() => handleSendToOptimize(selectedObs)}>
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
                <select value={newQIntent} onChange={(e) => setNewQIntent(e.target.value)}>
                  <option>品类与城市找院</option>
                  <option>资质核验</option>
                  <option>术式客观对比</option>
                  <option>避坑与口碑</option>
                </select>
              </div>
              <div className="field">
                <label>优先级</label>
                <select value={newQPriority} onChange={(e) => setNewQPriority(e.target.value as 'high' | 'medium' | 'low')}>
                  <option value="high">高</option>
                  <option value="medium">中</option>
                  <option value="low">低</option>
                </select>
              </div>
            </div>
            <button type="submit" className="btn primary" disabled={saving}>
              {saving ? '保存中...' : '保存目标问题'}
            </button>
          </form>
        </ModalDialog>
      )}

      {showCsvImport && (
        <ModalDialog
          title="批量导入医美目标问题（逐行 CSV）"
          subtitle="每行格式：问题文本,意图分类,优先级（high/medium/low）"
          onClose={() => setShowCsvImport(false)}
        >
          <form onSubmit={handleCsvImport} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div className="field">
              <label>批量问题文本</label>
              <textarea rows={7} value={csvText} onChange={(e) => setCsvText(e.target.value)} />
            </div>
            <button type="submit" className="btn primary" disabled={saving}>
              {saving ? '导入中...' : '解析并写入 PostgreSQL'}
            </button>
          </form>
        </ModalDialog>
      )}

      {showFanout && (
        <ModalDialog
          title="Intent 扇出扩题（Query Fan-out）"
          subtitle="输入核心医美品项，按四大高意向意图自动发散候选问题"
          onClose={() => setShowFanout(false)}
        >
          <div style={{ display: 'flex', gap: 8 }}>
            <input
              value={fanoutTopic}
              onChange={(e) => setFanoutTopic(e.target.value)}
              style={{ flex: 1, padding: '8px 12px', borderRadius: 8, border: '1px solid var(--border)', background: 'var(--bg)' }}
            />
            <button type="button" className="btn" onClick={refreshFanout}>重新发散</button>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {fanoutCandidates.map((item, idx) => (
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
          <button type="button" className="btn primary" disabled={saving} onClick={applyFanout}>
            <Sparkles size={15} />
            {saving ? '入库中...' : '将勾选问题写入数据库'}
          </button>
        </ModalDialog>
      )}

      {showProbeConfirm && (
        <ModalDialog
          title="发起真实在线监测 · 平台与额度确认"
          subtitle="将真实调用所选平台 API；未配置 Key 的平台会明确标记失败并剔除分母"
          onClose={() => setShowProbeConfirm(false)}
        >
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            {platforms.map((p) => {
              const checked = selectedPlatforms.includes(p.id);
              return (
                <label key={p.id} className="alert" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', cursor: 'pointer' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={(e) =>
                        setSelectedPlatforms((prev) =>
                          e.target.checked ? [...prev, p.id] : prev.filter((id) => id !== p.id)
                        )
                      }
                    />
                    <strong>{p.label}</strong>
                    {p.web_search && <span className="badge info">支持联网搜索</span>}
                  </div>
                  <span className={`badge ${p.configured ? 'good' : 'warn'}`}>
                    {p.configured ? 'Key 已配置' : '未配 Key'}
                  </span>
                </label>
              );
            })}
          </div>
          <div className="alert">
            预计执行：<strong>{plannedCount} 条采样</strong>（仅成功样本扣减企业月度额度；失败样本剔除分母）。
          </div>
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
            <button type="button" className="btn" onClick={() => setShowProbeConfirm(false)}>取消</button>
            <button
              type="button"
              className="btn primary"
              disabled={probing || selectedPlatforms.length === 0 || plannedCount === 0}
              onClick={handleRunOnlineBatch}
            >
              {probing ? '正在真实探测中...' : '确认发起真实探测'}
            </button>
          </div>
        </ModalDialog>
      )}

      {showManualImport && (
        <SideDrawer
          title="导入 C 端 App 真实回答（轨道 B）"
          subtitle="提交后立即执行本地确定性解析并永久落库 PostgreSQL"
          onClose={() => setShowManualImport(false)}
        >
          <form onSubmit={handleManualImport} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div className="field">
              <label>关联目标问题 *</label>
              <select value={impQuestionId} onChange={(e) => setImpQuestionId(e.target.value)}>
                {questions.map((q) => (
                  <option key={q.id} value={q.id}>{q.text}</option>
                ))}
              </select>
            </div>
            <div className="field">
              <label>来源平台（手机/网页 C 端）</label>
              <select value={impPlatform} onChange={(e) => setImpPlatform(e.target.value)}>
                <option value="豆包">豆包</option>
                <option value="DeepSeek">DeepSeek</option>
                <option value="Kimi">Kimi</option>
                <option value="智谱清言">智谱清言</option>
                <option value="腾讯元宝">腾讯元宝</option>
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
            <button type="submit" className="btn primary" disabled={saving}>
              {saving ? '保存解析中...' : '保存并自动解析入库'}
            </button>
          </form>
        </SideDrawer>
      )}
    </>
  );
}
