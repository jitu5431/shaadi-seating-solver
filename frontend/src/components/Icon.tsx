// A few line icons, drawn for this app on a 24 x 24 grid. They take the text colour, and are
// hidden from screen readers unless given a label: the text beside them says the same.
import type { ReactNode } from 'react';

const C = 12; // the centre of the grid

/** Lines from radius r1 to r2 around the centre, every 360 / count degrees from start. */
function spokes(count: number, r1: number, r2: number, start = 0): ReactNode[] {
  return Array.from({ length: count }, (_, i) => {
    const a = ((start + (360 / count) * i) * Math.PI) / 180;
    const p = (r: number) => [C + r * Math.cos(a), C + r * Math.sin(a)].map((v) => Number(v.toFixed(2)));
    const [x1, y1] = p(r1);
    const [x2, y2] = p(r2);
    return <line key={i} x1={x1} y1={y1} x2={x2} y2={y2} />;
  });
}

/** A snowflake: three bars, with a small V near the end of each arm. */
function snowflake(): ReactNode[] {
  const arms = spokes(6, 0, 9, -90);
  const twigs = Array.from({ length: 6 }, (_, i) => {
    const a = ((-90 + 60 * i) * Math.PI) / 180;
    const at = (r: number, turn: number) => {
      const t = a + turn;
      return `${(C + r * Math.cos(a) + 2.4 * Math.cos(t)).toFixed(2)} ${(C + r * Math.sin(a) + 2.4 * Math.sin(t)).toFixed(2)}`;
    };
    const tip = `${(C + 6 * Math.cos(a)).toFixed(2)} ${(C + 6 * Math.sin(a)).toFixed(2)}`;
    return <path key={`t${i}`} d={`M${at(8, (3 * Math.PI) / 4)} L${tip} L${at(8, -(3 * Math.PI) / 4)}`} />;
  });
  return [...arms, ...twigs];
}

const DOT = { fill: 'currentColor', stroke: 'none' };

const ICONS = {
  check: <polyline points="5 12.5 10 17.5 19 7" />,
  cross: (
    <>
      <line x1="6.5" y1="6.5" x2="17.5" y2="17.5" />
      <line x1="17.5" y1="6.5" x2="6.5" y2="17.5" />
    </>
  ),
  alert: (
    <>
      <path d="M12 3.8 21 19.5H3z" />
      <line x1="12" y1="9.5" x2="12" y2="13.8" />
      <circle cx="12" cy="16.6" r="1.1" {...DOT} />
    </>
  ),
  info: (
    <>
      <circle cx="12" cy="12" r="9" />
      <line x1="12" y1="11" x2="12" y2="16.5" />
      <circle cx="12" cy="7.7" r="1.1" {...DOT} />
    </>
  ),
  question: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M9.6 9.6a2.5 2.5 0 1 1 3.4 2.3c-.6.3-1 .8-1 1.5v.5" />
      <circle cx="12" cy="16.8" r="1.1" {...DOT} />
    </>
  ),
  sun: (
    <>
      <circle cx="12" cy="12" r="4" />
      {spokes(8, 6.6, 9.4)}
    </>
  ),
  snow: <>{snowflake()}</>,
  wheelchair: (
    <>
      <circle cx="12" cy="4" r="1.8" />
      <path d="M12 7.2v5.8h4.6l2.2 5.5" />
      <path d="M12 9.6h4" />
      <path d="M9.2 10.6a5.4 5.4 0 1 0 6.7 7.3" />
    </>
  ),
  elder: (
    <>
      <circle cx="10" cy="4" r="1.8" />
      <path d="M10 7.2 9.4 13.6 8 20" />
      <path d="M9.4 13.6 11.6 20" />
      <path d="M9.8 9.2 14.2 12" />
      <path d="M14.2 12v8" />
      <path d="M14.2 12c0-1.2.7-1.9 1.8-1.9" />
    </>
  ),
  search: (
    <>
      <circle cx="10.5" cy="10.5" r="6" />
      <line x1="15" y1="15" x2="20" y2="20" />
    </>
  ),
  printer: (
    <>
      <path d="M7 9V3.5h10V9" />
      <rect x="3.5" y="9" width="17" height="7.5" rx="1.5" />
      <rect x="7" y="13.5" width="10" height="7" />
    </>
  ),
  arrow: (
    <>
      <line x1="4" y1="12" x2="19" y2="12" />
      <polyline points="13.5 6.5 19 12 13.5 17.5" />
    </>
  ),
  moved: (
    <>
      <path d="M5 19v-7a4.5 4.5 0 0 1 4.5-4.5H19" />
      <polyline points="15 3.5 19 7.5 15 11.5" />
    </>
  ),
  plus: (
    <>
      <line x1="12" y1="5" x2="12" y2="19" />
      <line x1="5" y1="12" x2="19" y2="12" />
    </>
  ),
  users: (
    <>
      <circle cx="9" cy="8" r="3.2" />
      <path d="M3 19.5c.6-3.4 3-5.4 6-5.4s5.4 2 6 5.4" />
      <circle cx="16.8" cy="9" r="2.5" />
      <path d="M16 14.3c2.7-.3 4.6 1.4 5.1 4.6" />
    </>
  ),
  table: (
    <>
      <circle cx="12" cy="12" r="5" />
      {spokes(8, 7.2, 9.2, 22.5)}
    </>
  ),
  apart: (
    <>
      <circle cx="6.5" cy="8" r="2.5" />
      <circle cx="17.5" cy="8" r="2.5" />
      <path d="M2.5 19c.4-3 2-4.6 4-4.6s3.6 1.6 4 4.6" />
      <path d="M13.5 19c.4-3 2-4.6 4-4.6s3.6 1.6 4 4.6" />
      <line x1="12" y1="3" x2="12" y2="21" strokeDasharray="2 2.5" />
    </>
  ),
  seat: (
    <>
      <path d="M7 4v9h10" />
      <path d="M7 13v7M17 13v7" />
      <path d="M7 9h8" />
    </>
  ),
} satisfies Record<string, ReactNode>;

export type IconName = keyof typeof ICONS;

export function Icon({ name, label, className }: { name: IconName; label?: string; className?: string }) {
  return (
    <svg
      className={`icon icon-${name}${className ? ` ${className}` : ''}`}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      focusable="false"
      role={label ? 'img' : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
    >
      {ICONS[name]}
    </svg>
  );
}
