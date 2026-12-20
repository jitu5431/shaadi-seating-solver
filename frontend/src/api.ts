import type { DiffResponse, EventData, Execution, Health, Plan, RsvpRequest, SeedResult, SolveRequest } from './types';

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
  baseUrl: string;
  health(): Promise<Health>;
  seed(eventId: string): Promise<SeedResult>;
  getEvent(eventId: string): Promise<EventData>;
  startSolve(eventId: string, body: SolveRequest): Promise<Execution>;
  startRsvp(eventId: string, body: RsvpRequest): Promise<Execution>;
  getExecution(executionId: string): Promise<Execution>;
  getLatestPlan(eventId: string): Promise<Plan>;
  getDiff(eventId: string, from: number, to: number): Promise<DiffResponse>;
}

type ErrorBody = { error?: { code?: unknown; message?: unknown } } | null;

export function createApi(baseUrl: string, fetchFn: typeof fetch = (...args) => fetch(...args)): Api {
  async function request<T>(method: 'GET' | 'POST', path: string, body?: unknown): Promise<T> {
    let response: Response;
    try {
      response = await fetchFn(baseUrl + path, {
        method,
        headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch {
      throw new ApiError(0, 'network', `Could not reach the API at ${baseUrl}.`);
    }
    let data: unknown = null;
    try {
      data = await response.json();
    } catch {
      data = null;
    }
    if (!response.ok) {
      const error = (data as ErrorBody)?.error;
      const code = typeof error?.code === 'string' ? error.code : `http_${response.status}`;
      const message = typeof error?.message === 'string' ? error.message : `The API answered with status ${response.status}.`;
      throw new ApiError(response.status, code, message);
    }
    return data as T;
  }

  const id = encodeURIComponent;
  return {
    baseUrl,
    health: () => request('GET', '/health'),
    seed: (eventId) => request('POST', `/events/${id(eventId)}/seed`),
    getEvent: (eventId) => request('GET', `/events/${id(eventId)}`),
    startSolve: (eventId, body) => request('POST', `/events/${id(eventId)}/solve`, body),
    startRsvp: (eventId, body) => request('POST', `/events/${id(eventId)}/rsvp`, body),
    getExecution: (executionId) => request('GET', `/executions/${id(executionId)}`),
    getLatestPlan: (eventId) => request('GET', `/events/${id(eventId)}/plans/latest`),
    getDiff: (eventId, from, to) => request('GET', `/events/${id(eventId)}/diff?from=${from}&to=${to}`),
  };
}

export function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

/** No answer (status 0), or a server error: the request may or may not have taken effect. */
export function outcomeUnknown(error: unknown): boolean {
  return !(error instanceof ApiError) || error.status === 0 || error.status >= 500;
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
