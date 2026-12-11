import { useMutation, useQuery } from '@tanstack/react-query'
import { Suspense, lazy, useCallback, useEffect, useMemo, useState } from 'react'
import { fetchHeatmap, planTrip } from './api/client'
import type { IntervalKey, TripPlan, TripPlanRequest } from './api/types'
import { CheckpointTable } from './components/CheckpointTable'
import { ForecastControls } from './components/ForecastControls'
import { Legend } from './components/Legend'
import { RouteCards } from './components/RouteCards'
import { TripForm } from './components/TripForm'
import { formatDateTime, formatLbs } from './lib/format'
import { type HeatMetric, buildCellFeatures } from './lib/heatmap'

// MapLibre is most of the bundle: load it in parallel so the form is usable immediately.
const MapView = lazy(() => import('./components/MapView').then((m) => ({ default: m.MapView })))

const INTERVALS: IntervalKey[] = ['10', '25', '50']

const STAGES: [number, string][] = [
  [0, 'Finding truck routes…'],
  [3, 'Checking the forecast at every checkpoint…'],
  [6, 'Scoring weather risk and comparing routes…'],
  [15, 'Long trips take a little longer – almost there…'],
]

function usePendingStage(pending: boolean): string {
  const [elapsed, setElapsed] = useState(0)
  useEffect(() => {
    if (!pending) return
    const started = Date.now()
    const id = window.setInterval(() => setElapsed((Date.now() - started) / 1000), 500)
    return () => {
      window.clearInterval(id)
      setElapsed(0)
    }
  }, [pending])
  return [...STAGES].reverse().find(([t]) => elapsed >= t)![1]
}

