import { useState, type FormEvent } from 'react';
import {
  CalendarClock,
  CheckCircle2,
  Globe2,
  Layers,
  Send,
  Share2,
  ShieldCheck,
} from 'lucide-react';
import type { WorkflowDraftItem } from '../../../api/types';
import { PrototypeBadge } from '../../../shared/geoCharts';
import { useGeoStore } from '../../../shared/geoStore';

interface PublishQueueItem {
  id: string;
  draftTitle: string;
  channels: string[];
  mode: 'immediate' | 'scheduled';
  scheduledAt: string;
  autoReprobe: boolean;
  status: string;
}

const CHANNEL_CONNECTORS = [
  {
    id: 'zhimei_hub',
    name: '智媒总平台矩阵分发',
    badge: '优先对接总台',
    connected: true,
    desc: '直接复用公司智媒总平台已绑定的媒体矩阵与审核分发能力，零重复建设。',
  },
  {
    id: 'wechat_mp',
    name: '微信公众号官方草稿箱 API',
    badge: '官方合规接口',
    connected: false,
    desc: '自动排版推入机构服务号/订阅号草稿箱，运营一键群发，零封号风险。',
  },
  {
    id: 'official_cms',
    name: '机构官网 CMS / Webhook',
    badge: '同步更新 llms.txt',
    connected: true,
    desc: '推送文章至机构官网专栏，同时自动刷新 MedicalClinic Schema 与 /llms.txt。',
  },
  {
    id: 'third_party_brief',
    name: '知乎 / 小红书 / 百家号成品包',
    badge: '安全防封号',
    connected: true,
    desc: '一键导出含广审号与免责声明的多渠道成品包，支持发布后回链追踪收录。',
  },
];

