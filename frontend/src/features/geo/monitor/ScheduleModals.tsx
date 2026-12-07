import type { FormEvent } from 'react';
import { ChevronRight } from 'lucide-react';
import type {
  GeoBatchItem,
  GeoScheduleItem,
  MonitorPlatformInfo,
  ScheduleFrequencyType,
  ScheduleQuestionScope,
} from '../../../api/types';
import { ModalDialog, SideDrawer } from '../../../shared/geoComponents';

const WEEKDAY_OPTIONS: { value: number; label: string }[] = [
  { value: 1, label: '周一' },
  { value: 2, label: '周二' },
  { value: 3, label: '周三' },
  { value: 4, label: '周四' },
  { value: 5, label: '周五' },
  { value: 6, label: '周六' },
  { value: 7, label: '周日' },
];

export function ScheduleFormModal({
  editingPlan,
  saving,
  name,
  setName,
  frequencyType,
  setFrequencyType,
  weekdays,
  toggleWeekday,
  runTime,
  setRunTime,
  availablePlatforms,
  pickedPlatforms,
  togglePlatform,
  questionScope,
  setQuestionScope,
  sourceBatchOptions,
  pickedBatches,
  toggleBatch,
  serviceLineOptions,
  pickedServiceLines,
  toggleServiceLine,
  intentOptions,
  pickedIntents,
  toggleIntent,
  formMatchedCount,
  p0AlertEnabled,
  setP0AlertEnabled,
  webhookInput,
  setWebhookInput,
  clearWebhook,
  setClearWebhook,
  onSubmit,
  onClose,
}: {
  editingPlan: GeoScheduleItem | null;
  saving: boolean;
  name: string;
  setName: (v: string) => void;
  frequencyType: ScheduleFrequencyType;
  setFrequencyType: (v: ScheduleFrequencyType) => void;
  weekdays: number[];
  toggleWeekday: (d: number) => void;
  runTime: string;
  setRunTime: (v: string) => void;
  availablePlatforms: MonitorPlatformInfo[];
  pickedPlatforms: string[];
  togglePlatform: (pid: string) => void;
  questionScope: ScheduleQuestionScope;
  setQuestionScope: (v: ScheduleQuestionScope) => void;
  sourceBatchOptions: string[];
  pickedBatches: string[];
  toggleBatch: (b: string) => void;
  serviceLineOptions: string[];
  pickedServiceLines: string[];
  toggleServiceLine: (s: string) => void;
  intentOptions: string[];
  pickedIntents: string[];
  toggleIntent: (i: string) => void;
  formMatchedCount: number;
  p0AlertEnabled: boolean;
  setP0AlertEnabled: (v: boolean) => void;
  webhookInput: string;
  setWebhookInput: (v: string) => void;
  clearWebhook: boolean;
  setClearWebhook: (v: boolean) => void;
  onSubmit: (e: FormEvent) => void;
  onClose: () => void;
}) {
  return (
    <ModalDialog
      title={editingPlan ? '编辑定时监测巡检计划' : '新建定时监测巡检计划'}
      subtitle="保存后写入 PostgreSQL，后台调度器每 60 秒扫描到期计划并异步并发执行"
      onClose={onClose}
    >
      <form onSubmit={onSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div className="field">
          <label>计划名称 *</label>
          <input
            required
            placeholder="例如：上海热玛吉高意向周巡检"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </div>

        <div className="grid-2">
          <div className="field">
            <label>执行频率</label>
            <select
              value={frequencyType}
              onChange={(e) => setFrequencyType(e.target.value as ScheduleFrequencyType)}
            >
              <option value="daily">每天定时巡检</option>
              <option value="weekly">每周指定星期</option>
              <option value="post_publish">发布后自动复测（待 B 线发布流联调）</option>
            </select>
          </div>
          <div className="field">
            <label>触发时间（北京时间）</label>
            <input
              type="time"
              value={runTime}
              disabled={frequencyType === 'post_publish'}
              onChange={(e) => setRunTime(e.target.value)}
            />
          </div>
        </div>

        {frequencyType === 'weekly' && (
          <div className="field">
            <label>选择执行星期</label>
            <div className="chip-row">
              {WEEKDAY_OPTIONS.map((d) => (
                <button
                  key={d.value}
                  type="button"
                  className={`chip ${weekdays.includes(d.value) ? 'active' : ''}`}
                  onClick={() => toggleWeekday(d.value)}
                >
                  {d.label}
                </button>
              ))}
            </div>
          </div>
        )}

        {frequencyType === 'post_publish' && (
          <div className="alert">
            「发布后自动复测」已保留数据库配置字段，目前待与 B 线内容发布回链流联调自动触发；保存后可随时点击「立即执行」手动复测。
          </div>
        )}

        <div className="field">
          <label>巡检 AI 平台 *</label>
          <div className="chip-row">
            {availablePlatforms.map((p) => (
              <button
                key={p.id}
                type="button"
                className={`chip ${pickedPlatforms.includes(p.id) ? 'active' : ''}`}
                onClick={() => togglePlatform(p.id)}
              >
                <span>{p.label}</span>
                <span className="muted" style={{ fontSize: 11 }}>
                  {p.configured ? 'Key已配' : '未配Key'}
                </span>
              </button>
            ))}
          </div>
        </div>

        <div className="field">
          <label>题集范围</label>
          <select
            value={questionScope}
            onChange={(e) => setQuestionScope(e.target.value as ScheduleQuestionScope)}
          >
            <option value="benchmark">核心基准池（推荐 · 口径稳定控预算）</option>
            <option value="all_active">项目全部启用标准问法</option>
            <option value="high_priority">仅高优先级问题</option>
            <option value="service_line">按医美业务线筛选</option>
            <option value="intent">按用户意图筛选</option>
            <option value="source_batch">按专题 / 导入批次筛选</option>
          </select>
        </div>

        {questionScope === 'source_batch' && (
          <div className="field">
            <label>选择专题 / 导入批次</label>
            {sourceBatchOptions.length ? (
              <div className="chip-row">
                {sourceBatchOptions.map((b) => (
                  <button
                    key={b}
                    type="button"
                    className={`chip ${pickedBatches.includes(b) ? 'active' : ''}`}
                    onClick={() => toggleBatch(b)}
                  >
                    {b}
                  </button>
                ))}
              </div>
            ) : (
              <div className="muted" style={{ fontSize: 12 }}>
                当前项目暂无已打专题标签的问题，可先在问题库批量设置专题标签或通过入库闸门导入。
              </div>
            )}
          </div>
        )}

        {questionScope === 'service_line' && (
          <div className="field">
            <label>选择业务线</label>
            {serviceLineOptions.length ? (
              <div className="chip-row">
                {serviceLineOptions.map((line) => (
                  <button
                    key={line}
                    type="button"
                    className={`chip ${pickedServiceLines.includes(line) ? 'active' : ''}`}
                    onClick={() => toggleServiceLine(line)}
                  >
                    {line}
                  </button>
                ))}
              </div>
            ) : (
              <div className="muted" style={{ fontSize: 12 }}>
                当前题库暂无业务线标签，请先添加问题或改选其他范围。
              </div>
            )}
          </div>
        )}

        {questionScope === 'intent' && (
          <div className="field">
            <label>选择意图分类</label>
            <div className="chip-row">
              {intentOptions.map((intent) => (
                <button
                  key={intent}
                  type="button"
                  className={`chip ${pickedIntents.includes(intent) ? 'active' : ''}`}
                  onClick={() => toggleIntent(intent)}
                >
                  {intent}
                </button>
              ))}
            </div>
          </div>
        )}

        <div className="alert" style={{ fontSize: 12 }}>
          预计命中 <strong>{formMatchedCount} 题</strong> ×{' '}
          <strong>{pickedPlatforms.length} 平台</strong> = 单次最多{' '}
          <strong>{formMatchedCount * pickedPlatforms.length} 条采样</strong>
          （仅成功样本扣减企业月额度，失败样本自动剔除分母）。
        </div>

        <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13 }}>
          <input
            type="checkbox"
            checked={p0AlertEnabled}
            onChange={(e) => setP0AlertEnabled(e.target.checked)}
          />
          命中 P0 医疗资质误述时自动推送企业微信 / 钉钉 Webhook 告警
        </label>

        {p0AlertEnabled && (
          <div className="field">
            <label>
              计划独立 Webhook URL（可选，留空回退系统全局 ALERT_WEBHOOK_URL）
            </label>
            <input
              type="url"
              disabled={clearWebhook}
              placeholder={
                editingPlan?.p0_alert_webhook_configured
                  ? `已配置（${editingPlan.p0_alert_webhook_masked}），留空保持不变`
                  : 'https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=...'
              }
              value={webhookInput}
              onChange={(e) => setWebhookInput(e.target.value)}
            />
            {editingPlan?.p0_alert_webhook_configured && (
              <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, marginTop: 4 }}>
                <input
                  type="checkbox"
                  checked={clearWebhook}
                  onChange={(e) => {
                    setClearWebhook(e.target.checked);
                    if (e.target.checked) setWebhookInput('');
                  }}
                />
                清空已保存的自定义 Webhook
              </label>
            )}
          </div>
        )}

        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
          <button type="button" className="btn" onClick={onClose}>
            取消
          </button>
          <button
            type="submit"
            className="btn primary"
            disabled={saving || !name.trim() || pickedPlatforms.length === 0}
          >
            {saving ? '保存中...' : editingPlan ? '保存修改' : '保存巡检计划'}
          </button>
        </div>
      </form>
    </ModalDialog>
  );
}

