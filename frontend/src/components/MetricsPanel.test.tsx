import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { execution, rsvpPlanFixture, solvePlanFixture } from '../test/apiExamples';
import { MetricsPanel } from './MetricsPanel';

function tile(name: string): HTMLElement {
  return screen.getByRole('group', { name });
}

describe('MetricsPanel', () => {
  const attempts = execution('solve-done').result!.attempts;

  it('shows the plan quality of the documented solve', () => {
    render(<MetricsPanel plan={solvePlanFixture()} attempts={attempts} />);
    expect(screen.getByRole('heading', { name: /Plan quality/ })).toHaveTextContent('version 1');
    expect(within(tile('Hard violations')).getByText('0')).toBeInTheDocument();
    expect(within(tile('Hard violations')).getByText('Every hard rule holds.')).toBeInTheDocument();
    expect(within(tile('Elders at warm tables')).getByText('18 of 20')).toBeInTheDocument();
    expect(within(tile('Elders at warm tables')).getByText('2 at normal tables, 0 in the draught.')).toBeInTheDocument();
    expect(within(tile('Families kept together')).getByText('100%')).toBeInTheDocument();
    expect(within(tile('Families kept together')).getByText('110 of 110 parties sit at one table.')).toBeInTheDocument();
    expect(within(tile('Total penalty')).getByText('104')).toBeInTheDocument();
    expect(
      within(tile('Total penalty')).getByText('Elder warmth 80 + family split 0 + seat balance 24. Lower is better.'),
    ).toBeInTheDocument();
  });

  it('compares the attempts: best, median and worst', () => {
    render(<MetricsPanel plan={solvePlanFixture()} attempts={attempts} />);
    const section = screen.getByRole('region', { name: 'Attempts compared' });
    expect(within(section).getByText(/4 attempts ran in parallel/)).toBeInTheDocument();
    expect(within(tile('Best')).getByText('104')).toBeInTheDocument();
    expect(within(tile('Median')).getByText('104')).toBeInTheDocument();
    expect(within(tile('Worst')).getByText('132')).toBeInTheDocument();
  });

  it('lists every attempt and marks the one kept', async () => {
    render(<MetricsPanel plan={solvePlanFixture()} attempts={attempts} />);
    const details = screen.getByText('Every attempt').closest('details')!;
    expect(details).not.toHaveAttribute('open');
    await userEvent.click(screen.getByText('Every attempt'));
    expect(details).toHaveAttribute('open');
    const rows = within(screen.getByRole('table')).getAllByRole('row').slice(1);
    expect(rows.map((r) => [...r.querySelectorAll('td')].map((td) => td.textContent))).toEqual([
      ['1 (kept)', '1', '104'],
      ['2', '2', '104'],
      ['3', '3', '104'],
      ['4', '4', '132'],
    ]);
  });

  it('shows the share of families kept together after a late RSVP', () => {
    render(<MetricsPanel plan={rsvpPlanFixture()} attempts={null} />);
    expect(within(tile('Families kept together')).getByText('99.1%')).toBeInTheDocument();
    expect(within(tile('Elders at warm tables')).getByText('18 of 21')).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Attempts compared' })).toBeNull();
  });

  it('says when there is no plan yet', () => {
    render(<MetricsPanel plan={null} attempts={null} />);
    expect(screen.getByText(/No seating plan yet/)).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'Hard violations' })).toBeNull();
  });
});
