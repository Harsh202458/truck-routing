import { describe, expect, it } from 'vitest'
import { formatDuration, formatMiles, nextWholeHour, toLocalInputValue } from './format'

describe('format', () => {
  it('formats durations', () => {
    expect(formatDuration(59 * 60)).toBe('59 min')
    expect(formatDuration(3600)).toBe('1 h')
    expect(formatDuration(13.8 * 3600)).toBe('13 h 48 min')
  })

  it('formats miles', () => {
    expect(formatMiles(0)).toBe('0 mi')
    expect(formatMiles(4.25)).toBe('4.3 mi')
    expect(formatMiles(1006.1)).toBe(`${(1006).toLocaleString()} mi`)
  })

  it('builds datetime-local values and the next whole hour', () => {
    const d = new Date(2030, 0, 2, 3, 4)
    expect(toLocalInputValue(d)).toBe('2030-01-02T03:04')
    const next = nextWholeHour(new Date(2030, 0, 2, 23, 30))
    expect([next.getDate(), next.getHours(), next.getMinutes()]).toEqual([3, 0, 0])
  })
})