export function ScheduleDeleteModal({
  plan,
  onConfirm,
  onClose,
}: {
  plan: GeoScheduleItem;
  onConfirm: () => void;
  onClose: () => void;
}) {
  return (
    <ModalDialog
      title="确认删除定时巡检计划"
      subtitle="将软删除该计划并停止后续定时调度，已生成的历史监测批次与原始回答证据会被完整保留"
      onClose={onClose}
    >
      <div className="alert">
        确定删除「<strong>{plan.name}</strong>」吗？
      </div>
      <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
        <button type="button" className="btn" onClick={onClose}>
          取消
        </button>
        <button type="button" className="btn primary" onClick={onConfirm}>
          确认删除
        </button>
      </div>
    </ModalDialog>
  );
}

export function ScheduleHistoryDrawer({
  plan,
  loading,
  batches,
  statusMeta,
  triggerLabels,
  formatDateTime,
  onOpenBatchEvidence,
  onClose,
}: {
  plan: GeoScheduleItem;
  loading: boolean;
  batches: GeoBatchItem[];
  statusMeta: Record<string, { label: string; tone: string }>;
  triggerLabels: Record<string, string>;
  formatDateTime: (iso: string | null) => string;
  onOpenBatchEvidence: (batchId: string) => void;
  onClose: () => void;
}) {
  return (
    <SideDrawer
      title={`历史执行批次 · ${plan.name}`}
      subtitle="按触发时间倒序展示最近 30 条真实巡检批次，点击可直达对应批次的回答证据"
      onClose={onClose}
    >
      {loading ? (
        <div className="muted" style={{ padding: 20 }}>
          正在加载历史批次...
        </div>
      ) : batches.length === 0 ? (
        <div className="muted" style={{ padding: 20 }}>
          该计划尚未产生执行批次，可点击卡片上的「立即执行」跑一轮真实探测。
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          {batches.map((b) => {
            const st = statusMeta[b.status] || { label: b.status, tone: '' };
            return (
              <div
                key={b.id}
                className="alert"
                style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10 }}
              >
                <div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                    <code>{b.id}</code>
                    <span className={`badge ${st.tone}`}>{st.label}</span>
                    <span className="badge">
                      {triggerLabels[b.trigger_source || 'schedule_manual'] || b.trigger_source}
                    </span>
                  </div>
                  <div className="muted" style={{ marginTop: 4, fontSize: 12 }}>
                    时间：{formatDateTime(b.created_at)} ｜ 进度：
                    {b.completed_count ?? b.valid_count + b.failed_count}/{b.total_count}（有效{' '}
                    {b.valid_count} · 失败 {b.failed_count}
                    {(b.p0_count ?? 0) > 0 ? ` · P0 ${b.p0_count} 条` : ''}）
                  </div>
                </div>
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    onClose();
                    onOpenBatchEvidence(b.id);
                  }}
                >
                  查看证据
                  <ChevronRight size={13} />
                </button>
              </div>
            );
          })}
        </div>
      )}
    </SideDrawer>
  );
}
