import type {
  ApiErrorBody,
  GeocodeResponse,
  Heatmap,
  SuppliedWeatherChunk,
  TripPlan,
  TripPlanRequest,
  WeatherRequest,
} from './types'
import { fetchRequestedWeather } from './weather'

export class ApiError extends Error {
  readonly status: number
  readonly service?: string
  readonly code?: string
  readonly weatherRequest?: WeatherRequest

  constructor(message: string, status: number, service?: string, body?: ApiErrorBody) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.service = service
    this.code = body?.code
    this.weatherRequest = body?.weather_request
  }
}

async function request<T>(path: string, init: RequestInit & { signal?: AbortSignal } = {}): Promise<T> {
  let response: Response
  try {
    response = await fetch(path, {
      ...init,
      headers: {
        Accept: 'application/json',
        ...(init.body ? { 'Content-Type': 'application/json' } : {}),
        ...(init.headers as Record<string, string> | undefined),
      },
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
  const weatherNeeded = response.status === 202 && (body as ApiErrorBody | null)?.code === 'weather_needed'
  if (!response.ok || weatherNeeded) {
    const err = (body ?? {}) as ApiErrorBody
    const fallback =
      response.status === 429
        ? 'Too many requests. Please wait a minute and try again.'
        : `The server returned an error (${response.status}).`
    throw new ApiError(err.error ?? fallback, response.status, err.service, err)
  }
  return body as T
}

const MAX_WEATHER_ROUNDS = 3

/**
 * POST that tells the server this browser can fetch weather itself. If the server's Open-Meteo
 * quota is used up it answers 202 "weather_needed"; we fetch exactly what it lists and repeat the
 * request with that data attached (more than one round only if the routes changed meanwhile).
 */
async function postWithBrowserWeather<T>(path: string, payload: object, signal?: AbortSignal): Promise<T> {
  let weather: SuppliedWeatherChunk[] = []
  for (let round = 0; round < MAX_WEATHER_ROUNDS; round++) {
    try {
      return await request<T>(path, {
        method: 'POST',
        body: JSON.stringify(weather.length ? { ...payload, weather } : payload),
        headers: { 'X-Client-Weather': '1' },
        signal,
      })
    } catch (err) {
      if (!(err instanceof ApiError) || err.code !== 'weather_needed' || !err.weatherRequest) throw err
      weather = [...weather, ...(await fetchRequestedWeather(err.weatherRequest, signal))]
    }
  }
  throw new ApiError('Could not get weather data for this trip. Please try again.', 503, 'Open-Meteo')
}

export function planTrip(payload: TripPlanRequest): Promise<TripPlan> {
  return postWithBrowserWeather<TripPlan>('/api/trip-plan', payload)
}

export function fetchHeatmap(
  payload: { routes: [number, number][][]; departure: string; load_lbs: number },
  signal?: AbortSignal,
): Promise<Heatmap> {
  return postWithBrowserWeather<Heatmap>('/api/heatmap', payload, signal)
}

export function geocode(q: string, signal?: AbortSignal): Promise<GeocodeResponse> {
  return request<GeocodeResponse>(`/api/geocode?q=${encodeURIComponent(q)}`, { signal })
}
