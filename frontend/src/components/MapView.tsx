import 'maplibre-gl/dist/maplibre-gl.css'
import { setWorkerUrl } from 'maplibre-gl'
// MapLibre 6 loads its web worker from a sibling URL that bundlers don't emit; ship it as a
// hashed asset and point MapLibre at it (works in dev and in the production build).
import maplibreWorkerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url'
import { memo, useEffect, useMemo, useRef, useState } from 'react'
import Map, {
  Layer,
  type MapLayerMouseEvent,
  type MapRef,
  Marker,
  NavigationControl,
  Popup,
  ScaleControl,
  Source,
} from 'react-map-gl/maplibre'
import type { FillLayerSpecification } from 'react-map-gl/maplibre'
import type { Checkpoint, Heatmap, IntervalKey, RiskLevel, TripPlan } from '../api/types'
import { formatDayTime, formatMiles } from '../lib/format'
import { type LonLat, type TruckPosition, boundsOf, riskSegments } from '../lib/geo'
import { type CellFeatureCollection, type HeatMetric, METRICS, fillColorExpression, valuesAt } from '../lib/heatmap'
import { RISK_COLORS, riskLabel } from '../lib/risk'

setWorkerUrl(maplibreWorkerUrl)

const MAP_STYLE = 'https://tiles.openfreemap.org/styles/positron'
const INITIAL_VIEW = { longitude: -96, latitude: 38.5, zoom: 3.6 }

type FillColor = NonNullable<FillLayerSpecification['paint']>['fill-color']

const riskColorExpr = [
  'match',
  ['get', 'level'],
  ...([0, 1, 2, 3, 4] as RiskLevel[]).flatMap((l) => [l, RISK_COLORS[l]]),
  RISK_COLORS[0],
] as unknown as string

interface Props {
  plan: TripPlan | null
  interval: IntervalKey
  selectedRouteId: string | null
  selectedCheckpoint: number | null
  onSelectRoute: (id: string) => void
  onSelectCheckpoint: (index: number | null) => void
  heatmap: Heatmap | null
  heatFeatures: CellFeatureCollection | null
  metric: HeatMetric
  hour: number
  showHeatmap: boolean
  truck: TruckPosition | null
}

// What the pointer is over. State changes only when this changes, not on every mouse move.
type Hover =
  | { kind: 'checkpoint'; key: string; index: number }
  | { kind: 'cell'; key: string; id: number }
  | { kind: 'route'; key: string; lngLat: LonLat; id: string }

const EMPTY_FC = { type: 'FeatureCollection' as const, features: [] }

