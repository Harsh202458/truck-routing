import type { Checkpoint, RiskLevel } from '../api/types'

export type LonLat = [number, number]

const EARTH_RADIUS_MI = 3958.7613

export function haversineMiles(a: LonLat, b: LonLat): number {
  const toRad = Math.PI / 180
  const dLat = (b[1] - a[1]) * toRad
  const dLon = (b[0] - a[0]) * toRad
  const h =
    Math.sin(dLat / 2) ** 2 + Math.cos(a[1] * toRad) * Math.cos(b[1] * toRad) * Math.sin(dLon / 2) ** 2
  return 2 * EARTH_RADIUS_MI * Math.asin(Math.min(1, Math.sqrt(h)))
}

export function cumulativeMiles(line: LonLat[]): number[] {
  const out = [0]
  for (let i = 1; i < line.length; i++) {
    out.push(out[i - 1]! + haversineMiles(line[i - 1]!, line[i]!))
  }
  return out
}

/** Index i such that cum[i] <= d < cum[i+1] (clamped). */
function segmentIndex(cum: number[], d: number): number {
  let lo = 0
  let hi = cum.length - 1
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1
    if (cum[mid]! <= d) lo = mid
    else hi = mid
  }
  return lo
}

export function pointAtMile(line: LonLat[], cum: number[], d: number): LonLat {
  const total = cum[cum.length - 1]!
  if (d <= 0) return line[0]!
  if (d >= total) return line[line.length - 1]!
  const i = segmentIndex(cum, d)
  const a = line[i]!
  const b = line[i + 1]!
  const span = cum[i + 1]! - cum[i]!
  const t = span > 0 ? (d - cum[i]!) / span : 0
  return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]
}

/** The part of ``line`` between two distances (in the line's own miles). */
export function sliceLine(line: LonLat[], cum: number[], from: number, to: number): LonLat[] {
  if (to <= from) return []
  const out: LonLat[] = [pointAtMile(line, cum, from)]
  // Binary search to the first vertex past ``from``, then walk only the vertices inside.
  for (let i = segmentIndex(cum, from) + 1; i < line.length && cum[i]! < to; i++) {
    if (cum[i]! > from) out.push(line[i]!)
  }
  out.push(pointAtMile(line, cum, to))
  return out
}

export interface RiskSegment {
  level: RiskLevel
  coordinates: LonLat[]
}

/**
 * Split a route into the stretches each checkpoint represents (half-way to each neighbour,
 * matching how the backend counts risk miles), so the map colours exactly the miles counted.
 * ``routeMiles`` is the official route length the checkpoint mile markers are measured in.
 */
export function riskSegments(line: LonLat[], checkpoints: Checkpoint[], routeMiles: number): RiskSegment[] {
  if (line.length < 2 || checkpoints.length === 0) return []
  const cum = cumulativeMiles(line)
  const scale = cum[cum.length - 1]! / (routeMiles || 1)
  const out: RiskSegment[] = []
  // Neighbouring checkpoints with the same level share one line, so a long calm route is a
  // handful of features rather than one per checkpoint.
  let start = 0
  checkpoints.forEach((cp, i) => {
    const next = checkpoints[i + 1]
    if (next && next.level === cp.level) return
    const first = checkpoints[start]!
    const prev = checkpoints[start - 1]
    const from = prev ? (prev.mile + first.mile) / 2 : 0
    const to = next ? (cp.mile + next.mile) / 2 : routeMiles
    const coords = sliceLine(line, cum, from * scale, to * scale)
    if (coords.length >= 2) out.push({ level: cp.level, coordinates: coords })
    start = i + 1
  })
  return out
}

export type TruckPosition =
  | { status: 'before'; position: LonLat }
  | { status: 'driving'; position: LonLat; mile: number }
  | { status: 'arrived'; position: LonLat }

/** Where the truck is at ``time`` along the route, interpolated between checkpoint ETAs. */
export function truckPositionAt(
  line: LonLat[],
  checkpoints: Checkpoint[],
  routeMiles: number,
  time: Date,
): TruckPosition | null {
  if (line.length < 2 || checkpoints.length < 2) return null
  const t = time.getTime()
  const first = checkpoints[0]!
  const last = checkpoints[checkpoints.length - 1]!
  if (t < Date.parse(first.eta)) return { status: 'before', position: line[0]! }
  if (t >= Date.parse(last.eta)) return { status: 'arrived', position: line[line.length - 1]! }
  let i = 0
  while (i < checkpoints.length - 2 && Date.parse(checkpoints[i + 1]!.eta) <= t) i++
  const a = checkpoints[i]!
  const b = checkpoints[i + 1]!
  const ta = Date.parse(a.eta)
  const tb = Date.parse(b.eta)
  const mile = a.mile + (tb > ta ? ((t - ta) / (tb - ta)) * (b.mile - a.mile) : 0)
  const cum = cumulativeMiles(line)
  const scale = cum[cum.length - 1]! / (routeMiles || 1)
  return { status: 'driving', position: pointAtMile(line, cum, mile * scale), mile }
}

export function boundsOf(lines: LonLat[][]): [LonLat, LonLat] | null {
  let minX = Infinity
  let minY = Infinity
  let maxX = -Infinity
  let maxY = -Infinity
  for (const line of lines) {
    for (const [x, y] of line) {
      minX = Math.min(minX, x)
      minY = Math.min(minY, y)
      maxX = Math.max(maxX, x)
      maxY = Math.max(maxY, y)
    }
  }
  return Number.isFinite(minX) ? [[minX, minY], [maxX, maxY]] : null
}
