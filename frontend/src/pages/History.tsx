import { useState } from 'react'
import { fetchTrades } from '../api'
import { usePolling } from '../hooks/usePolling'
import type { TradeItem } from '../types'
import { formatDateTime } from '../utils/format'

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—'
  // Sub-cent prices (LUNC, PEPE...) need significant digits, not fixed decimals.
  if (v > 0 && Math.abs(v) < 0.01) {
    return v.toLocaleString('uk-UA', { maximumSignificantDigits: 4 })
  }
  return v.toLocaleString('uk-UA', { maximumFractionDigits: digits })
}

export default function History() {
  const [query, setQuery] = useState('')
  const [side, setSide] = useState('all')
  const trades = usePolling(async () => (await fetchTrades(200)).items, 15000)
  const items: TradeItem[] = (trades.data ?? []).filter(
    (item) =>
      item.symbol.toLowerCase().includes(query.trim().toLowerCase()) &&
      (side === 'all' || item.side === side),
  )

  return (
    <div className="space-y-6">
      <header className="page-header">
        <div>
          <div className="page-eyebrow">Ваш портфель</div>
          <h1 className="page-title">Історія угод</h1>
          <p className="page-description">
            Усі виконані ордери, їхній обсяг, комісії та причини входу.
          </p>
        </div>
        <button className="btn btn-ghost" onClick={trades.refresh}>
          Оновити дані
        </button>
      </header>

      {trades.error && (
        <div className="feedback-error" role="alert">
          {trades.error}
          {trades.data && ' · Показано останні отримані дані.'}
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div
          className="flex gap-1 rounded-xl border border-zinc-800 bg-zinc-900/50 p-1"
          aria-label="Сторона угоди"
        >
          {[
            ['all', 'Усі угоди'],
            ['BUY', 'Купівля'],
            ['SELL', 'Продаж'],
          ].map(([value, label]) => (
            <button
              key={value}
              className={`rounded-lg px-4 py-2 text-sm transition-colors ${side === value ? 'bg-lime-300/10 text-lime-300' : 'text-zinc-400 hover:text-zinc-200'}`}
              aria-pressed={side === value}
              onClick={() => setSide(value)}
            >
              {label}
            </button>
          ))}
        </div>
        <input
          type="search"
          aria-label="Пошук угод за парою"
          className="input sm:max-w-xs"
          placeholder="Знайти пару…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </div>

      <div className="card overflow-x-auto">
        <div className="panel-heading">
          <h2>Журнал ордерів</h2>
          <span className="badge badge-neutral">
            {trades.data ? `${items.length} із ${trades.data.length}` : 'Завантаження'}
          </span>
        </div>
        <table className="w-full text-left text-sm">
          <thead className="text-zinc-400">
            <tr className="border-b border-zinc-800">
              <th className="px-3 py-2">Час · Київ</th>
              <th className="px-3 py-2">Пара</th>
              <th className="px-3 py-2">Сторона</th>
              <th className="px-3 py-2 text-right">Кількість</th>
              <th className="px-3 py-2 text-right">Ціна</th>
              <th className="px-3 py-2 text-right">Обсяг USDT</th>
              <th className="px-3 py-2 text-right">Комісія</th>
              <th className="px-3 py-2">Причина</th>
            </tr>
          </thead>
          <tbody>
            {trades.loading && (
              <tr>
                <td colSpan={8} className="empty-state">
                  Завантажуємо історію…
                </td>
              </tr>
            )}
            {!trades.loading && !trades.error && items.length === 0 && (
              <tr>
                <td colSpan={8} className="empty-state">
                  {query || side !== 'all'
                    ? 'Угод за цими фільтрами не знайдено.'
                    : 'Тут з’явиться історія після першої виконаної угоди.'}
                </td>
              </tr>
            )}
            {items.map((t) => (
              <tr key={t.id} className="border-b border-zinc-900 text-zinc-300">
                <td className="px-3 py-1.5 text-zinc-500">{formatDateTime(t.executed_at)}</td>
                <td className="px-3 py-3 font-semibold text-zinc-100">
                  {t.symbol}
                  <div className="mt-1 text-[10px] font-normal uppercase tracking-wider text-zinc-500">
                    {t.mode}
                  </div>
                </td>
                <td className="px-3 py-3">
                  <span
                    className={`badge ${t.side === 'BUY' ? 'badge-positive' : 'border-rose-400/20 bg-rose-400/10 text-rose-300'}`}
                  >
                    {t.side === 'BUY' ? 'Купівля' : t.side === 'SELL' ? 'Продаж' : t.side}
                  </span>
                </td>
                <td className="px-3 py-1.5 text-right">{fmt(t.quantity, 6)}</td>
                <td className="px-3 py-1.5 text-right">{fmt(t.price, 4)}</td>
                <td className="px-3 py-1.5 text-right">{fmt(t.quote_quantity)}</td>
                <td className="px-3 py-1.5 text-right text-zinc-500">
                  {fmt(t.fee, 6)} {t.fee_asset}
                </td>
                <td
                  className="max-w-[20rem] truncate px-3 py-1.5 text-zinc-500"
                  title={t.reason ?? ''}
                >
                  {t.reason ?? '—'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
