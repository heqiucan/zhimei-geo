import { useState, type FormEvent } from 'react';
import { Bell, CalendarClock, CheckCircle2, Play, Plus, Trash2 } from 'lucide-react';
import type { GeoProject } from '../../../api/types';
import { ModalDialog } from '../../../shared/geoComponents';
import { PrototypeBadge } from '../../../shared/geoCharts';
import { useGeoStore } from '../../../shared/geoStore';

interface SchedulePlan {
  id: string;
  name: string;
  frequency: string;
  runTime: string;
  platforms: string[];
  questionScope: string;
  p0AlertWebhook: boolean;
  reprobeAfterPublish: boolean;
  enabled: boolean;
  lastRunAt: string;
  lastResult: string;
}

export default function SchedulePanel({
  project,
  questionCount,
}: {
  project: GeoProject;
  questionCount: number;
}) {
  const { notify } = useGeoStore();
  const [plans, setPlans] = useState<SchedulePlan[]>([
    {
      id: 'sch_core_weekly',
      name: `${project.city || '核心'}高意向问题周巡检`,
      frequency: '每周一、三、五',
      runTime: '09:00',
      platforms: ['DeepSeek', '智谱清言'],
      questionScope: `高优先级问题集（当前共 ${questionCount} 题）`,
      p0AlertWebhook: true,
      reprobeAfterPublish: true,
      enabled: true,
      lastRunAt: '计划中 · 待接入后台调度器',
      lastResult: '预计每次消耗约 8 监测额度',
    },
    {
      id: 'sch_p0_daily',
      name: 'P0 机构资质误述每日防线巡检',
      frequency: '每天',
      runTime: '10:30',
      platforms: ['智谱清言'],
      questionScope: '仅「资质核验」意图问题',
      p0AlertWebhook: true,
      reprobeAfterPublish: false,
      enabled: true,
      lastRunAt: '计划中 · 待接入后台调度器',
      lastResult: '命中 P0 误述自动推企微/钉钉',
    },
    {
      id: 'sch_post_publish',
      name: '合规稿件发布后 7天/14天 自动复测',
      frequency: '发布回链后自动触发',
      runTime: 'T+7 / T+14 天',
      platforms: ['DeepSeek', '智谱清言'],
      questionScope: '关联已登记发布的草稿目标问题',
      p0AlertWebhook: false,
      reprobeAfterPublish: true,
      enabled: false,
      lastRunAt: '未启用',
      lastResult: '用于自动验收可见度环比提升',
    },
  ]);

  const [showCreate, setShowCreate] = useState(false);
  const [name, setName] = useState('');
  const [frequency, setFrequency] = useState('每周一、三、五');
  const [runTime, setRunTime] = useState('09:00');
  const [pickedPlatforms, setPickedPlatforms] = useState<string[]>(['DeepSeek', '智谱清言']);
  const [alertOn, setAlertOn] = useState(true);

  const togglePlatform = (p: string) => {
    setPickedPlatforms((prev) =>
      prev.includes(p) ? prev.filter((item) => item !== p) : [...prev, p]
    );
  };

  const handleCreate = (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim() || pickedPlatforms.length === 0) return;
    setPlans((prev) => [
      {
        id: `sch_${Date.now()}`,
        name: name.trim(),
        frequency,
        runTime,
        platforms: pickedPlatforms,
        questionScope: `当前项目全部启用问题（${questionCount} 题）`,
        p0AlertWebhook: alertOn,
        reprobeAfterPublish: false,
        enabled: true,
        lastRunAt: '刚刚创建（前端原型态）',
        lastResult: '待 A 线接通 APScheduler 后自动执行',
      },
      ...prev,
    ]);
    setName('');
    setShowCreate(false);
    notify('定时巡检计划已加入界面列表（待 A 线接入后端调度持久化）。');
  };

  const togglePlan = (id: string) => {
    setPlans((prev) =>
      prev.map((item) => (item.id === id ? { ...item, enabled: !item.enabled } : item))
    );
  };

  const deletePlan = (id: string) => {
    setPlans((prev) => prev.filter((item) => item.id !== id));
    notify('已移除该定时任务计划。');
  };

  return (
    <section className="card">
      <div className="section-head" style={{ marginBottom: 14 }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <h3>定时监测巡检与自动复测计划</h3>
            <PrototypeBadge line="A 线" note="定时调度 UI 已就绪 · A 线待接后端" />
          </div>
          <p className="muted" style={{ margin: '6px 0 0' }}>
            无需每天手动点击监测：按周期自动跑完高意向题集，生成环比趋势，发现 P0 资质误述即时推送企微 / 钉钉告警。
          </p>
        </div>
        <button type="button" className="btn primary" onClick={() => setShowCreate(true)}>
          <Plus size={15} />
          新建定时巡检
        </button>
      </div>

      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        {plans.map((plan) => (
          <div
            key={plan.id}
            style={{
              padding: 16,
              borderRadius: 12,
              border: '1px solid var(--border)',
              background: 'var(--surface-elevated)',
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              gap: 14,
              flexWrap: 'wrap',
              opacity: plan.enabled ? 1 : 0.62,
            }}
          >
            <div style={{ flex: 1, minWidth: 260 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <CalendarClock size={16} color="var(--accent)" />
                <strong>{plan.name}</strong>
                <span className="badge accent">
                  {plan.frequency} · {plan.runTime}
                </span>
                {plan.p0AlertWebhook && (
                  <span className="badge good">
                    <Bell size={11} />
                    P0 企微/钉钉预警
                  </span>
                )}
              </div>
              <div className="muted" style={{ marginTop: 6 }}>
                覆盖平台：{plan.platforms.join('、')} ｜ 题集范围：{plan.questionScope}
              </div>
              <div className="muted" style={{ marginTop: 4, fontSize: 12 }}>
                <CheckCircle2 size={12} style={{ verticalAlign: '-2px', marginRight: 4 }} />
                {plan.lastRunAt} · {plan.lastResult}
              </div>
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <button
                type="button"
                className="btn"
                onClick={() =>
                  notify(`「${plan.name}」为界面原型；A 线接通后台异步队列后可一键触发试跑。`)
                }
              >
                <Play size={13} />
                立即试跑
              </button>
              <button
                type="button"
                aria-label={plan.enabled ? '停用定时任务' : '启用定时任务'}
                className={`switch-pill ${plan.enabled ? 'on' : ''}`}
                onClick={() => togglePlan(plan.id)}
              />
              <button
                type="button"
                className="btn"
                aria-label="删除定时任务"
                onClick={() => deletePlan(plan.id)}
              >
                <Trash2 size={13} />
              </button>
            </div>
          </div>
        ))}
      </div>

      {showCreate && (
        <ModalDialog
          title="新建定时监测巡检计划"
          subtitle="对应 A 线待建接口：POST /api/v1/geo/projects/{id}/monitor/schedules"
          onClose={() => setShowCreate(false)}
        >
          <form onSubmit={handleCreate} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <div className="field">
              <label>计划名称</label>
              <input
                required
                placeholder="例如：上海热玛吉竞品每周二巡检"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </div>
            <div className="grid-2">
              <div className="field">
                <label>执行频率</label>
                <select value={frequency} onChange={(e) => setFrequency(e.target.value)}>
                  <option value="每天">每天</option>
                  <option value="每周一、三、五">每周一、三、五</option>
                  <option value="每周一">每周一</option>
                  <option value="每月 1 日 / 15 日">每月 1 日 / 15 日</option>
                </select>
              </div>
              <div className="field">
                <label>触发时间（北京时间）</label>
                <input type="time" value={runTime} onChange={(e) => setRunTime(e.target.value)} />
              </div>
            </div>
            <div className="field">
              <label>巡检 AI 平台</label>
              <div className="chip-row">
                {['DeepSeek', '智谱清言', '豆包', 'Kimi'].map((p) => (
                  <button
                    key={p}
                    type="button"
                    className={`chip ${pickedPlatforms.includes(p) ? 'active' : ''}`}
                    onClick={() => togglePlatform(p)}
                  >
                    {p}
                  </button>
                ))}
              </div>
            </div>
            <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13 }}>
              <input
                type="checkbox"
                checked={alertOn}
                onChange={(e) => setAlertOn(e.target.checked)}
              />
              检测到 P0 医疗资质误述或可见度下跌超过 10% 时，自动推送企业微信 / 钉钉告警
            </label>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
              <button type="button" className="btn" onClick={() => setShowCreate(false)}>
                取消
              </button>
              <button type="submit" className="btn primary">
                保存巡检计划
              </button>
            </div>
          </form>
        </ModalDialog>
      )}
    </section>
  );
}