function MapViewImpl({
  plan,
  interval,
  selectedRouteId,
  selectedCheckpoint,
  onSelectRoute,
  onSelectCheckpoint,
  heatmap,
  heatFeatures,
  metric,
  hour,
  showHeatmap,
  truck,
}: Props) {
  const mapRef = useRef<MapRef>(null)
  const [hover, setHover] = useState<Hover | null>(null)
  const [loaded, setLoaded] = useState(false)

  const selected = plan?.routes.find((r) => r.id === selectedRouteId) ?? null
  const checkpoints = useMemo(() => selected?.intervals[interval].checkpoints ?? [], [selected, interval])

  // Fit the map to all routes whenever a new plan arrives.
  useEffect(() => {
    if (!plan || !loaded) return
    const b = boundsOf(plan.routes.map((r) => r.geometry))
    if (b) mapRef.current?.fitBounds(b, { padding: { top: 50, bottom: 50, left: 50, right: 70 }, duration: 900 })
  }, [plan, loaded])

  // Bring a checkpoint picked in the table into view.
  useEffect(() => {
    if (selectedCheckpoint == null) return
    const cp = checkpoints[selectedCheckpoint]
    if (cp) mapRef.current?.easeTo({ center: [cp.lon, cp.lat], duration: 600 })
  }, [selectedCheckpoint, checkpoints])

  // Route lines are uploaded once per plan; selecting a route only changes layer filters.
  const routesGeoJSON = useMemo(
    () => ({
      type: 'FeatureCollection' as const,
      features: (plan?.routes ?? []).map((r) => ({
        type: 'Feature' as const,
        properties: { id: r.id },
        geometry: { type: 'LineString' as const, coordinates: r.geometry },
      })),
    }),
    [plan],
  )
  const selectedId = selectedRouteId ?? ''
  const otherFilter = useMemo(() => ['!=', ['get', 'id'], selectedId] as never, [selectedId])
  const selectedFilter = useMemo(() => ['==', ['get', 'id'], selectedId] as never, [selectedId])

  const segmentsGeoJSON = useMemo(() => {
    if (!selected) return null
    return {
      type: 'FeatureCollection' as const,
      features: riskSegments(selected.geometry, checkpoints, selected.distance_miles).map((s) => ({
        type: 'Feature' as const,
        properties: { level: s.level },
        geometry: { type: 'LineString' as const, coordinates: s.coordinates },
      })),
    }
  }, [selected, checkpoints])

  const checkpointsGeoJSON = useMemo(
    () => ({
      type: 'FeatureCollection' as const,
      features: checkpoints.map((cp, i) => ({
        type: 'Feature' as const,
        id: i,
        properties: { i, level: cp.level },
        geometry: { type: 'Point' as const, coordinates: [cp.lon, cp.lat] },
      })),
    }),
    [checkpoints],
  )
  // The highlighted checkpoint is a one-point source, so picking one never re-uploads the rest.
  const pinned = selectedCheckpoint != null ? checkpoints[selectedCheckpoint] : undefined
  const pinnedGeoJSON = useMemo(
    () =>
      pinned
        ? {
            type: 'FeatureCollection' as const,
            features: [
              {
                type: 'Feature' as const,
                properties: { level: pinned.level },
                geometry: { type: 'Point' as const, coordinates: [pinned.lon, pinned.lat] },
              },
            ],
          }
        : EMPTY_FC,
    [pinned],
  )

  // Labels sit near 45% of each route so overlapping routes don't stack their badges.
  const routeLabels = useMemo(
    () =>
      (plan?.routes ?? []).map((r, k) => {
        const idx = Math.floor(r.geometry.length * (0.35 + 0.12 * k))
        return { id: r.id, at: r.geometry[Math.min(idx, r.geometry.length - 1)]! }
      }),
    [plan],
  )

  const sliderTime = heatmap?.hours[hour]

  const heatColor = useMemo(() => fillColorExpression(metric) as unknown as FillColor, [metric])
  const heatVisible = showHeatmap && heatFeatures != null
  const heatValues = useMemo(() => (heatmap ? valuesAt(heatmap, metric, hour) : null), [heatmap, metric, hour])

  // Scrubbing writes one number per cell into feature-state: no re-tiling, no geometry upload.
  useEffect(() => {
    const map = mapRef.current?.getMap()
    if (!map || !heatValues || !heatFeatures) return
    const apply = () => {
      if (!map.getSource('heat')) return false
      heatValues.forEach((v, id) => map.setFeatureState({ source: 'heat', id }, { v }))
      return true
    }
    if (apply()) return
    const onData = () => {
      if (apply()) map.off('sourcedata', onData)
    }
    map.on('sourcedata', onData)
    return () => {
      map.off('sourcedata', onData)
    }
  }, [heatValues, heatFeatures, loaded])

  const interactive = useMemo(
    () => ['checkpoints', 'route-hit', ...(heatVisible ? ['heat-cells'] : [])],
    [heatVisible],
  )

  function onMove(e: MapLayerMouseEvent) {
    const f = e.features?.[0]
    let next: Hover | null = null
    if (f?.layer.id === 'checkpoints') {
      const index = Number(f.properties?.i)
      next = { kind: 'checkpoint', key: `c${index}`, index }
    } else if (f?.layer.id === 'route-hit') {
      const id = String(f.properties?.id)
      next = { kind: 'route', key: `r${id}`, lngLat: [e.lngLat.lng, e.lngLat.lat], id }
    } else if (f?.layer.id === 'heat-cells') {
      const id = Number(f.id)
      next = { kind: 'cell', key: `h${id}`, id }
    }
    setHover((prev) => (prev?.key === next?.key ? prev : next))
  }

  function onClick(e: MapLayerMouseEvent) {
    const f = e.features?.[0]
    if (f?.layer.id === 'checkpoints') {
      onSelectCheckpoint(Number(f.properties?.i))
    } else if (f?.layer.id === 'route-hit') {
      onSelectRoute(String(f.properties?.id))
      onSelectCheckpoint(null)
    } else {
      onSelectCheckpoint(null)
    }
  }

  const hoverCp = hover?.kind === 'checkpoint' ? checkpoints[hover.index] : undefined
  const hoverCell = hover?.kind === 'cell' ? heatmap?.cells[hover.id] : undefined

  return (
    <Map
      ref={mapRef}
      initialViewState={INITIAL_VIEW}
      mapStyle={MAP_STYLE}
      interactiveLayerIds={interactive}
      onMouseMove={onMove}
      onMouseLeave={() => setHover(null)}
      onMoveStart={() => setHover(null)}
      onClick={onClick}
      onLoad={() => setLoaded(true)}
      cursor={hover && hover.kind !== 'cell' ? 'pointer' : 'grab'}
      dragRotate={false}
      touchPitch={false}
      style={{ position: 'absolute', inset: 0 }}
    >
      <NavigationControl position="top-right" showCompass={false} />
      <ScaleControl position="top-right" unit="imperial" />

      {heatFeatures && (
        <Source id="heat" type="geojson" data={heatFeatures}>
          <Layer
            id="heat-cells"
            type="fill"
            beforeId={plan ? 'route-hit' : undefined}
            layout={{ visibility: heatVisible ? 'visible' : 'none' }}
            paint={{
              'fill-color': heatColor,
              'fill-opacity': 0.55,
              'fill-outline-color': 'rgba(255,255,255,0.35)',
              'fill-color-transition': { duration: 0 },
            }}
          />
        </Source>
      )}

      {plan && (
        <Source id="routes" type="geojson" data={routesGeoJSON}>
          <Layer
            id="route-hit"
            type="line"
            paint={{ 'line-color': '#000', 'line-opacity': 0, 'line-width': 16 }}
            layout={{ 'line-cap': 'round', 'line-join': 'round' }}
          />
          <Layer
            id="routes-other"
            type="line"
            filter={otherFilter}
            paint={{ 'line-color': '#7d8794', 'line-width': 3.5, 'line-opacity': 0.85 }}
            layout={{ 'line-cap': 'round', 'line-join': 'round' }}
          />
          <Layer
            id="route-selected-casing"
            type="line"
            filter={selectedFilter}
            paint={{ 'line-color': '#1d3557', 'line-width': 9 }}
            layout={{ 'line-cap': 'round', 'line-join': 'round' }}
          />
        </Source>
      )}

      {segmentsGeoJSON && (
        <Source id="segments" type="geojson" data={segmentsGeoJSON}>
          <Layer
            id="risk-segments"
            type="line"
            paint={{ 'line-color': riskColorExpr, 'line-width': 5 }}
            layout={{ 'line-cap': 'butt', 'line-join': 'round' }}
          />
        </Source>
      )}

      {plan && (
        <Source id="checkpoints" type="geojson" data={checkpointsGeoJSON}>
          <Layer
            id="checkpoints"
            type="circle"
            paint={{
              'circle-radius': 5.5,
              'circle-color': riskColorExpr,
              'circle-stroke-color': '#ffffff',
              'circle-stroke-width': 2,
            }}
          />
        </Source>
      )}

      {plan && (
        <Source id="checkpoint-pinned" type="geojson" data={pinnedGeoJSON}>
          <Layer
            id="checkpoint-pinned"
            type="circle"
            paint={{
              'circle-radius': 9,
              'circle-color': riskColorExpr,
              'circle-stroke-color': '#191919',
              'circle-stroke-width': 2.5,
            }}
          />
        </Source>
      )}

      {plan && (
        <>
          <Marker longitude={plan.origin.lon} latitude={plan.origin.lat} anchor="center">
            <span className="pin pin-start" title={`Origin: ${plan.origin.label}`} aria-label="Origin" />
          </Marker>
          <Marker longitude={plan.destination.lon} latitude={plan.destination.lat} anchor="center">
            <span className="pin pin-end" title={`Destination: ${plan.destination.label}`} aria-label="Destination" />
          </Marker>
          {routeLabels.map(({ id, at }) => (
            <Marker
              key={id}
              longitude={at[0]}
              latitude={at[1]}
              anchor="center"
              onClick={(e) => {
                e.originalEvent.stopPropagation()
                onSelectRoute(id)
              }}
            >
              <button
                type="button"
                className={`route-badge${id === selectedRouteId ? ' selected' : ''}`}
                aria-label={`Select route ${id}`}
              >
                {id}
              </button>
            </Marker>
          ))}
        </>
      )}

      {truck?.status === 'driving' && heatVisible && (
        <Marker longitude={truck.position[0]} latitude={truck.position[1]} anchor="center">
          <span className="truck-marker" title="Truck position at the forecast hour" aria-label="Truck position">
            <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
              <path
                fill="currentColor"
                d="M3 6h11v9H3zM14 9h4l3 3.5V15h-7zM6.5 19a1.8 1.8 0 1 1 0-3.6 1.8 1.8 0 0 1 0 3.6zm11 0a1.8 1.8 0 1 1 0-3.6 1.8 1.8 0 0 1 0 3.6z"
              />
            </svg>
          </span>
        </Marker>
      )}

      {pinned && (
        <Popup
          longitude={pinned.lon}
          latitude={pinned.lat}
          anchor="bottom"
          offset={12}
          closeOnClick={false}
          onClose={() => onSelectCheckpoint(null)}
          maxWidth="280px"
        >
          <CheckpointDetails cp={pinned} />
        </Popup>
      )}

      {hoverCp && hoverCp !== pinned && (
        <Popup
          longitude={hoverCp.lon}
          latitude={hoverCp.lat}
          anchor="bottom"
          offset={10}
          closeButton={false}
          closeOnClick={false}
          className="hover-popup"
          maxWidth="260px"
        >
          <CheckpointDetails cp={hoverCp} compact />
        </Popup>
      )}
      {hover?.kind === 'route' && (
        <Popup
          longitude={hover.lngLat[0]}
          latitude={hover.lngLat[1]}
          anchor="bottom"
          offset={10}
          closeButton={false}
          closeOnClick={false}
          className="hover-popup"
        >
          <span>Route {hover.id} — click to select</span>
        </Popup>
      )}
      {hover?.kind === 'cell' && hoverCell && sliderTime && (
        <Popup
          longitude={hoverCell[0]}
          latitude={hoverCell[1]}
          anchor="bottom"
          offset={4}
          closeButton={false}
          closeOnClick={false}
          className="hover-popup"
        >
          <span>
            {METRICS[metric].label}: <strong>{METRICS[metric].format(heatValues?.[hover.id] ?? 0)}</strong>
            <br />
            <span className="muted">{formatDayTime(sliderTime)}</span>
          </span>
        </Popup>
      )}
    </Map>
  )
}

function CheckpointDetails({ cp, compact = false }: { cp: Checkpoint; compact?: boolean }) {
  return (
    <div className="cp-details">
      <div className="cp-head">
        <span className="risk-chip" data-level={cp.level}>
          {riskLabel(cp.level)}
        </span>
        <span className="muted">Mile {formatMiles(cp.mile).replace(' mi', '')}</span>
      </div>
      <div className="cp-eta">ETA {formatDayTime(cp.eta)}</div>
      {!compact && <p className="cp-reason">{cp.reason}</p>}
      <dl className="cp-grid">
        <dt>Wind</dt>
        <dd>
          {cp.wind_mph.toFixed(0)} mph <span className="muted">(gusts {cp.gust_mph.toFixed(0)})</span>
        </dd>
        <dt>Rain</dt>
        <dd>{cp.rain_in_hr.toFixed(2)} in/hr</dd>
        <dt>Snow</dt>
        <dd>{cp.snow_in_hr.toFixed(2)} in/hr</dd>
      </dl>
      {cp.load_adjusted && <p className="cp-note">Raised by the load-weight rule.</p>}
    </div>
  )
}

export const MapView = memo(MapViewImpl)
