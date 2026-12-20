import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it } from 'vitest';
import sampleText from '../../data/sample_event.json?raw';
import App from './App';
import { defaultPenalties } from './benchmark';
import {
  eventAfterRsvpFixture,
  eventFixture,
  request,
  response,
  rsvpPlanFixture,
  solvePlanFixture,
} from './test/apiExamples';
import { BASE_URL, example, fakeServer, noPlanYet, ok, type FakeServer } from './test/fakeApi';
import type { DiffResponse, EventData, Execution, Guest, Plan, Rule, Table } from './types';

const SOLVE_RUN = `GET /executions/${response<Execution>('solve').executionId}`;
const RSVP_RUN = `GET /executions/${response<Execution>('rsvp').executionId}`;
const FAIL_RUN = `GET /executions/${response<Execution>('fail-start').executionId}`;
const RSVP_ID = response<Execution>('rsvp').executionId;

function renderApp(server: FakeServer, eventId = 'demo', maxWaitMs?: number) {
  const user = userEvent.setup();
  render(<App api={server.api} eventId={eventId} pollMs={5} maxWaitMs={maxWaitMs} />);
  return user;
}

const generate = () => screen.findByRole('button', { name: 'Generate seating plan' });
const addRsvp = () => screen.getByRole('button', { name: 'Add late RSVP' });
const outcome = () => document.querySelector('[data-outcome]');
const posts = (server: FakeServer, key: string) => server.calls.filter((c) => c.key === key).length;
const savedSolve = () => screen.findByText(/^Saved as plan version 1\. Total soft penalty 104/);
const savedRsvp = () => screen.findByText(/^Saved as plan version 2: “Sharma family” is seated\./);

/** The page open on plan version 1, ready for a late RSVP that the API accepts. */
function rsvpServer(runReplies: Parameters<FakeServer['reply']>[1] = [example('rsvp'), example('rsvp-done')]) {
  return fakeServer({
    'GET /health': example('health'),
    'GET /events/demo': [ok(eventFixture()), ok(eventAfterRsvpFixture())],
    'GET /events/demo/plans/latest': [ok(solvePlanFixture()), ok(rsvpPlanFixture())],
    [SOLVE_RUN]: example('solve-done'),
    'POST /events/demo/rsvp': example('rsvp'),
    [RSVP_RUN]: runReplies,
  });
}

async function sendExampleRsvp(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole('button', { name: 'Use an example' }));
  await user.click(addRsvp());
}

