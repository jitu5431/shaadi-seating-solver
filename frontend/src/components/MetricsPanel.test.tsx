import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { buildComparison } from '../comparison';
import { browserTiming, serverTiming } from '../plan';
import { eventAfterRsvpFixture, execution, response, rsvpPlanFixture, solvePlanFixture } from '../test/apiExamples';
import type { Execution, Health, Plan } from '../types';
import type { RunTiming } from '../plan';
import { MetricsPanel, SolverDetails } from './MetricsPanel';

function tile(name: string, container: HTMLElement = document.body): HTMLElement {
  return within(container).getByRole('group', { name });
}

/** A tile's value: "18 of 20" is the count and a smaller total, so it is matched as one text. */
function value(name: string, container: HTMLElement = document.body): HTMLElement {
  return tile(name, container).querySelector<HTMLElement>('.tile-number')!;
}

const health = response<Health>('health');

interface Shown {
  plan: Plan;
  execution: Execution | null;
  timing: RunTiming | null;
  benchmark: number | null;
}

/** The quality tiles and the solver details, as the page shows them for a plan. */
function both({ plan, execution, timing, benchmark }: Shown, comparison: ReturnType<typeof buildComparison> | null = null) {
  return render(
    <>
      <MetricsPanel plan={plan} timing={timing} comparison={comparison} benchmark={benchmark} />
      <SolverDetails plan={plan} execution={execution} timing={timing} benchmark={benchmark} health={health} />
    </>,
  );
}

function solved(props: Partial<Shown> = {}) {
  return both({ plan: solvePlanFixture(), execution: execution('solve-done'), timing: browserTiming(1.2), benchmark: null, ...props });
}

function repaired(run: Execution = execution('rsvp-done')) {
  const plan = rsvpPlanFixture();
  const comparison = buildComparison(eventAfterRsvpFixture(), plan, solvePlanFixture().assignments);
  return both({ plan, execution: run, timing: browserTiming(0.4), benchmark: null }, comparison);
}

async function openDetails() {
  const summary = screen.getByText('Solver details');
  const details = summary.closest('details')!;
  expect(details).not.toHaveAttribute('open');
  await userEvent.click(summary);
  expect(details).toHaveAttribute('open');
  return details;
}

const rows = (table: HTMLElement) =>
  within(table)
    .getAllByRole('row')
    .slice(1)
    .map((r) => [...r.querySelectorAll('td')].map((td) => td.textContent));

describe('MetricsPanel after a solve', () => {
  it('shows the plan quality, most important first', () => {
    solved();
    expect(screen.getByRole('heading', { name: /Seating quality/ })).toHaveTextContent('plan version 1');
    expect(value('Guests seated')).toHaveTextContent(/^400 of 400$/);
    expect(within(tile('Hard violations')).getByText('0')).toBeInTheDocument();
    expect(within(tile('Hard violations')).getByText('Every hard rule holds.')).toBeInTheDocument();
    expect(tile('Hard violations')).toHaveAttribute('data-status', 'good');
    expect(value('Elder warmth')).toHaveTextContent(/^18 of 20$/);
    expect(tile('Elder warmth')).toHaveTextContent('Elders at warm tables; 2 at normal tables, 0 in the draught.');
    expect(value('Wheelchair accessibility')).toHaveTextContent(/^10 of 10$/);
    expect(value('Families kept together')).toHaveTextContent(/^110 of 110$/);
    expect(tile('Families kept together')).toHaveTextContent('100% of parties sit at one table.');
    expect(within(tile('Total soft penalty')).getByText('104')).toBeInTheDocument();
    expect(tile('Total soft penalty')).toHaveTextContent('Elder warmth 80 + family split 0 + seat balance 24. Lower is better.');
    expect(within(tile('Execution time')).getByText('1.20 s')).toBeInTheDocument();
    expect(tile('Execution time')).toHaveTextContent('Measured in this browser');
    const labels = [...document.querySelectorAll('.tiles:not(.tiles-small) > .tile .tile-label')].map((el) => el.textContent);
    expect(labels).toEqual([
      'Guests seated',
      'Hard violations',
      'Elder warmth',
      'Wheelchair accessibility',
      'Families kept together',
      'Total soft penalty',
      'Execution time',
    ]);
    expect(screen.queryByRole('group', { name: 'Late RSVP repair' })).toBeNull();
  });

  it('says how a time was measured, and when it is not known', () => {
    const { unmount } = solved({ timing: serverTiming('2026-12-19T18:23:54Z', '2026-12-19T18:23:55Z') });
    expect(within(tile('Execution time')).getByText('about 1 s')).toBeInTheDocument();
    expect(tile('Execution time')).toHaveTextContent('whole seconds');
    unmount();
    solved({ timing: null });
    expect(within(tile('Execution time')).getByText('–')).toBeInTheDocument();
    expect(tile('Execution time')).toHaveTextContent('Not known');
  });

  it('shows the sample benchmark only when the app says it applies', () => {
    const { unmount } = solved({ benchmark: 104 });
    expect(screen.getByTestId('benchmark')).toHaveTextContent('Sample benchmark 104 · this plan 104 · gap 0');
    unmount();
    solved({ benchmark: null });
    expect(screen.queryByTestId('benchmark')).toBeNull();
    expect(screen.queryByText(/benchmark/i)).toBeNull();
  });

  it('folds the solver details: the breakdown, the environment and every attempt', async () => {
    solved();
    const details = await openDetails();
    const breakdown = within(details).getByLabelText('Penalty breakdown');
    expect([...breakdown.querySelectorAll('div')].map((d) => [d.querySelector('dt')?.textContent, d.querySelector('dd')?.textContent])).toEqual([
      ['Elder warmth', '80'],
      ['Family split', '0'],
      ['Seat balance', '24'],
      ['Total soft penalty', '104'],
    ]);
    expect(details).toHaveTextContent('This page uses the local API (solver processes on the API’s computer).');
    expect(within(tile('Best', details)).getByText('104')).toBeInTheDocument();
    expect(within(tile('Median', details)).getByText('104')).toBeInTheDocument();
    expect(within(tile('Worst', details)).getByText('132')).toBeInTheDocument();
    expect(rows(within(details).getByRole('table'))).toEqual([
      ['1 (selected)', '1', '104', '18', '0.94 s'],
      ['2', '2', '104', '18', '0.95 s'],
      ['3', '3', '104', '18', '0.94 s'],
      ['4', '4', '132', '17', '0.95 s'],
    ]);
    expect(details).toHaveTextContent('The backend selected attempt 1');
  });

  it('claims the attempts ran in parallel only when their times prove it', async () => {
    const { unmount } = solved({ timing: browserTiming(1.2) });
    await openDetails();
    expect(screen.getByText(/They ran in parallel: their solver times add up to 3\.79 s, but the whole run took 1\.20 s\./)).toBeInTheDocument();
    unmount();

    const server = solved({ timing: serverTiming('2026-12-19T18:23:54Z', '2026-12-19T18:23:55Z') });
    await openDetails();
    expect(screen.getByText(/but the whole run took at most 2\.00 s\./)).toBeInTheDocument();
    server.unmount();

    solved({ timing: browserTiming(5) }); // 3.79 s of solver time fits in 5 s run one after another
    await openDetails();
    expect(screen.queryByText(/in parallel/)).toBeNull();
  });

  it('shows no attempts from another run than the one that saved the plan', async () => {
    const other = execution('solve-done');
    other.executionId = 'solve-someone-else';
    solved({ execution: other });
    const details = await openDetails();
    expect(details).toHaveTextContent('The attempts of the run that saved this plan are not available.');
    expect(within(details).queryByRole('table')).toBeNull();
  });
});

