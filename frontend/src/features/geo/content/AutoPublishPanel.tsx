import { useState, type FormEvent } from 'react';
import { api } from '../../../api/client';
import type { WorkflowDraftItem } from '../../../api/types';
import { useGeoStore } from '../../../shared/geoStore';
import { PUBLISH_CHANNELS, channelShort } from './compliance/channels';

const PLAN_LABEL = { planned: '待发布', done: '已发布', cancelled: '已取消' };

function tomorrowTen() {
  const d = new Date(Date.now() + 86400000);
  const two = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}T10:00`;
}

export default function AutoPublishPanel({
  projectId,
  drafts,
  canWrite,
  onUpdated,
  onGoReview,
}: {
  projectId: string;
  drafts: WorkflowDraftItem[];
  canWrite: boolean;
  onUpdated: (draft: WorkflowDraftItem) => void;
  onGoReview: () => void;
}) {
  const { notify } = useGeoStore();
  const ready = drafts.filter((d) => d.status === 'approved' || d.status === 'published');
  const [draftId, setDraftId] = useState('');
  const [channel, setChannel] = useState('official_web');
  const [when, setWhen] = useState(tomorrowTen);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const target = ready.find((d) => d.id === draftId) || ready[0];
  const plans = drafts
    .flatMap((d) => d.publish_plans.map((plan) => ({ plan, draft: d })))
    .sort((a, b) => (a.plan.scheduled_at < b.plan.scheduled_at ? -1 : 1));

  const run = async (action: () => Promise<WorkflowDraftItem>, done: string) => {
    setBusy(true);
    setError('');
    try {
      onUpdated(await action());
      notify(done);
    } catch (err) {
      setError(err instanceof Error ? err.message : '操作失败');
    } finally {
      setBusy(false);
    }
  };

  const handleAdd = (e: FormEvent) => {
    e.preventDefault();
    if (!target || !when) return;
    void run(
      () =>
        api.createPublishPlan(projectId, target.id, {
          channel,
          scheduled_at: new Date(when).toISOString(),
          note,
        }),
      '已加入发布计划。'
    );
  };

  return (
    <div className="rv-plans">
      <div className="alert">
        发布渠道接口尚未接通，系统不会自动发帖。到时间后请手工发布，再在审校台登记链接，对应计划会标记为已发布。
      </div>
      {error && <div className="alert error">{error}</div>}

      <section className="card">
        <h3>安排发布</h3>
        {!target ? (
          <>
            <p className="muted">还没有审核通过的内容。</p>
            <button type="button" className="btn primary" onClick={onGoReview}>
              去审校
            </button>
          </>
        ) : (
          <form className="rv-plan-form" onSubmit={handleAdd}>
            <div className="field">
              <label htmlFor="pp-draft">内容</label>
              <select id="pp-draft" value={target.id} onChange={(e) => setDraftId(e.target.value)}>
                {ready.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.title}（v{d.current_revision}）
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="pp-channel">渠道</label>
              <select id="pp-channel" value={channel} onChange={(e) => setChannel(e.target.value)}>
                {PUBLISH_CHANNELS.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="pp-when">计划时间</label>
              <input id="pp-when" type="datetime-local" required value={when} onChange={(e) => setWhen(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="pp-note">备注</label>
              <input id="pp-note" maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} />
            </div>
            <button type="submit" className="btn primary" disabled={busy || !canWrite}>
              加入计划
            </button>
          </form>
        )}
      </section>

      <section className="card">
        <h3>计划列表</h3>
        {plans.length === 0 ? (
          <p className="muted">还没有发布计划。</p>
        ) : (
          <div className="table-scroll">
            <table className="table">
              <thead>
                <tr>
                  <th>内容</th>
                  <th>渠道</th>
                  <th>计划时间</th>
                  <th>状态</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {plans.map(({ plan, draft }) => {
                  const due = plan.status === 'planned' && new Date(plan.scheduled_at).getTime() < Date.now();
                  return (
                    <tr key={plan.id}>
                      <td>
                        <strong>{draft.title}</strong>
                        {plan.note && <div className="muted">{plan.note}</div>}
                      </td>
                      <td>{channelShort(plan.channel)}</td>
                      <td>{new Date(plan.scheduled_at).toLocaleString('zh-CN', { hour12: false })}</td>
                      <td>
                        <span className={`badge ${due ? 'warn' : plan.status === 'done' ? 'good' : ''}`}>
                          {due ? '已到期，请发布' : PLAN_LABEL[plan.status]}
                        </span>
                      </td>
                      <td>
                        {plan.status === 'planned' && canWrite && (
                          <button
                            type="button"
                            className="btn"
                            disabled={busy}
                            onClick={() =>
                              void run(() => api.cancelPublishPlan(projectId, draft.id, plan.id), '计划已取消。')
                            }
                          >
                            取消
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
