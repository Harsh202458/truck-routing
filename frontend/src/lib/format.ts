const timeFmt = new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit' })
const dayTimeFmt = new Intl.DateTimeFormat(undefined, {
  weekday: 'short',
  hour: 'numeric',
  minute: '2-digit',
})
const fullFmt = new Intl.DateTimeFormat(undefined, {
  weekday: 'short',
  month: 'short',
  day: 'numeric',
  hour: 'numeric',
  minute: '2-digit',
})

export function formatDuration(seconds: number): string {
  const minutes = Math.round(seconds / 60)
  const h = Math.floor(minutes / 60)
  const m = minutes % 60
  if (h === 0) return `${m} min`
  return m === 0 ? `${h} h` : `${h} h ${m} min`
}

export function formatMiles(miles: number): string {
  if (miles === 0) return '0 mi'
  if (miles < 10) return `${miles.toFixed(1)} mi`
  return `${Math.round(miles).toLocaleString()} mi`
}

export function formatTime(iso: string): string {
  return timeFmt.format(new Date(iso))
}

export function formatDayTime(iso: string): string {
  return dayTimeFmt.format(new Date(iso))
}

export function formatDateTime(iso: string): string {
  return fullFmt.format(new Date(iso))
}

export function formatLbs(lbs: number): string {
  return `${Math.round(lbs).toLocaleString()} lb`
}

/** Value for <input type="datetime-local"> in the browser's local time zone. */
export function toLocalInputValue(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
    `T${pad(date.getHours())}:${pad(date.getMinutes())}`
  )
}

/** The next whole hour from now (a sensible default departure). */
export function nextWholeHour(now = new Date()): Date {
  const d = new Date(now)
  d.setMinutes(0, 0, 0)
  d.setHours(d.getHours() + 1)
  return d
}
