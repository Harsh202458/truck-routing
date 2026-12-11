import { describe, expect, it } from 'vitest'
import type { Checkpoint, RiskLevel } from '../api/types'
import { type LonLat, boundsOf, cumulativeMiles, haversineMiles, pointAtMile, riskSegments, sliceLine, truckPositionAt } from './geo'

// Due north along a meridian: 1 degree of latitude ~= 69.09 miles.
const LINE: LonLat[] = [
  [-97, 30],
  [-97, 31],
  [-97, 32],
]
const MILES_PER_DEG = haversineMiles([-97, 30], [-97, 31])

function cp(mile: number, level: RiskLevel, eta: string): Checkpoint {
  return {
    index: 0,
    lat: 0,
    lon: 0,
    mile,
    segment_miles: 0,
    eta,
    wind_mph: 0,
    gust_mph: 0,
    rain_in_hr: 0,
    snow_in_hr: 0,
    level,
    level_label: 'Low',
    load_adjusted: false,
    reason: '',
  }
}

describe('geo', () => {
  it('measures distance', () => {
    expect(MILES_PER_DEG).toBeCloseTo(69.09, 1)
    expect(cumulativeMiles(LINE)[2]).toBeCloseTo(2 * MILES_PER_DEG, 6)
  })

  it('finds points along a line, clamped at the ends', () => {
    const cum = cumulativeMiles(LINE)
    expect(pointAtMile(LINE, cum, MILES_PER_DEG / 2)[1]).toBeCloseTo(30.5, 6)
    expect(pointAtMile(LINE, cum, -5)).toEqual(LINE[0])
    expect(pointAtMile(LINE, cum, 1e6)).toEqual(LINE[2])
  })

  it('slices a line between two distances', () => {
    const cum = cumulativeMiles(LINE)
    const part = sliceLine(LINE, cum, MILES_PER_DEG * 0.5, MILES_PER_DEG * 1.5)
    expect(part).toHaveLength(3) // start, the original vertex at 31, end
    expect(part[0]![1]).toBeCloseTo(30.5, 6)
    expect(part[1]).toEqual([-97, 31])
    expect(part[2]![1]).toBeCloseTo(31.5, 6)
    expect(sliceLine(LINE, cum, 5, 5)).toEqual([])
  })

  it('splits a route into checkpoint-owned risk segments that cover it exactly', () => {
    const total = 2 * MILES_PER_DEG
    // Route reported as 1% longer than the polyline: mile markers are rescaled.
    const routeMiles = total * 1.01
    const cps = [cp(0, 0, ''), cp(routeMiles / 2, 3, ''), cp(routeMiles, 1, '')]
    const segs = riskSegments(LINE, cps, routeMiles)
    expect(segs.map((s) => s.level)).toEqual([0, 3, 1])
    const covered = segs.reduce((sum, s) => sum + cumulativeMiles(s.coordinates).at(-1)!, 0)
    expect(covered).toBeCloseTo(total, 6)
    expect(segs[1]!.coordinates[0]![1]).toBeCloseTo(30.5, 6) // halfway between checkpoints 0 and 1
  })

  it('merges neighbouring checkpoints of the same level into one line', () => {
    const total = 2 * MILES_PER_DEG
    const step = total / 4
    const cps = [0, 1, 2, 3, 4].map((k) => cp(k * step, k === 3 ? 2 : 0, '2030-01-01T00:00:00Z'))
    const segs = riskSegments(LINE, cps, total)
    expect(segs.map((s) => s.level)).toEqual([0, 2, 0])
    const covered = segs.reduce((sum, s) => sum + cumulativeMiles(s.coordinates).at(-1)!, 0)
    expect(covered).toBeCloseTo(total, 6)
    expect(segs[1]!.coordinates[0]![1]).toBeCloseTo(31.25, 6) // half-way between checkpoints 2 and 3
  })

  it('interpolates the truck position between checkpoint ETAs', () => {
    const t0 = Date.parse('2030-01-01T00:00:00Z')
    const total = 2 * MILES_PER_DEG
    const cps = [
      cp(0, 0, new Date(t0).toISOString()),
      cp(total / 2, 0, new Date(t0 + 3_600_000).toISOString()),
      cp(total, 0, new Date(t0 + 3 * 3_600_000).toISOString()), // slower second half
    ]
    const mid = truckPositionAt(LINE, cps, total, new Date(t0 + 2 * 3_600_000))
    expect(mid?.status).toBe('driving')
    expect(mid?.position[1]).toBeCloseTo(31.5, 4)
    expect(truckPositionAt(LINE, cps, total, new Date(t0 - 1))?.status).toBe('before')
    const atDeparture = truckPositionAt(LINE, cps, total, new Date(t0))
    expect(atDeparture?.status).toBe('driving') // +0 h is the departure itself
    expect(atDeparture?.position[1]).toBeCloseTo(30, 6)
    expect(truckPositionAt(LINE, cps, total, new Date(t0 + 4 * 3_600_000))?.status).toBe('arrived')
  })

  it('computes bounds', () => {
    expect(boundsOf([LINE, [[-90, 29]]])).toEqual([
      [-97, 29],
      [-90, 32],
    ])
    expect(boundsOf([])).toBeNull()
  })
})
