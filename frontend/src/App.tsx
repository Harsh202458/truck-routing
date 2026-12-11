import { useMutation, useQuery } from '@tanstack/react-query'
import { Suspense, lazy, useCallback, useDeferredValue, useEffect, useMemo, useState } from 'react'
import { fetchHeatmap, planTrip } from './api/client'
import type { IntervalKey, TripPlan, TripPlanRequest } from './api/types'
import { CheckpointTable } from './components/CheckpointTable'
import { ForecastControls } from './components/ForecastControls'
import { Legend } from './components/Legend'
import { RiskProfile } from './components/RiskProfile'
import { RouteCards } from './components/RouteCards'
import { TripForm } from './components/TripForm'
import { TripSummary } from './components/TripSummary'
import { truckPositionAt } from './lib/geo'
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
  const [editing, setEditing] = useState(true)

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
      setEditing(false)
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
  const editTrip = useCallback(() => setEditing(true), [])

  const selected = plan?.routes.find((r) => r.id === selectedRouteId) ?? null
  const rec = plan?.recommendation[intervalKey]
  const checkpoints = useMemo(() => selected?.intervals[intervalKey].checkpoints ?? [], [selected, intervalKey])

  // Where the selected route's truck is at the slider hour (10-mile checkpoints give the finest ETAs).
  const sliderTime = heatmap?.hours[hour]
  const truck = useMemo(() => {
    if (!selected || !sliderTime) return null
    const cps = selected.intervals['10'].checkpoints
    return truckPositionAt(selected.geometry, cps, selected.distance_miles, new Date(sliderTime))
  }, [selected, sliderTime])
  const truckText = !truck || !selected
    ? null
    : truck.status === 'before'
      ? `Route ${selected.id}: not departed yet`
      : truck.status === 'arrived'
        ? `Route ${selected.id}: arrived`
        : `Route ${selected.id}: truck at mile ${Math.round(truck.mile)}`
  const showForm = !plan || editing

  // The table and chart (100+ rows at 10 mi) render in a deferred pass: the clicked card, the
  // toggle and the map respond at once, and the long list follows without blocking input.
  const view = useMemo(() => ({ route: selected, checkpoints }), [selected, checkpoints])
  const listView = useDeferredValue(view)
  const listStale = listView !== view

  return (
    <div className="app">
      <aside className="sidebar">
        <header className="app-header">
          <h1>
            <span className="brand-mark" aria-hidden="true">
              <svg viewBox="0 0 24 24" width="16" height="16">
                <path
                  fill="#fff"
                  d="M3 6h11v9H3zM14 9h4l3 3.5V15h-7zM6.5 19a1.8 1.8 0 1 1 0-3.6 1.8 1.8 0 0 1 0 3.6zm11 0a1.8 1.8 0 1 1 0-3.6 1.8 1.8 0 0 1 0 3.6z"
                />
              </svg>
            </span>
            Weather-Aware Truck Routing
          </h1>
          <p>Compare three truck routes by weather risk, load weight and drive time.</p>
        </header>

        {/* Kept mounted while folded so the typed trip is still there when editing. */}
        <div hidden={!showForm}>
          <TripForm pending={planMutation.isPending} onSubmit={submit} />
          {plan && (
            <button type="button" className="link cancel-edit" onClick={() => setEditing(false)}>
              Back to results
            </button>
          )}
        </div>
        {plan && !showForm && <TripSummary plan={plan} onEdit={editTrip} />}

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

        {plan && rec && !planMutation.isPending && !showForm && (
          <div className="results">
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

            {listView.route && (
              <div className={listStale ? 'list-stale' : undefined}>
                <RiskProfile
                  routeId={listView.route.id}
                  checkpoints={listView.checkpoints}
                  distanceMiles={listView.route.distance_miles}
                  selected={listStale ? null : selectedCheckpoint}
                  onSelect={setSelectedCheckpoint}
                />
                <section className="checkpoints">
                  <h2>
                    Route {listView.route.id} checkpoints{' '}
                    <span className="muted">({listView.checkpoints.length})</span>
                  </h2>
                  <CheckpointTable
                    checkpoints={listView.checkpoints}
                    selected={listStale ? null : selectedCheckpoint}
                    onSelect={setSelectedCheckpoint}
                  />
                </section>
              </div>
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
        <div className="map-canvas">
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
              truck={truck}
            />
          </Suspense>
          {!plan && !planMutation.isPending && (
            <div className="map-empty">
              <strong>Plan a trip to compare routes</strong>
              <span>Routes, checkpoints, risk and a 48-hour weather heatmap will appear here.</span>
            </div>
          )}
        </div>
        {plan && (
          <div className="map-dock">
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
            truckText={showHeatmap ? truckText : null}
            />
            <Legend metric={metric} showHeatmap={showHeatmap && heatmap != null} />
          </div>
        )}
      </main>
    </div>
  )
}
