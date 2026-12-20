import type { RuleCheck } from '../plan';

/** One badge per hard rule, e.g. "Uncles apart: OK", with the detail on hover and for screen readers. */
export function RuleBadges({ checks }: { checks: RuleCheck[] }) {
  return (
    <ul className="rule-badges" aria-label="Hard rules">
      {checks.map((check) => (
        <li key={check.id} className="rule-badge" data-ok={check.ok} data-rule={check.id} title={check.detail}>
          <span className="rule-icon" aria-hidden="true">
            {check.ok ? '✓' : '✗'}
          </span>
          <span className="rule-text">
            {check.label}: {check.ok ? 'OK' : 'broken'}
          </span>
          <span className="sr-only">. {check.detail}</span>
        </li>
      ))}
    </ul>
  );
}
