import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import App from './App';
import {
  eventAfterRsvpFixture,
  eventFixture,
  request,
  response,
  rsvpPlanFixture,
  solvePlanFixture,
} from './test/apiExamples';
import { BASE_URL, example, fakeServer, noPlanYet, ok } from './test/fakeApi';
import type { EventData, Execution } from './types';

const SOLVE_RUN = `GET /executions/${response<Execution>('solve').executionId}`;
const RSVP_RUN = `GET /executions/${response<Execution>('rsvp').executionId}`;
const FAIL_RUN = `GET /executions/${response<Execution>('fail-start').executionId}`;

function renderApp(server: ReturnType<typeof fakeServer>, eventId = 'demo') {
  const user = userEvent.setup();
  render(<App api={server.api} eventId={eventId} pollMs={5} />);
  return user;
}

const generate = () => screen.findByRole('button', { name: 'Generate seating plan' });

describe('App: generating a plan', () => {
  it('shows the progress, then the plan with 0 hard violations', async () => {
    const server = fakeServer({
      'GET /events/demo': ok(eventFixture()),
      'GET /events/demo/plans/latest': [noPlanYet, ok(solvePlanFixture())],
      'POST /events/demo/solve': example('solve'),
      [SOLVE_RUN]: [example('solve'), example('solve-done')],
    });
    const user = renderApp(server);
    await user.click(await generate());
    expect(screen.getByRole('button', { name: 'Generate seating plan' })).toBeDisabled();
    expect(server.lastBody('POST /events/demo/solve')).toEqual({ attempts: 8, seconds: 5 });

    expect(await screen.findByText('Saved as plan version 1')).toBeInTheDocument();
    const steps = within(screen.getByRole('region', { name: 'Generating the seating plan' })).getAllByRole('listitem');
    expect(steps.map((s) => s.querySelector('.step-label')?.textContent)).toEqual([
      'Preparing',
      'Solving 4 attempts in parallel', // the documented run asked for 4
      'Choosing the best',
      'Saved as plan version 1',
    ]);
    expect(steps.every((s) => s.getAttribute('data-state') === 'done')).toBe(true);

    expect(within(screen.getByRole('group', { name: 'Hard violations' })).getByText('0')).toBeInTheDocument();
    expect(within(screen.getByRole('group', { name: 'Worst' })).getByText('132')).toBeInTheDocument();
    expect(screen.getByText('Uncles apart: OK')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Generate seating plan' })).toBeEnabled();
  });

  it('shows each step while the run is in progress', async () => {
    const server = fakeServer({
      'GET /events/demo': ok(eventFixture()),
      'GET /events/demo/plans/latest': [noPlanYet, ok(solvePlanFixture())],
      'POST /events/demo/solve': example('solve'),
      [SOLVE_RUN]: [example('solve'), example('solve-done')],
    });
    const release = server.hold(SOLVE_RUN);
    const user = renderApp(server);
    await user.click(await generate());
    const solving = (await screen.findByText('Solving 4 attempts in parallel')).closest('li')!;
    expect(solving).toHaveAttribute('data-state', 'active');
    expect(solving).toHaveAttribute('aria-current', 'step');
    expect(screen.getByText('Preparing').closest('li')).toHaveAttribute('data-state', 'done');
    expect(screen.getByText('Choosing the best').closest('li')).toHaveAttribute('data-state', 'todo');
    release();
    expect(await screen.findByText('Saved as plan version 1')).toBeInTheDocument();
  });

  it('shows the attempts of the saved plan when the page opens', async () => {
    const server = fakeServer({
      'GET /events/demo': ok(eventFixture()),
      'GET /events/demo/plans/latest': ok(solvePlanFixture()),
      [SOLVE_RUN]: example('solve-done'),
    });
    renderApp(server);
    expect(await screen.findByRole('region', { name: 'Attempts compared' })).toBeInTheDocument();
    expect(within(screen.getByRole('group', { name: 'Best' })).getByText('104')).toBeInTheDocument();
  });
});

describe('App: a late RSVP', () => {
  it('seats the family and highlights the guests who moved', async () => {
    const server = fakeServer({
      'GET /events/demo': [ok(eventFixture()), ok(eventAfterRsvpFixture())],
      'GET /events/demo/plans/latest': [ok(solvePlanFixture()), ok(rsvpPlanFixture())],
      [SOLVE_RUN]: example('solve-done'),
      'POST /events/demo/rsvp': example('rsvp'),
      [RSVP_RUN]: [example('rsvp'), example('rsvp-done')],
    });
    const user = renderApp(server);
    await user.click(await screen.findByRole('button', { name: 'Use an example' }));
    await user.click(screen.getByRole('button', { name: 'Add late RSVP' }));

    expect(await screen.findByText('3 guests moved')).toBeInTheDocument();
    expect(server.lastBody('POST /events/demo/rsvp')).toEqual(request('rsvp').body);
    expect(screen.getByText('Saved as plan version 2')).toBeInTheDocument();
    expect(screen.getByText('Solving 2 attempts in parallel')).toBeInTheDocument();

    const moved = [...document.querySelectorAll('[data-moved="true"]')].map((el) => el.getAttribute('data-guest'));
    expect(moved).toEqual(['G199', 'G200', 'G201']);
    expect(document.querySelectorAll('[data-new="true"]')).toHaveLength(5);
    const moves = within(screen.getByRole('list', { name: 'Moved guests' })).getAllByRole('listitem');
    expect(moves.map((m) => m.textContent)).toEqual([
      'Meera DubeyT07 → T17, from T07 to T17',
      'Isha ChauhanT16 → T35, from T16 to T35',
      'Anil ChauhanT16 → T35, from T16 to T35',
    ]);
    expect(within(screen.getByRole('group', { name: 'Families kept together' })).getByText('99.1%')).toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: 'Party name' })).toHaveValue('');
  });

  it('cannot be sent before there is a plan', async () => {
    const server = fakeServer({ 'GET /events/demo': ok(eventFixture()), 'GET /events/demo/plans/latest': noPlanYet });
    renderApp(server);
    expect(await screen.findByText('Generate a seating plan first, then add late guests to it.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Add late RSVP' })).toBeDisabled();
  });

  it("shows the API's answer when it refuses the request", async () => {
    const server = fakeServer({
      'GET /events/demo': ok(eventFixture()),
      'GET /events/demo/plans/latest': ok(solvePlanFixture()),
      'POST /events/demo/rsvp': example('rsvp-no-plan'),
    });
    const user = renderApp(server);
    await user.click(await screen.findByRole('button', { name: 'Use an example' }));
    await user.click(screen.getByRole('button', { name: 'Add late RSVP' }));
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('The late RSVP for Sharma family was not sent');
    expect(alert).toHaveTextContent(response<{ error: { message: string } }>('rsvp-no-plan').error.message);
    expect(screen.getByRole('textbox', { name: 'Party name' })).toHaveValue('Sharma family');
  });
});

