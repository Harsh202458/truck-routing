import type { TripPlan } from '../api/types'
import { formatDateTime, formatLbs } from '../lib/format'

/** The planned trip in one compact card; the form folds away so results are visible at once. */
export function TripSummary({ plan, onEdit }: { plan: TripPlan; onEdit: () => void }) {
  return (
    <section className="trip-card" aria-label="Planned trip">
      <div className="trip-card-main">
        <div className="trip-ends">
          <span className="pin-dot start" aria-hidden="true" />
          <span>{plan.origin.label}</span>
          <span className="arrow" aria-hidden="true">
            →
          </span>
          <span className="pin-dot end" aria-hidden="true" />
          <span>{plan.destination.label}</span>
        </div>
        <div className="muted">
          Departs {formatDateTime(plan.departure)} · {formatLbs(plan.load_lbs)} load
        </div>
      </div>
      <button type="button" className="btn-secondary" onClick={onEdit}>
        Edit trip
      </button>
    </section>
  )
}
