import { useMemo, useState } from 'react';
import {
  CalendarRange,
  Edit3,
  ExternalLink,
  ListChecks,
  Play,
  Plus,
  Square,
} from 'lucide-react';
import type { GeoScheduleItem, ScheduleTimelineEvent } from '../../../api/types';

interface ScheduleGanttTimelineProps {
  todayDateKey: string;
  events: ScheduleTimelineEvent[];
  plans: GeoScheduleItem[];
  platformLabelMap: Record<string, string>;
  onCreateNew: () => void;
  onEditPlan: (plan: GeoScheduleItem) => void;
  onRunNow: (plan: GeoScheduleItem) => void;
  onCancelBatch: (batchId: string) => void;
  onOpenBatchEvidence: (batchId: string) => void;
}

const WEEKDAY_CN = ['日', '一', '二', '三', '四', '五', '六'];

function addDays(dateKey: string, delta: number): string {
  const [y, m, d] = dateKey.split('-').map(Number);
  const dt = new Date(Date.UTC(y, (m || 1) - 1, (d || 1) + delta));
  const yy = dt.getUTCFullYear();
  const mm = String(dt.getUTCMonth() + 1).padStart(2, '0');
  const dd = String(dt.getUTCDate()).padStart(2, '0');
  return `${yy}-${mm}-${dd}`;
}

function dayMeta(dateKey: string): { weekday: string; dayNum: string; isWeekend: boolean; shortDate: string } {
  const [y, m, d] = dateKey.split('-').map(Number);
  const dt = new Date(Date.UTC(y, (m || 1) - 1, d || 1));
  const dow = dt.getUTCDay();
  return {
    weekday: `周${WEEKDAY_CN[dow]}`,
    dayNum: String(d),
    isWeekend: dow === 0 || dow === 6,
    shortDate: `${m}/${d}`,
  };
}

function formatDayRelative(dateKey: string, todayKey: string): string {
  if (dateKey === todayKey) return '今天';
  if (dateKey === addDays(todayKey, 1)) return '明天';
  if (dateKey === addDays(todayKey, -1)) return '昨天';
  const meta = dayMeta(dateKey);
  return `${meta.shortDate} ${meta.weekday}`;
}

