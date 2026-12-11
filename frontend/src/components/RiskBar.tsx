import type { RouteSummary } from '../api/types'
import { RISK_COLORS, RISK_LEVELS, riskLabel } from '../lib/risk'

/** Stacked bar of route miles by risk level; every segment also has a text label below. */
export function RiskBar({ summary }: { summary: RouteSummary }) {
  const total = RISK_LEVELS.reduce<number>((sum, l) => sum + summary.miles_by_level[riskLabel(l)], 0)
  const parts = RISK_LEVELS.map((level) => ({ level, miles: summary.miles_by_level[riskLabel(level)] })).filter(
    (p) => p.miles > 0,
  )
  return (
    <div className="risk-bar-wrap">
      <div className="risk-bar" role="img" aria-label={parts.map((p) => `${riskLabel(p.level)} ${p.miles} miles`).join(', ')}>
        {parts.map((p) => (
          <span
            key={p.level}
            style={{ flexGrow: p.miles / (total || 1), background: RISK_COLORS[p.level] }}
            title={`${riskLabel(p.level)}: ${p.miles.toLocaleString()} mi`}
          />
        ))}
      </div>
      <ul className="risk-bar-legend">
        {parts.map((p) => (
          <li key={p.level}>
            <i style={{ background: RISK_COLORS[p.level] }} aria-hidden="true" />
            {riskLabel(p.level)} <b>{p.miles < 10 ? p.miles.toFixed(1) : Math.round(p.miles).toLocaleString()}</b> mi
          </li>
        ))}
      </ul>
    </div>
  )
}