describe('App: generating a plan', () => {
  it('shows each stage as it is measured, then the plan with 0 hard violations', async () => {
    const server = fakeServer({
      'GET /health': example('health'),
      'GET /events/demo': ok(eventFixture()),
      'GET /events/demo/plans/latest': [noPlanYet, ok(solvePlanFixture())],
      'POST /events/demo/solve': example('solve'),
      [SOLVE_RUN]: [example('solve'), example('solve-done')],
    });
    const user = renderApp(server);
    await user.click(await generate());
    expect(screen.getByRole('button', { name: 'Generate seating plan' })).toBeDisabled();
    expect(server.lastBody('POST /events/demo/solve')).toEqual({ attempts: 4, seconds: 5 });

    expect(await savedSolve()).toBeInTheDocument();
    const run = screen.getByRole('region', { name: 'Generating the seating plan' });
    const steps = within(run).getAllByRole('listitem');
    expect(steps.map((s) => s.querySelector('.step-label')?.textContent)).toEqual([
      'Preparing request',
      'Optimizing seating — 4 attempts', // as the API accepted the run
      'Loading saved seating plan',
      'Saved as plan version 1',
    ]);
    expect(steps.every((s) => s.getAttribute('data-state') === 'done')).toBe(true);
    expect(steps.slice(0, 3).every((s) => /^\d+\.\d\d s$/.test(s.querySelector('.step-time')?.textContent ?? ''))).toBe(true);
    expect(run.querySelector('.run-elapsed-value')?.textContent).toMatch(/^\d+\.\d\d s$/);
    expect(run).toHaveTextContent('Times measured in this browser, using the local API (solver processes on the API’s computer).');

    expect(within(screen.getByRole('group', { name: 'Hard violations' })).getByText('0')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Uncles apart: OK/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Generate seating plan' })).toBeEnabled();
    expect(screen.queryByTestId('benchmark')).toBeNull(); // not the original sample
    expect(screen.getByRole('contentinfo')).toHaveTextContent('connected to the local API');
    expect(screen.getByRole('contentinfo')).not.toHaveTextContent(BASE_URL);
  });

  it('marks the stage in progress, with nothing estimated', async () => {
    const server = fakeServer({
      'GET /events/demo': ok(eventFixture()),
      'GET /events/demo/plans/latest': [noPlanYet, ok(solvePlanFixture())],
      'POST /events/demo/solve': example('solve'),
      [SOLVE_RUN]: [example('solve'), example('solve-done')],
    });
    const release = server.hold(SOLVE_RUN);
    const user = renderApp(server);
    await user.click(await generate());
    const optimizing = (await screen.findByText('Optimizing seating — 4 attempts', { selector: '.step-label' })).closest('li')!;
    expect(optimizing).toHaveAttribute('data-state', 'active');
    expect(optimizing).toHaveAttribute('aria-current', 'step');
    expect(screen.getByText('Preparing request').closest('li')).toHaveAttribute('data-state', 'done');
    expect(screen.getByText('Loading saved seating plan').closest('li')).toHaveAttribute('data-state', 'todo');
    expect(document.querySelector('.run')).not.toHaveTextContent('%');
    release();
    expect(await savedSolve()).toBeInTheDocument();
  });

  it('shows the attempts of the saved plan when the page opens', async () => {
    const server = fakeServer({
      'GET /events/demo': ok(eventFixture()),
      'GET /events/demo/plans/latest': ok(solvePlanFixture()),
      [SOLVE_RUN]: example('solve-done'),
    });
    const user = renderApp(server);
    await user.click(await screen.findByText('Solver details'));
    expect(screen.getByRole('region', { name: 'Attempts compared' })).toBeInTheDocument();
    expect(within(screen.getByRole('group', { name: 'Best' })).getByText('104')).toBeInTheDocument();
    // the server's whole-second times: 18:23:54 to 18:23:55
    expect(within(screen.getByRole('group', { name: 'Execution time' })).getByText('about 1 s')).toBeInTheDocument();
  });

  it('shows the 104 benchmark for the original sample with the default scoring only', async () => {
    const sample = JSON.parse(sampleText) as { guests: Guest[]; tables: Table[]; rules: Rule[] };
    const event: EventData = {
      eventId: 'demo',
      counts: { guests: 400, parties: 110, tables: 46, rules: 1, seatsNeeded: 410, seats: 460 },
      ...sample,
    };
    // A made-up seating of the sample (no elder in the draught), scored with the default weights.
    const open = event.tables.filter((t) => t.zone !== 'draughty');
    const plan: Plan = { ...solvePlanFixture(), assignments: Object.fromEntries(event.guests.map((g, i) => [g.id, open[i % open.length].id])) };
    const p = defaultPenalties(event, plan);
    Object.assign(plan.metrics, { elder_warmth_penalty: p.warmth, party_split_penalty: p.split, seat_imbalance_penalty: p.balance });
    plan.score = p.warmth + p.split + p.balance;
    const server = fakeServer({ 'GET /events/demo': ok(event), 'GET /events/demo/plans/latest': ok(plan) });
    renderApp(server);
    expect(await screen.findByTestId('benchmark')).toHaveTextContent(
      `Sample benchmark 104 · this plan ${plan.score} · gap ${plan.score - 104}`,
    );
  });

  it('prints the seating chart without ages, wheelchairs or rules', async () => {
    const server = fakeServer({ 'GET /events/demo': ok(eventFixture()), 'GET /events/demo/plans/latest': ok(solvePlanFixture()) });
    const user = renderApp(server);
    await user.click(await screen.findByRole('button', { name: 'Print seating chart' }));
    expect(window.print).toHaveBeenCalledTimes(1);
    const chart = document.querySelector('.print-chart')!;
    expect(chart).toHaveTextContent('Event demo · plan version 1 · 8 guests at 9 tables');
    expect(chart.querySelector('.print-table')).toHaveTextContent('T01 0 guests');
    expect(chart).toHaveTextContent('Lata Das P001');
    expect(chart.textContent).not.toMatch(/wheelchair|elder|age|apart|penalty/i);
  });
});

describe('App: a late RSVP', () => {
  it('seats the family, then compares the plans: who moved, who is new, how much stayed', async () => {
    const server = rsvpServer();
    const user = renderApp(server);
    await sendExampleRsvp(user);

    expect(await savedRsvp()).toBeInTheDocument();
    expect(server.lastBody('POST /events/demo/rsvp')).toEqual({ ...(request('rsvp').body as object), attempts: 2, seconds: 3 });
    expect(screen.getByText('Optimizing seating — 2 attempts', { selector: '.step-label' })).toBeInTheDocument();

    const panel = screen.getByTestId('comparison');
    expect(within(panel).getByRole('heading', { level: 2 })).toHaveTextContent('Late RSVP accommodated');
    // docs/api.md lists 8 of the 400 guests: 3 of those 8 moved, so 5 of 8 kept their tables.
    expect(within(screen.getByTestId('preserved')).getByText('62.5%')).toBeInTheDocument();
    const moves = within(within(panel).getByRole('list', { name: 'Moved guests' })).getAllByRole('listitem');
    expect(moves.map((m) => m.getAttribute('data-guest'))).toEqual(['G199', 'G200', 'G201']);
    expect(moves.map((m) => m.querySelector('.sr-only')?.textContent)).toEqual([
      ', from T07 to T17',
      ', from T16 to T35',
      ', from T16 to T35',
    ]);
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
    // the plan before came from this page's own cache: no extra request
    expect(posts(server, 'GET /events/demo/diff')).toBe(0);

    const moved = [...document.querySelectorAll('.chip[data-moved="true"]')].map((el) => el.getAttribute('data-guest'));
    expect(moved).toEqual(['G199', 'G200', 'G201']);
    expect(document.querySelectorAll('.chip[data-new="true"]')).toHaveLength(5);
    expect(within(screen.getByRole('group', { name: 'Seating preserved' })).getByText('62.5%')).toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: 'Party name' })).toHaveValue('');
  });

  it('refuses to seat the same late party twice', async () => {
    const server = rsvpServer();
    const user = renderApp(server);
    await sendExampleRsvp(user);
    expect(await savedRsvp()).toBeInTheDocument();
    await sendExampleRsvp(user);
    expect(screen.getByText(/“Sharma family” is already seated as a late RSVP/)).toBeInTheDocument();
    expect(posts(server, 'POST /events/demo/rsvp')).toBe(1);
  });

  it('rebuilds the plan before from the diff API, and switches between before and after', async () => {
    const server = fakeServer({
      'GET /events/demo': ok(eventAfterRsvpFixture()),
      'GET /events/demo/plans/latest': ok(rsvpPlanFixture()),
      [RSVP_RUN]: example('rsvp-done'),
      'GET /events/demo/diff': example('diff'),
    });
    const user = renderApp(server);
    const panel = await screen.findByTestId('comparison');
    expect(posts(server, 'GET /events/demo/diff')).toBe(1);
    const diff = response<DiffResponse>('diff').diff;
    const moves = within(within(panel).getByRole('list', { name: 'Moved guests' })).getAllByRole('listitem');
    expect(moves.map((m) => [m.getAttribute('data-guest'), m.querySelector('.sr-only')?.textContent])).toEqual(
      diff.moved.map((m) => [m.guest, `, from ${m.from_table} to ${m.to_table}`]),
    );

    await user.click(screen.getByRole('radio', { name: /Before RSVP/ }));
    expect(screen.getByText('Plan version 1, before the late RSVP')).toBeInTheDocument();
    expect(document.querySelector('.table-card[data-table="T07"] .chip[data-guest="G199"]')).not.toBeNull();
    await user.click(within(panel).getByRole('button', { name: 'Show the affected tables on the floor plan' }));
    expect(screen.getByText('Plan version 2, after the late RSVP')).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: /Show affected tables only/ })).toBeChecked();
    expect(document.querySelectorAll('.table-card:not(.ghost)')).toHaveLength(4);
  });

  it('cannot be sent before there is a plan', async () => {
    const server = fakeServer({ 'GET /events/demo': ok(eventFixture()), 'GET /events/demo/plans/latest': noPlanYet });
    renderApp(server);
    expect(await screen.findByText('Generate a seating plan first, then add late guests to it.')).toBeInTheDocument();
    expect(addRsvp()).toBeDisabled();
  });

  it('says the request was not accepted when the API refuses it, and that nothing started', async () => {
    const server = fakeServer({
      'GET /events/demo': ok(eventFixture()),
      'GET /events/demo/plans/latest': ok(solvePlanFixture()),
      'POST /events/demo/rsvp': example('rsvp-no-plan'),
    });
    const user = renderApp(server);
    await sendExampleRsvp(user);
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('The late RSVP for “Sharma family” was not accepted');
    expect(alert).toHaveTextContent(response<{ error: { message: string } }>('rsvp-no-plan').error.message);
    expect(alert).toHaveTextContent('Nothing was started, and nothing was saved.');
    expect(screen.getByRole('textbox', { name: 'Party name' })).toHaveValue('Sharma family');
  });

  it('keeps the previous plan when the late party cannot be seated', async () => {
    const failed: Execution = {
      ...response<Execution>('rsvp-done'),
      status: 'FAILED',
      result: null,
      error:
        'Could not seat the late party: Not enough accessible space: wheelchair users need 52 seat-equivalents ' +
        '(26 users x 2), but the accessible tables hold only 50 seats (5 tables).',
    };
    const server = rsvpServer(ok(failed));
    server.reply('GET /events/demo/plans/latest', ok(solvePlanFixture())); // a failed RSVP saves no plan
    const user = renderApp(server);
    await sendExampleRsvp(user);
    const alert = await screen.findByRole('alert');
    expect(within(alert).getByRole('heading')).toHaveTextContent('“Sharma family” could not be seated');
    expect(alert).toHaveTextContent('Not enough accessible space');
    // The page checked the latest plan before saying so.
    expect(alert).toHaveTextContent('Nothing was saved: the previous plan is unchanged.');
    expect(screen.getByRole('heading', { name: /Seating quality/ })).toHaveTextContent('plan version 1');
    expect(screen.getByText('Plan version 1')).toBeInTheDocument();
    expect(screen.queryByTestId('comparison')).toBeNull();
    expect(outcome()).toHaveAttribute('data-outcome', 'failed');
  });
});

