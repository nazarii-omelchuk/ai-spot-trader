import { useEffect, useState } from 'react'
import { closePosition, fetchPositions } from '../api'
import { usePolling } from '../hooks/usePolling'
import type { PositionItem } from '../types'
import { formatDateTime } from '../utils/format'

function pnlColor(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return 'text-zinc-400'
  return v > 0 ? 'text-emerald-400' : v < 0 ? 'text-rose-400' : 'text-zinc-400'
}

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—'
  // Sub-cent prices (LUNC, PEPE...) need significant digits, not fixed decimals.
  if (v > 0 && Math.abs(v) < 0.01) {
    return v.toLocaleString('uk-UA', { maximumSignificantDigits: 4 })
  }
  return v.toLocaleString('uk-UA', { maximumFractionDigits: digits })
}

type StatusFilter = 'open' | 'closed' | 'all'

const TABS: { key: StatusFilter; label: string }[] = [
  { key: 'open', label: 'Відкриті' },
  { key: 'closed', label: 'Закриті' },
  { key: 'all', label: 'Всі' },
]

const protectionLabels: Record<string, string> = {
  active: 'SL/TP на біржі',
  pending: 'Встановлення захисту',
  unknown: 'Звіряння з біржею',
  rejected: 'Захист відхилено',
  none: 'Захист не підтверджено',
  dust: 'Залишок нижче мінімуму біржі',
}

