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
import { type LonLat, boundsOf, riskSegments, truckPositionAt } from '../lib/geo'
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
}

type Hover =
  | { kind: 'checkpoint'; lngLat: LonLat; cp: Checkpoint }
  | { kind: 'cell'; lngLat: LonLat; value: number }
  | { kind: 'route'; lngLat: LonLat; id: string }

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
    if (b) mapRef.current?.fitBounds(b, { padding: { top: 60, bottom: 150, left: 60, right: 60 }, duration: 900 })
  }, [plan, loaded])

  // Bring a checkpoint picked in the table into view.
  useEffect(() => {
    if (selectedCheckpoint == null) return
    const cp = checkpoints[selectedCheckpoint]
    if (cp) mapRef.current?.easeTo({ center: [cp.lon, cp.lat], duration: 600 })
  }, [selectedCheckpoint, checkpoints])

  const routesGeoJSON = useMemo(
    () => ({
      type: 'FeatureCollection' as const,
      features: (plan?.routes ?? []).map((r) => ({
        type: 'Feature' as const,
        properties: { id: r.id, selected: r.id === selectedRouteId ? 1 : 0 },
        geometry: { type: 'LineString' as const, coordinates: r.geometry },
      })),
    }),
    [plan, selectedRouteId],
  )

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
        properties: { i, level: cp.level, selected: i === selectedCheckpoint ? 1 : 0 },
        geometry: { type: 'Point' as const, coordinates: [cp.lon, cp.lat] },
      })),
    }),
    [checkpoints, selectedCheckpoint],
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
  const truck = useMemo(() => {
    if (!selected || !sliderTime) return null
    const cps10 = selected.intervals['10'].checkpoints
    return truckPositionAt(selected.geometry, cps10, selected.distance_miles, new Date(sliderTime))
  }, [selected, sliderTime])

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

  const interactive = ['checkpoints', 'route-hit', ...(heatVisible ? ['heat-cells'] : [])]

  function onMove(e: MapLayerMouseEvent) {
    const f = e.features?.[0]
    if (!f) {
      setHover(null)
      return
    }
    const lngLat: LonLat = [e.lngLat.lng, e.lngLat.lat]
    if (f.layer.id === 'checkpoints') {
      const cp = checkpoints[Number(f.properties?.i)]
      setHover(cp ? { kind: 'checkpoint', lngLat, cp } : null)
    } else if (f.layer.id === 'route-hit') {
      setHover({ kind: 'route', lngLat, id: String(f.properties?.id) })
    } else if (f.layer.id === 'heat-cells') {
      setHover({ kind: 'cell', lngLat, value: heatValues?.[Number(f.id)] ?? 0 })
    }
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

  const pinned = selectedCheckpoint != null ? checkpoints[selectedCheckpoint] : undefined

  return (
    <Map
      ref={mapRef}
      initialViewState={INITIAL_VIEW}
      mapStyle={MAP_STYLE}
      interactiveLayerIds={interactive}
      onMouseMove={onMove}
      onMouseLeave={() => setHover(null)}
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
            filter={['==', ['get', 'selected'], 0]}
            paint={{ 'line-color': '#7d8794', 'line-width': 3.5, 'line-opacity': 0.85 }}
            layout={{ 'line-cap': 'round', 'line-join': 'round' }}
          />
          <Layer
            id="route-selected-casing"
            type="line"
            filter={['==', ['get', 'selected'], 1]}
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
              'circle-radius': ['case', ['==', ['get', 'selected'], 1], 8, 5.5],
              'circle-color': riskColorExpr,
              'circle-stroke-color': '#ffffff',
              'circle-stroke-width': 2,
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

      {truck && heatVisible && sliderTime && (
        <Marker longitude={truck.position[0]} latitude={truck.position[1]} anchor="bottom">
          <div className="truck-marker">
            <span>
              {truck.status === 'before'
                ? 'Not departed'
                : truck.status === 'arrived'
                  ? 'Arrived'
                  : `Truck · mile ${Math.round(truck.mile)}`}
            </span>
          </div>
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

      {hover && !(hover.kind === 'checkpoint' && pinned === hover.cp) && (
        <Popup
          longitude={hover.lngLat[0]}
          latitude={hover.lngLat[1]}
          anchor="bottom"
          offset={10}
          closeButton={false}
          closeOnClick={false}
          className="hover-popup"
          maxWidth="260px"
        >
          {hover.kind === 'checkpoint' && <CheckpointDetails cp={hover.cp} compact />}
          {hover.kind === 'route' && <span>Route {hover.id} — click to select</span>}
          {hover.kind === 'cell' && sliderTime && (
            <span>
              {METRICS[metric].label}: <strong>{METRICS[metric].format(hover.value)}</strong>
              <br />
              <span className="muted">{formatDayTime(sliderTime)}</span>
            </span>
          )}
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