describe('App: a run that fails while saving', () => {
  const failedWhileSaving = (): Execution => ({
    ...response<Execution>('rsvp-done'),
    status: 'FAILED',
    result: null,
    error:
      'The database did not confirm the save, so it is not known whether the new plan was saved. ' +
      'Reload the latest plan to check before trying again.',
  });

  it('shows the plan the run saved before it failed, and says what happened', async () => {
    const server = rsvpServer(ok(failedWhileSaving())); // the latest plan is the RSVP's own: the save went through
    const user = renderApp(server);
    await sendExampleRsvp(user);
    expect(await savedRsvp()).toBeInTheDocument();
    expect(screen.getByText('The server reported an error at the end of the run, but the run did save plan version 2.')).toBeInTheDocument();
    expect(outcome()).toHaveAttribute('data-outcome', 'saved');
    expect(screen.getByTestId('comparison')).toBeInTheDocument();
  });

  it('never says that nothing was saved when it could not check', async () => {
    const server = rsvpServer(ok(failedWhileSaving()));
    const user = renderApp(server);
    await screen.findByText('Plan version 1');
    server.goOffline('GET /events/demo/plans/latest', 1);
    await sendExampleRsvp(user);
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('it is not known whether the new plan was saved');
    expect(alert).toHaveTextContent('The page could not check whether anything was saved');
    expect(alert).not.toHaveTextContent('Nothing was saved');
  });
});

