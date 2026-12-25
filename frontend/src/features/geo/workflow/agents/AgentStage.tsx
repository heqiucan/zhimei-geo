import { useCallback, useEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent } from 'react';
import { ArrowRight, ChevronLeft, ChevronRight, Pause, Play } from 'lucide-react';
import type { AgentProfile } from '../../../../api/types';
import Mascot from './Mascot';
import { prefersReducedMotion } from './widgets';

const TOUR_MS = 10000;
const SWIPE_PX = 56;

interface Props {
  agents: AgentProfile[];
  selectedId: string;
  onSelect: (id: string) => void;
}

/** Swipeable "meet the team" carousel: one agent per slide, with a step-by-step explanation. */
export default function AgentStage({ agents, selectedId, onSelect }: Props) {
  const index = Math.max(0, agents.findIndex((a) => a.id === selectedId));
  const [tour, setTour] = useState(!prefersReducedMotion());
  const [hover, setHover] = useState(false);
  const [visible, setVisible] = useState(true);
  const [dragX, setDragX] = useState(0);
  const [dragging, setDragging] = useState(false);
  const rootRef = useRef<HTMLElement>(null);
  const startX = useRef(0);
  const moved = useRef(false);

  useEffect(() => {
    const el = rootRef.current;
    if (!el || typeof IntersectionObserver === 'undefined') return;
    const io = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting), { threshold: 0.35 });
    io.observe(el);
    return () => io.disconnect();
  }, []);

  const go = useCallback(
    (to: number, manual = true) => {
      const next = Math.min(agents.length - 1, Math.max(0, to));
      if (manual) setTour(false); // any manual move ends the auto tour
      if (next !== index) onSelect(agents[next].id);
    },
    [agents, index, onSelect]
  );

  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    startX.current = e.clientX;
    moved.current = false;
    setDragging(true);
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const onPointerMove = (e: PointerEvent<HTMLDivElement>) => {
    if (!dragging) return;
    let dx = e.clientX - startX.current;
    if (Math.abs(dx) > 4) moved.current = true;
    // rubber-band at both ends
    if ((index === 0 && dx > 0) || (index === agents.length - 1 && dx < 0)) dx *= 0.3;
    setDragX(dx);
  };
  const endDrag = () => {
    if (!dragging) return;
    setDragging(false);
    if (dragX <= -SWIPE_PX) go(index + 1);
    else if (dragX >= SWIPE_PX) go(index - 1);
    else if (moved.current) setTour(false);
    setDragX(0);
  };
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'ArrowRight') go(index + 1);
    else if (e.key === 'ArrowLeft') go(index - 1);
    else return;
    e.preventDefault();
  };

  const running = tour && !hover && visible;
  const atEnd = index === agents.length - 1;

  const onTourEnd = (name: string) => {
    if (name !== 'agsProgress' || !tour) return;
    if (atEnd) setTour(false);
    else go(index + 1, false);
  };

  const toggleTour = () => {
    if (tour) return setTour(false);
    if (atEnd) onSelect(agents[0].id);
    setTour(true);
  };

  return (
    <section
      ref={rootRef}
      className={`card ags${running ? ' touring' : ''}`}
      aria-roledescription="carousel"
      aria-label="认识五位 Agent"
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
    >
      <div className="ags-top">
        <div>
          <h3>认识你的 Agent 团队</h3>
          <span className="muted">左右滑动、点击标签或按 ← → 键，一位一位看它们怎么干活</span>
        </div>
        <div className="ags-ctrl">
          <button type="button" className="ags-iconbtn" onClick={toggleTour} aria-label={tour ? '暂停导览' : '开始导览'} title={tour ? '暂停导览' : '开始导览'}>
            {tour ? <Pause size={14} /> : <Play size={14} />}
          </button>
          <button type="button" className="ags-iconbtn" onClick={() => go(index - 1)} disabled={index === 0} aria-label="上一位">
            <ChevronLeft size={16} />
          </button>
          <button type="button" className="ags-iconbtn" onClick={() => go(index + 1)} disabled={atEnd} aria-label="下一位">
            <ChevronRight size={16} />
          </button>
        </div>
      </div>

      <div
        className={`ags-viewport${dragging ? ' dragging' : ''}`}
        tabIndex={0}
        onKeyDown={onKeyDown}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
      >
        <div
          className="ags-track"
          style={{ transform: `translateX(calc(${-index * 100}% + ${dragX}px))`, transition: dragging ? 'none' : undefined }}
        >
          {agents.map((a, i) => {
            const current = i === index;
            return (
              <article
                key={a.id}
                className={`ags-slide${current ? ' is-current' : ''}`}
                style={{ '--c': a.accent } as CSSProperties}
                aria-hidden={!current}
                aria-roledescription="slide"
                aria-label={`${i + 1} / ${agents.length}`}
              >
                <div className="ags-left">
                  <div className="ags-orbit">
                    <span className="ags-ring r1" />
                    <span className="ags-ring r2" />
                    <span className="ags-dot d1" />
                    <span className="ags-dot d2" />
                    <Mascot kind={a.mascot} accent={a.accent} health={a.health} size={176} active={current} />
                  </div>
                  <div className="ags-id">
                    <span className="ags-stepno">
                      STEP {String(a.step).padStart(2, '0')} / {String(agents.length).padStart(2, '0')}
                    </span>
                    <h4>{a.name}</h4>
                    <div className="ags-sub">
                      <span className="ags-code">{a.codename}</span>
                      <span className={`ag-kind ${a.kind}`}>{a.kind_label}</span>
                    </div>
                    {/* key restarts the typing animation each time the slide becomes current */}
                    <p
                      key={current ? 'on' : 'off'}
                      className="ags-tagline"
                      style={{ '--n': a.tagline.length } as CSSProperties}
                    >
                      “{a.tagline}”
                    </p>
                  </div>
                </div>

                <div className="ags-right">
                  <div className="ag-label">它是怎么工作的</div>
                  <ol className="ags-steps">
                    {a.walkthrough.map((w, k) => (
                      <li key={w.title} className="ags-step" style={{ '--i': k } as CSSProperties}>
                        <span className="ags-num">{k + 1}</span>
                        <div>
                          <strong>{w.title}</strong>
                          <p>{w.body}</p>
                        </div>
                      </li>
                    ))}
                  </ol>
                  <div className="ags-example">
                    <div className="ags-ex-box">
                      <small>输入示例</small>
                      <pre>{a.example.input}</pre>
                    </div>
                    <div className="ags-ex-arrow" aria-hidden>
                      <span />
                      <ArrowRight size={16} />
                    </div>
                    <div className="ags-ex-box out">
                      <small>输出示例</small>
                      <pre>{a.example.output}</pre>
                    </div>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      </div>

      <div className="ags-pager" role="tablist" aria-label="选择 Agent">
        {agents.map((a, i) => (
          <button
            key={a.id}
            type="button"
            role="tab"
            aria-selected={i === index}
            className={`ags-pill${i === index ? ' on' : ''}${i < index ? ' seen' : ''}`}
            style={{ '--c': a.accent } as CSSProperties}
            onClick={() => go(i)}
            onAnimationEnd={i === index ? (e) => onTourEnd(e.animationName) : undefined}
          >
            <b>{String(a.step).padStart(2, '0')}</b>
            {a.name}
            {i === index && tour && <span key={a.id} className="ags-progress" style={{ animationDuration: `${TOUR_MS}ms` }} />}
          </button>
        ))}
      </div>
    </section>
  );
}
