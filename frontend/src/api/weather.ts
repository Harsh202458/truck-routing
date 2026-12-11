import { ApiError } from './errors'
import type { CompactLocation, SuppliedWeatherChunk, WeatherRequest } from './types'

/**
 * Browser fallback for weather. Open-Meteo's free quota is per IP address; on shared hosting the
 * server's IP can run out, so the server answers "weather_needed" with the exact requests to make.
 * The browser makes them with its own quota and the server does all the risk logic as usual.
 */

const MAX_PARALLEL = 3
// Re-planning the same trip (another load, another interval) asks for the same cells: reuse them.
const CACHE_MS = 30 * 60 * 1000
const CACHE_MAX = 60
// Open-Meteo's free tier allows 600 locations a minute per visitor; one long trip uses ~450.
const MINUTE_LIMIT_RETRY_MS = 15_000

const responseCache = new Map<string, { at: number; chunk: SuppliedWeatherChunk }>()

/** Test hook: forget cached forecasts. */
export function clearWeatherCache(): void {
  responseCache.clear()
}

const sleep = (ms: number, signal?: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const t = setTimeout(resolve, ms)
    signal?.addEventListener('abort', () => {
      clearTimeout(t)
      reject(new DOMException('Aborted', 'AbortError'))
    })
  })

interface OpenMeteoLocation {
  hourly_units?: Record<string, string>
  hourly?: Record<string, unknown[]>
}

/** Trim one Open-Meteo location to units, first hour and the requested hourly series. */
export function compactLocation(item: OpenMeteoLocation, variables: string[]): CompactLocation {
  const hourly = item.hourly ?? {}
  const times = (hourly.time ?? []) as string[]
  if (!item.hourly_units || times.length === 0) {
    throw new ApiError('The weather service returned an unexpected response.', 502, 'Open-Meteo')
  }
  const values: Record<string, (number | null)[]> = {}
  for (const v of variables) values[v] = (hourly[v] ?? []) as (number | null)[]
  return { units: item.hourly_units, start: times[0]!, values }
}

async function fetchChunk(
  req: WeatherRequest,
  chunk: WeatherRequest['chunks'][number],
  signal?: AbortSignal,
): Promise<SuppliedWeatherChunk> {
  const url = new URL(req.url)
  for (const [k, v] of Object.entries({ ...req.params, ...chunk })) url.searchParams.set(k, v)
  const key = url.toString()
  const hit = responseCache.get(key)
  if (hit && Date.now() - hit.at < CACHE_MS) return hit.chunk

  let result: SuppliedWeatherChunk
  try {
    result = await fetchOnce(req, chunk, url, signal)
  } catch (err) {
    // A per-minute limit clears quickly: wait once and retry rather than fail the whole plan.
    if (!(err instanceof MinuteLimitError)) throw err
    await sleep(MINUTE_LIMIT_RETRY_MS, signal)
    result = await fetchOnce(req, chunk, url, signal)
  }
  if (responseCache.size >= CACHE_MAX) responseCache.delete(responseCache.keys().next().value!)
  responseCache.set(key, { at: Date.now(), chunk: result })
  return result
}

class MinuteLimitError extends ApiError {}

async function fetchOnce(
  req: WeatherRequest,
  chunk: WeatherRequest['chunks'][number],
  url: URL,
  signal?: AbortSignal,
): Promise<SuppliedWeatherChunk> {
  let response: Response
  try {
    response = await fetch(url, { signal })
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err
    throw new ApiError('Cannot reach the weather service. Check your connection and try again.', 0, 'Open-Meteo')
  }
  const body = (await response.json().catch(() => null)) as unknown
  if (!response.ok) {
    const reason = (body as { reason?: string } | null)?.reason
    const message =
      response.status === 429
        ? `The weather service is busy${reason ? ` (${reason})` : ''}. Please try again later.`
        : `The weather service rejected the request${reason ? `: ${reason}` : ''}.`
    if (response.status === 429 && /minutely/i.test(reason ?? '')) throw new MinuteLimitError(message, 503, 'Open-Meteo')
    throw new ApiError(message, response.status === 429 ? 503 : 502, 'Open-Meteo')
  }
  const items = (Array.isArray(body) ? body : [body]) as OpenMeteoLocation[]
  const variables = (req.params.hourly ?? '').split(',').filter(Boolean)
  return { latitude: chunk.latitude, longitude: chunk.longitude, locations: items.map((i) => compactLocation(i, variables)) }
}

/** Make every request in ``req`` (a few at a time) and return the data to send back. */
export async function fetchRequestedWeather(req: WeatherRequest, signal?: AbortSignal): Promise<SuppliedWeatherChunk[]> {
  const out: SuppliedWeatherChunk[] = new Array(req.chunks.length)
  let next = 0
  const worker = async () => {
    while (next < req.chunks.length) {
      const i = next++
      out[i] = await fetchChunk(req, req.chunks[i]!, signal)
    }
  }
  await Promise.all(Array.from({ length: Math.min(MAX_PARALLEL, req.chunks.length) }, worker))
  return out
}
