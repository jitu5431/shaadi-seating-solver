import type { Board, Execution, GuestDraft, JoinRequest, JoinStatus, Venue } from './types';

/** An error answer from the API ({"error": {"code", "message"}}), or no answer at all (status 0). */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }
}

export interface Api {
  createWedding(name: string, venue: Venue): Promise<Board>;
  getBoard(eventId: string): Promise<Board>;
  saveVenue(eventId: string, venue: Venue): Promise<Board>;
  saveGuests(eventId: string, guests: GuestDraft[]): Promise<Board>;
  startSolve(
    eventId: string,
    body: { attempts: number; seconds: number; keepGroups?: boolean; allowStanding?: boolean },
  ): Promise<Execution>;
  getExecution(executionId: string): Promise<Execution>;
  /** The guest is not coming: their seat goes to the first person waiting who fits it. */
  freeSeat(eventId: string, guestId: string): Promise<Board>;
  actOnRequest(eventId: string, requestId: string, action: 'seat' | 'notify' | 'remove'): Promise<Board>;
  getJoin(code: string): Promise<{ name: string }>;
  requestSeat(code: string, body: JoinRequest): Promise<{ requestId: string }>;
  getRequest(code: string, requestId: string): Promise<JoinStatus>;
}

export interface ApiOptions {
  /** Give up on a GET after this long (ms). */
  getTimeoutMs?: number;
  /** Give up on a POST after this long (ms). With sam local a solve runs inside its POST, for up to 29 s. */
  postTimeoutMs?: number;
  /** Extra tries for a GET that got no answer, a 429, 502, 503 or 504. A POST is never sent twice:
   * it may have started a run already. */
  retries?: number;
  /** The wait before extra try n (from 0) is random, up to baseDelayMs x 2^n ("full jitter"), and
   * never more than maxDelayMs. A Retry-After header, when there is one, sets it instead (also capped). */
  baseDelayMs?: number;
  maxDelayMs?: number;
  sleep?(ms: number): Promise<void>;
  random?(): number;
}

const DEFAULTS: Required<Omit<ApiOptions, 'sleep' | 'random'>> = {
  getTimeoutMs: 10_000,
  postTimeoutMs: 35_000,
  retries: 2,
  baseDelayMs: 300,
  maxDelayMs: 4_000,
};

/** Answers worth asking again for (GET only): throttled, or the server busy or unreachable. */
const RETRYABLE = new Set([429, 502, 503, 504]);

/** What an error answer without the API's own error body means (API Gateway answers some itself). */
function fallbackError(status: number): { code: string; message: string } {
  if (status === 429) return { code: 'rate_limited', message: 'The server is handling too many requests. Wait a few seconds and try again.' };
  if (status === 403) return { code: 'forbidden', message: 'This is not allowed on this demo.' };
  if (status === 502 || status === 503 || status === 504)
    return { code: 'unavailable', message: 'The server is busy or unavailable at the moment. Try again in a moment.' };
  return { code: `http_${status}`, message: `The API answered with status ${status}.` };
}

type ErrorBody = { error?: { code?: unknown; message?: unknown } } | null;

const realSleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

export function createApi(baseUrl: string, fetchFn: typeof fetch = (...args) => fetch(...args), options: ApiOptions = {}): Api {
  const settings = { ...DEFAULTS, ...options };
  const sleep = options.sleep ?? realSleep;
  const random = options.random ?? Math.random;

  /** One try: the answer, or an ApiError with status 0 when there is none in time. */
  async function send(method: 'GET' | 'POST', path: string, body: unknown): Promise<Response> {
    const timeoutMs = method === 'GET' ? settings.getTimeoutMs : settings.postTimeoutMs;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const late = new Promise<never>((_, reject) => {
      timer = setTimeout(() => {
        controller.abort();
        reject(new ApiError(0, 'timeout', `The API at ${baseUrl} did not answer within ${Math.round(timeoutMs / 1000)} seconds.`));
      }, timeoutMs);
    });
    try {
      return await Promise.race([
        fetchFn(baseUrl + path, {
          method,
          headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
          body: body === undefined ? undefined : JSON.stringify(body),
          signal: controller.signal,
        }),
        late,
      ]);
    } catch (error) {
      if (error instanceof ApiError) throw error;
      throw new ApiError(0, 'network', `Could not reach the API at ${baseUrl}.`);
    } finally {
      clearTimeout(timer);
    }
  }

  function delayBefore(retry: number, retryAfter: string | null): number {
    const seconds = retryAfter === null ? NaN : Number(retryAfter);
    if (Number.isFinite(seconds) && seconds >= 0) return Math.min(seconds * 1000, settings.maxDelayMs);
    return Math.min(settings.maxDelayMs, settings.baseDelayMs * 2 ** retry) * random();
  }

  async function request<T>(method: 'GET' | 'POST', path: string, body?: unknown): Promise<T> {
    const tries = method === 'GET' ? 1 + Math.max(0, settings.retries) : 1;
    for (let attempt = 1; ; attempt++) {
      let response: Response;
      try {
        response = await send(method, path, body);
      } catch (error) {
        if (attempt >= tries) throw error;
        await sleep(delayBefore(attempt - 1, null));
        continue;
      }
      if (!response.ok && RETRYABLE.has(response.status) && attempt < tries) {
        await sleep(delayBefore(attempt - 1, response.headers?.get('retry-after') ?? null));
        continue;
      }
      let data: unknown = null;
      try {
        data = await response.json();
      } catch {
        data = null;
      }
      if (!response.ok) {
        const error = (data as ErrorBody)?.error;
        const fallback = fallbackError(response.status);
        const code = typeof error?.code === 'string' ? error.code : fallback.code;
        const message = typeof error?.message === 'string' ? error.message : fallback.message;
        throw new ApiError(response.status, code, message);
      }
      return data as T;
    }
  }

  const id = encodeURIComponent;
  return {
    createWedding: (name, venue) => request('POST', '/weddings', { name, venue }),
    getBoard: (eventId) => request('GET', `/events/${id(eventId)}/board`),
    saveVenue: (eventId, venue) => request('POST', `/events/${id(eventId)}/venue`, { venue }),
    saveGuests: (eventId, guests) => request('POST', `/events/${id(eventId)}/guests`, { guests }),
    startSolve: (eventId, body) => request('POST', `/events/${id(eventId)}/solve`, body),
    getExecution: (executionId) => request('GET', `/executions/${id(executionId)}`),
    freeSeat: (eventId, guestId) => request('POST', `/events/${id(eventId)}/seats/free`, { guestId }),
    actOnRequest: (eventId, requestId, action) => request('POST', `/events/${id(eventId)}/requests/${id(requestId)}`, { action }),
    getJoin: (code) => request('GET', `/join/${id(code)}`),
    requestSeat: (code, body) => request('POST', `/join/${id(code)}`, body),
    getRequest: (code, requestId) => request('GET', `/join/${id(code)}/${id(requestId)}`),
  };
}

export function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
