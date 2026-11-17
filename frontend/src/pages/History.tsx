import { fetchTrades } from '../api'
import { usePolling } from '../hooks/usePolling'
import type { TradeItem } from '../types'

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—'
  // Sub-cent prices (LUNC, PEPE...) need significant digits, not fixed decimals.
  if (v > 0 && Math.abs(v) < 0.01) {
    return v.toLocaleString('uk-UA', { maximumSignificantDigits: 4 })
  }
  return v.toLocaleString('uk-UA', { maximumFractionDigits: digits })
}

export default function History() {
  const trades = usePolling(async () => (await fetchTrades(200)).items, 15000)
  const items: TradeItem[] = trades.data ?? []

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-lg font-semibold text-zinc-100">Історія угод</h1>
        <p className="text-xs text-zinc-500">
          Виконані BUY/SELL ордери двигуна (включно з комісіями та причинами)
        </p>
      </header>

      <div className="card overflow-x-auto">
        <table className="w-full text-left font-mono text-xs">
          <thead className="text-zinc-600">
            <tr className="border-b border-zinc-800">
              <th className="px-3 py-2">Час</th>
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
                <td colSpan={8} className="px-3 py-4 text-center text-zinc-600">
                  завантаження...
                </td>
              </tr>
            )}
            {!trades.loading && items.length === 0 && (
              <tr>
                <td colSpan={8} className="px-3 py-4 text-center text-zinc-600">
                  угод ще немає
                </td>
              </tr>
            )}
            {items.map((t) => (
              <tr key={t.id} className="border-b border-zinc-900 text-zinc-300">
                <td className="px-3 py-1.5 text-zinc-500">{t.executed_at?.slice(5, 16).replace('T', ' ')}</td>
                <td className="px-3 py-1.5">{t.symbol}</td>
                <td className={`px-3 py-1.5 ${t.side === 'BUY' ? 'text-emerald-400' : 'text-rose-400'}`}>
                  {t.side}
                </td>
                <td className="px-3 py-1.5 text-right">{fmt(t.quantity, 6)}</td>
                <td className="px-3 py-1.5 text-right">{fmt(t.price, 4)}</td>
                <td className="px-3 py-1.5 text-right">{fmt(t.quote_quantity)}</td>
                <td className="px-3 py-1.5 text-right text-zinc-500">
                  {fmt(t.fee, 6)} {t.fee_asset}
                </td>
                <td className="max-w-[20rem] truncate px-3 py-1.5 text-zinc-500" title={t.reason ?? ''}>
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
