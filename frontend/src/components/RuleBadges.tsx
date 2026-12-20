import type { RuleCheck } from '../plan';
import { Icon } from './Icon';

interface Props {
  checks: RuleCheck[];
  /** The badge whose guests and tables the floor plan shows, if any. */
  selected: string | null;
  onSelect(ruleId: string | null): void;
}

/** One badge per hard rule, e.g. "Uncles apart: OK". Pressing one shows its guests and tables
 * on the floor plan, with the detail in words. */
export function RuleBadges({ checks, selected, onSelect }: Props) {
  return (
    <ul className="rule-badges" aria-label="Hard rules">
      {checks.map((check) => (
        <li key={check.id} className="rule-badge" data-ok={check.ok} data-rule={check.id}>
          <button
            type="button"
            className="rule-button"
            aria-pressed={selected === check.id}
            onClick={() => onSelect(selected === check.id ? null : check.id)}
          >
            <span className="rule-icon" aria-hidden="true">
              <Icon name={check.ok ? 'check' : 'cross'} />
            </span>
            <span className="rule-text">
              {check.label}: {check.ok ? 'OK' : 'broken'}
            </span>
            <span className="sr-only">. {check.detail} Show on the floor plan.</span>
          </button>
        </li>
      ))}
    </ul>
  );
}
