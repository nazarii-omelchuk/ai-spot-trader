const kyivDateTime = new Intl.DateTimeFormat('uk-UA', {
  day: '2-digit',
  month: '2-digit',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
  timeZone: 'Europe/Kyiv',
})

/** API timestamps without an explicit offset are UTC, not browser-local time. */
export function formatDateTime(timestamp: string | null | undefined): string {
  if (!timestamp?.trim()) return '—'
  const value = timestamp.trim().replace(' ', 'T')
  const hasTime = value.includes('T')
  const hasOffset = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value)
  const date = new Date(hasTime && !hasOffset ? `${value}Z` : value)
  return Number.isFinite(date.getTime()) ? kyivDateTime.format(date) : '—'
}

const signalStatuses: Record<string, string> = {
  accepted: 'Прийнято',
  rejected: 'Відхилено',
  executed: 'Виконано',
  pending: 'Очікування',
  skipped: 'Пропущено',
  new: 'Новий',
  generated: 'Сформовано',
}

export function statusLabel(status: string): string {
  return signalStatuses[status.toLowerCase()] ?? status
}
