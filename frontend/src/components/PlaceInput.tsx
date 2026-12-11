import { useQuery } from '@tanstack/react-query'
import { useId, useState } from 'react'
import { geocode } from '../api/client'
import type { Place, PlaceInput as PlaceValue } from '../api/types'
import { useDebounced } from '../lib/useDebounced'

interface Props {
  label: string
  value: PlaceValue
  onChange: (value: PlaceValue) => void
  placeholder?: string
  disabled?: boolean
  error?: string
}

/** Address autocomplete (WAI-ARIA combobox). Typing clears the chosen coordinates. */
export function PlaceInput({ label, value, onChange, placeholder, disabled, error }: Props) {
  const id = useId()
  const listId = `${id}-list`
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const query = useDebounced(value.label.trim(), 250)
  const chosen = value.lat != null && value.lon != null

  const { data, isFetching } = useQuery({
    queryKey: ['geocode', query],
    queryFn: ({ signal }) => geocode(query, signal),
    enabled: open && !chosen && query.length >= 3,
    staleTime: 60 * 60 * 1000,
  })
  const results = open && !chosen ? (data?.results ?? []) : []

  function choose(place: Place) {
    onChange({ label: place.label, lat: place.lat, lon: place.lon })
    setOpen(false)
    setActive(-1)
  }

  function onKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (!results.length) return
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setActive((i) => (i + 1) % results.length)
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActive((i) => (i <= 0 ? results.length - 1 : i - 1))
    } else if (e.key === 'Enter' && active >= 0) {
      e.preventDefault()
      choose(results[active]!)
    } else if (e.key === 'Escape') {
      setOpen(false)
    }
  }

  return (
    <div className="field place-input">
      <label htmlFor={id}>{label}</label>
      <div className="combo">
        <input
          id={id}
          type="text"
          role="combobox"
          aria-expanded={results.length > 0}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={active >= 0 ? `${listId}-${active}` : undefined}
          aria-invalid={error ? true : undefined}
          autoComplete="off"
          spellCheck={false}
          placeholder={placeholder}
          disabled={disabled}
          value={value.label}
          onChange={(e) => {
            onChange({ label: e.target.value })
            setOpen(true)
            setActive(-1)
          }}
          onFocus={() => setOpen(true)}
          onBlur={() => window.setTimeout(() => setOpen(false), 120)}
          onKeyDown={onKeyDown}
        />
        {chosen && (
          <span className="combo-check" aria-hidden="true" title="Location selected">
            ✓
          </span>
        )}
        {isFetching && !chosen && <span className="combo-spinner" aria-hidden="true" />}
        {results.length > 0 && (
          <ul id={listId} role="listbox" className="combo-list">
            {results.map((place, i) => (
              <li
                id={`${listId}-${i}`}
                key={`${place.label}-${place.lat}`}
                role="option"
                aria-selected={i === active}
                className={i === active ? 'active' : undefined}
                onMouseDown={(e) => {
                  e.preventDefault()
                  choose(place)
                }}
                onMouseEnter={() => setActive(i)}
              >
                {place.label}
              </li>
            ))}
          </ul>
        )}
      </div>
      {error && <p className="field-error">{error}</p>}
    </div>
  )
}
