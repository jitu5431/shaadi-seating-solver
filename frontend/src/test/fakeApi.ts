// A fake API for the tests: fetch answered from a table of routes, with the bodies taken
// from the docs/api.md examples (see apiExamples.ts).
import { createApi, type Api } from '../api';
import { response, status } from './apiExamples';

export const BASE_URL = 'http://api.test';

export interface Reply {
  status: number;
  body: unknown;
}

export interface Call {
  /** "METHOD /path", e.g. "POST /events/demo/solve". */
  key: string;
  body: unknown;
}

/** A documented example's response, as a reply. */
export function example(name: string): Reply {
  return { status: status(name), body: response(name) };
}

export function ok(body: unknown): Reply {
  return { status: 200, body };
}

export const noPlanYet: Reply = {
  status: 404,
  body: { error: { code: 'not_found', message: 'Event has no plan yet.' } },
};

export interface FakeServer {
  api: Api;
  calls: Call[];
  /** The body of the last call to a route. */
  lastBody(key: string): unknown;
  /** Make calls to a route wait until the returned function is called. */
  hold(key: string): () => void;
  /** Make the next calls to a route fail as if the network were down. */
  goOffline(key: string, times?: number): void;
  /** Change a route's replies from now on. */
  reply(key: string, replies: Reply | Reply[]): void;
}

/**
 * A route answers with its replies in order, and the last one repeats: e.g. a plan route
 * set to [noPlanYet, ok(plan)] has no plan at first, then the plan from then on. A route
 * that is not in the table answers 404.
 */
export function fakeServer(routes: Record<string, Reply | Reply[]>): FakeServer {
  const calls: Call[] = [];
  const queues = new Map(Object.entries(routes).map(([key, replies]) => [key, Array.isArray(replies) ? [...replies] : [replies]]));
  const gates = new Map<string, Promise<void>>();
  const offline = new Map<string, number>();

  async function fetchFn(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
    const url = new URL(String(input));
    const key = `${init?.method ?? 'GET'} ${url.pathname}`;
    const body = typeof init?.body === 'string' ? JSON.parse(init.body) : undefined;
    calls.push({ key, body });
    const down = offline.get(key) ?? 0;
    if (down > 0) {
      offline.set(key, down - 1);
      throw new TypeError('Failed to fetch');
    }
    await gates.get(key);
    const queue = queues.get(key);
    const reply: Reply =
      queue && queue.length > 0
        ? queue.length > 1
          ? queue.shift()!
          : queue[0]
        : { status: 404, body: { error: { code: 'not_found', message: `No fake route for ${key}.` } } };
    const copy = structuredClone(reply.body);
    return {
      ok: reply.status >= 200 && reply.status < 300,
      status: reply.status,
      json: async () => copy,
    } as Response;
  }

  return {
    // No retries here: these tests are about how the page handles each answer; api.test.ts covers the retries.
    api: createApi(BASE_URL, fetchFn as typeof fetch, { retries: 0 }),
    calls,
    lastBody(key) {
      return [...calls].reverse().find((c) => c.key === key)?.body;
    },
    hold(key) {
      let release!: () => void;
      gates.set(key, new Promise<void>((resolve) => (release = resolve)));
      return () => {
        gates.delete(key);
        release();
      };
    },
    goOffline(key, times = 1) {
      offline.set(key, times);
    },
    reply(key, replies) {
      queues.set(key, Array.isArray(replies) ? [...replies] : [replies]);
    },
  };
}
