import { memo } from 'react'
import { type HeatMetric, METRICS } from '../lib/heatmap'
import { RISK_COLORS, RISK_LEVELS, riskLabel } from '../lib/risk'

function LegendImpl({ metric, showHeatmap }: { metric: HeatMetric; showHeatmap: boolean }) {
  const cfg = METRICS[metric]
  const visibleStops = cfg.stops.slice(1)
  return (
    <aside className="legend" aria-label="Map legend">
      <div className="legend-title">Route &amp; checkpoint risk</div>
      <ul className="legend-risk">
        {RISK_LEVELS.map((l) => (
          <li key={l}>
            <i style={{ background: RISK_COLORS[l] }} aria-hidden="true" />
            {riskLabel(l)}
          </li>
        ))}
      </ul>
      {showHeatmap && (
        <>
          <div className="legend-title">
            Heatmap: {cfg.label}
            {cfg.unit && <span className="muted"> ({cfg.unit})</span>}
          </div>
          {cfg.stepped ? (
            <p className="legend-note">Same colours as above; Low is left clear.</p>
          ) : (
            <div className="legend-ramp">
              <div
                className="legend-gradient"
                style={{
                  background: `linear-gradient(to right, ${visibleStops.map(([, c]) => c).join(', ')})`,
                }}
              />
              <div className="legend-ticks">
                {visibleStops.map(([v]) => (
                  <span key={v}>{v}</span>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </aside>
  )
}

export const Legend = memo(LegendImpl)
