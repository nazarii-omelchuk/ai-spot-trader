import { useEffect, useState } from 'react'
import {
  deleteBacktestResult,
  fetchBacktestResult,
  fetchBacktestResults,
  runBacktest,
} from '../api'
import type {
  BacktestMetrics,
  BacktestResultListItem,
  BacktestRunRequest,
  BacktestRunResponse,
  EquityPoint,
} from '../types'

const SYMBOLS = ['BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'BNBUSDT', 'XRPUSDT', 'DOGEUSDT']

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—'
  return v.toLocaleString('uk-UA', { maximumFractionDigits: digits })
}

function pnlColor(v: number): string {
  return v > 0 ? 'text-emerald-400' : v < 0 ? 'text-rose-400' : 'text-zinc-400'
}

function Metric({ label, value, cls = '' }: { label: string; value: string; cls?: string }) {
  return (
    <div className="card px-3 py-2">
      <div className="stat-label">{label}</div>
      <div className={`mt-1 font-mono text-sm ${cls || 'text-zinc-200'}`}>{value}</div>
    </div>
  )
}

function EquityChart({ points }: { points: EquityPoint[] }) {
  if (points.length < 2) {
    return <div className="text-xs text-zinc-600">недостатньо точок для графіка</div>
  }
  const values = points.map((p) => p.v)
  const min = Math.min(...values)
  const max = Math.max(...values)
  const span = max - min || 1
  const W = 800
  const H = 180
  const coords = points.map((p, i) => {
    const x = (i / (points.length - 1)) * W
    const y = H - ((p.v - min) / span) * (H - 10) - 5
    return `${x.toFixed(1)},${y.toFixed(1)}`
  })
  const last = values[values.length - 1]
  const first = values[0]
  const stroke = last >= first ? '#34d399' : '#fb7185'
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="h-44 w-full" preserveAspectRatio="none">
      <polyline points={coords.join(' ')} fill="none" stroke={stroke} strokeWidth="2" />
    </svg>
  )
}

interface RunFormProps {
  running: boolean
  onRun: (req: BacktestRunRequest) => void
}

