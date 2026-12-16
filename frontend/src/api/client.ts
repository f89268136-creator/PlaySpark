import type { components } from './schema';

export type User = components['schemas']['PublicUser'];
export type Session = components['schemas']['SessionResponse'];
export type Game = components['schemas']['GameCard'];
export type GameDetails = components['schemas']['GameDetails'];
export type PlayGame = components['schemas']['PlayGame'];
export type JobSnapshot = components['schemas']['JobSnapshot'];
export type CreatorUsage = components['schemas']['CreatorUsage'];
export type ModelUsage = components['schemas']['UsageSummary'];
export type JobAccepted = components['schemas']['JobAccepted'];
export type CreatorGames = components['schemas']['CreatorGames'];
export type ImageResult = components['schemas']['ImageResult'];
export type PreviewResult = components['schemas']['PreviewResult'];

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public requestId: string | null = null) {
    super(message);
  }
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  return (await apiWithRequestId<T>(path, init)).data;
}

export async function apiWithRequestId<T>(path: string, init?: RequestInit): Promise<{ data: T; requestId: string | null }> {
  const response = await fetch(`/api/v1${path}`, init);
  const requestId = response.headers.get('X-Request-ID');
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new ApiError(response.status, error?.code ?? 'REQUEST_FAILED', error?.message ?? '请求失败，请重试', requestId);
  }
  const data = response.status === 204 ? undefined : await response.json();
  return { data, requestId };
}

export function json(method: string, body?: unknown, extra?: Record<string, string>): RequestInit {
  return {
    method,
    headers: { ...(body === undefined ? {} : { 'Content-Type': 'application/json' }), ...extra },
    body: body === undefined ? undefined : JSON.stringify(body),
  };
}