export default function Positions() {
  const [tab, setTab] = useState<StatusFilter>('open')
  const [query, setQuery] = useState('')
  const [closing, setClosing] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const positions = usePolling(async () => (await fetchPositions(tab, 200)).items, 10000, true)

  const items: PositionItem[] = (positions.data ?? []).filter(
    (item) =>
      item.symbol.toLowerCase().includes(query.trim().toLowerCase()) &&
      (tab === 'all' || item.status === tab),
  )
  const refresh = positions.refresh
  useEffect(() => {
    refresh()
  }, [tab, refresh])

  const doClose = async (id: number) => {
    setClosing(id)
    setError(null)
    try {
      const result = await closePosition(id)
      if (result.position.status !== 'closed') {
        setError(
          `Позицію закрито не повністю. Залишок: ${fmt(result.position.quantity, 8)}. ${result.position.execution_error ?? 'Перевірте статус виконання.'}`,
        )
      }
      await positions.refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не вдалося закрити позицію')
    } finally {
      setClosing(null)
    }
  }

  return (
    <div className="space-y-6">
      <header className="page-header">
        <div>
          <div className="page-eyebrow">Ваш портфель</div>
          <h1 className="page-title">Позиції</h1>
          <p className="page-description">
            Контролюйте відкриті позиції, прибуток і захисні рівні.
          </p>
        </div>
        <button className="btn btn-ghost" onClick={positions.refresh}>
          Оновити ціни
        </button>
      </header>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div
          className="flex gap-1 rounded-xl border border-zinc-800 bg-zinc-900/50 p-1"
          aria-label="Статус позицій"
        >
          {TABS.map((t) => (
            <button
              key={t.key}
              className={`rounded-lg px-4 py-2 text-sm transition-colors ${
                tab === t.key ? 'bg-lime-300/10 text-lime-300' : 'text-zinc-400 hover:text-zinc-200'
              }`}
              aria-pressed={tab === t.key}
              onClick={() => setTab(t.key)}
            >
              {t.label}
            </button>
          ))}
        </div>
        <input
          type="search"
          aria-label="Пошук позицій за парою"
          className="input sm:max-w-xs"
          placeholder="Знайти пару…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </div>

      {(error || positions.error) && (
        <div className="feedback-error" role="alert">
          {error || positions.error}
          {positions.error && positions.data && ' · Показано останні отримані дані.'}
        </div>
      )}

      <div className="card overflow-x-auto">
        <div className="panel-heading">
          <h2>{TABS.find((item) => item.key === tab)?.label} позиції</h2>
          <span className="badge badge-neutral">
            {positions.data ? `${items.length} записів` : 'Завантаження'}
          </span>
        </div>
        <table className="w-full text-left text-sm">
          <thead className="text-zinc-400">
            <tr className="border-b border-zinc-800">
              <th className="px-3 py-2">Пара</th>
              <th className="px-3 py-2">Статус</th>
              <th className="px-3 py-2 text-right">Кількість</th>
              <th className="px-3 py-2 text-right">Вхід</th>
              <th className="px-3 py-2 text-right">Поточна</th>
              <th className="px-3 py-2 text-right">SL / TP</th>
              <th className="px-3 py-2 text-right">PnL</th>
              <th className="px-3 py-2">Відкрито · Київ</th>
              <th className="px-3 py-2"></th>
            </tr>
          </thead>
          <tbody>
            {positions.loading && (
              <tr>
                <td colSpan={9} className="empty-state">
                  Завантажуємо позиції…
                </td>
              </tr>
            )}
            {!positions.loading && !positions.error && items.length === 0 && (
              <tr>
                <td colSpan={9} className="empty-state">
                  {query
                    ? 'Позицій за цією парою не знайдено.'
                    : 'У цьому розділі поки немає позицій.'}
                </td>
              </tr>
            )}
            {items.map((p) => (
              <tr key={p.id} className="border-b border-zinc-900 text-zinc-300">
                <td className="px-3 py-3 font-semibold text-zinc-100">
                  {p.symbol}
                  <div className="mt-1 text-[10px] font-normal uppercase tracking-wider text-zinc-500">
                    {p.mode}
                  </div>
                </td>
                <td className="px-3 py-1.5">
                  <span
                    className={`badge ${p.status === 'open' ? 'badge-positive' : 'badge-neutral'}`}
                  >
                    {p.status === 'open'
                      ? 'Відкрита'
                      : p.status === 'closed'
                        ? 'Закрита'
                        : p.status}
                  </span>
                  {p.trailing_active && p.status === 'open' && (
                    <span className="ml-1 text-[10px] text-amber-400/80">trail</span>
                  )}
                  {p.mode === 'live' && p.status === 'open' && (
                    <div
                      className={`mt-2 min-w-40 text-xs ${p.protection_status === 'active' ? 'text-lime-300' : 'text-amber-300'}`}
                    >
                      {protectionLabels[p.protection_status ?? 'none'] ?? p.protection_status}
                    </div>
                  )}
                  {p.execution_error && (
                    <p className="mt-1 min-w-40 max-w-72 text-xs leading-relaxed text-amber-300">
                      {p.execution_error}
                    </p>
                  )}
                </td>
                <td className="px-3 py-1.5 text-right">{fmt(p.quantity, 6)}</td>
                <td className="px-3 py-1.5 text-right">{fmt(p.entry_price, 4)}</td>
                <td className="px-3 py-1.5 text-right">
                  {fmt(p.current_price, 4)}
                  {p.price_available === false && (
                    <div className="text-xs text-zinc-500">Ціна недоступна</div>
                  )}
                </td>
                <td className="px-3 py-1.5 text-right text-zinc-500">
                  {fmt(p.stop_loss, 4)} / {fmt(p.take_profit, 4)}
                </td>
                <td
                  className={`px-3 py-1.5 text-right ${pnlColor(p.status === 'open' ? p.unrealized_pnl : p.pnl)}`}
                >
                  {fmt(p.status === 'open' ? p.unrealized_pnl : p.pnl)}
                  {p.status === 'open' && Boolean(p.realized_pnl) && (
                    <div className="mt-1 text-xs text-zinc-400">
                      Зафіксовано: {fmt(p.realized_pnl)}
                    </div>
                  )}
                </td>
                <td className="px-3 py-1.5 text-zinc-500">
                  {formatDateTime(p.opened_at)}
                  {p.reason_close && (
                    <div className="text-[10px] text-zinc-600">{p.reason_close}</div>
                  )}
                </td>
                <td className="px-3 py-1.5 text-right">
                  {p.status === 'open' && (
                    <button
                      className="btn btn-danger text-xs"
                      disabled={closing !== null}
                      aria-label={`Закрити позицію ${p.symbol}`}
                      onClick={() => void doClose(p.id)}
                    >
                      {closing === p.id ? '...' : 'закрити'}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