export default function AutoPublishPanel({
  drafts,
  onGoReview,
}: {
  drafts: WorkflowDraftItem[];
  onGoReview: () => void;
}) {
  const { notify } = useGeoStore();
  const approvedDrafts = drafts.filter(
    (d) => d.status === 'approved' || d.status === 'published'
  );

  const [selectedDraftId, setSelectedDraftId] = useState(approvedDrafts[0]?.id || '');
  const [pickedChannels, setPickedChannels] = useState<string[]>([
    'zhimei_hub',
    'official_cms',
  ]);
  const [publishMode, setPublishMode] = useState<'immediate' | 'scheduled'>('scheduled');
  const [scheduleTime, setScheduleTime] = useState('2026-12-05T10:00');
  const [autoReprobe, setAutoReprobe] = useState(true);
  const [queue, setQueue] = useState<PublishQueueItem[]>([
    {
      id: 'pubq_demo_1',
      draftTitle: approvedDrafts[0]?.title || '上海旗舰院 · 执业资质与四维验真科普页（示例排期）',
      channels: ['机构官网 CMS / Webhook', '智媒总平台矩阵分发'],
      mode: 'scheduled',
      scheduledAt: '每周三 10:00 定时分发',
      autoReprobe: true,
      status: '待 B 线接通分发执行器',
    },
  ]);

  const toggleChannel = (id: string) => {
    setPickedChannels((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  };

  const handleEnqueue = (e: FormEvent) => {
    e.preventDefault();
    const target = approvedDrafts.find((d) => d.id === selectedDraftId) || approvedDrafts[0];
    if (!target || pickedChannels.length === 0) return;
    const channelNames = CHANNEL_CONNECTORS.filter((c) => pickedChannels.includes(c.id)).map(
      (c) => c.name
    );
    setQueue((prev) => [
      {
        id: `pubq_${Date.now()}`,
        draftTitle: target.title,
        channels: channelNames,
        mode: publishMode,
        scheduledAt: publishMode === 'immediate' ? '立即推送' : scheduleTime.replace('T', ' '),
        autoReprobe,
        status: '已加入前端排期队列（待 B 线接通 API）',
      },
      ...prev,
    ]);
    notify('已创建审后分发排期任务（并挂载 T+7/T+14 自动复测）。');
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {/* Compliance Hard Gate Notice */}
      <section
        className="card"
        style={{
          borderColor: 'var(--border-strong)',
          background: 'var(--accent-soft)',
          padding: '14px 18px',
        }}
      >
        <div className="section-head">
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <ShieldCheck size={20} color="var(--accent)" />
            <div>
              <strong>医美审后自动分发门禁（先人工终审签发，后定时自动分发）</strong>
              <div className="muted">
                严禁 AI 未经审核直接发公网：仅「已签发可发布」状态的内容允许进入分发队列，确保 100% 符合医疗广告监管。
              </div>
            </div>
          </div>
          <PrototypeBadge line="B 线" note="自动分发 UI 已就绪 · B 线待接渠道 API" />
        </div>
      </section>

      {/* 4 Channel Connector Cards */}
      <section className="card">
        <div className="section-head" style={{ marginBottom: 14 }}>
          <div>
            <h3>官方与智媒分发渠道配置</h3>
            <span className="muted">分层对接正规官方接口与智媒总台通道，杜绝黑产模拟登录导致蓝 V 封号</span>
          </div>
        </div>
        <div className="channel-card-grid">
          {CHANNEL_CONNECTORS.map((ch) => (
            <div key={ch.id} className="channel-card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                <strong style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 14 }}>
                  {ch.id === 'zhimei_hub' ? (
                    <Layers size={15} color="var(--accent)" />
                  ) : ch.id === 'official_cms' ? (
                    <Globe2 size={15} color="var(--good)" />
                  ) : (
                    <Share2 size={15} color="#60a5fa" />
                  )}
                  {ch.name}
                </strong>
                <span className={`badge ${ch.connected ? 'good' : 'warn'}`}>
                  {ch.connected ? '预置通道' : '待授权'}
                </span>
              </div>
              <span className="muted" style={{ lineHeight: 1.5 }}>{ch.desc}</span>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 'auto' }}>
                <span className="badge accent">{ch.badge}</span>
                <button
                  type="button"
                  className="btn"
                  onClick={() => notify(`「${ch.name}」配置弹窗将在 B 线对接渠道 Webhook/AppID 后启用。`)}
                >
                  配置凭据
                </button>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Create Scheduled Publish Task + Queue */}
      <div className="grid-2">
        <section className="card">
          <h3 style={{ marginTop: 0, marginBottom: 12 }}>创建审后分发 / 定时发布任务</h3>
          {approvedDrafts.length === 0 ? (
            <div className="alert">
              当前项目还没有「已签发可发布」的内容稿件（现有 {drafts.length} 份草稿待审核）。请先在「双栏合规终审」签发后再执行自动分发。
              <div style={{ marginTop: 10 }}>
                <button type="button" className="btn primary" onClick={onGoReview}>
                  前往双栏合规终审
                </button>
              </div>
            </div>
          ) : (
            <form onSubmit={handleEnqueue} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              <div className="field">
                <label>选择已终审签发的内容（仅允许已签发版本）</label>
                <select
                  value={selectedDraftId || approvedDrafts[0].id}
                  onChange={(e) => setSelectedDraftId(e.target.value)}
                >
                  {approvedDrafts.map((d) => (
                    <option key={d.id} value={d.id}>
                      [v{d.current_revision}] {d.title}
                    </option>
                  ))}
                </select>
              </div>

              <div className="field">
                <label>勾选目标分发渠道</label>
                <div className="chip-row">
                  {CHANNEL_CONNECTORS.map((c) => (
                    <button
                      key={c.id}
                      type="button"
                      className={`chip ${pickedChannels.includes(c.id) ? 'active' : ''}`}
                      onClick={() => toggleChannel(c.id)}
                    >
                      {c.name}
                    </button>
                  ))}
                </div>
              </div>

              <div className="grid-2">
                <div className="field">
                  <label>分发时机</label>
                  <select
                    value={publishMode}
                    onChange={(e) => setPublishMode(e.target.value as 'immediate' | 'scheduled')}
                  >
                    <option value="scheduled">定时发布（排期）</option>
                    <option value="immediate">立即推送</option>
                  </select>
                </div>
                {publishMode === 'scheduled' && (
                  <div className="field">
                    <label>计划发布时间</label>
                    <input
                      type="datetime-local"
                      value={scheduleTime}
                      onChange={(e) => setScheduleTime(e.target.value)}
                    />
                  </div>
                )}
              </div>

              <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13 }}>
                <input
                  type="checkbox"
                  checked={autoReprobe}
                  onChange={(e) => setAutoReprobe(e.target.checked)}
                />
                发布成功后自动创建 T+7 天 / T+14 天定时复测，闭环验证 AI 收录与排名提升
              </label>

              <button type="submit" className="btn primary" style={{ alignSelf: 'flex-start' }}>
                <Send size={14} />
                加入自动分发排期
              </button>
            </form>
          )}
        </section>

        <section className="card">
          <div className="section-head" style={{ marginBottom: 12 }}>
            <h3>待发 / 定时分发排期队列</h3>
            <span className="badge">{queue.length} 项</span>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {queue.map((item) => (
              <div
                key={item.id}
                style={{
                  padding: 12,
                  borderRadius: 10,
                  border: '1px solid var(--border)',
                  background: 'var(--surface-elevated)',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                  <strong>{item.draftTitle}</strong>
                  <span className="badge accent">
                    <CalendarClock size={12} />
                    {item.scheduledAt}
                  </span>
                </div>
                <div className="muted" style={{ marginTop: 6 }}>
                  分发渠道：{item.channels.join('、')}
                </div>
                <div className="muted" style={{ marginTop: 4, fontSize: 12 }}>
                  <CheckCircle2 size={12} style={{ verticalAlign: '-2px', marginRight: 4 }} />
                  {item.status} {item.autoReprobe ? '· 已关联 T+7/T+14 自动复测' : ''}
                </div>
              </div>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}
