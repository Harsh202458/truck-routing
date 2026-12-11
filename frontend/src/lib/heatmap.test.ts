import { describe, expect, it } from 'vitest'
import type { Heatmap } from '../api/types'
import { METRICS, buildCellFeatures, fillColorExpression, hourlyMax, valuesAt } from './heatmap'

const HEAT: Heatmap = {
  start: '2030-01-01T00:00:00+00:00',
  hours: ['2030-01-01T00:00:00+00:00', '2030-01-01T01:00:00+00:00'],
  grid_deg: 0.2,
  cells: [
    [-97, 30],
    [-96.8, 30],
  ],
  risk: [
    [0, 3],
    [1, 4],
  ],
  wind_mph: [
    [5, 47],
    [12, 56],
  ],
  rain_in_hr: [
    [0, 0.1],
    [0, 0.3],
  ],
  snow_in_hr: [
    [0, 0],
    [0, 0],
  ],
}

describe('heatmap', () => {
  it('builds one square cell per grid point, ids matching cell indexes', () => {
    const fc = buildCellFeatures(HEAT)
    expect(fc.features).toHaveLength(2)
    const f = fc.features[1]!
    expect(f.id).toBe(1)
    const ring = f.geometry.coordinates[0]!
    expect(ring).toHaveLength(5)
    expect(ring[0]![0]).toBeCloseTo(-96.9, 9)
    expect(ring[2]![1]).toBeCloseTo(30.1, 9)
  })

  it('reads values from feature-state and picks the hour per metric', () => {
    const expr = JSON.stringify(fillColorExpression('wind_mph'))
    expect(expr).toContain('["feature-state","v"]')
    expect(expr.startsWith('["interpolate"')).toBe(true)
    expect(JSON.stringify(fillColorExpression('risk')).startsWith('["step"')).toBe(true)
    expect(valuesAt(HEAT, 'wind_mph', 1)).toEqual([12, 56])
    expect(valuesAt(HEAT, 'risk', 99)).toEqual([])
  })

  it('magnitude ramps fade from clear blue, never from transparent black', () => {
    for (const m of ['wind_mph', 'rain_in_hr', 'snow_in_hr'] as const) {
      expect(METRICS[m].stops[0]![1]).toBe('rgba(204,227,253,0)')
    }
  })

  it('risk steps align with levels and Low stays transparent', () => {
    const expr = fillColorExpression('risk')
    expect(expr[2]).toBe('rgba(0,0,0,0)')
    expect(expr.slice(3)).toEqual([1, '#e98b45', 2, '#cc5a28', 3, '#a3321e', 4, '#621a12'])
  })

  it('wind colour stops sit on the risk thresholds', () => {
    expect(METRICS.wind_mph.stops.map(([v]) => v)).toEqual([10, 15, 25, 35, 45, 55])
  })

  it('finds the corridor peak per hour', () => {
    expect(hourlyMax(HEAT, 'risk')).toEqual([3, 4])
    expect(hourlyMax(HEAT, 'rain_in_hr')).toEqual([0.1, 0.3])
  })
})
