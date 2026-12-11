import { useState } from 'react'
import type { PlaceInput as PlaceValue, TripPlanRequest } from '../api/types'
import { nextWholeHour, toLocalInputValue } from '../lib/format'
import { PlaceInput } from './PlaceInput'

const MAX_LOAD = 80_000
const MAX_DAYS_AHEAD = 10

interface Props {
  pending: boolean
  onSubmit: (req: TripPlanRequest) => void
}

type Errors = Partial<Record<'origin' | 'destination' | 'departure' | 'load', string>>

const EXAMPLES: { origin: string; destination: string; load: number }[] = [
  { origin: 'Chicago, IL', destination: 'Denver, CO', load: 42_000 },
  { origin: 'Dallas, TX', destination: 'Houston, TX', load: 28_000 },
]

export function TripForm({ pending, onSubmit }: Props) {
  const [origin, setOrigin] = useState<PlaceValue>({ label: '' })
  const [destination, setDestination] = useState<PlaceValue>({ label: '' })
  const [departure, setDeparture] = useState(() => toLocalInputValue(nextWholeHour()))
  const [load, setLoad] = useState('35000')
  const [errors, setErrors] = useState<Errors>({})

  // Input bounds are fixed at mount; validate() re-checks against the real clock on submit.
  const [bounds] = useState(() => {
    const now = new Date()
    return { min: toLocalInputValue(now), max: toLocalInputValue(new Date(now.getTime() + MAX_DAYS_AHEAD * 86_400_000)) }
  })

  function validate(): Errors {
    const e: Errors = {}
    if (origin.label.trim().length < 2) e.origin = 'Enter a starting point.'
    if (destination.label.trim().length < 2) e.destination = 'Enter a destination.'
    const dep = new Date(departure).getTime()
    const now = Date.now()
    if (Number.isNaN(dep)) e.departure = 'Choose a departure date and time.'
    else if (dep < now - 60 * 60 * 1000) e.departure = 'Departure is in the past.'
    else if (dep > now + MAX_DAYS_AHEAD * 86_400_000) e.departure = `Departure must be within ${MAX_DAYS_AHEAD} days.`
    const lbs = Number(load)
    if (load.trim() === '' || !Number.isFinite(lbs) || lbs < 0 || lbs > MAX_LOAD)
      e.load = `Enter a load between 0 and ${MAX_LOAD.toLocaleString()} lb.`
    return e
  }

  function submit(e: React.FormEvent) {
    e.preventDefault()
    const found = validate()
    setErrors(found)
    if (Object.keys(found).length) return
    onSubmit({
      origin,
      destination,
      departure: new Date(departure).toISOString(),
      load_lbs: Number(load),
    })
  }

  function applyExample(i: number) {
    const ex = EXAMPLES[i]!
    setOrigin({ label: ex.origin })
    setDestination({ label: ex.destination })
    setLoad(String(ex.load))
    setErrors({})
  }

  return (
    <form className="trip-form" onSubmit={submit} noValidate>
      <PlaceInput
        label="Origin"
        value={origin}
        onChange={setOrigin}
        placeholder="City, address or ZIP"
        disabled={pending}
        error={errors.origin}
      />
      <PlaceInput
        label="Destination"
        value={destination}
        onChange={setDestination}
        placeholder="City, address or ZIP"
        disabled={pending}
        error={errors.destination}
      />
      <div className="field-row">
        <div className="field">
          <label htmlFor="departure">Departure</label>
          <input
            id="departure"
            type="datetime-local"
            value={departure}
            min={bounds.min}
            max={bounds.max}
            onChange={(e) => setDeparture(e.target.value)}
            disabled={pending}
            aria-invalid={errors.departure ? true : undefined}
          />
          {errors.departure && <p className="field-error">{errors.departure}</p>}
        </div>
        <div className="field">
          <label htmlFor="load">Load weight (lb)</label>
          <input
            id="load"
            type="number"
            inputMode="numeric"
            min={0}
            max={MAX_LOAD}
            step={500}
            value={load}
            onChange={(e) => setLoad(e.target.value)}
            disabled={pending}
            aria-invalid={errors.load ? true : undefined}
          />
          {errors.load && <p className="field-error">{errors.load}</p>}
        </div>
      </div>
      <button type="submit" className="btn-primary" disabled={pending}>
        {pending ? 'Planning…' : 'Plan routes'}
      </button>
      <p className="examples">
        Try:{' '}
        {EXAMPLES.map((ex, i) => (
          <button key={ex.origin} type="button" className="link" onClick={() => applyExample(i)} disabled={pending}>
            {ex.origin.split(',')[0]} → {ex.destination.split(',')[0]}
          </button>
        ))}
      </p>
    </form>
  )
}
