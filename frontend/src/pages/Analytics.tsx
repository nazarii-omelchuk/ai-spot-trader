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
  trades: number
}

function dailyActivity(trades: TradeItem[]): Bucket[] {
  const map = new Map<string, Bucket>()
  for (const t of trades) {
    if (!t.executed_at || t.side !== 'SELL') continue
    const day = t.executed_at.slice(0, 10)
    const bucket = map.get(day) ?? { day, trades: 0 }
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

  const s = summary.data
  const mode = !summary.error ? s?.mode : undefined
  const points: EquityPoint[] = mode
    ? (equity.data ?? [])
        .filter((point) => point.mode === mode)
        .map((point) => ({ t: point.t, v: point.total }))
    : []
  const buckets = dailyActivity(
    mode ? (trades.data ?? []).filter((trade) => trade.mode === mode) : [],
  )
  const maxAbs = Math.max(1e-9, ...buckets.map((b) => Math.abs(b.trades)))

  return (
    <div className="space-y-6">
      <header className="page-header">
        <div>
          <div className="page-eyebrow">Ефективність стратегії</div>
          <h1 className="page-title">Аналітика портфеля</h1>
          <p className="page-description">
            Прибутковість, динаміка балансу та ваша торгова активність.
          </p>
        </div>
        {mode ? (
          <span className="badge badge-neutral">{mode.toUpperCase()} · USDT</span>
        ) : (
          <span className="text-xs text-zinc-500" role="status">
            {summary.loading ? 'Перевіряємо режим…' : 'Режим не підтверджено'}
          </span>
        )}
      </header>

      {summary.error && (
        <div className="feedback-error" role="alert">
          {summary.error}
          {s && ' · Показано останні отримані показники.'}
          <button className="ml-3 underline" onClick={summary.refresh}>
            Спробувати ще
          </button>
        </div>
      )}

      <section className="grid grid-cols-2 gap-4 md:grid-cols-4">
        {[
          { label: 'ROI', value: `${fmt(s?.roi_pct)}%`, cls: pnlColor(s?.roi_pct) },
          {
            label: 'Реалізований PnL',
            value: fmt(s?.realized_pnl),
            cls: pnlColor(s?.realized_pnl),
          },
          { label: 'PnL 7д', value: fmt(s?.pnl_7d), cls: pnlColor(s?.pnl_7d) },
          { label: 'PnL 30д', value: fmt(s?.pnl_30d), cls: pnlColor(s?.pnl_30d) },
          { label: 'Win rate', value: `${fmt(s?.win_rate_pct, 1)}%`, cls: 'text-zinc-100' },
          { label: 'Max drawdown', value: `${fmt(s?.max_drawdown_pct)}%`, cls: 'text-amber-400' },
          { label: 'Закритих угод', value: s ? String(s.total_trades) : '—', cls: 'text-zinc-100' },
          { label: 'Початковий баланс', value: fmt(s?.initial_balance), cls: 'text-zinc-100' },
        ].map((m) => (
          <div key={m.label} className="card">
            <div className="stat-label">{m.label}</div>
            <div className={`mt-3 font-mono text-2xl font-medium tracking-tight ${m.cls}`}>
              {m.value}
            </div>
          </div>
        ))}
      </section>

      <section className="card p-4">
        <div className="panel-heading">
          <h2>Динаміка балансу</h2>
          <span className="badge badge-neutral">USDT</span>
        </div>
        {equity.error && (
          <div className="feedback-error mb-4" role="alert">
            {equity.error}
          </div>
        )}
        {!mode ? (
          <div className="empty-state">
            {summary.loading
              ? 'Завантажуємо параметри портфеля…'
              : 'Графік буде доступний після підтвердження режиму портфеля.'}
          </div>
        ) : equity.loading ? (
          <div className="empty-state">Завантажуємо історію балансу…</div>
        ) : (
          (equity.data || !equity.error) && (
            <EquityChart
              points={points}
              emptyText={`Історії балансу для ${mode.toUpperCase()} поки недостатньо. Вона з’явиться після роботи бота.`}
            />
          )
        )}
      </section>

      <section className="card p-4">
        <div className="panel-heading">
          <h2>Торгова активність</h2>
          <span className="badge badge-neutral">Продажі за днями</span>
        </div>
        {trades.error && (
          <div className="feedback-error mb-4" role="alert">
            {trades.error}
          </div>
        )}
        {!mode ? (
          <div className="empty-state">
            {summary.loading
              ? 'Завантажуємо параметри портфеля…'
              : 'Активність буде доступна після підтвердження режиму портфеля.'}
          </div>
        ) : trades.loading ? (
          <div className="empty-state">Завантажуємо активність…</div>
        ) : buckets.length === 0 ? (
          !trades.error && (
            <div className="empty-state">Графік з’явиться після першого виконаного продажу.</div>
          )
        ) : (
          <div className="flex h-44 items-end gap-2 border-b border-zinc-800 pb-0">
            {buckets.map((b) => (
              <div
                key={b.day}
                className="group relative flex h-full flex-1 items-end"
                title={`${b.day}: ${b.trades} угод`}
              >
                <div
                  className="w-full rounded-t-md bg-lime-300/50 transition-colors group-hover:bg-lime-300"
                  style={{ height: `${(b.trades / maxAbs) * 100}%`, minHeight: 2 }}
                />
              </div>
            ))}
          </div>
        )}
        {buckets.length > 0 && (
          <div className="mt-3 flex justify-between text-xs text-zinc-400">
            <span>{buckets[0].day}</span>
            <span>{buckets[buckets.length - 1].day}</span>
          </div>
        )}
        <p className="mt-4 text-xs leading-relaxed text-zinc-500">
          Кількість продажів для поточного режиму серед останніх 300 ордерів, до 30 активних днів.
          Прибуток за 7 і 30 днів — у показниках вище.
        </p>
      </section>
    </div>
  )
}