export default function App() {
  const [plan, setPlan] = useState<TripPlan | null>(null)
  const [planId, setPlanId] = useState(0)
  const [lastRequest, setLastRequest] = useState<TripPlanRequest | null>(null)
  const [intervalKey, setIntervalKey] = useState<IntervalKey>('10')
  const [selectedRouteId, setSelectedRouteId] = useState<string | null>(null)
  const [selectedCheckpoint, setSelectedCheckpoint] = useState<number | null>(null)
  const [metric, setMetric] = useState<HeatMetric>('risk')
  const [hour, setHour] = useState(0)
  const [showHeatmap, setShowHeatmap] = useState(true)

  const planMutation = useMutation({
    mutationFn: planTrip,
    onSuccess: (data) => {
      const key = String(data.default_interval) as IntervalKey
      setPlan(data)
      setPlanId((n) => n + 1)
      setIntervalKey(key)
      setSelectedRouteId(data.recommendation[key].route_id)
      setSelectedCheckpoint(null)
      setHour(0)
    },
  })
  const stage = usePendingStage(planMutation.isPending)

  const { mutate } = planMutation
  const submit = useCallback(
    (req: TripPlanRequest) => {
      setLastRequest(req)
      mutate(req)
    },
    [mutate],
  )

  const heatQuery = useQuery({
    queryKey: ['heatmap', planId],
    queryFn: ({ signal }) =>
      fetchHeatmap(
        { routes: plan!.routes.map((r) => r.geometry), departure: plan!.departure, load_lbs: plan!.load_lbs },
        signal,
      ),
    enabled: plan != null,
    staleTime: Infinity,
  })
  const heatmap = heatQuery.data ?? null
  const heatFeatures = useMemo(() => (heatmap ? buildCellFeatures(heatmap) : null), [heatmap])

  const selectRoute = useCallback((id: string) => {
    setSelectedRouteId(id)
    setSelectedCheckpoint(null)
  }, [])
  const changeInterval = (key: IntervalKey) => {
    setIntervalKey(key)
    setSelectedCheckpoint(null)
  }

  const selected = plan?.routes.find((r) => r.id === selectedRouteId) ?? null
  const rec = plan?.recommendation[intervalKey]
  const checkpoints = selected?.intervals[intervalKey].checkpoints ?? []

  return (
    <div className="app">
      <aside className="sidebar">
        <header className="app-header">
          <h1>Weather-Aware Truck Routing</h1>
          <p>Compare three truck routes by weather risk, load weight and drive time.</p>
        </header>

        <TripForm pending={planMutation.isPending} onSubmit={submit} />

        {planMutation.isError && (
          <div className="banner banner-error" role="alert">
            <strong>Couldn't plan this trip.</strong> {planMutation.error.message}
            {lastRequest && (
              <button type="button" className="link" onClick={() => submit(lastRequest)}>
                Try again
              </button>
            )}
          </div>
        )}

        {planMutation.isPending && (
          <div className="loading" aria-live="polite">
            <p>
              <span className="spinner" aria-hidden="true" /> {stage}
            </p>
            <div className="skeleton" />
            <div className="skeleton" />
            <div className="skeleton" />
          </div>
        )}

        {plan && rec && !planMutation.isPending && (
          <div className="results">
            <section className="trip-summary">
              <div className="trip-ends">
                <span>{plan.origin.label}</span>
                <span className="arrow" aria-hidden="true">→</span>
                <span>{plan.destination.label}</span>
              </div>
              <div className="muted">
                Departs {formatDateTime(plan.departure)} · {formatLbs(plan.load_lbs)} load
              </div>
            </section>

            <div className="interval-row">
              <span id="interval-label">Weather checkpoint every</span>
              <div className="segmented" role="group" aria-labelledby="interval-label">
                {INTERVALS.map((k) => (
                  <button
                    key={k}
                    type="button"
                    aria-pressed={k === intervalKey}
                    className={k === intervalKey ? 'active' : undefined}
                    onClick={() => changeInterval(k)}
                  >
                    {k} mi
                  </button>
                ))}
              </div>
            </div>

            <section
              className={`recommendation${rec.all_routes_blocked ? ' blocked' : ''}`}
              aria-labelledby="rec-title"
            >
              <h2 id="rec-title">
                {rec.all_routes_blocked ? '⚠ All routes hit No Travel conditions' : `Recommended: Route ${rec.route_id}`}
              </h2>
              <p>{rec.reason}</p>
              {rec.warnings.map((w) => (
                <p key={w} className="warning">
                  ⚠ {w}
                </p>
              ))}
            </section>

            <RouteCards plan={plan} interval={intervalKey} selectedRouteId={selectedRouteId} onSelect={selectRoute} />

            {selected && (
              <section className="checkpoints">
                <h2>
                  Route {selected.id} checkpoints <span className="muted">({checkpoints.length})</span>
                </h2>
                <CheckpointTable
                  checkpoints={checkpoints}
                  selected={selectedCheckpoint}
                  onSelect={setSelectedCheckpoint}
                />
              </section>
            )}

            {plan.notes.length > 0 && (
              <ul className="notes">
                {plan.notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            )}
          </div>
        )}

        <footer className="app-footer">
          Routing &amp; geocoding © TomTom · Weather © Open-Meteo · Map © OpenStreetMap contributors, OpenFreeMap
        </footer>
      </aside>

      <main className="map-area">
        <Suspense fallback={<div className="map-loading">Loading map…</div>}>
          <MapView
          plan={plan}
          interval={intervalKey}
          selectedRouteId={selectedRouteId}
          selectedCheckpoint={selectedCheckpoint}
          onSelectRoute={selectRoute}
          onSelectCheckpoint={setSelectedCheckpoint}
          heatmap={heatmap}
          heatFeatures={heatFeatures}
          metric={metric}
          hour={hour}
          showHeatmap={showHeatmap}
          />
        </Suspense>
        <Legend metric={metric} showHeatmap={showHeatmap && heatmap != null} />
        {plan ? (
          <ForecastControls
            heatmap={heatmap}
            loading={heatQuery.isFetching}
            error={heatQuery.isError ? heatQuery.error.message : null}
            onRetry={() => void heatQuery.refetch()}
            metric={metric}
            onMetric={setMetric}
            hour={hour}
            onHour={setHour}
            show={showHeatmap}
            onShow={setShowHeatmap}
          />
        ) : (
          !planMutation.isPending && (
            <div className="map-empty">
              <strong>Plan a trip to compare routes</strong>
              <span>Routes, checkpoints, risk and a 48-hour weather heatmap will appear here.</span>
            </div>
          )
        )}
      </main>
    </div>
  )
}
