import type { ApiErrorBody, GeocodeResponse, Heatmap, TripPlan, TripPlanRequest } from './types'

export class ApiError extends Error {
  readonly status: number
  readonly service?: string

  constructor(message: string, status: number, service?: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.service = service
  }
}

async function request<T>(path: string, init: RequestInit & { signal?: AbortSignal } = {}): Promise<T> {
  let response: Response
  try {
    response = await fetch(path, {
      ...init,
      headers: { Accept: 'application/json', ...(init.body ? { 'Content-Type': 'application/json' } : {}) },
    })
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err
    throw new ApiError('Cannot reach the server. Check your connection and try again.', 0)
  }

  let body: unknown = null
  try {
    body = await response.json()
  } catch {
    // non-JSON (e.g. a proxy error page) – handled below
  }
  if (!response.ok) {
    const err = (body ?? {}) as ApiErrorBody
    const fallback =
      response.status === 429
        ? 'Too many requests. Please wait a minute and try again.'
        : `The server returned an error (${response.status}).`
    throw new ApiError(err.error ?? fallback, response.status, err.service)
  }
  return body as T
}

export function planTrip(payload: TripPlanRequest): Promise<TripPlan> {
  return request<TripPlan>('/api/trip-plan', { method: 'POST', body: JSON.stringify(payload) })
}

export function fetchHeatmap(
  payload: { routes: [number, number][][]; departure: string; load_lbs: number },
  signal?: AbortSignal,
): Promise<Heatmap> {
  return request<Heatmap>('/api/heatmap', { method: 'POST', body: JSON.stringify(payload), signal })
}

export function geocode(q: string, signal?: AbortSignal): Promise<GeocodeResponse> {
  return request<GeocodeResponse>(`/api/geocode?q=${encodeURIComponent(q)}`, { signal })
}
