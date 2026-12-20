import { describe, expect, it, vi } from 'vitest';
import { ApiError, createApi, outcomeUnknown, type ApiOptions } from './api';

const BASE = 'http://api.test';

function reply(status: number, body: unknown, headers: Record<string, string> = {}): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { 'content-type': 'application/json', ...headers } });
}

/** An API over a fetch that answers from a list (the last answer repeats); an Error in the list is a lost connection. */
function apiWith(answers: (Response | Error | 'hang')[], options: ApiOptions = {}) {
  const calls: { url: string; init?: RequestInit }[] = [];
  const sleeps: number[] = [];
  const fetchFn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    calls.push({ url: String(input), init });
    const next = answers.length > 1 ? answers.shift()! : answers[0];
    if (next === 'hang') return new Promise<Response>(() => {});
    if (next instanceof Error) throw next;
    return next.clone();
  });
  const api = createApi(BASE, fetchFn as typeof fetch, {
    sleep: async (ms) => {
      sleeps.push(ms);
    },
    random: () => 0.5,
    ...options,
  });
  return { api, calls, sleeps };
}

const health = { status: 'ok', service: 'shaadi-seating-solver', store: 'memory', workflow: 'local', access: 'open', time: 'now' };

describe('createApi: timeouts and retries', () => {
  it('asks again after a lost connection or a busy server, with growing, jittered waits', async () => {
    const { api, calls, sleeps } = apiWith([new TypeError('Failed to fetch'), reply(502, undefined), reply(200, health)]);
    await expect(api.health()).resolves.toMatchObject({ status: 'ok' });
    expect(calls).toHaveLength(3);
    expect(sleeps).toEqual([150, 300]); // random 0.5 x 300 x 2^n
  });

  it('waits as long as Retry-After says, up to a limit', async () => {
    const { api, sleeps } = apiWith([reply(429, { message: 'Too Many Requests' }, { 'retry-after': '2' }), reply(503, undefined, { 'retry-after': '60' }), reply(200, health)]);
    await api.health();
    expect(sleeps).toEqual([2000, 4000]);
  });

  it('gives up after a few tries, and says the API could not be reached', async () => {
    const { api, calls } = apiWith([new TypeError('Failed to fetch')]);
    const error = await api.getEvent('demo').catch((e: unknown) => e);
    expect(calls).toHaveLength(3);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 0, code: 'network', message: `Could not reach the API at ${BASE}.` });
    expect(outcomeUnknown(error)).toBe(true);
  });

  it('never sends a POST twice: it may have started a run', async () => {
    for (const answer of [new TypeError('Failed to fetch'), reply(503, { error: { code: 'service_unavailable', message: 'busy' } }), reply(429, {})]) {
      const { api, calls } = apiWith([answer, reply(202, { executionId: 'solve-1' })]);
      await expect(api.startSolve('demo', { attempts: 1, seconds: 1 })).rejects.toBeInstanceOf(ApiError);
      expect(calls).toHaveLength(1);
    }
  });

  it('does not retry a bug (500) or a refusal (4xx)', async () => {
    for (const status of [500, 400, 403, 404]) {
      const { api, calls } = apiWith([reply(status, { error: { code: 'x', message: 'no' } }), reply(200, health)]);
      await expect(api.health()).rejects.toMatchObject({ status, message: 'no' });
      expect(calls).toHaveLength(1);
    }
  });

  it('stops waiting for an answer that does not come', async () => {
    vi.useFakeTimers();
    try {
      const { api } = apiWith(['hang'], { retries: 0, getTimeoutMs: 10_000 });
      const pending = api.getLatestPlan('demo').catch((e: unknown) => e);
      await vi.advanceTimersByTimeAsync(10_000);
      const error = await pending;
      expect(error).toMatchObject({ status: 0, code: 'timeout', message: `The API at ${BASE} did not answer within 10 seconds.` });
      expect(outcomeUnknown(error)).toBe(true);
    } finally {
      vi.useRealTimers();
    }
  });

  it('gives a POST longer: a local solve runs inside it', async () => {
    vi.useFakeTimers();
    try {
      const { api, calls } = apiWith(['hang']);
      const pending = api.startSolve('demo', {}).catch((e: unknown) => e);
      await vi.advanceTimersByTimeAsync(30_000);
      expect(calls).toHaveLength(1);
      await vi.advanceTimersByTimeAsync(5_000);
      expect(await pending).toMatchObject({ code: 'timeout' });
      expect((calls[0].init?.signal as AbortSignal).aborted).toBe(true);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('createApi: error answers', () => {
  it('uses the API error body', async () => {
    const { api } = apiWith([reply(409, { error: { code: 'conflict', message: 'Solve it first.' } })]);
    await expect(api.startRsvp('demo', { party: 'A', size: 1 })).rejects.toMatchObject({ status: 409, code: 'conflict', message: 'Solve it first.' });
  });

  it("explains API Gateway's own answers, which have no error body", async () => {
    const cases: [number, string, RegExp][] = [
      [429, 'rate_limited', /too many requests/i],
      [403, 'forbidden', /not allowed on this demo/],
      [503, 'unavailable', /busy or unavailable/],
      [418, 'http_418', /status 418/],
    ];
    for (const [status, code, message] of cases) {
      const { api } = apiWith([reply(status, { message: 'Gateway text' })], { retries: 0 });
      const error = (await api.getEvent('demo').catch((e: unknown) => e)) as ApiError;
      expect(error.code).toBe(code);
      expect(error.message).toMatch(message);
    }
  });

  it('makes a demo copy with POST /sessions', async () => {
    const { api, calls } = apiWith([reply(201, { eventId: 'session-0123456789abcdef01234567' })]);
    await expect(api.createSession()).resolves.toMatchObject({ eventId: 'session-0123456789abcdef01234567' });
    expect(calls[0]).toMatchObject({ url: `${BASE}/sessions`, init: { method: 'POST' } });
  });
});
