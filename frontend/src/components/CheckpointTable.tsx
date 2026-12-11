import { memo, useEffect, useRef } from 'react'
import type { Checkpoint } from '../api/types'
import { formatDayTime } from '../lib/format'
import { riskLabel } from '../lib/risk'

interface Props {
  checkpoints: Checkpoint[]
  selected: number | null
  onSelect: (index: number) => void
}

function CheckpointTableImpl({ checkpoints, selected, onSelect }: Props) {
  const bodyRef = useRef<HTMLTableSectionElement>(null)

  useEffect(() => {
    if (selected == null) return
    bodyRef.current?.querySelector(`[data-row="${selected}"]`)?.scrollIntoView({ block: 'nearest' })
  }, [selected])

  return (
    <div className="table-wrap">
      <table className="cp-table">
        <thead>
          <tr>
            <th scope="col">Mile</th>
            <th scope="col">ETA</th>
            <th scope="col" title="Sustained wind (gusts)">Wind mph</th>
            <th scope="col">Rain in/hr</th>
            <th scope="col">Snow in/hr</th>
            <th scope="col">Risk</th>
          </tr>
        </thead>
        <tbody ref={bodyRef}>
          {checkpoints.map((cp, i) => (
            <Row key={cp.index} cp={cp} i={i} selected={i === selected} onSelect={onSelect} />
          ))}
        </tbody>
      </table>
    </div>
  )
}

// Rows are memoised: picking a checkpoint re-renders two rows, not the whole table.
const Row = memo(function Row({
  cp,
  i,
  selected,
  onSelect,
}: {
  cp: Checkpoint
  i: number
  selected: boolean
  onSelect: (index: number) => void
}) {
  return (
    <tr
      data-row={i}
      className={selected ? 'selected' : undefined}
      onClick={() => onSelect(i)}
      tabIndex={0}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          onSelect(i)
        }
      }}
      aria-selected={selected}
    >
      <td>{Math.round(cp.mile)}</td>
      <td>{formatDayTime(cp.eta)}</td>
      <td>
        {cp.wind_mph.toFixed(0)} <span className="muted">({cp.gust_mph.toFixed(0)})</span>
      </td>
      <td>{cp.rain_in_hr.toFixed(2)}</td>
      <td>{cp.snow_in_hr.toFixed(2)}</td>
      <td>
        <span className="risk-chip" data-level={cp.level} title={cp.reason}>
          {riskLabel(cp.level)}
          {cp.load_adjusted && <span aria-label="raised by load weight"> ⚖</span>}
        </span>
      </td>
    </tr>
  )
})

export const CheckpointTable = memo(CheckpointTableImpl)
