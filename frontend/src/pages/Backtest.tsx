import { useEffect, useRef, useState } from 'react'
import {
  deleteBacktestResult,
  fetchBacktestResult,
  fetchBacktestResults,
  runBacktest,
} from '../api'
import EquityChart from '../components/EquityChart'
import { formatDateTime } from '../utils/format'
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
    <div className="card">
      <div className="stat-label">{label}</div>
      <div className={`mt-3 font-mono text-xl ${cls || 'text-zinc-200'}`}>{value}</div>
    </div>
  )
}

function EquityChartLocal({ points }: { points: EquityPoint[] }) {
  return <EquityChart points={points} />
}

interface RunFormProps {
  running: boolean
  disabled: boolean
  onRun: (req: BacktestRunRequest) => void
}

function RunForm({ running, disabled, onRun }: RunFormProps) {
  const [symbol, setSymbol] = useState('BTCUSDT')
  const [days, setDays] = useState(30)
  const [everyN, setEveryN] = useState(1)
  const [balance, setBalance] = useState(100)
  const [name, setName] = useState('')

  return (
    <form
      className="card"
      onSubmit={(event) => {
        event.preventDefault()
        if (!disabled)
          onRun({
            symbol,
            days,
            every_n_bars: everyN,
            initial_balance: balance,
            name,
          })
      }}
    >
      <div className="panel-heading">
        <h2>Новий тест стратегії</h2>
        <span className="badge badge-neutral">Історичні дані</span>
      </div>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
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
          <span className="mt-1 block text-xs text-zinc-500">
            1 — кожна закрита свічка; більше — частину сигналів буде пропущено.
          </span>
        </label>
        <label className="block">
          <span className="stat-label">Баланс, USDT</span>
          <input
            type="number"
            className="input mt-1"
            min={1}
            max={1000000}
            step="any"
            required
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
      <div className="mt-5 flex flex-wrap items-center gap-3 border-t border-zinc-800 pt-5">
        <button className="btn btn-primary" type="submit" disabled={disabled}>
          {running ? 'Тестуємо стратегію…' : 'Запустити бектест'}
        </button>
        <span className="text-[10px] text-zinc-600">
          довгі прогони (N=1, 90 днів) можуть тривати кілька хвилин
        </span>
      </div>
    </form>
  )
}

