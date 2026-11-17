import { useState } from 'react'
import { closePosition, fetchPositions } from '../api'
import { usePolling } from '../hooks/usePolling'
import type { PositionItem } from '../types'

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

export default function Positions() {
  const [tab, setTab] = useState<StatusFilter>('open')
  const [closing, setClosing] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const positions = usePolling(async () => (await fetchPositions(tab, 200)).items, 10000, true)

  const items: PositionItem[] = positions.data ?? []

  const doClose = async (id: number) => {
    setClosing(id)
    setError(null)
    try {
      await closePosition(id)
      await positions.refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не вдалося закрити позицію')
    } finally {
      setClosing(null)
    }
  }

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-lg font-semibold text-zinc-100">Позиції</h1>
        <p className="text-xs text-zinc-500">
          Відкриті та закриті угоди бота; ціни оновлюються з Binance (paper-режим)
        </p>
      </header>

      <div className="flex gap-2">
        {TABS.map((t) => (
          <button
            key={t.key}
            className={`rounded px-3 py-1.5 text-xs ${
              tab === t.key ? 'bg-emerald-500/10 text-emerald-400' : 'text-zinc-500 hover:text-zinc-300'
            }`}
            onClick={() => setTab(t.key)}
          >
            {t.label}
          </button>
        ))}
      </div>

      {error && (
        <div className="rounded border border-rose-900/50 bg-rose-950/30 px-3 py-2 text-xs text-rose-400">
          {error}
        </div>
      )}

      <div className="card overflow-x-auto">
        <table className="w-full text-left font-mono text-xs">
          <thead className="text-zinc-600">
            <tr className="border-b border-zinc-800">
              <th className="px-3 py-2">Пара</th>
              <th className="px-3 py-2">Статус</th>
              <th className="px-3 py-2 text-right">Кількість</th>
              <th className="px-3 py-2 text-right">Вхід</th>
              <th className="px-3 py-2 text-right">Поточна</th>
              <th className="px-3 py-2 text-right">SL / TP</th>
              <th className="px-3 py-2 text-right">PnL</th>
              <th className="px-3 py-2">Відкрито</th>
              <th className="px-3 py-2"></th>
            </tr>
          </thead>
          <tbody>
            {positions.loading && (
              <tr>
                <td colSpan={9} className="px-3 py-4 text-center text-zinc-600">
                  завантаження...
                </td>
              </tr>
            )}
            {!positions.loading && items.length === 0 && (
              <tr>
                <td colSpan={9} className="px-3 py-4 text-center text-zinc-600">
                  позицій немає
                </td>
              </tr>
            )}
            {items.map((p) => (
              <tr key={p.id} className="border-b border-zinc-900 text-zinc-300">
                <td className="px-3 py-1.5">{p.symbol}</td>
                <td className="px-3 py-1.5">
                  <span className={p.status === 'open' ? 'text-sky-400' : 'text-zinc-600'}>{p.status}</span>
                  {p.trailing_active && p.status === 'open' && (
                    <span className="ml-1 text-[10px] text-amber-400/80">trail</span>
                  )}
                </td>
                <td className="px-3 py-1.5 text-right">{fmt(p.quantity, 6)}</td>
                <td className="px-3 py-1.5 text-right">{fmt(p.entry_price, 4)}</td>
                <td className="px-3 py-1.5 text-right">{fmt(p.current_price, 4)}</td>
                <td className="px-3 py-1.5 text-right text-zinc-500">
                  {fmt(p.stop_loss, 4)} / {fmt(p.take_profit, 4)}
                </td>
                <td className={`px-3 py-1.5 text-right ${pnlColor(p.status === 'open' ? p.unrealized_pnl : p.pnl)}`}>
                  {fmt(p.status === 'open' ? p.unrealized_pnl : p.pnl)}
                </td>
                <td className="px-3 py-1.5 text-zinc-500">
                  {p.opened_at?.slice(5, 16).replace('T', ' ')}
                  {p.reason_close && (
                    <div className="text-[10px] text-zinc-600">{p.reason_close}</div>
                  )}
                </td>
                <td className="px-3 py-1.5 text-right">
                  {p.status === 'open' && (
                    <button
                      className="text-rose-400/80 hover:text-rose-300 disabled:opacity-40"
                      disabled={closing === p.id}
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
