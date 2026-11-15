import { fetchPortfolioEquity, fetchPortfolioSummary, fetchTrades } from '../api'
import { usePolling } from '../hooks/usePolling'
import EquityChart from '../components/EquityChart'
import type { EquityPoint, TradeItem } from '../types'

function pnlColor(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return 'text-zinc-100'
  return v > 0 ? 'text-emerald-400' : v < 0 ? 'text-rose-400' : 'text-zinc-100'
}

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—'
  return v.toLocaleString('uk-UA', { maximumFractionDigits: digits })
}

interface Bucket {
  day: string
  pnl: number
  trades: number
}

function dailyPnl(trades: TradeItem[]): Bucket[] {
  const map = new Map<string, Bucket>()
  for (const t of trades) {
    if (!t.executed_at || t.side !== 'SELL') continue
    const day = t.executed_at.slice(0, 10)
    const bucket = map.get(day) ?? { day, pnl: 0, trades: 0 }
    bucket.trades += 1
    map.set(day, bucket)
  }
  // Realized pnl per day comes from closed positions; approximate per-day
  // activity here by trade count + quote volume (pnl lives on positions).
  return [...map.values()].sort((a, b) => a.day.localeCompare(b.day)).slice(-30)
}

export default function Analytics() {
  const summary = usePolling(fetchPortfolioSummary, 15000)
  const equity = usePolling(async () => (await fetchPortfolioEquity(500)).items, 60000)
  const trades = usePolling(async () => (await fetchTrades(300)).items, 30000)

  const points: EquityPoint[] = (equity.data ?? []).map((p) => ({ t: p.t, v: p.total }))
  const buckets = dailyPnl(trades.data ?? [])
  const maxAbs = Math.max(1e-9, ...buckets.map((b) => Math.abs(b.trades)))
  const s = summary.data

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-lg font-semibold text-zinc-100">Аналітика</h1>
        <p className="text-xs text-zinc-500">
          Крива балансу, активність за днями та агрегати портфеля (paper-режим)
        </p>
      </header>

      <section className="grid grid-cols-2 gap-4 md:grid-cols-4">
        {[
          { label: 'ROI', value: `${fmt(s?.roi_pct)}%`, cls: pnlColor(s?.roi_pct) },
          { label: 'Реалізований PnL', value: fmt(s?.realized_pnl), cls: pnlColor(s?.realized_pnl) },
          { label: 'PnL 7д', value: fmt(s?.pnl_7d), cls: pnlColor(s?.pnl_7d) },
          { label: 'PnL 30д', value: fmt(s?.pnl_30d), cls: pnlColor(s?.pnl_30d) },
          { label: 'Win rate', value: `${fmt(s?.win_rate_pct, 1)}%`, cls: 'text-zinc-100' },
          { label: 'Max drawdown', value: `${fmt(s?.max_drawdown_pct)}%`, cls: 'text-amber-400' },
          { label: 'Закритих угод', value: String(s?.total_trades ?? 0), cls: 'text-zinc-100' },
          { label: 'Початковий баланс', value: fmt(s?.initial_balance), cls: 'text-zinc-100' },
        ].map((m) => (
          <div key={m.label} className="card px-3 py-2">
            <div className="stat-label">{m.label}</div>
            <div className={`mt-1 font-mono text-sm ${m.cls}`}>{m.value}</div>
          </div>
        ))}
      </section>

      <section className="card p-4">
        <div className="mb-2 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-zinc-200">Крива балансу</h2>
          <span className="font-mono text-[10px] text-zinc-600">{equity.data?.length ?? 0} снапшотів</span>
        </div>
        <EquityChart points={points} emptyText="снапшоти з'являться після роботи бота" />
      </section>

      <section className="card p-4">
        <h2 className="mb-3 text-sm font-semibold text-zinc-200">Активність за днями (SELL-угоди)</h2>
        {buckets.length === 0 ? (
          <div className="text-xs text-zinc-600">поки немає закритих позицій</div>
        ) : (
          <div className="flex h-32 items-end gap-1">
            {buckets.map((b) => (
              <div key={b.day} className="group relative flex-1" title={`${b.day}: ${b.trades} угод`}>
                <div
                  className="w-full rounded-t bg-sky-500/60 group-hover:bg-sky-400"
                  style={{ height: `${(b.trades / maxAbs) * 100}%`, minHeight: 2 }}
                />
              </div>
            ))}
          </div>
        )}
        <p className="mt-2 text-[10px] text-zinc-600">
          PnL на день доступний у розділі Портфель на Дашборді (реалізований / сьогодні / 7д / 30д)
        </p>
      </section>
    </div>
  )
}
