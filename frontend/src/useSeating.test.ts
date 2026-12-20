import { act, renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { eventAfterRsvpFixture, eventFixture, request, response, rsvpPlanFixture, solvePlanFixture } from './test/apiExamples';
import { example, fakeServer, noPlanYet, ok, type FakeServer } from './test/fakeApi';
import type { Execution, RsvpRequest } from './types';
import { useSeating } from './useSeating';

const SOLVE_RUN = `GET /executions/${response<Execution>('solve').executionId}`;
const RSVP_RUN = `GET /executions/${response<Execution>('rsvp').executionId}`;
const RSVP = request('rsvp').body as RsvpRequest;

const count = (server: FakeServer, key: string) => server.calls.filter((c) => c.key === key).length;

async function ready(server: FakeServer) {
  const hook = renderHook(() => useSeating(server.api, 'demo', { pollMs: 5 }));
  await waitFor(() => expect(hook.result.current.status).toBe('ready'));
  return hook;
}

function solveServer() {
  return fakeServer({
    'GET /events/demo': ok(eventFixture()),
    'GET /events/demo/plans/latest': [noPlanYet, ok(solvePlanFixture())],
    'POST /events/demo/solve': example('solve'),
    [SOLVE_RUN]: [example('solve'), example('solve-done')],
  });
}

function rsvpServer() {
  return fakeServer({
    'GET /events/demo': [ok(eventFixture()), ok(eventAfterRsvpFixture())],
    'GET /events/demo/plans/latest': [ok(solvePlanFixture()), ok(rsvpPlanFixture())],
    [SOLVE_RUN]: example('solve-done'),
    'POST /events/demo/rsvp': example('rsvp'),
    [RSVP_RUN]: [example('rsvp'), example('rsvp-done')],
  });
}

describe('useSeating: one run at a time', () => {
  it('sends one solve request when Generate is pressed twice at once', async () => {
    const server = solveServer();
    const { result } = await ready(server);
    await act(async () => {
      await Promise.all([result.current.generate(), result.current.generate()]);
    });
    expect(count(server, 'POST /events/demo/solve')).toBe(1);
    expect(result.current.run?.phase).toBe('saved');
    expect(result.current.plan?.version).toBe(1);
  });

  it('sends one late RSVP when it is sent twice at once, and says the second did not seat anyone', async () => {
    const server = rsvpServer();
    const { result } = await ready(server);
    let outcomes: boolean[] = [];
    await act(async () => {
      outcomes = await Promise.all([result.current.addLateRsvp(RSVP), result.current.addLateRsvp(RSVP)]);
    });
    expect(outcomes).toEqual([true, false]);
    expect(count(server, 'POST /events/demo/rsvp')).toBe(1);
    expect(result.current.run).toMatchObject({ phase: 'saved', version: 2, baseVersion: 1 });
    expect(result.current.previous).toEqual(solvePlanFixture().assignments);
  });
});

describe('useSeating: how a run that did not finish is reported', () => {
  it('treats a server error on the request as an unknown outcome, not a refusal', async () => {
    const server = solveServer();
    server.reply('POST /events/demo/solve', { status: 503, body: { error: { code: 'unavailable', message: 'Try later.' } } });
    const { result } = await ready(server);
    await act(() => result.current.generate());
    expect(result.current.run).toMatchObject({ phase: 'unknown', lostAt: 'start', message: 'Try later.' });
  });

  it('treats a 4xx answer as a refusal: nothing started', async () => {
    const server = solveServer();
    server.reply('POST /events/demo/solve', example('bad-solve'));
    const { result } = await ready(server);
    await act(() => result.current.generate());
    expect(result.current.run).toMatchObject({ phase: 'refused', message: 'attempts must be a whole number from 1 to 8.' });
    expect(result.current.run?.executionId).toBeUndefined();
  });

  it('locks late RSVPs while the last one’s outcome is unknown, and checks the same execution', async () => {
    const server = rsvpServer();
    server.goOffline(RSVP_RUN, 3);
    const { result } = await ready(server);
    await act(() => result.current.addLateRsvp(RSVP));
    expect(result.current.run).toMatchObject({ phase: 'unknown', lostAt: 'follow', executionId: response<Execution>('rsvp').executionId });
    expect(result.current.rsvpLocked).toBe(true);

    let sent = true;
    await act(async () => {
      sent = await result.current.addLateRsvp(RSVP);
    });
    expect(sent).toBe(false);
    expect(count(server, 'POST /events/demo/rsvp')).toBe(1);

    await act(() => result.current.checkAgain());
    expect(result.current.run).toMatchObject({ phase: 'saved', version: 2 });
    expect(result.current.rsvpLocked).toBe(false);
    expect(count(server, 'POST /events/demo/rsvp')).toBe(1);
  });

  it('confirms a run only when the latest plan has its execution and version', async () => {
    const server = rsvpServer();
    server.reply('GET /events/demo/plans/latest', [ok(solvePlanFixture()), ok({ ...rsvpPlanFixture(), executionId: 'rsvp-other' })]);
    const { result } = await ready(server);
    await act(() => result.current.addLateRsvp(RSVP));
    expect(result.current.run).toMatchObject({ phase: 'unverified', latest: { version: 2, executionId: 'rsvp-other' } });
    // the page shows the latest plan, but does not call it this run's result
    expect(result.current.plan?.executionId).toBe('rsvp-other');
  });
});
