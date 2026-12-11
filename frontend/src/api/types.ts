// Mirrors the Django API responses (backend/api/services.py). Keep in sync.

export type RiskLevel = 0 | 1 | 2 | 3 | 4
export type RiskLabel = 'Low' | 'Moderate' | 'High' | 'Severe' | 'No Travel'
export type IntervalMiles = 10 | 25 | 50
export type IntervalKey = '10' | '25' | '50'

export interface Place {
  label: string
  lat: number
  lon: number
}

export interface PlaceInput {
  label: string
  lat?: number | null
  lon?: number | null
}

export interface TripPlanRequest {
  origin: PlaceInput
  destination: PlaceInput
  departure: string
  load_lbs: number
}

export interface Checkpoint {
  index: number
  lat: number
  lon: number
  mile: number
  segment_miles: number
  eta: string
  wind_mph: number
  gust_mph: number
  rain_in_hr: number
  snow_in_hr: number
  level: RiskLevel
  level_label: RiskLabel
  load_adjusted: boolean
  reason: string
}

export interface RouteSummary {
  miles_by_level: Record<RiskLabel, number>
  no_travel_miles: number
  severe_miles: number
  high_miles: number
  avg_risk: number
  max_level: RiskLevel
  max_level_label: RiskLabel
}

export interface IntervalResult {
  checkpoints: Checkpoint[]
  summary: RouteSummary
}

export interface Route {
  id: string
  source: 'tomtom' | 'detour'
  distance_miles: number
  duration_s: number
  traffic_delay_s: number
  arrival: string
  /** [lon, lat] pairs */
  geometry: [number, number][]
  intervals: Record<IntervalKey, IntervalResult>
}

export interface Recommendation {
  route_id: string
  ranking: string[]
  reason: string
  all_routes_blocked: boolean
  warnings: string[]
}

export interface TripPlan {
  origin: Place
  destination: Place
  departure: string
  load_lbs: number
  intervals: IntervalMiles[]
  weather_grid_deg: number
  default_interval: IntervalMiles
  routes: Route[]
  recommendation: Record<IntervalKey, Recommendation>
  notes: string[]
}

export interface Heatmap {
  start: string
  hours: string[]
  grid_deg: number
  /** [lon, lat] cell centres */
  cells: [number, number][]
  /** [hour][cell] */
  risk: RiskLevel[][]
  wind_mph: number[][]
  rain_in_hr: number[][]
  snow_in_hr: number[][]
}

export interface GeocodeResponse {
  results: Place[]
}

export interface ApiErrorBody {
  error?: string
  service?: string
  fields?: unknown
  /** "weather_needed": fetch ``weather_request`` from Open-Meteo in the browser and retry. */
  code?: string
  weather_request?: WeatherRequest
}

/** Open-Meteo requests the server could not make itself (its IP quota ran out). */
export interface WeatherRequest {
  url: string
  params: Record<string, string>
  chunks: { latitude: string; longitude: string; start_date: string; end_date: string }[]
}

/** One Open-Meteo location, trimmed to what the server parses. */
export interface CompactLocation {
  units: Record<string, string>
  start: string
  values: Record<string, (number | null)[]>
}

/** Browser-fetched weather attached to the retried request. */
export interface SuppliedWeatherChunk {
  latitude: string
  longitude: string
  locations: CompactLocation[]
}
