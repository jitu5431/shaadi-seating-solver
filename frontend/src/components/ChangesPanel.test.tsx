import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { lateChange } from '../plan';
import { eventAfterRsvpFixture, rsvpPlanFixture } from '../test/apiExamples';
import { ChangesPanel } from './ChangesPanel';

describe('ChangesPanel', () => {
  it("lists the documented RSVP's moves, from table and to table", () => {
    render(<ChangesPanel change={lateChange(eventAfterRsvpFixture(), rsvpPlanFixture())} />);
    expect(screen.getByRole('heading', { name: 'Changes for Sharma family' })).toBeInTheDocument();
    expect(screen.getByText('3 guests moved')).toBeInTheDocument();
    expect(screen.getByText(/5 new guests seated at T07 and T16\./)).toBeInTheDocument();
    expect(screen.getByText(/No elder or wheelchair user was moved\./)).toBeInTheDocument();
    const moves = within(screen.getByRole('list', { name: 'Moved guests' })).getAllByRole('listitem');
    expect(moves.map((m) => m.querySelector('.move-name')?.textContent)).toEqual(['Meera Dubey', 'Isha Chauhan', 'Anil Chauhan']);
    expect(moves.map((m) => m.querySelector('.move-route')?.textContent)).toEqual(['T07 → T17', 'T16 → T35', 'T16 → T35']);
    expect(moves[0]).toHaveTextContent('from T07 to T17');
    expect(screen.getByText('How it was seated: keeping the party together (2 close tables).')).toBeInTheDocument();
  });

  it('says so when nobody had to move', () => {
    const plan = rsvpPlanFixture();
    plan.diff = { ...plan.diff!, moved: [], moved_count: 0 };
    render(<ChangesPanel change={lateChange(eventAfterRsvpFixture(), plan)} />);
    expect(screen.getByText('0 guests moved')).toBeInTheDocument();
    expect(screen.getByText('No seated guest had to move.')).toBeInTheDocument();
  });

  it('explains itself before any late RSVP', () => {
    render(<ChangesPanel change={null} />);
    expect(screen.getByText(/every seated guest who had to move is listed here/)).toBeInTheDocument();
  });
});