function ResultDetail({ result }: { result: BacktestRunResponse }) {
  const m: BacktestMetrics = result.metrics
  const profitFactorCls =
    m.profit_factor !== null && m.profit_factor >= 1 ? 'text-emerald-400' : 'text-rose-400'
  return (
    <div className="space-y-4">
      {result.params.engine_version !== 'causal_ohlcv_v2' && (
        <div
          className="rounded-xl border border-amber-400/20 bg-amber-400/5 p-4 text-sm text-amber-200"
          role="status"
        >
          Цей результат створено попередньою версією бектесту. Запустіть тест повторно: виправлено
          доступ до майбутніх свічок, комісії та розрахунок метрик.
        </div>
      )}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4">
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
        <Metric label="Sharpe" value={m.sharpe === null ? '—' : fmt(m.sharpe)} />
        <Metric label="Середній результат, R" value={m.avg_rr === null ? '—' : fmt(m.avg_rr)} />
        <Metric label="Сигналів" value={String(m.signals_generated)} />
        <Metric label="Барів" value={String(m.bars_analyzed)} />
        <Metric
          label="Період"
          value={`${m.period_start.slice(0, 10)} → ${m.period_end.slice(0, 10)}`}
        />
      </div>

      <div className="card text-sm leading-relaxed text-zinc-400">
        <p>
          Тест використовує збережену стратегію та моделює одну пару. Рух усередині свічки
          невідомий: якщо порядок SL і TP не можна визначити за відкриттям, першим вважається стоп.
          Рухомий стоп оновлюється на закритті свічки; результат може відрізнятися від торгівлі за
          поточними котируваннями.
        </p>
        <details className="mt-3">
          <summary className="cursor-pointer text-zinc-200">
            Параметри та відтворюваність цього тесту
          </summary>
          <pre className="mt-3 max-h-80 overflow-auto whitespace-pre-wrap break-words rounded-xl bg-zinc-950 p-4 text-xs">
            {JSON.stringify(result.params, null, 2)}
          </pre>
        </details>
      </div>

      <div className="card p-4">
        <div className="panel-heading">
          <h2>Динаміка балансу</h2>
          <span className="badge badge-neutral">Результат тесту</span>
        </div>
        <EquityChartLocal points={result.equity_curve} />
      </div>

      <div className="card overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="text-zinc-400">
            <tr className="border-b border-zinc-800">
              <th className="px-3 py-2">#</th>
              <th className="px-3 py-2">Вхід · Київ</th>
              <th className="px-3 py-2">Вихід · Київ</th>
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
                  Угод немає: сигнали могли не пройти умови стратегії або перевірки ризику.
                </td>
              </tr>
            )}
            {result.trades.map((t, i) => (
              <tr key={i} className="border-b border-zinc-900 text-zinc-300">
                <td className="px-3 py-1.5 text-zinc-600">{i + 1}</td>
                <td className="px-3 py-1.5">{formatDateTime(t.entry_time)}</td>
                <td className="px-3 py-1.5">{formatDateTime(t.exit_time)}</td>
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
  const [listLoading, setListLoading] = useState(true)
  const [listError, setListError] = useState<string | null>(null)
  const [openingId, setOpeningId] = useState<number | null>(null)
  const [deletingId, setDeletingId] = useState<number | null>(null)
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null)
  const actionLock = useRef(false)
  const actionBusy = running || openingId !== null || deletingId !== null

  const loadResults = async () => {
    try {
      const list = await fetchBacktestResults()
      setResults(list.items)
      setListError(null)
    } catch (err) {
      setListError(err instanceof Error ? err.message : 'Не вдалося завантажити попередні тести')
    } finally {
      setListLoading(false)
    }
  }

  useEffect(() => {
    void loadResults()
  }, [])

  const run = async (req: BacktestRunRequest) => {
    if (actionLock.current) return
    actionLock.current = true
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
      actionLock.current = false
      setRunning(false)
    }
  }

  const openResult = async (id: number) => {
    if (actionLock.current) return
    actionLock.current = true
    setOpeningId(id)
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
    } finally {
      actionLock.current = false
      setOpeningId(null)
    }
  }

  const removeResult = async (id: number) => {
    if (actionLock.current) return
    actionLock.current = true
    setDeletingId(id)
    setError(null)
    try {
      await deleteBacktestResult(id)
      if (openId === id) {
        setLatest(null)
        setOpenId(null)
      }
      await loadResults()
      setConfirmDeleteId(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не вдалося видалити результат')
    } finally {
      actionLock.current = false
      setDeletingId(null)
    }
  }

  return (
    <div className="space-y-6">
      <header className="page-header">
        <div>
          <div className="page-eyebrow">Лабораторія стратегії</div>
          <h1 className="page-title">Бектест</h1>
          <p className="page-description">
            Перевіряйте стратегію на історичних свічках Binance з урахуванням комісій і прослизання.
          </p>
        </div>
        <span className="badge badge-neutral">Без реальних ордерів</span>
      </header>

      <RunForm running={running} disabled={actionBusy} onRun={(req) => void run(req)} />

      {error && (
        <div className="feedback-error" role="alert">
          {error}
        </div>
      )}

      {listError && (
        <div className="feedback-error" role="alert">
          {listError}
          <button className="ml-3 underline" onClick={() => void loadResults()}>
            Спробувати ще
          </button>
        </div>
      )}
      {listLoading && <div className="card empty-state">Завантажуємо збережені тести…</div>}
      {!listLoading && !listError && results.length === 0 && (
        <div className="card empty-state">
          <p className="mb-2 text-base font-medium text-zinc-200">Ваша перша перевірка стратегії</p>
          <p>Оберіть пару та період вище. Тут з’являться збережені результати.</p>
        </div>
      )}
      {results.length > 0 && (
        <div className="card overflow-x-auto">
          <div className="panel-heading">
            <h2>Збережені тести</h2>
            <span className="badge badge-neutral">{results.length} результатів</span>
          </div>
          <table className="w-full text-left text-sm">
            <thead className="text-zinc-400">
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
                <tr
                  key={r.id}
                  className={`border-b border-zinc-900 text-zinc-300 ${openId === r.id ? 'bg-lime-300/5' : ''}`}
                >
                  <td className="px-3 py-3 font-medium">{r.name || `Тест #${r.id}`}</td>
                  <td className="px-3 py-1.5">{r.symbol}</td>
                  <td className="px-3 py-1.5 text-zinc-500">
                    {r.start.slice(0, 10)} → {r.end.slice(0, 10)}
                  </td>
                  <td className={`px-3 py-1.5 text-right ${pnlColor(r.metrics.total_return_pct)}`}>
                    {fmt(r.metrics.total_return_pct)}%
                  </td>
                  <td className="px-3 py-1.5 text-right">{r.metrics.total_trades}</td>
                  <td className="px-3 py-1.5 text-right">{fmt(r.metrics.win_rate_pct, 1)}%</td>
                  <td className="px-3 py-1.5 text-right text-amber-400/80">
                    {fmt(r.metrics.max_drawdown_pct)}%
                  </td>
                  <td className="px-3 py-1.5 text-right">
                    <button
                      className="btn btn-ghost mr-2 text-xs"
                      disabled={actionBusy}
                      onClick={() => void openResult(r.id)}
                    >
                      {openingId === r.id ? 'Відкриваємо…' : 'Переглянути'}
                    </button>
                    {confirmDeleteId === r.id ? (
                      <span className="inline-flex gap-2">
                        <button
                          className="btn btn-danger text-xs"
                          disabled={actionBusy}
                          onClick={() => void removeResult(r.id)}
                        >
                          {deletingId === r.id ? 'Видаляємо…' : 'Підтвердити'}
                        </button>
                        <button
                          className="btn btn-ghost text-xs"
                          disabled={actionBusy}
                          onClick={() => setConfirmDeleteId(null)}
                        >
                          Скасувати
                        </button>
                      </span>
                    ) : (
                      <button
                        className="btn btn-ghost text-xs text-rose-300"
                        aria-label={`Видалити тест ${r.name || r.symbol}`}
                        disabled={actionBusy}
                        onClick={() => setConfirmDeleteId(r.id)}
                      >
                        Видалити
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {latest && (
        <div className="space-y-2">
          <div className="flex flex-wrap items-baseline gap-3">
            <h2 className="font-mono text-sm text-zinc-300">
              {latest.name || latest.symbol} <span className="text-zinc-600">#{latest.id}</span>
            </h2>
            <span className="text-[10px] text-zinc-600">
              {formatDateTime(latest.created_at)} · Київ
            </span>
          </div>
          <ResultDetail result={latest} />
        </div>
      )}
    </div>
  )
}