function RunForm({ running, onRun }: RunFormProps) {
  const [symbol, setSymbol] = useState('BTCUSDT')
  const [days, setDays] = useState(30)
  const [everyN, setEveryN] = useState(10)
  const [balance, setBalance] = useState(100)
  const [name, setName] = useState('')

  return (
    <div className="card p-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <label className="block">
          <span className="stat-label">Пара</span>
          <select className="input mt-1" value={symbol} onChange={(e) => setSymbol(e.target.value)}>
            {SYMBOLS.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </label>
        <label className="block">
          <span className="stat-label">Днів історії</span>
          <input
            type="number"
            className="input mt-1"
            min={1}
            max={90}
            value={days}
            onChange={(e) => setDays(Math.min(90, Math.max(1, e.target.valueAsNumber || 1)))}
          />
        </label>
        <label className="block">
          <span className="stat-label">Кожен N-бар</span>
          <input
            type="number"
            className="input mt-1"
            min={1}
            max={60}
            value={everyN}
            onChange={(e) => setEveryN(Math.min(60, Math.max(1, e.target.valueAsNumber || 1)))}
          />
          <span className="mt-1 block text-[10px] text-zinc-600">10 ≈ частота live-скану</span>
        </label>
        <label className="block">
          <span className="stat-label">Баланс, USDT</span>
          <input
            type="number"
            className="input mt-1"
            min={1}
            value={balance}
            onChange={(e) => setBalance(e.target.valueAsNumber || 100)}
          />
        </label>
        <label className="block">
          <span className="stat-label">Назва</span>
          <input
            className="input mt-1"
            placeholder="btc-30d"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </label>
      </div>
      <div className="mt-3 flex items-center gap-3">
        <button className="btn btn-primary" disabled={running} onClick={() => void onRun({
          symbol,
          days,
          every_n_bars: everyN,
          initial_balance: balance,
          name,
        })}>
          {running ? 'Прогін...' : 'Запустити бектест'}
        </button>
        <span className="text-[10px] text-zinc-600">
          довгі прогони (N=1, 90 днів) можуть тривати кілька хвилин
        </span>
      </div>
    </div>
  )
}

function ResultDetail({ result }: { result: BacktestRunResponse }) {
  const m: BacktestMetrics = result.metrics
  const profitFactorCls = m.profit_factor !== null && m.profit_factor >= 1 ? 'text-emerald-400' : 'text-rose-400'
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-2 md:grid-cols-4 lg:grid-cols-6">
        <Metric
          label="ROI"
          value={`${fmt(m.total_return_pct)}%`}
          cls={pnlColor(m.total_return_pct)}
        />
        <Metric label="Buy & Hold" value={`${fmt(m.buy_hold_return_pct)}%`} />
        <Metric label="Кінцевий баланс" value={fmt(m.final_equity)} />
        <Metric label="Угод" value={String(m.total_trades)} />
        <Metric label="Win rate" value={`${fmt(m.win_rate_pct, 1)}%`} />
        <Metric
          label="Profit factor"
          value={m.profit_factor === null ? '∞' : fmt(m.profit_factor)}
          cls={m.profit_factor === null ? 'text-emerald-400' : profitFactorCls}
        />
        <Metric label="Max drawdown" value={`${fmt(m.max_drawdown_pct)}%`} cls="text-amber-400" />
        <Metric label="Sharpe (5m)" value={m.sharpe === null ? '—' : fmt(m.sharpe)} />
        <Metric label="Avg RR" value={m.avg_rr === null ? '—' : fmt(m.avg_rr)} />
        <Metric label="Сигналів" value={String(m.signals_generated)} />
        <Metric label="Барів" value={String(m.bars_analyzed)} />
        <Metric label="Період" value={`${m.period_start.slice(0, 10)} → ${m.period_end.slice(0, 10)}`} />
      </div>

      <div className="card p-4">
        <div className="stat-label mb-2">Крива балансу (equity curve)</div>
        <EquityChart points={result.equity_curve} />
      </div>

      <div className="card overflow-x-auto">
        <table className="w-full text-left font-mono text-xs">
          <thead className="text-zinc-600">
            <tr className="border-b border-zinc-800">
              <th className="px-3 py-2">#</th>
              <th className="px-3 py-2">Вхід</th>
              <th className="px-3 py-2">Вихід</th>
              <th className="px-3 py-2">Entry</th>
              <th className="px-3 py-2">Exit</th>
              <th className="px-3 py-2">SL</th>
              <th className="px-3 py-2">Причина</th>
              <th className="px-3 py-2 text-right">PnL</th>
              <th className="px-3 py-2 text-right">PnL %</th>
            </tr>
          </thead>
          <tbody>
            {result.trades.length === 0 && (
              <tr>
                <td colSpan={9} className="px-3 py-4 text-center text-zinc-600">
                  жодної угоди — сигналів із score ≥ порогу не було
                </td>
              </tr>
            )}
            {result.trades.map((t, i) => (
              <tr key={i} className="border-b border-zinc-900 text-zinc-300">
                <td className="px-3 py-1.5 text-zinc-600">{i + 1}</td>
                <td className="px-3 py-1.5">{t.entry_time.slice(5, 16).replace('T', ' ')}</td>
                <td className="px-3 py-1.5">{t.exit_time.slice(5, 16).replace('T', ' ')}</td>
                <td className="px-3 py-1.5">{fmt(t.entry_price, 4)}</td>
                <td className="px-3 py-1.5">{fmt(t.exit_price, 4)}</td>
                <td className="px-3 py-1.5 text-zinc-500">{fmt(t.stop_loss, 4)}</td>
                <td className="px-3 py-1.5 text-zinc-500">{t.reason}</td>
                <td className={`px-3 py-1.5 text-right ${pnlColor(t.pnl)}`}>{fmt(t.pnl, 4)}</td>
                <td className={`px-3 py-1.5 text-right ${pnlColor(t.pnl)}`}>{fmt(t.pnl_pct)}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export default function Backtest() {
  const [running, setRunning] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [latest, setLatest] = useState<BacktestRunResponse | null>(null)
  const [results, setResults] = useState<BacktestResultListItem[]>([])
  const [openId, setOpenId] = useState<number | null>(null)

  const loadResults = async () => {
    try {
      const list = await fetchBacktestResults()
      setResults(list.items)
    } catch {
      /* list is secondary */
    }
  }

  useEffect(() => {
    void loadResults()
  }, [])

  const run = async (req: BacktestRunRequest) => {
    setRunning(true)
    setError(null)
    try {
      const report = await runBacktest(req)
      setLatest(report)
      setOpenId(report.id)
      await loadResults()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Помилка бектесту')
    } finally {
      setRunning(false)
    }
  }

  const openResult = async (id: number) => {
    setError(null)
    try {
      const full = await fetchBacktestResult(id)
      setLatest({
        id: full.id,
        name: full.name,
        symbol: full.symbol,
        created_at: full.created_at,
        metrics: full.metrics,
        trades: full.trades ?? [],
        equity_curve: full.equity_curve ?? [],
        params: full.params,
      })
      setOpenId(id)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не вдалося завантажити результат')
    }
  }

  const removeResult = async (id: number) => {
    try {
      await deleteBacktestResult(id)
      if (openId === id) {
        setLatest(null)
        setOpenId(null)
      }
      await loadResults()
    } catch {
      /* ignore */
    }
  }

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-lg font-semibold text-zinc-100">Бектест</h1>
        <p className="text-xs text-zinc-500">
          Прогін стратегії на історичних 5m-свічках Binance: ті ж гейти ризику, комісії 10 bps і
          slippage 5 bps, що й у live-режимі
        </p>
      </header>

      <RunForm running={running} onRun={(req) => void run(req)} />

      {error && (
        <div className="rounded border border-rose-900/50 bg-rose-950/30 px-3 py-2 text-xs text-rose-400">
          {error}
        </div>
      )}

      {results.length > 0 && (
        <div className="card overflow-x-auto">
          <table className="w-full text-left font-mono text-xs">
            <thead className="text-zinc-600">
              <tr className="border-b border-zinc-800">
                <th className="px-3 py-2">Назва</th>
                <th className="px-3 py-2">Пара</th>
                <th className="px-3 py-2">Період</th>
                <th className="px-3 py-2 text-right">ROI</th>
                <th className="px-3 py-2 text-right">Угод</th>
                <th className="px-3 py-2 text-right">Win rate</th>
                <th className="px-3 py-2 text-right">DD</th>
                <th className="px-3 py-2"></th>
              </tr>
            </thead>
            <tbody>
              {results.map((r) => (
                <tr key={r.id} className="border-b border-zinc-900 text-zinc-300">
                  <td className="px-3 py-1.5">{r.name}</td>
                  <td className="px-3 py-1.5">{r.symbol}</td>
                  <td className="px-3 py-1.5 text-zinc-500">{r.start.slice(0, 10)} → {r.end.slice(0, 10)}</td>
                  <td className={`px-3 py-1.5 text-right ${pnlColor(r.metrics.total_return_pct)}`}>
                    {fmt(r.metrics.total_return_pct)}%
                  </td>
                  <td className="px-3 py-1.5 text-right">{r.metrics.total_trades}</td>
                  <td className="px-3 py-1.5 text-right">{fmt(r.metrics.win_rate_pct, 1)}%</td>
                  <td className="px-3 py-1.5 text-right text-amber-400/80">{fmt(r.metrics.max_drawdown_pct)}%</td>
                  <td className="px-3 py-1.5 text-right">
                    <button
                      className="mr-2 text-sky-400/80 hover:text-sky-300"
                      onClick={() => void openResult(r.id)}
                    >
                      відкрити
                    </button>
                    <button
                      className="text-rose-400/70 hover:text-rose-400"
                      onClick={() => void removeResult(r.id)}
                    >
                      ×
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {latest && (
        <div className="space-y-2">
          <div className="flex items-baseline gap-3">
            <h2 className="font-mono text-sm text-zinc-300">
              {latest.name || latest.symbol} <span className="text-zinc-600">#{latest.id}</span>
            </h2>
            <span className="text-[10px] text-zinc-600">{latest.created_at}</span>
          </div>
          <ResultDetail result={latest} />
        </div>
      )}
    </div>
  )
}