describe('App: the public demo, where each visitor works on an own copy', () => {
  const SESSION = response<{ eventId: string }>('session').eventId;
  const publicHealth = ok({ ...response<object>('health'), access: 'sessions' });
  const addressEvent = () => new URLSearchParams(window.location.search).get('event');

  function publicServer(extra: Parameters<typeof fakeServer>[0] = {}) {
    return fakeServer({
      'GET /health': publicHealth,
      'POST /sessions': example('session'),
      [`GET /events/${SESSION}`]: ok(eventFixture()),
      [`GET /events/${SESSION}/plans/latest`]: noPlanYet,
      ...extra,
    });
  }

  function open(server: FakeServer) {
    const user = userEvent.setup();
    render(<App api={server.api} pollMs={5} />);
    return user;
  }

  afterEach(() => window.history.replaceState(null, '', '/'));

  it('makes a copy of the sample for the visitor and keeps it in the address', async () => {
    const server = publicServer();
    open(server);
    expect(await screen.findByText('your demo copy')).toBeInTheDocument();
    expect(await generate()).toBeEnabled();
    expect(addressEvent()).toBe(SESSION);
    expect(posts(server, 'POST /sessions')).toBe(1);
    expect(server.calls.some((c) => c.key.endsWith('/seed'))).toBe(false);
  });

  it('comes back to the same copy', async () => {
    window.history.replaceState(null, '', `/?event=${SESSION}`);
    const server = publicServer();
    open(server);
    expect(await screen.findByText('your demo copy')).toBeInTheDocument();
    expect(posts(server, 'POST /sessions')).toBe(0);
  });

  it('makes a copy instead of opening a shared event', async () => {
    window.history.replaceState(null, '', '/?event=demo');
    const server = publicServer();
    open(server);
    expect(await screen.findByText('your demo copy')).toBeInTheDocument();
    expect(addressEvent()).toBe(SESSION);
    expect(server.calls.some((c) => c.key === 'GET /events/demo')).toBe(false);
  });

  it('offers a new copy, never loading the sample, when the copy has expired', async () => {
    const gone = `session-${'a'.repeat(24)}`;
    window.history.replaceState(null, '', `/?event=${gone}`);
    const server = publicServer({
      [`GET /events/${gone}`]: { status: 404, body: { error: { code: 'not_found', message: `There is no event '${gone}'.` } } },
    });
    const user = open(server);
    expect(await screen.findByRole('heading', { name: 'This demo copy is no longer here' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Load the sample guests' })).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Start a new demo copy' }));
    expect(await screen.findByText('your demo copy')).toBeInTheDocument();
    expect(addressEvent()).toBe(SESSION);
  });

  it('says so when the copy cannot be made, and tries again on request', async () => {
    const busy = { status: 503, body: { error: { code: 'service_unavailable', message: 'The database is busy.' } } };
    const server = publicServer({ 'POST /sessions': [busy, example('session')] });
    const user = open(server);
    expect(await screen.findByRole('heading', { name: 'Your copy of the sample could not be made' })).toBeInTheDocument();
    expect(screen.getByText('The database is busy.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('your demo copy')).toBeInTheDocument();
  });

  it('runs locally as before when the API is open', async () => {
    window.history.replaceState(null, '', '/?event=demo');
    const server = fakeServer({
      'GET /health': example('health'),
      'GET /events/demo': ok(eventFixture()),
      'GET /events/demo/plans/latest': noPlanYet,
    });
    open(server);
    expect(await screen.findByText('demo')).toBeInTheDocument();
    expect(posts(server, 'POST /sessions')).toBe(0);
  });
});

describe('App: when the page cannot tell how a run ended', () => {
  it('checks the same run again after losing contact, without sending the RSVP again', async () => {
    const server = rsvpServer(example('rsvp-done'));
    server.goOffline(RSVP_RUN, 3);
    const user = renderApp(server);
    await sendExampleRsvp(user);
    const alert = await screen.findByRole('alert');
    expect(within(alert).getByRole('heading')).toHaveTextContent('Lost contact while the run was going');
    expect(alert).toHaveTextContent(`The server accepted the run (execution ${RSVP_ID}).`);
    expect(alert).toHaveTextContent('does not mean that the event cannot be seated');
    expect(alert).not.toHaveTextContent('Nothing was saved');
    // the form is locked, so the family cannot be sent twice
    expect(screen.getByTestId('rsvp-locked')).toBeInTheDocument();
    expect(addRsvp()).toBeDisabled();

    await user.click(within(alert).getByRole('button', { name: 'Check status again' }));
    expect(await savedRsvp()).toBeInTheDocument();
    expect(posts(server, 'POST /events/demo/rsvp')).toBe(1);
    expect(screen.getByTestId('comparison')).toBeInTheDocument();
    expect(screen.queryByTestId('rsvp-locked')).toBeNull();
  });

  it('stops waiting after a while, says the run may still finish, and checks it on request', async () => {
    const server = rsvpServer(example('rsvp')); // RUNNING, for as long as the page asks
    const user = renderApp(server, 'demo', 60);
    await sendExampleRsvp(user);
    const alert = await screen.findByRole('alert');
    expect(within(alert).getByRole('heading')).toHaveTextContent('Still waiting for the run');
    // A regression: a wait under a second was rounded to "after 0 s".
    expect(alert).toHaveTextContent('The run was still going after 60 ms, so the page stopped waiting.');
    expect(alert).not.toHaveTextContent('could not be seated');

    server.reply(RSVP_RUN, example('rsvp-done'));
    await user.click(within(alert).getByRole('button', { name: 'Check status again' }));
    expect(await savedRsvp()).toBeInTheDocument();
    expect(posts(server, 'POST /events/demo/rsvp')).toBe(1);
  });

  it('does not claim success when the latest plan is not the one the run saved', async () => {
    const other: Plan = { ...rsvpPlanFixture(), version: 3, executionId: 'rsvp-someone-else' };
    const server = rsvpServer();
    server.reply('GET /events/demo/plans/latest', [ok(solvePlanFixture()), ok(other)]);
    const user = renderApp(server);
    await sendExampleRsvp(user);
    const alert = await screen.findByRole('alert');
    expect(within(alert).getByRole('heading')).toHaveTextContent('Not confirmed');
    expect(alert).toHaveTextContent(`The run saved plan version 2 (execution ${RSVP_ID}), but the latest plan is version 3`);
    expect(screen.queryByText(/^Saved as plan version/)).toBeNull();
    expect(outcome()).toHaveAttribute('data-outcome', 'unverified');
  });

  it('looks for a new plan when the request itself got no answer', async () => {
    const server = fakeServer({
      'GET /events/demo': ok(eventFixture()),
      'GET /events/demo/plans/latest': noPlanYet,
      'POST /events/demo/solve': example('solve'),
    });
    server.goOffline('POST /events/demo/solve');
    const user = renderApp(server);
    await user.click(await generate());
    const alert = await screen.findByRole('alert');
    expect(within(alert).getByRole('heading')).toHaveTextContent('No answer to the request');
    expect(alert).toHaveTextContent('This does not mean that nothing was saved.');

    await user.click(within(alert).getByRole('button', { name: 'Check for a new plan' }));
    expect(await within(alert).findByText(/^No newer plan has been saved\./)).toBeInTheDocument();

    server.reply('GET /events/demo/plans/latest', ok(solvePlanFixture()));
    await user.click(within(alert).getByRole('button', { name: 'Check for a new plan' }));
    const settled = (await screen.findByRole('heading', { name: 'Not confirmed' })).closest('[role="alert"]')!;
    expect(settled).toHaveTextContent('A newer plan, version 1, has been saved: a new seating plan, as this request asked.');
    expect(posts(server, 'POST /events/demo/solve')).toBe(1);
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
    expect(within(alert).getByRole('heading')).toHaveTextContent('The run ended without a seating plan');
    expect(alert).toHaveTextContent(response<Execution>('fail-done').error!);
    expect(alert).toHaveTextContent('Nothing was saved.');
    expect(alert).toHaveTextContent('Change the event as the message says, then generate the plan again.');
    await user.click(within(alert).getByRole('button', { name: 'Dismiss' }));
    expect(screen.queryByRole('alert')).toBeNull();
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
    expect(await savedSolve()).toBeInTheDocument();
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
    expect(within(stats).getByText('Seat-equivalents').nextSibling).toHaveTextContent('9 needed');
  });

  it('shows a short hint on the first visit until it is dismissed', async () => {
    const server = fakeServer({ 'GET /events/demo': ok(eventFixture()), 'GET /events/demo/plans/latest': noPlanYet });
    const user = renderApp(server);
    const hint = screen.getByText(/New here\?/).closest('.hint') as HTMLElement;
    expect(hint).toHaveTextContent('New here? 1. Press Generate seating plan to seat every guest.');
    await user.click(within(hint).getByRole('button', { name: 'Got it' }));
    expect(screen.queryByText(/New here\?/)).toBeNull();
    expect(window.localStorage.getItem('shaadi-solver:hint-dismissed')).toBe('1');
  });

  it('says so, instead of calling localhost, when the build has no API address', () => {
    render(<App api={null} eventId="demo" />);
    expect(screen.getByRole('heading', { name: 'This build has no API address' })).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent('localhost');
  });
});
