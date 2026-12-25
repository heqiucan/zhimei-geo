import { useId, type CSSProperties, type ReactNode } from 'react';
import type { AgentHealth, AgentProfile } from '../../../../api/types';

export type MascotKind = AgentProfile['mascot'];

interface MascotProps {
  kind: MascotKind;
  accent: string;
  health?: AgentHealth;
  size?: number;
  /** The selected / currently speaking robot: stronger glow, livelier motion. */
  active?: boolean;
  className?: string;
}

/** One animated SVG robot per agent. Pure SVG + CSS (see agents.css), no runtime animation library. */
export default function Mascot({ kind, accent, health = 'ready', size = 96, active = false, className = '' }: MascotProps) {
  const uid = useId().replace(/:/g, '');
  const style = { '--c': accent } as CSSProperties;

  return (
    <svg
      viewBox="0 0 120 120"
      width={size}
      height={size}
      role="img"
      aria-label={`${kind} 机器人`}
      className={`mc mc-${kind} mood-${health}${active ? ' is-active' : ''} ${className}`.trim()}
      style={style}
    >
      <ellipse className="mc-shadow" cx="60" cy="114" rx="26" ry="4" />
      <g className="mc-float">
        {antenna(kind)}
        {arms(kind)}
        <rect className="mc-foot" x="44" y="104" width="12" height="7" rx="3.5" />
        <rect className="mc-foot" x="64" y="104" width="12" height="7" rx="3.5" />
        <rect className="mc-body" x="38" y="74" width="44" height="32" rx="13" />
        {chest(kind)}
        <rect className="mc-head" x="26" y="26" width="68" height="46" rx="17" />
        <rect className="mc-gloss" x="30" y="29" width="60" height="16" rx="8" />
        <rect className="mc-face" x="34" y="33" width="52" height="32" rx="11" />
        {eyes(kind, uid)}
      </g>
    </svg>
  );
}

function antenna(kind: MascotKind): ReactNode {
  switch (kind) {
    case 'anchor':
      return (
        <g className="mc-swing">
          <line className="mc-stick" x1="60" y1="26" x2="60" y2="19" />
          <g className="mc-line-ico" transform="translate(60 11)">
            <circle cx="0" cy="-3" r="2" />
            <path d="M0 -1V7M-3 1H3M-6 4Q-6 8 0 8Q6 8 6 4" />
          </g>
        </g>
      );
    case 'radar':
      return (
        <g>
          <line className="mc-stick" x1="60" y1="26" x2="60" y2="16" />
          <circle className="mc-bulb" cx="60" cy="14" r="3.2" />
          <path className="mc-wave w1" d="M53 11Q60 4 67 11" />
          <path className="mc-wave w2" d="M48 9Q60 -1 72 9" />
        </g>
      );
    case 'scribe':
      return (
        <g>
          <line className="mc-stick" x1="60" y1="26" x2="60" y2="18" />
          <path className="mc-nib" d="M60 3L65 10L60 18L55 10Z" />
          <circle className="mc-spark" cx="70" cy="6" r="1.8" />
        </g>
      );
    case 'shield':
      return (
        <g>
          <line className="mc-stick" x1="60" y1="26" x2="60" y2="18" />
          <circle className="mc-beacon" cx="60" cy="13" r="5" />
        </g>
      );
    case 'gatekeeper':
      return <path className="mc-halo" d="M36 24Q60 -2 84 24" />;
  }
}

function arms(kind: MascotKind): ReactNode {
  const left = <rect className="mc-arm mc-arm-l" x="25" y="78" width="9" height="22" rx="4.5" />;
  switch (kind) {
    case 'scribe':
      return (
        <>
          {left}
          <g className="mc-write">
            <rect className="mc-arm" x="86" y="78" width="9" height="20" rx="4.5" />
            <path className="mc-pen" d="M95 96L103 86" />
          </g>
        </>
      );
    case 'gatekeeper':
      return (
        <>
          {left}
          <g className="mc-stamp">
            <rect className="mc-arm" x="86" y="78" width="9" height="20" rx="4.5" />
            <rect className="mc-stamp-head" x="86" y="96" width="9" height="6" rx="2" />
          </g>
        </>
      );
    default:
      return (
        <>
          {left}
          <rect className="mc-arm mc-arm-r" x="86" y="78" width="9" height="22" rx="4.5" />
        </>
      );
  }
}