describe('App: infeasible and error states', () => {
  it('says why no valid plan exists, and that nothing was saved', async () => {
    const smallHall: EventData = { ...eventFixture(), eventId: 'small-hall' };
    const server = fakeServer({
      'GET /events/small-hall': ok(smallHall),
      'GET /events/small-hall/plans/latest': noPlanYet,
      'POST /events/small-hall/solve': example('fail-start'),
      [FAIL_RUN]: example('fail-done'),
    });
    const user = renderApp(server, 'small-hall');
    await user.click(await generate());
    const alert = await screen.findByRole('alert');
    expect(within(alert).getByRole('heading')).toHaveTextContent('No valid seating plan exists for this event');
    expect(alert).toHaveTextContent(response<Execution>('fail-done').error!);
    expect(alert).toHaveTextContent('Nothing was saved.');
    expect(alert).toHaveTextContent('Change the event as the message says, then generate the plan again.');
    await user.click(within(alert).getByRole('button', { name: 'Dismiss' }));
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('keeps the previous plan when a late party cannot be seated', async () => {
    const failed: Execution = {
      ...response<Execution>('rsvp-done'),
      status: 'FAILED',
      result: null,
      error:
        'Could not seat the late party: Not enough accessible space: wheelchair users need 52 seat-equivalents ' +
        '(26 users x 2), but the accessible tables hold only 50 seats (5 tables).',
    };
    const server = fakeServer({
      'GET /events/demo': ok(eventFixture()),
      'GET /events/demo/plans/latest': ok(solvePlanFixture()),
      'POST /events/demo/rsvp': example('rsvp'),
      [RSVP_RUN]: ok(failed),
    });
    const user = renderApp(server);
    await user.click(await screen.findByRole('button', { name: 'Use an example' }));
    await user.click(screen.getByRole('button', { name: 'Add late RSVP' }));
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Sharma family cannot be seated');
    expect(alert).toHaveTextContent('Not enough accessible space');
    expect(alert).toHaveTextContent('Nothing was saved: the previous plan is unchanged.');
    expect(within(screen.getByRole('heading', { name: /Plan quality/ })).getByText('version 1')).toBeInTheDocument();
  });

  it('says when the API cannot be reached, and tries again', async () => {
    const server = fakeServer({
      'GET /events/demo': ok(eventFixture()),
      'GET /events/demo/plans/latest': noPlanYet,
    });
    server.goOffline('GET /events/demo');
    const user = renderApp(server);
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('The event could not be loaded');
    expect(alert).toHaveTextContent(`Could not reach the API at ${BASE_URL}.`);
    expect(alert).toHaveTextContent('scripts/dev_server.py');
    await user.click(within(alert).getByRole('button', { name: 'Try again' }));
    expect(await generate()).toBeEnabled();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('keeps polling through a dropped connection', async () => {
    const server = fakeServer({
      'GET /events/demo': ok(eventFixture()),
      'GET /events/demo/plans/latest': [noPlanYet, ok(solvePlanFixture())],
      'POST /events/demo/solve': example('solve'),
      [SOLVE_RUN]: [example('solve'), example('solve-done')],
    });
    server.goOffline(SOLVE_RUN, 2);
    const user = renderApp(server);
    await user.click(await generate());
    expect(await screen.findByText('Saved as plan version 1')).toBeInTheDocument();
  });

  it('offers to load the sample guests for an event that does not exist', async () => {
    const nobody: EventData = { ...eventFixture(), eventId: 'nobody' };
    const server = fakeServer({
      'GET /events/nobody': [example('no-event'), ok(nobody)],
      'GET /events/nobody/plans/latest': noPlanYet,
      'POST /events/nobody/seed': example('seed'),
    });
    const user = renderApp(server, 'nobody');
    expect(await screen.findByRole('heading', { name: 'There is no event called “nobody” yet' })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Load the sample guests' }));
    expect(await generate()).toBeEnabled();
    expect(server.calls.map((c) => c.key)).toContain('POST /events/nobody/seed');
    const stats = screen.getByRole('list', { name: 'The event in numbers' });
    expect(within(stats).getByText('Guests').previousSibling).toHaveTextContent('8');
  });

  it('shows a one-line hint on the first visit until it is dismissed', async () => {
    const server = fakeServer({ 'GET /events/demo': ok(eventFixture()), 'GET /events/demo/plans/latest': noPlanYet });
    const user = renderApp(server);
    const hint = screen.getByText(/New here\?/).closest('.hint') as HTMLElement;
    expect(hint).toHaveTextContent('New here? Press Generate seating plan to seat every guest');
    await user.click(within(hint).getByRole('button', { name: 'Got it' }));
    expect(screen.queryByText(/New here\?/)).toBeNull();
    expect(window.localStorage.getItem('shaadi-solver:hint-dismissed')).toBe('1');
  });
});
