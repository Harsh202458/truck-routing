import { memo, useMemo, useRef, useState } from 'react'
import type { Checkpoint } from '../api/types'
import { formatDayTime } from '../lib/format'
import { RISK_COLORS, riskLabel } from '../lib/risk'

interface Props {
  routeId: string
  checkpoints: Checkpoint[]
  distanceMiles: number
  selected: number | null
  onSelect: (index: number) => void
}

// Chart geometry in viewBox units; the SVG scales to the sidebar width.
const W = 380
const H = 150
const PAD = { left: 30, right: 10, top: 10, bottom: 36 }
const PLOT_H = H - PAD.top - PAD.bottom
const BAND_Y = H - PAD.bottom + 6
const BAND_H = 8
const THRESHOLDS = [25, 35, 45, 55]

/**
 * Wind along the selected route by mile, with the wind thresholds from the brief as reference
 * lines and a strip underneath showing each checkpoint's overall risk (wind, rain, snow and load).
 * Hover reads a checkpoint; click selects it (same as the table and the map).
 */
function RiskProfileImpl({ routeId, checkpoints, distanceMiles, selected, onSelect }: Props) {
  const svgRef = useRef<SVGSVGElement>(null)
  const [hover, setHover] = useState<number | null>(null)

  const geo = useMemo(() => {
    const maxGust = Math.max(0, ...checkpoints.map((c) => c.gust_mph))
    const yMax = Math.max(60, Math.ceil((maxGust + 5) / 10) * 10)
    const x = (mile: number) => PAD.left + (mile / (distanceMiles || 1)) * (W - PAD.left - PAD.right)
    const y = (mph: number) => PAD.top + PLOT_H * (1 - mph / yMax)
    const line = (key: 'wind_mph' | 'gust_mph') =>
      checkpoints.map((c, i) => `${i ? 'L' : 'M'}${x(c.mile).toFixed(1)},${y(c[key]).toFixed(1)}`).join('')
    const band = checkpoints.map((c, i) => {
      const prev = checkpoints[i - 1]
      const next = checkpoints[i + 1]
      const from = prev ? (prev.mile + c.mile) / 2 : 0
      const to = next ? (c.mile + next.mile) / 2 : distanceMiles
      return { x: x(from), w: Math.max(0.5, x(to) - x(from)), level: c.level }
    })
    return { yMax, x, y, wind: line('wind_mph'), gust: line('gust_mph'), band }
  }, [checkpoints, distanceMiles])

  if (checkpoints.length < 2) return null

  function indexAt(clientX: number): number {
    const rect = svgRef.current!.getBoundingClientRect()
    const vx = ((clientX - rect.left) / rect.width) * W
    const mile = ((vx - PAD.left) / (W - PAD.left - PAD.right)) * distanceMiles
    let best = 0
    for (let i = 1; i < checkpoints.length; i++) {
      if (Math.abs(checkpoints[i]!.mile - mile) < Math.abs(checkpoints[best]!.mile - mile)) best = i
    }
    return best
  }

  const shown = hover ?? selected
  const cp = shown != null ? checkpoints[shown] : undefined

  return (
    <section className="profile" aria-labelledby="profile-title">
      <div className="profile-head">
        <h2 id="profile-title">Wind and risk along Route {routeId}</h2>
        <span className="profile-key" aria-hidden="true">
          <i className="key-wind" /> Wind <i className="key-gust" /> Gusts
        </span>
      </div>
      <div className="profile-readout" aria-live="polite">
        {cp ? (
          <>
            <span className="risk-chip" data-level={cp.level}>
              {riskLabel(cp.level)}
            </span>
            <span>
              Mile <b>{Math.round(cp.mile)}</b> · {formatDayTime(cp.eta)}
            </span>
            <span>
              Wind <b>{cp.wind_mph.toFixed(0)}</b> ({cp.gust_mph.toFixed(0)}) mph
            </span>
            <span>
              Rain <b>{cp.rain_in_hr.toFixed(2)}</b> · Snow <b>{cp.snow_in_hr.toFixed(2)}</b> in/hr
            </span>
          </>
        ) : (
          <span className="muted">Hover the chart to read any checkpoint; click to select it.</span>
        )}
      </div>
      <div className="profile-chart">
        <svg
          ref={svgRef}
          viewBox={`0 0 ${W} ${H}`}
          role="img"
          aria-label={`Sustained wind and gusts by mile along route ${routeId}, with risk by checkpoint`}
          onMouseMove={(e) => {
            const i = indexAt(e.clientX)
            setHover((h) => (h === i ? h : i))
          }}
          onMouseLeave={() => setHover(null)}
          onClick={(e) => onSelect(indexAt(e.clientX))}
        >
          {THRESHOLDS.filter((t) => t < geo.yMax).map((t) => (
            <g key={t}>
              <line className="profile-threshold" x1={PAD.left} x2={W - PAD.right} y1={geo.y(t)} y2={geo.y(t)} />
              <text className="profile-tick" x={PAD.left - 5} y={geo.y(t) + 3.5} textAnchor="end">
                {t}
              </text>
            </g>
          ))}
          <text className="profile-tick" x={PAD.left - 5} y={geo.y(0) + 3.5} textAnchor="end">
            0
          </text>
          <line className="profile-axis" x1={PAD.left} x2={W - PAD.right} y1={geo.y(0)} y2={geo.y(0)} />
          <path className="profile-gust" d={geo.gust} />
          <path className="profile-wind" d={geo.wind} />
          {geo.band.map((b, i) => (
            <rect key={i} x={b.x} y={BAND_Y} width={b.w} height={BAND_H} fill={RISK_COLORS[b.level]} />
          ))}
          <text className="profile-tick" x={PAD.left} y={H - 6}>
            0 mi
          </text>
          <text className="profile-tick" x={W - PAD.right} y={H - 6} textAnchor="end">
            {Math.round(distanceMiles).toLocaleString()} mi
          </text>
          <text className="profile-tick" x={(PAD.left + W - PAD.right) / 2} y={H - 6} textAnchor="middle">
            risk by checkpoint
          </text>
          <text className="profile-unit" x={4} y={PAD.top + 2}>
            mph
          </text>
          {cp && (
            <g pointerEvents="none">
              <line
                className="profile-cursor"
                x1={geo.x(cp.mile)}
                x2={geo.x(cp.mile)}
                y1={PAD.top}
                y2={BAND_Y + BAND_H}
              />
              <circle className="profile-dot" cx={geo.x(cp.mile)} cy={geo.y(cp.wind_mph)} r={3.5} />
            </g>
          )}
        </svg>
      </div>
      <p className="profile-caption">
        Dashed lines are the wind thresholds (25 / 35 / 45 / 55 mph). The strip shows each checkpoint’s overall risk,
        including rain, snow and the load rules.
      </p>
    </section>
  )
}

export const RiskProfile = memo(RiskProfileImpl)