function chest(kind: MascotKind): ReactNode {
  switch (kind) {
    case 'anchor':
      return (
        <g>
          <circle className="mc-porthole" cx="60" cy="90" r="9" />
          <path className="mc-water" d="M53 90Q56.5 86 60 90T67 90" />
        </g>
      );
    case 'radar':
      return (
        <g className="mc-eq">
          <rect x="49" y="84" width="5" height="12" rx="2" />
          <rect x="57.5" y="84" width="5" height="12" rx="2" />
          <rect x="66" y="84" width="5" height="12" rx="2" />
        </g>
      );
    case 'scribe':
      return (
        <g>
          <rect className="mc-pad" x="48" y="81" width="24" height="19" rx="3" />
          <path className="mc-type t1" d="M52 87H67" pathLength="1" />
          <path className="mc-type t2" d="M52 91H64" pathLength="1" />
          <path className="mc-type t3" d="M52 95H66" pathLength="1" />
        </g>
      );
    case 'shield':
      return (
        <g className="mc-shield">
          <path className="mc-shield-body" d="M60 80L70 84V91Q70 99 60 103Q50 99 50 91V84Z" />
          <path className="mc-check" d="M55.5 91.5L59 95L65 87.5" />
        </g>
      );
    case 'gatekeeper':
      return (
        <g>
          <circle className="mc-ripple" cx="60" cy="90" r="9" />
          <circle className="mc-badge" cx="60" cy="90" r="9" />
          <path className="mc-check dark" d="M55.5 90.5L59 94L65 86.5" />
        </g>
      );
  }
}

function eyes(kind: MascotKind, uid: string): ReactNode {
  switch (kind) {
    case 'radar':
      return (
        <g>
          <circle className="mc-lens" cx="60" cy="49" r="13" />
          <g className="mc-sweep">
            <path d="M60 49L60 37A12 12 0 0 1 70.4 43Z" />
          </g>
          <circle className="mc-blip" cx="66" cy="55" r="1.8" />
          <circle className="mc-lens-dot" cx="60" cy="49" r="1.8" />
        </g>
      );
    case 'shield':
      return (
        <g>
          <clipPath id={`visor-${uid}`}>
            <rect x="40" y="43" width="40" height="12" rx="6" />
          </clipPath>
          <rect className="mc-eye mc-visor" x="40" y="43" width="40" height="12" rx="6" />
          <g clipPath={`url(#visor-${uid})`}>
            <rect className="mc-beam" x="40" y="43" width="9" height="12" fill="#fff" />
          </g>
        </g>
      );
    case 'gatekeeper':
      return (
        <g>
          <path className="mc-eye-arc" d="M42 51Q48 42 54 51" />
          <path className="mc-eye-arc" d="M66 51Q72 42 78 51" />
          <path className="mc-smile" d="M53 58Q60 63 67 58" />
        </g>
      );
    case 'scribe':
      return (
        <g>
          <ellipse className="mc-eye look-down" cx="49" cy="50" rx="4.5" ry="5.5" />
          <ellipse className="mc-eye look-down" cx="71" cy="50" rx="4.5" ry="5.5" />
          <circle className="mc-glass" cx="49" cy="50" r="8.5" />
          <circle className="mc-glass" cx="71" cy="50" r="8.5" />
          <path className="mc-glass" d="M57.5 50H62.5" />
        </g>
      );
    default:
      return (
        <g>
          <ellipse className="mc-eye" cx="49" cy="49" rx="4.5" ry="6" />
          <ellipse className="mc-eye" cx="71" cy="49" rx="4.5" ry="6" />
        </g>
      );
  }
}
