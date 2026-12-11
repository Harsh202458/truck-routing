import { memo } from 'react'
import { type HeatMetric, METRICS } from '../lib/heatmap'
import { RISK_COLORS, RISK_LEVELS, riskLabel } from '../lib/risk'

/** Compact legend for the map dock: risk colours, plus the heatmap scale when it's on. */
function LegendImpl({ metric, showHeatmap }: { metric: HeatMetric; showHeatmap: boolean }) {
  const cfg = METRICS[metric]
  const visibleStops = cfg.stops.slice(1)
  return (
    <div className="legend" aria-label="Map legend">
      <ul className="legend-risk">
        {RISK_LEVELS.map((l) => (
          <li key={l}>
            <i style={{ background: RISK_COLORS[l] }} aria-hidden="true" />
            {riskLabel(l)}
          </li>
        ))}
      </ul>
      {showHeatmap && !cfg.stepped && (
        <div className="legend-ramp">
          <span className="legend-ramp-label">
            {cfg.label}
            {cfg.unit && <span className="muted"> {cfg.unit}</span>}
          </span>
          <div>
            <div
              className="legend-gradient"
              style={{ background: `linear-gradient(to right, ${visibleStops.map(([, c]) => c).join(', ')})` }}
            />
            <div className="legend-ticks">
              {visibleStops.map(([v]) => (
                <span key={v}>{v}</span>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

export const Legend = memo(LegendImpl)