describe('MetricsPanel after a late RSVP', () => {
  it('leads with the repair, in order: preserved, moved, protected, new, violations', () => {
    repaired();
    const repair = screen.getByRole('group', { name: 'Late RSVP repair' });
    expect([...repair.querySelectorAll('.tile-label')].map((el) => el.textContent)).toEqual([
      'Seating preserved',
      'Existing guests moved',
      'Protected guests moved',
      'Newly accommodated',
      'Hard violations',
    ]);
    // The fixture's cut of the plan: 8 guests seated before, 3 of them moved.
    expect(within(tile('Seating preserved', repair)).getByText('62.5%')).toBeInTheDocument();
    expect(tile('Seating preserved', repair)).toHaveTextContent('5 of 8 existing guests kept their tables.');
    expect(within(tile('Existing guests moved', repair)).getByText('3')).toBeInTheDocument();
    expect(within(tile('Protected guests moved', repair)).getByText('0')).toBeInTheDocument();
    expect(tile('Protected guests moved', repair)).toHaveAttribute('data-status', 'good');
    expect(within(tile('Newly accommodated', repair)).getByText('5')).toBeInTheDocument();
    expect(tile('Newly accommodated', repair)).toHaveTextContent('Guests of Sharma family.');
    expect(within(tile('Hard violations', repair)).getByText('0')).toBeInTheDocument();
    // One hard-violations tile only: the repair's.
    expect(screen.getAllByRole('group', { name: 'Hard violations' })).toHaveLength(1);
    expect(value('Families kept together')).toHaveTextContent(/^110 of 111$/);
    expect(value('Elder warmth')).toHaveTextContent(/^18 of 21$/);
  });

  it('shows the attempt the backend selected, with the ranking that chose it', async () => {
    repaired();
    const details = await openDetails();
    expect(details).toHaveTextContent('The backend selected attempt 1. It ranks attempts by, in order: fewest elders and wheelchair users moved');
    expect(rows(within(details).getByRole('table'))).toEqual([
      ['1 (selected)', '0', 'two close tables (T07, T16)', '3', '208'],
      ['2', '0', 'two close tables (T07, T16)', '3', '208'],
    ]);
    expect(details.querySelector('.attempt-why')).toBeNull();
  });

  it('explains when the selected attempt is not the one with the lowest penalty', async () => {
    const run = execution('rsvp-done');
    const second = run.result!.attempts[1];
    second.score = 180;
    second.metrics.moved_count = 7;
    repaired(run);
    const details = await openDetails();
    expect(rows(within(details).getByRole('table'))).toEqual([
      ['1 (selected)', '0', 'two close tables (T07, T16)', '3', '208'],
      ['2', '0', 'two close tables (T07, T16)', '7', '180'],
    ]);
    expect(details.querySelector('.attempt-why')).toHaveTextContent(
      'Attempt 2 has a lower penalty (180) but ranks lower: it moves 7 seated guests instead of 3.',
    );
  });
});

describe('MetricsPanel without a plan', () => {
  it('says there is no plan yet', () => {
    render(<MetricsPanel plan={null} timing={null} comparison={null} benchmark={null} />);
    expect(screen.getByText(/No seating plan yet/)).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'Hard violations' })).toBeNull();
  });
});
