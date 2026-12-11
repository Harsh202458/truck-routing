import { memo, useEffect, useMemo, useState } from 'react'
import type { Heatmap } from '../api/types'
import { formatDayTime } from '../lib/format'
import { type HeatMetric, METRICS, METRIC_ORDER, hourlyMax } from '../lib/heatmap'

interface Props {
  heatmap: Heatmap | null
  loading: boolean
  error: string | null
  onRetry: () => void
  metric: HeatMetric
  onMetric: (m: HeatMetric) => void
  hour: number
  onHour: (h: number) => void
  show: boolean
  onShow: (v: boolean) => void
  /** Where the selected route's truck is at the slider hour, e.g. "Truck at mile 412". */
  truckText: string | null
}

const PLAY_STEP_MS = 450

function ForecastControlsImpl({ heatmap, loading, error, onRetry, metric, onMetric, hour, onHour, show, onShow, truckText }: Props) {
  const [playing, setPlaying] = useState(false)
  const maxHour = (heatmap?.hours.length ?? 49) - 1

  useEffect(() => {
    if (!playing || !heatmap) return
    const id = window.setInterval(() => onHour(hour >= maxHour ? 0 : hour + 1), PLAY_STEP_MS)
    return () => window.clearInterval(id)
  }, [playing, heatmap, hour, maxHour, onHour])

  const peaks = useMemo(() => (heatmap ? hourlyMax(heatmap, metric) : []), [heatmap, metric])
  const time = heatmap?.hours[hour]
  const disabled = !heatmap || !show

  return (
    <section className="forecast-panel" aria-label="Weather forecast heatmap">
      <div className="forecast-top">
        <label className="toggle">
          <input type="checkbox" checked={show} onChange={(e) => onShow(e.target.checked)} />
          Weather heatmap
        </label>
        <div className="segmented" role="group" aria-label="Heatmap layer">
          {METRIC_ORDER.map((m) => (
            <button
              key={m}
              type="button"
              aria-pressed={m === metric}
              className={m === metric ? 'active' : undefined}
              onClick={() => onMetric(m)}
              disabled={disabled}
            >
              {METRICS[m].label}
            </button>
          ))}
        </div>
      </div>

      {error ? (
        <div className="forecast-msg error" role="alert">
          {error}{' '}
          <button type="button" className="link" onClick={onRetry}>
            Retry
          </button>
        </div>
      ) : loading || !heatmap ? (
        <div className="forecast-msg">
          <span className="spinner" aria-hidden="true" /> Loading 48-hour corridor forecast…
        </div>
      ) : (
        <div className="forecast-slider">
          <button
            type="button"
            className="play"
            onClick={() => setPlaying((p) => !p)}
            disabled={disabled}
            aria-label={playing ? 'Pause forecast animation' : 'Play forecast animation'}
          >
            {playing ? '❚❚' : '▶'}
          </button>
          <input
            type="range"
            min={0}
            max={maxHour}
            step={1}
            value={hour}
            onChange={(e) => onHour(Number(e.target.value))}
            disabled={disabled}
            aria-label="Forecast hour"
            aria-valuetext={time ? `+${hour} hours, ${formatDayTime(time)}` : undefined}
          />
          <div className="forecast-time">
            <strong>+{hour} h</strong>
            <span>{time ? formatDayTime(time) : ''}</span>
          </div>
          <div className="forecast-peak">
            {truckText && (
              <span className="truck-status">
                <span className="truck-dot" aria-hidden="true" /> {truckText}
              </span>
            )}
            <span title="Highest value anywhere in the corridor at this hour">
              Corridor peak: <strong>{METRICS[metric].format(peaks[hour] ?? 0)}</strong>
            </span>
          </div>
        </div>
      )}
    </section>
  )
}

export const ForecastControls = memo(ForecastControlsImpl)
