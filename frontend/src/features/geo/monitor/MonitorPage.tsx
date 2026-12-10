import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Bot, RefreshCw, Square } from 'lucide-react';
import { api } from '../../../api/client';
import type {
  GeoBatchItem,
  GeoProject,
  GeoQuestionRowItem,
  MonitorPlatformInfo,
} from '../../../api/types';
import type { GeoTab } from '../../../app/navigation';
import { ModalDialog } from '../../../shared/geoComponents';
import { useGeoStore } from '../../../shared/geoStore';
import EvidenceWorkspace from './EvidenceWorkspace';
import ProbeLaunchModal, {
  type ActiveFilterSnapshot,
  type ProbeScopePreset,
} from './ProbeLaunchModal';
import PublishLoopPanel from './PublishLoopPanel';
import QuestionBankWorkspace from './QuestionBankWorkspace';
import QuestionIntakeModal, { type IntakeMode } from './QuestionIntakeModal';
import SchedulePanel from './SchedulePanel';
import './monitor-workspace.css';

export type MonitorSection = 'questions' | 'evidence' | 'schedules';

export default function MonitorPage({
  project,
  section = 'questions',
  onNavigate,
  onQuotaChanged,
}: {
  project: GeoProject;
  section?: MonitorSection;
  onNavigate: (tab: GeoTab) => void;
  onQuotaChanged: () => void;
}) {
  const { notify } = useGeoStore();

  const [platforms, setPlatforms] = useState<MonitorPlatformInfo[]>([]);
  const [batches, setBatches] = useState<GeoBatchItem[]>([]);
  const [activeBatch, setActiveBatch] = useState<GeoBatchItem | null>(null);
  const [refreshToken, setRefreshToken] = useState(0);
  const [knownServiceLines, setKnownServiceLines] = useState<string[]>([]);
  const [scheduleSubTab, setScheduleSubTab] = useState<'plans' | 'publish_loop'>('plans');

  // Cross-section focus state
  const [focusQuestionId, setFocusQuestionId] = useState('');
  const [focusBatchId, setFocusBatchId] = useState('');
  const [recentHighlight, setRecentHighlight] = useState<{
    sourceBatch: string;
    createdCount: number;
    attachedCount: number;
    createdIds: string[];
  } | null>(null);

  // Shared modals
  const [intakeMode, setIntakeMode] = useState<IntakeMode | null>(null);
  const [probeConfig, setProbeConfig] = useState<{
    selectedIds?: string[];
    filter?: ActiveFilterSnapshot;
    defaultScope?: ProbeScopePreset;
  } | null>(null);

  // Manual C-end app answer import modal (uses server-side search instead of loading 797 options!)
  const [showManualImport, setShowManualImport] = useState(false);
  const [manualSearch, setManualSearch] = useState('');
  const [manualCandidates, setManualCandidates] = useState<GeoQuestionRowItem[]>([]);
  const [impQuestionId, setImpQuestionId] = useState('');
  const [impPlatform, setImpPlatform] = useState('豆包');
  const [impAnswer, setImpAnswer] = useState('');
  const [impUrl, setImpUrl] = useState('');
  const [savingManual, setSavingManual] = useState(false);
  const [manualError, setManualError] = useState('');

  const loadShellMeta = useCallback(async () => {
    try {
      const [summary, batchList] = await Promise.all([
        api.monitorSummary(project.id),
        api.listBatches(project.id),
      ]);
      setPlatforms(summary.platforms);
      setBatches(batchList);
      const running = batchList.find((b) => b.status === 'queued' || b.status === 'running') || null;
      setActiveBatch(running);
    } catch {
      // Child workspaces surface their own load errors cleanly
    }
  }, [project.id]);

  useEffect(() => {
    void loadShellMeta();
  }, [loadShellMeta]);

  // Poll active async batch every 2s until finished
  useEffect(() => {
    if (!activeBatch || (activeBatch.status !== 'queued' && activeBatch.status !== 'running')) {
      return;
    }
    const timer = window.setInterval(async () => {
      try {
        const latest = await api.getBatch(project.id, activeBatch.id);
        setActiveBatch(latest);
        if (latest.status !== 'queued' && latest.status !== 'running') {
          window.clearInterval(timer);
          await loadShellMeta();
          setRefreshToken((n) => n + 1);
          onQuotaChanged();
          if (latest.status === 'cancelled') {
            notify(`监测批次已取消：已完成 ${latest.valid_count} 条有效采样。`);
          } else {
            notify(`监测批次完成：有效 ${latest.valid_count} 条，失败 ${latest.failed_count} 条。`);
          }
        }
      } catch {
        // Ignore transient poll errors
      }
    }, 2000);
    return () => window.clearInterval(timer);
  }, [activeBatch, loadShellMeta, notify, onQuotaChanged, project.id]);

  // Load compact searchable question choices ONLY when Manual C-end Import modal is open
  useEffect(() => {
    if (!showManualImport) return;
    let cancelled = false;
    const t = setTimeout(async () => {
      try {
        const res = await api.listQuestionsPaged(project.id, {
          pool: 'all_active',
          q: manualSearch.trim() || undefined,
          only_canonical: true,
          page: 1,
          page_size: 30,
        });
        if (!cancelled) {
          setManualCandidates(res.items);
          setImpQuestionId((prev) =>
            prev && res.items.some((q) => q.id === prev) ? prev : res.items[0]?.id || ''
          );
        }
      } catch {
        // Ignore
      }
    }, 200);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, [showManualImport, manualSearch, project.id]);

  const handleCancelBatch = async () => {
    if (!activeBatch) return;
    try {
      const updated = await api.cancelBatch(project.id, activeBatch.id);
      setActiveBatch(updated);
      notify('已发送取消指令，正在停止剩余探测任务…');
    } catch (err) {
      notify(err instanceof Error ? err.message : '取消监测批次失败');
    }
  };

  const handleRetryBatch = async (batchId: string) => {
    try {
      const res = await api.retryBatchFailed(project.id, batchId);
      setActiveBatch(res.batch);
      notify(`已提交失败重试（共 ${res.retry_count} 条失败样本），正在后台补采…`);
    } catch (err) {
      notify(err instanceof Error ? err.message : '一键重试失败样本出错');
    }
  };

  const handleSubmitManualImport = async (e: FormEvent) => {
    e.preventDefault();
    if (!impQuestionId || !impAnswer.trim()) {
      setManualError('请选择关联问题并粘贴 AI 完整回答文本。');
      return;
    }
    setSavingManual(true);
    setManualError('');
    try {
      const urls = impUrl
        .split(/[\n,\s]+/)
        .map((u) => u.trim())
        .filter((u) => u.startsWith('http'));
      await api.importManualObservation(project.id, {
        question_id: impQuestionId,
        platform: impPlatform,
        answer_text: impAnswer.trim(),
        citation_urls: urls,
      });
      setShowManualImport(false);
      setImpAnswer('');
      setImpUrl('');
      notify('已导入 C 端真实回答并完成解析与权威事实核查');
      await loadShellMeta();
      setRefreshToken((n) => n + 1);
    } catch (err) {
      setManualError(err instanceof Error ? err.message : '导入 C 端回答失败');
    } finally {
      setSavingManual(false);
    }
  };

  const runningBatchProgress =
    activeBatch && (activeBatch.status === 'queued' || activeBatch.status === 'running');

  return (
    <div className="stack">
      {/* Shared Live Async Batch Progress Bar */}
      {runningBatchProgress && activeBatch && (
        <div
          className="card"
          style={{
            borderColor: 'var(--border-strong)',
            background: 'var(--accent-soft)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 12,
            flexWrap: 'wrap',
            padding: '12px 16px',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <Bot size={18} color="var(--accent)" />
            <div>
              <strong>
                异步监测执行中（{activeBatch.completed_count ?? activeBatch.valid_count + activeBatch.failed_count} / {activeBatch.total_count}）
              </strong>
              <div className="muted" style={{ fontSize: 12 }}>
                平台：{activeBatch.platforms.join('、')} · 有效 {activeBatch.valid_count} · 失败 {activeBatch.failed_count}
              </div>
            </div>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <button type="button" className="btn" onClick={() => void loadShellMeta()}>
              <RefreshCw size={13} />
              刷新
            </button>
            <button type="button" className="btn" onClick={handleCancelBatch}>
              <Square size={13} />
              取消任务
            </button>
          </div>
        </div>
      )}

      {/* Section 1: Full-Width High-Craft Question Bank Workspace */}
      {section === 'questions' && (
        <QuestionBankWorkspace
          project={project}
          refreshToken={refreshToken}
          recentHighlight={recentHighlight}
          onClearRecentHighlight={() => setRecentHighlight(null)}
          onOpenIntake={(mode) => setIntakeMode(mode)}
          onOpenProbe={(opts) => setProbeConfig(opts)}
          onOpenEvidenceForQuestion={(qid) => {
            setFocusQuestionId(qid);
            setFocusBatchId('');
            onNavigate('monitor_evidence');
          }}
          onServiceLinesLoaded={setKnownServiceLines}
        />
      )}

      {/* Section 2: Zero-Chip-Wall Evidence & Multi-Platform Matrix Workspace */}
      {section === 'evidence' && (
        <EvidenceWorkspace
          project={project}
          batches={batches}
          refreshToken={refreshToken}
          focusQuestionId={focusQuestionId}
          focusBatchId={focusBatchId}
          onClearFocusQuestion={() => setFocusQuestionId('')}
          onOpenProbe={() => setProbeConfig({ defaultScope: 'benchmark' })}
          onOpenManualImport={() => {
            setManualError('');
            setShowManualImport(true);
          }}
          onRetryBatch={handleRetryBatch}
          onNavigate={onNavigate}
        />
      )}

      {/* Section 3: Scheduled Monitoring Plans + Publish Verification & Reprobe Loop */}
      {section === 'schedules' && (
        <div className="stack">
          <div className="ga-scope">
            <div className="ga-segmented" role="tablist" aria-label="巡检与发布复测视图切换">
              <button
                type="button"
                role="tab"
                aria-selected={scheduleSubTab === 'plans'}
                className={`ga-seg-btn ${scheduleSubTab === 'plans' ? 'active' : ''}`}
                onClick={() => setScheduleSubTab('plans')}
              >
                智能巡检调度
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={scheduleSubTab === 'publish_loop'}
                className={`ga-seg-btn ${scheduleSubTab === 'publish_loop' ? 'active' : ''}`}
                onClick={() => setScheduleSubTab('publish_loop')}
              >
                发布验收与复测闭环
              </button>
            </div>
          </div>

          {scheduleSubTab === 'plans' ? (
            <SchedulePanel
              project={project}
              platforms={platforms}
              onQuotaChanged={() => {
                onQuotaChanged();
                setRefreshToken((n) => n + 1);
              }}
              onOpenBatchEvidence={(bid) => {
                setFocusBatchId(bid);
                setFocusQuestionId('');
                onNavigate('monitor_evidence');
              }}
            />
          ) : (
            <PublishLoopPanel
              project={project}
              platforms={platforms}
              refreshToken={refreshToken}
              onReprobeLaunched={(batch) => {
                setActiveBatch(batch);
                void loadShellMeta();
              }}
              onOpenBatchEvidence={(bid) => {
                setFocusBatchId(bid);
                setFocusQuestionId('');
                onNavigate('monitor_evidence');
              }}
            />
          )}
        </div>
      )}

      {/* Unified 3-Step Intake Governance Modal */}
      {intakeMode && (
        <QuestionIntakeModal
          project={project}
          initialMode={intakeMode}
          existingServiceLines={knownServiceLines}
          onClose={() => setIntakeMode(null)}
          onCommitted={(info) => {
            setIntakeMode(null);
            setRecentHighlight(info);
            setRefreshToken((n) => n + 1);
            void loadShellMeta();
          }}
        />
      )}

      {/* Budget-Aware Online Probe Launcher Modal */}
      {probeConfig && (
        <ProbeLaunchModal
          project={project}
          platforms={platforms}
          selectedQuestionIds={probeConfig.selectedIds}
          currentFilter={probeConfig.filter}
          defaultScope={probeConfig.defaultScope}
          onClose={() => setProbeConfig(null)}
          onLaunched={(batch) => {
            setProbeConfig(null);
            setActiveBatch(batch);
            void loadShellMeta();
          }}
        />
      )}

      {/* Manual C-End Real App Answer Import Modal */}
      {showManualImport && (
        <ModalDialog
          title="导入 C 端 App 真实回答快照"
          subtitle="将豆包 / Kimi / DeepSeek / 智谱 / 千问 / 元宝 App 实测回答粘贴落库，自动解析推荐顺位、官网引用与 P0 事实冲突"
          onClose={() => setShowManualImport(false)}
        >
          <form className="stack" onSubmit={handleSubmitManualImport}>
            {manualError && <div className="error-box">{manualError}</div>}
            <div className="field">
              <label>搜索并选择关联监测问题</label>
              <input
                value={manualSearch}
                onChange={(e) => setManualSearch(e.target.value)}
                placeholder="输入关键词快速缩小问题范围…"
                style={{ marginBottom: 6 }}
              />
              <select
                value={impQuestionId}
                onChange={(e) => setImpQuestionId(e.target.value)}
                required
              >
                {manualCandidates.map((q) => (
                  <option key={q.id} value={q.id}>
                    [{q.service_line}] {q.text}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label>来源 AI 平台</label>
              <select value={impPlatform} onChange={(e) => setImpPlatform(e.target.value)}>
                <option value="豆包">豆包</option>
                <option value="DeepSeek">DeepSeek</option>
                <option value="智谱清言">智谱清言</option>
                <option value="Kimi">Kimi</option>
                <option value="千问">千问</option>
                <option value="元宝">元宝</option>
              </select>
            </div>
            <div className="field">
              <label>AI 完整回答文本 *</label>
              <textarea
                rows={5}
                required
                value={impAnswer}
                onChange={(e) => setImpAnswer(e.target.value)}
                placeholder="粘贴 C 端 AI 返回的完整回答内容…"
              />
            </div>
            <div className="field">
              <label>附带引用链接（选填，每行一条 https:// 链接）</label>
              <textarea
                rows={2}
                value={impUrl}
                onChange={(e) => setImpUrl(e.target.value)}
                placeholder="https://..."
              />
            </div>
            <div className="form-actions" style={{ justifyContent: 'flex-end' }}>
              <button type="button" className="btn" onClick={() => setShowManualImport(false)}>
                取消
              </button>
              <button type="submit" className="btn primary" disabled={savingManual}>
                {savingManual ? '解析入库中…' : '导入并自动解析核查'}
              </button>
            </div>
          </form>
        </ModalDialog>
      )}
    </div>
  );
}
