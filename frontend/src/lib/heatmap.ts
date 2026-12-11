import type { Heatmap } from '../api/types'
import { RISK_COLORS } from './risk'

export type HeatMetric = 'risk' | 'wind_mph' | 'rain_in_hr' | 'snow_in_hr'

interface MetricConfig {
  label: string
  unit: string
  /** value -> colour stops; the first stop is transparent ("nothing to show") */
  stops: [number, string][]
  /** stepped (discrete levels) vs interpolated (continuous magnitude) */
  stepped: boolean
  format: (v: number) => string
}

const TRANSPARENT = 'rgba(0,0,0,0)'
// Sequential blue ramp (dataviz reference ramp): light = little, dark = a lot.
const BLUES = ['#cce3fd', '#84b9f3', '#338ced', '#1b64be', '#0e3d7e']
// Fade in from the lightest blue at zero opacity; fading from transparent *black* mixes in grey.
const BLUE_CLEAR = 'rgba(204,227,253,0)'

export const METRICS: Record<HeatMetric, MetricConfig> = {
  risk: {
    label: 'Risk',
    unit: '',
    stepped: true,
    stops: [
      [0, TRANSPARENT],
      [1, RISK_COLORS[1]],
      [2, RISK_COLORS[2]],
      [3, RISK_COLORS[3]],
      [4, RISK_COLORS[4]],
    ],
    format: (v) => ['Low', 'Moderate', 'High', 'Severe', 'No Travel'][v] ?? '–',
  },
  wind_mph: {
    label: 'Wind',
    unit: 'mph',
    stepped: false,
    // Stops sit on the risk thresholds (25 / 35 / 45 / 55 mph).
    stops: [
      [10, BLUE_CLEAR],
      [15, BLUES[0]!],
      [25, BLUES[1]!],
      [35, BLUES[2]!],
      [45, BLUES[3]!],
      [55, BLUES[4]!],
    ],
    format: (v) => `${v.toFixed(0)} mph`,
  },
  rain_in_hr: {
    label: 'Rain',
    unit: 'in/hr',
    stepped: false,
    stops: [
      [0, BLUE_CLEAR],
      [0.02, BLUES[0]!],
      [0.1, BLUES[1]!],
      [0.25, BLUES[2]!],
      [0.5, BLUES[3]!],
      [1, BLUES[4]!],
    ],
    format: (v) => `${v.toFixed(2)} in/hr`,
  },
  snow_in_hr: {
    label: 'Snow',
    unit: 'in/hr',
    stepped: false,
    stops: [
      [0, BLUE_CLEAR],
      [0.05, BLUES[0]!],
      [0.5, BLUES[1]!],
      [1, BLUES[2]!],
      [2, BLUES[3]!],
      [3, BLUES[4]!],
    ],
    format: (v) => `${v.toFixed(2)} in/hr`,
  },
}

export const METRIC_ORDER: HeatMetric[] = ['risk', 'wind_mph', 'rain_in_hr', 'snow_in_hr']

export interface CellFeatureCollection {
  type: 'FeatureCollection'
  features: {
    type: 'Feature'
    id: number
    properties: Record<string, never>
    geometry: { type: 'Polygon'; coordinates: [number, number][][] }
  }[]
}

/**
 * One square polygon per grid cell (feature id = cell index). Geometry only: the value shown
 * comes from feature-state, so moving the slider never re-tiles or re-uploads geometry.
 */
export function buildCellFeatures(heatmap: Heatmap): CellFeatureCollection {
  const half = heatmap.grid_deg / 2
  return {
    type: 'FeatureCollection',
    features: heatmap.cells.map(([lon, lat], i) => ({
      type: 'Feature',
      id: i,
      properties: {},
      geometry: {
        type: 'Polygon',
        coordinates: [
          [
            [lon - half, lat - half],
            [lon + half, lat - half],
            [lon + half, lat + half],
            [lon - half, lat + half],
            [lon - half, lat - half],
          ],
        ],
      },
    })),
  }
}

/** Values of ``metric`` for every cell at ``hour`` (what gets written into feature-state). */
export function valuesAt(heatmap: Heatmap, metric: HeatMetric, hour: number): number[] {
  return heatmap[metric][hour] ?? []
}

/** MapLibre fill-color expression reading the cell value from feature-state ``v``. */
export function fillColorExpression(metric: HeatMetric): unknown[] {
  const cfg = METRICS[metric]
  const value = ['coalesce', ['feature-state', 'v'], 0]
  if (cfg.stepped) {
    const [first, ...rest] = cfg.stops
    return ['step', value, first![1], ...rest.flatMap(([v, c]) => [v, c])]
  }
  return ['interpolate', ['linear'], value, ...cfg.stops.flatMap(([v, c]) => [v, c])]
}

/** Peak value of ``metric`` in each hour – drives the "corridor peak" readout. */
export function hourlyMax(heatmap: Heatmap, metric: HeatMetric): number[] {
  return heatmap[metric].map((row) => row.reduce((m, v) => Math.max(m, v), 0))
}