export default function ScheduleGanttTimeline({
  todayDateKey,
  events,
  plans,
  platformLabelMap,
  onCreateNew,
  onEditPlan,
  onRunNow,
  onCancelBatch,
  onOpenBatchEvidence,
}: ScheduleGanttTimelineProps) {
  const [viewMode, setViewMode] = useState<'gantt' | 'list'>('gantt');
  const [hideCompleted, setHideCompleted] = useState(false);
  const [windowDays, setWindowDays] = useState<7 | 14>(14);

  const planById = useMemo(() => {
    const map = new Map<string, GeoScheduleItem>();
    plans.forEach((p) => map.set(p.id, p));
    return map;
  }, [plans]);

  const dateCols = useMemo(() => {
    const startOffset = windowDays === 14 ? -3 : -1;
    const cols: string[] = [];
    for (let i = 0; i < windowDays; i += 1) {
      cols.push(addDays(todayDateKey, startOffset + i));
    }
    return cols;
  }, [todayDateKey, windowDays]);

  const todayColIdx = useMemo(() => dateCols.indexOf(todayDateKey), [dateCols, todayDateKey]);

  const filteredEvents = useMemo(() => {
    return events.filter((ev) => {
      if (hideCompleted && ev.is_past && ev.status === 'completed' && ev.p0_count === 0) {
        return false;
      }
      return true;
    });
  }, [events, hideCompleted]);

  // Group rows for Gantt view: every active schedule + any ad-hoc manual batches in window
  const ganttRows = useMemo(() => {
    const rowMap = new Map<
      string,
      { key: string; name: string; sub: string; schedule: GeoScheduleItem | null; eventsByDate: Map<string, ScheduleTimelineEvent> }
    >();

    plans.forEach((p) => {
      if (!p.is_enabled && !filteredEvents.some((e) => e.schedule_id === p.id)) return;
      rowMap.set(p.id, {
        key: p.id,
        name: p.name,
        sub: `${p.run_time} · ${p.platforms.map((pid) => platformLabelMap[pid] || pid).join('/')}`,
        schedule: p,
        eventsByDate: new Map(),
      });
    });

    filteredEvents.forEach((ev) => {
      if (!dateCols.includes(ev.date_key)) return;
      const rowKey = ev.schedule_id || `manual_${ev.schedule_name}`;
      if (!rowMap.has(rowKey)) {
        rowMap.set(rowKey, {
          key: rowKey,
          name: ev.schedule_name,
          sub: ev.platforms.map((pid) => platformLabelMap[pid] || pid).join('/') || '手动批次',
          schedule: ev.schedule_id ? planById.get(ev.schedule_id) || null : null,
          eventsByDate: new Map(),
        });
      }
      const row = rowMap.get(rowKey)!;
      const prev = row.eventsByDate.get(ev.date_key);
      // Prefer active/running or P0 event if multiple occur on the same date
      if (!prev || ev.status === 'running' || ev.p0_count > prev.p0_count) {
        row.eventsByDate.set(ev.date_key, ev);
      }
    });

    return Array.from(rowMap.values());
  }, [plans, filteredEvents, dateCols, platformLabelMap, planById]);

  const handleEventClick = (ev: ScheduleTimelineEvent) => {
    if (ev.batch_id) {
      onOpenBatchEvidence(ev.batch_id);
      return;
    }
    if (ev.schedule_id) {
      const plan = planById.get(ev.schedule_id);
      if (plan) onEditPlan(plan);
    }
  };

  const labelColWidth = 156;
  const gridTemplate = `${labelColWidth}px repeat(${dateCols.length}, minmax(42px, 1fr))`;

  return (
    <section className="ic-card">
      <div className="ic-card-head">
        <div>
          <h3 className="ic-card-title">
            <CalendarRange size={16} color="#7652E8" />
            巡检调度时间轴
          </h3>
          <div className="muted" style={{ fontSize: 12, marginTop: 2 }}>
            支持横向甘特排期（含今日红线）与竖向明细双视图，点击任意节点可查看证据或编辑排期
          </div>
        </div>
        <span className="badge">{filteredEvents.length} 项日程</span>
      </div>

      {/* Toolbar matching Gantt reference (View switcher + Hide Completed + Zoom + New Event) */}
      <div className="ic-tl-toolbar">
        <div className="ic-tl-toolbar-left">
          <div className="ic-view-switch" role="tablist" aria-label="调度时间轴视图切换">
            <button
              type="button"
              role="tab"
              aria-selected={viewMode === 'gantt'}
              className={`ic-view-btn ${viewMode === 'gantt' ? 'active' : ''}`}
              onClick={() => setViewMode('gantt')}
            >
              <CalendarRange size={13} />
              甘特排期
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={viewMode === 'list'}
              className={`ic-view-btn ${viewMode === 'list' ? 'active' : ''}`}
              onClick={() => setViewMode('list')}
            >
              <ListChecks size={13} />
              列表时间轴
            </button>
          </div>

          <label className="ic-check-label">
            <input
              type="checkbox"
              checked={hideCompleted}
              onChange={(e) => setHideCompleted(e.target.checked)}
            />
            隐藏已完成
          </label>
        </div>

        <div className="ic-tl-toolbar-right">
          {viewMode === 'gantt' && (
            <div className="ic-view-switch" role="group" aria-label="甘特时间跨度">
              <button
                type="button"
                className={`ic-view-btn ${windowDays === 7 ? 'active' : ''}`}
                onClick={() => setWindowDays(7)}
              >
                7 天
              </button>
              <button
                type="button"
                className={`ic-view-btn ${windowDays === 14 ? 'active' : ''}`}
                onClick={() => setWindowDays(14)}
              >
                14 天
              </button>
            </div>
          )}
          <button
            type="button"
            className="btn primary"
            style={{ padding: '5px 11px', fontSize: 12 }}
            onClick={onCreateNew}
          >
            <Plus size={13} />
            新建排期
          </button>
        </div>
      </div>

      {/* Empty State — honest, zero fake bars */}
      {ganttRows.length === 0 && filteredEvents.length === 0 ? (
        <div
          style={{
            padding: '26px 16px',
            borderRadius: 11,
            border: '1px dashed var(--border)',
            textAlign: 'center',
          }}
        >
          <strong>当前尚未排定定时巡检日程</strong>
          <p className="muted" style={{ margin: '6px 0 12px', fontSize: 12.5 }}>
            不展示虚假排期。点击下方「推荐巡检策略模板」或右上角「新建排期」，系统将自动生成未来 14 天甘特日程并按时在后台执行。
          </p>
          <button type="button" className="btn primary" onClick={onCreateNew}>
            <Plus size={14} />
            立即配置第一条巡检排期
          </button>
        </div>
      ) : viewMode === 'gantt' ? (
        /* ── VIEW 1: Horizontal Gantt Calendar ── */
        <div className="ic-gantt-scroll">
          <div className="ic-gantt-grid">
            <div className="ic-gantt-header" style={{ gridTemplateColumns: gridTemplate }}>
              <div className="ic-gantt-col-head">巡检计划 / 任务</div>
              {dateCols.map((dk) => {
                const meta = dayMeta(dk);
                const isToday = dk === todayDateKey;
                return (
                  <div
                    key={dk}
                    className={`ic-gantt-col-head ${meta.isWeekend ? 'weekend' : ''} ${isToday ? 'today' : ''}`}
                  >
                    <span>{isToday ? '今天' : meta.weekday}</span>
                    <span>{meta.shortDate}</span>
                  </div>
                );
              })}
            </div>

            <div className="ic-gantt-body">
              {ganttRows.map((row, rowIdx) => (
                <div
                  key={row.key}
                  className="ic-gantt-row"
                  style={{ gridTemplateColumns: gridTemplate }}
                >
                  <div className="ic-gantt-label">
                    <div className="ic-gantt-label-name" title={row.name}>
                      {row.name}
                    </div>
                    <div className="ic-gantt-label-meta">{row.sub}</div>
                  </div>

                  {dateCols.map((dk, colIdx) => {
                    const meta = dayMeta(dk);
                    const isToday = colIdx === todayColIdx;
                    const ev = row.eventsByDate.get(dk);
                    let pillClass = rowIdx % 2 === 0 ? 'upcoming' : 'upcoming-alt';
                    let pillText = ev?.run_time || '';
                    if (ev) {
                      if (ev.status === 'running' || ev.status === 'queued') {
                        pillClass = 'running';
                        const pct =
                          ev.total_count > 0
                            ? Math.round((ev.completed_count / ev.total_count) * 100)
                            : 0;
                        pillText = `${pct}%`;
                      } else if (ev.p0_count > 0 || ev.status === 'failed' || ev.status === 'partial_failed') {
                        pillClass = 'alert';
                        pillText = ev.p0_count > 0 ? `P0·${ev.p0_count}` : '异常';
                      } else if (ev.status === 'completed') {
                        pillClass = 'completed';
                        pillText = '完成';
                      }
                    }

                    return (
                      <div
                        key={dk}
                        className={`ic-gantt-cell ${meta.isWeekend ? 'weekend' : ''} ${isToday ? 'today' : ''}`}
                      >
                        {isToday && (
                          <div className="ic-today-line" style={{ left: '50%' }}>
                            {rowIdx === 0 && <span className="ic-today-dot" />}
                          </div>
                        )}
                        {ev && (
                          <button
                            type="button"
                            className={`ic-gantt-pill ${pillClass}`}
                            title={`${ev.schedule_name} · ${ev.date_key} ${ev.run_time} · ${ev.status}${ev.p0_count > 0 ? ` · ${ev.p0_count} 条 P0 误述` : ''}`}
                            onClick={() => handleEventClick(ev)}
                          >
                            {pillText}
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>
              ))}
            </div>
          </div>
        </div>
      ) : (
        /* ── VIEW 2: Vertical List Timeline ── */
        <div className="ic-vtl-list">
          {filteredEvents.slice(0, 12).map((ev) => {
            const isRunning = ev.status === 'running' || ev.status === 'queued';
            const hasAlert = ev.p0_count > 0 || ev.status === 'failed' || ev.status === 'partial_failed';
            const dotColor = isRunning
              ? '#7652E8'
              : hasAlert
                ? '#DC2626'
                : ev.status === 'completed'
                  ? '#10B981'
                  : '#94A3B8';
            const pct =
              ev.total_count > 0
                ? Math.min(100, Math.round((ev.completed_count / ev.total_count) * 100))
                : 0;
            const plan = ev.schedule_id ? planById.get(ev.schedule_id) : undefined;

            return (
              <div key={ev.event_id} className={`ic-vtl-item ${isRunning ? 'running' : ''}`}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0, flex: '1 1 240px' }}>
                  <span className="ic-vtl-dot" style={{ background: dotColor }} />
                  <span className="ic-vtl-time">
                    {isRunning ? '进行中' : formatDayRelative(ev.date_key, todayDateKey)} · {ev.run_time}
                  </span>
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontWeight: 600, fontSize: 13 }}>{ev.schedule_name}</div>
                    <div className="muted" style={{ fontSize: 11.5 }}>
                      {ev.platforms.map((pid) => platformLabelMap[pid] || pid).join(' · ') || '全平台'}
                      {ev.question_count > 0 ? ` · ${ev.question_count} 题` : ''}
                    </div>
                  </div>
                </div>

                {isRunning && (
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 150 }}>
                    <div className="ic-hbar-track" style={{ width: 96 }}>
                      <div
                        className="ic-hbar-fill"
                        style={{ width: `${Math.max(8, pct)}%`, background: '#7652E8' }}
                      />
                    </div>
                    <span style={{ fontSize: 11.5, fontWeight: 600, fontVariantNumeric: 'tabular-nums' }}>
                      {pct}% ({ev.completed_count}/{ev.total_count})
                    </span>
                  </div>
                )}

                <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  {!isRunning && (
                    <span
                      className={`badge ${
                        hasAlert ? 'danger' : ev.status === 'completed' ? 'good' : ''
                      }`}
                    >
                      {ev.p0_count > 0
                        ? `${ev.p0_count} 条 P0`
                        : ev.status === 'completed'
                          ? '已完成'
                          : ev.status === 'upcoming'
                            ? '待执行'
                            : ev.status === 'partial_failed'
                              ? '部分失败'
                              : '异常'}
                    </span>
                  )}

                  {isRunning && ev.batch_id && (
                    <button
                      type="button"
                      className="btn"
                      style={{ padding: '4px 9px', fontSize: 12 }}
                      onClick={() => onCancelBatch(ev.batch_id!)}
                    >
                      <Square size={11} />
                      停止
                    </button>
                  )}
                  {!isRunning && ev.batch_id && (
                    <button
                      type="button"
                      className="link-btn"
                      style={{ fontSize: 12 }}
                      onClick={() => onOpenBatchEvidence(ev.batch_id!)}
                    >
                      <ExternalLink size={12} />
                      看证据
                    </button>
                  )}
                  {ev.status === 'upcoming' && plan && (
                    <>
                      <button
                        type="button"
                        className="link-btn"
                        style={{ fontSize: 12 }}
                        onClick={() => onRunNow(plan)}
                      >
                        <Play size={12} />
                        立即执行
                      </button>
                      <button
                        type="button"
                        className="btn"
                        style={{ padding: '3px 8px', fontSize: 11.5 }}
                        onClick={() => onEditPlan(plan)}
                      >
                        <Edit3 size={11} />
                        编辑
                      </button>
                    </>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
