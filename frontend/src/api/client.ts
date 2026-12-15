import type { components } from './schema';

export type User = components['schemas']['PublicUser'];
export type Session = components['schemas']['SessionResponse'];
export type Game = components['schemas']['GameCard'];
export type PlayGame = components['schemas']['PlayGame'];
export type JobSnapshot = components['schemas']['JobSnapshot'];
export type JobAccepted = components['schemas']['JobAccepted'];
export type CreatorGames = components['schemas']['CreatorGames'];
export type ImageResult = components['schemas']['ImageResult'];
export type PreviewResult = components['schemas']['PreviewResult'];

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
  }
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/v1${path}`, init);
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new ApiError(response.status, error?.code ?? 'REQUEST_FAILED', error?.message ?? '请求失败，请重试');
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export function json(method: string, body?: unknown, extra?: Record<string, string>): RequestInit {
  return {
    method,
    headers: { ...(body === undefined ? {} : { 'Content-Type': 'application/json' }), ...extra },
    body: body === undefined ? undefined : JSON.stringify(body),
  };
}
