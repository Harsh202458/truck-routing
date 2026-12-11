import { memo } from 'react'
import type { IntervalKey, TripPlan } from '../api/types'
import { formatDayTime, formatDuration, formatMiles } from '../lib/format'
import { RiskBar } from './RiskBar'

interface Props {
  plan: TripPlan
  interval: IntervalKey
  selectedRouteId: string | null
  onSelect: (id: string) => void
}

function RouteCardsImpl({ plan, interval, selectedRouteId, onSelect }: Props) {
  const rec = plan.recommendation[interval]
  const fastest = Math.min(...plan.routes.map((r) => r.duration_s))
  return (
    <div className="route-cards" role="radiogroup" aria-label="Route options">
      {plan.routes.map((route) => {
        const s = route.intervals[interval].summary
        const recommended = route.id === rec.route_id
        const selected = route.id === selectedRouteId
        const slower = route.duration_s - fastest
        return (
          <button
            key={route.id}
            type="button"
            role="radio"
            aria-checked={selected}
            className={`route-card${selected ? ' selected' : ''}${recommended ? ' recommended' : ''}`}
            onClick={() => onSelect(route.id)}
          >
            <div className="route-card-head">
              <span className="route-id">Route {route.id}</span>
              {recommended && <span className="badge badge-rec">★ Recommended</span>}
              {s.no_travel_miles > 0 && <span className="badge badge-nt">⛔ No Travel</span>}
              <span className="rank">#{rec.ranking.indexOf(route.id) + 1}</span>
            </div>
            <div className="route-stats">
              <div>
                <span className="stat-value">{formatMiles(route.distance_miles)}</span>
                <span className="stat-label">distance</span>
              </div>
              <div>
                <span className="stat-value">{formatDuration(route.duration_s)}</span>
                <span className="stat-label">{slower > 60 ? `+${formatDuration(slower)}` : 'fastest'}</span>
              </div>
              <div>
                <span className="stat-value">{formatDayTime(route.arrival)}</span>
                <span className="stat-label">arrival</span>
              </div>
            </div>
            <RiskBar summary={s} />
            <div className="route-foot">
              Avg risk <b>{s.avg_risk.toFixed(2)}</b> / 4 · Worst <b>{s.max_level_label}</b>
              {route.source === 'detour' && <span className="muted"> · via-point detour</span>}
            </div>
          </button>
        )
      })}
    </div>
  )
}

export const RouteCards = memo(RouteCardsImpl)
