import { afterEach, describe, expect, it, vi } from 'vitest'
import { fetchHeatmap } from './client'
import { compactLocation } from './weather'

const VARS = ['wind_speed_10m', 'wind_gusts_10m', 'rain', 'snowfall']
const location = {
  hourly_units: { time: 'iso8601', wind_speed_10m: 'mp/h', wind_gusts_10m: 'mp/h', rain: 'inch', snowfall: 'inch' },
  hourly: {
    time: ['2030-01-01T00:00', '2030-01-01T01:00'],
    wind_speed_10m: [5, 6],
    wind_gusts_10m: [9, 10],
    rain: [0, 0.1],
    snowfall: [0, null],
  },
}

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

afterEach(() => vi.unstubAllGlobals())

describe('browser weather fallback', () => {
  it('trims an Open-Meteo location to units, first hour and the requested series', () => {
    expect(compactLocation(location, VARS)).toEqual({
      units: location.hourly_units,
      start: '2030-01-01T00:00',
      values: { wind_speed_10m: [5, 6], wind_gusts_10m: [9, 10], rain: [0, 0.1], snowfall: [0, null] },
    })
  })

  it('fetches what the server asks for and retries with the data attached', async () => {
    const weatherRequest = {
      url: 'https://api.open-meteo.com/v1/forecast',
      params: { hourly: VARS.join(','), wind_speed_unit: 'mph', precipitation_unit: 'inch', timezone: 'GMT' },
      chunks: [{ latitude: '40.0000', longitude: '-100.0000', start_date: '2030-01-01', end_date: '2030-01-01' }],
    }
    const calls: { url: string; init?: RequestInit }[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string | URL, init?: RequestInit) => {
        calls.push({ url: String(url), init })
        if (String(url).startsWith('https://api.open-meteo.com')) return json(200, location)
        if (calls.length === 1) return json(202, { error: 'x', code: 'weather_needed', weather_request: weatherRequest })
        return json(200, { ok: true })
      }),
    )
    const result = await fetchHeatmap({ routes: [], departure: 'd', load_lbs: 1 })
    expect(result).toEqual({ ok: true })
    expect(calls).toHaveLength(3)
    expect(calls[1]!.url).toContain('latitude=40.0000')
    expect(calls[1]!.url).toContain('wind_speed_unit=mph')
    expect((calls[0]!.init!.headers as Record<string, string>)['X-Client-Weather']).toBe('1')
    const retried = JSON.parse(String(calls[2]!.init!.body))
    expect(retried.weather[0].latitude).toBe('40.0000')
    expect(retried.weather[0].locations[0].start).toBe('2030-01-01T00:00')
  })

  it('reports an Open-Meteo refusal in the browser clearly', async () => {
    const weatherRequest = { url: 'https://api.open-meteo.com/v1/forecast', params: { hourly: 'rain' }, chunks: [{ latitude: '1', longitude: '2', start_date: 'a', end_date: 'b' }] }
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string | URL) =>
        String(url).startsWith('https://api.open-meteo.com')
          ? json(429, { reason: 'Minutely API request limit exceeded.' })
          : json(202, { error: 'x', code: 'weather_needed', weather_request: weatherRequest }),
      ),
    )
    await expect(fetchHeatmap({ routes: [], departure: 'd', load_lbs: 1 })).rejects.toThrow(
      'The weather service is busy (Minutely API request limit exceeded.)',
    )
  })
})
