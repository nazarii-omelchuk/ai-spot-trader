import { useState } from 'react'
import {
  clearEmergencyStop,
  emergencyStop,
  fetchErrorLogs,
  fetchPortfolioEquity,
  fetchPortfolioSummary,
  fetchSignals,
  fetchSystemStatus,
  startBot,
  stopBot,
} from '../api'
import { usePolling } from '../hooks/usePolling'
import Stat from '../components/Stat'
import EquityChart from '../components/EquityChart'
import type { EquityPoint, ErrorLogItem, PortfolioSummary, SignalItem } from '../types'

function formatUptime(seconds: number): string {
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  if (h > 0) return `${h}г ${m}хв`
  if (m > 0) return `${m}хв`
  return `${Math.floor(seconds)}с`
}

function pnlColor(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return 'text-zinc-100'
  return v > 0 ? 'text-emerald-400' : v < 0 ? 'text-rose-400' : 'text-zinc-100'
}

function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—'
  return v.toLocaleString('uk-UA', { maximumFractionDigits: digits })
}

function PortfolioSection({ summary }: { summary: PortfolioSummary | null }) {
  return (
    <section className="card">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-sm font-semibold text-zinc-200">Портфель</h2>
        <span className="font-mono text-[10px] uppercase tracking-wider text-zinc-600">
          paper · USDT
        </span>
      </div>
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <div>
          <div className="stat-label">Загальна вартість</div>
          <div className="stat-value mt-1">{fmt(summary?.total_value)}</div>
          <div className="text-[10px] text-zinc-600">
            USDT {fmt(summary?.usdt_balance)} + позиції {fmt(summary?.open_positions_value)}
          </div>
        </div>
        <div>
          <div className="stat-label">Реалізований PnL</div>
          <div className={`stat-value mt-1 ${pnlColor(summary?.realized_pnl)}`}>
            {fmt(summary?.realized_pnl)}
          </div>
          <div className="text-[10px] text-zinc-600">
            сьогодні: <span className={pnlColor(summary?.realized_pnl_today)}>{fmt(summary?.realized_pnl_today)}</span>
          </div>
        </div>
        <div>
          <div className="stat-label">Нереалізований PnL</div>
          <div className={`stat-value mt-1 ${pnlColor(summary?.unrealized_pnl)}`}>
            {fmt(summary?.unrealized_pnl)}
          </div>
          <div className="text-[10px] text-zinc-600">{summary?.open_positions ?? 0} відкритих позицій</div>
        </div>
        <div>
          <div className="stat-label">ROI</div>
          <div className={`stat-value mt-1 ${pnlColor(summary?.roi_pct)}`}>
            {fmt(summary?.roi_pct)}%
          </div>
          <div className="text-[10px] text-zinc-600">
            просадка {fmt(summary?.drawdown_pct)}% · win rate {fmt(summary?.win_rate_pct, 1)}%
          </div>
        </div>
      </div>
    </section>
  )
}

function EquitySection() {
  const equity = usePolling(async () => (await fetchPortfolioEquity(300)).items, 60000)
  const points: EquityPoint[] = (equity.data ?? []).map((p) => ({ t: p.t, v: p.total }))
  return (
    <section className="card p-4">
      <div className="mb-2 flex items-center justify-between">
        <h2 className="text-sm font-semibold text-zinc-200">Баланс (equity snapshots)</h2>
        <span className="font-mono text-[10px] text-zinc-600">{equity.data?.length ?? 0} точок</span>
      </div>
      <EquityChart points={points} emptyText="снапшоти з'являться після роботи бота (раз на 5 хв)" />
    </section>
  )
}

function SignalsSection() {
  const signals = usePolling(async () => (await fetchSignals(8)).items, 30000)
  const items: SignalItem[] = signals.data ?? []
  return (
    <section className="card overflow-x-auto">
      <div className="flex items-center justify-between px-3 py-2">
        <h2 className="text-sm font-semibold text-zinc-200">Останні сигнали</h2>
        <span className="font-mono text-[10px] text-zinc-600">score ≥ 50 записуються двигуном</span>
      </div>
      <table className="w-full text-left font-mono text-xs">
        <thead className="text-zinc-600">
          <tr className="border-b border-zinc-800">
            <th className="px-3 py-1.5">Час</th>
            <th className="px-3 py-1.5">Пара</th>
            <th className="px-3 py-1.5">Score</th>
            <th className="px-3 py-1.5">Статус</th>
            <th className="px-3 py-1.5">Причина</th>
          </tr>
        </thead>
        <tbody>
          {items.length === 0 && (
            <tr>
              <td colSpan={5} className="px-3 py-4 text-center text-zinc-600">
                сигналів ще немає — запустіть бота
              </td>
            </tr>
          )}
          {items.map((s) => (
            <tr key={s.id} className="border-b border-zinc-900 text-zinc-300">
              <td className="px-3 py-1.5 text-zinc-500">{s.created_at.slice(5, 16).replace('T', ' ')}</td>
              <td className="px-3 py-1.5">{s.symbol}</td>
              <td className={`px-3 py-1.5 ${s.score >= 70 ? 'text-emerald-400' : 'text-zinc-400'}`}>
                {fmt(s.score, 0)}
              </td>
              <td className="px-3 py-1.5 text-zinc-500">{s.status}</td>
              <td className="max-w-[22rem] truncate px-3 py-1.5 text-zinc-500" title={s.reason ?? ''}>
                {s.reason ?? '—'}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}

function ErrorsSection() {
  const errors = usePolling(async () => (await fetchErrorLogs(10)).items, 30000)
  const items: ErrorLogItem[] = errors.data ?? []
  return (
    <section className="card overflow-x-auto">
      <div className="flex items-center justify-between px-3 py-2">
        <h2 className="text-sm font-semibold text-zinc-200">Журнал помилок</h2>
        <span className="font-mono text-[10px] text-zinc-600">
          {errors.data ? `${errors.data.length} останніх` : '…'}
        </span>
      </div>
      <table className="w-full text-left font-mono text-xs">
        <thead className="text-zinc-600">
          <tr className="border-b border-zinc-800">
            <th className="px-3 py-1.5">Час</th>
            <th className="px-3 py-1.5">Рівень</th>
            <th className="px-3 py-1.5">Джерело</th>
            <th className="px-3 py-1.5">Повідомлення</th>
          </tr>
        </thead>
        <tbody>
          {items.length === 0 && (
            <tr>
              <td colSpan={4} className="px-3 py-4 text-center text-zinc-600">
                помилок немає — система працює чисто
              </td>
            </tr>
          )}
          {items.map((e) => (
            <tr key={e.id} className="border-b border-zinc-900">
              <td className="px-3 py-1.5 text-zinc-500">{e.created_at.slice(5, 16).replace('T', ' ')}</td>
              <td className={`px-3 py-1.5 ${e.level === 'ERROR' ? 'text-rose-400' : 'text-amber-400'}`}>
                {e.level}
              </td>
              <td className="px-3 py-1.5 text-zinc-500">{e.source}</td>
              <td className="max-w-[28rem] truncate px-3 py-1.5 text-zinc-300" title={e.detail ?? e.message}>
                {e.message}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}

function BotControls({
  running,
  emergency,
  mode,
  onRefresh,
}: {
  running: boolean
  emergency: boolean
  mode: string
  onRefresh: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [armEmergency, setArmEmergency] = useState(false)
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null)

  const run = async (fn: () => Promise<{ message?: string }>) => {
    setBusy(true)
    setFeedback(null)
    try {
      const resp = await fn()
      setFeedback({ ok: true, text: resp.message ?? 'Виконано' })
      onRefresh()
    } catch (err) {
      setFeedback({ ok: false, text: err instanceof Error ? err.message : 'Помилка запиту' })
    } finally {
      setBusy(false)
    }
  }

  const onEmergencyClick = () => {
    if (!armEmergency) {
      setArmEmergency(true)
      window.setTimeout(() => setArmEmergency(false), 4000)
      return
    }
    setArmEmergency(false)
    void run(emergencyStop)
  }

  return (
    <section className={`card ${emergency ? 'border-rose-900/60' : ''}`}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-zinc-200">Керування ботом</h2>
          <p className="text-[10px] text-zinc-600">
            цикл 30с · SL/TP тримає бот · режим: {mode.toUpperCase()}
            {emergency ? ' · Emergency stop активний — нові угоди заблоковані' : ''}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            className="btn btn-primary"
            disabled={busy || running}
            onClick={() => void run(startBot)}
          >
            {busy ? '...' : 'Стартувати'}
          </button>
          <button
            className="btn btn-secondary"
            disabled={busy || !running}
            onClick={() => void run(stopBot)}
          >
            Зупинити
          </button>
          {emergency ? (
            <button
              className="btn border-amber-800/60 bg-amber-950/40 text-amber-300 hover:bg-amber-900/40"
              disabled={busy}
              onClick={() => void run(clearEmergencyStop)}
            >
              Зняти Emergency stop
            </button>
          ) : (
            <button
              className="btn border-rose-800/60 bg-rose-950/40 text-rose-300 hover:bg-rose-900/40"
              disabled={busy}
              onClick={onEmergencyClick}
            >
              {armEmergency ? 'Підтвердити Emergency?' : 'Emergency stop'}
            </button>
          )}
        </div>
      </div>
      {feedback && (
        <div
          className={`mt-3 rounded border px-3 py-2 text-xs ${
            feedback.ok
              ? 'border-emerald-900/50 bg-emerald-950/30 text-emerald-400'
              : 'border-rose-900/50 bg-rose-950/30 text-rose-400'
          }`}
        >
          {feedback.text}
        </div>
      )}
    </section>
  )
}

export default function Dashboard() {
  const status = usePolling(fetchSystemStatus, 10000)
  const { data, error, loading } = status
  const summary = usePolling(fetchPortfolioSummary, 10000)

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-lg font-semibold text-zinc-100">Дашборд</h1>
        <p className="text-xs text-zinc-500">Стан системи та портфеля Binance Spot</p>
      </header>

      {error && (
        <div className="rounded border border-rose-900/50 bg-rose-950/30 px-3 py-2 text-xs text-rose-400">
          {error}
        </div>
      )}

      <section className="grid grid-cols-2 gap-4 lg:grid-cols-3">
        <Stat
          label="Стан бота"
          value={(data?.bot.status ?? '-').toUpperCase()}
          tone={data?.bot.status === 'running' ? 'up' : 'neutral'}
          sub={loading ? 'завантаження...' : undefined}
        />
        <Stat
          label="Режим"
          value={(data?.bot.mode ?? '-').toUpperCase()}
          tone={data?.bot.mode === 'live' ? 'down' : 'neutral'}
          sub={data?.paper_mode ? 'Paper Trading активний' : undefined}
        />
        <Stat label="Uptime" value={data ? formatUptime(data.uptime_seconds) : '-'} />
        <Stat
          label="База даних"
          value={data?.database === 'ok' ? 'OK' : (data?.database ?? '-')}
          tone={data?.database === 'ok' ? 'up' : 'down'}
        />
        <Stat
          label="Binance API"
          value={data?.binance_configured ? 'ключі налаштовані' : 'ключі відсутні'}
          tone={data?.binance_configured ? 'up' : 'neutral'}
          sub={data?.binance_configured ? undefined : 'Paper Trading працює без ключів'}
        />
        <Stat
          label="Угод / Win rate"
          value={`${summary.data?.total_trades ?? 0} / ${fmt(summary.data?.win_rate_pct, 1)}%`}
        />
      </section>

      <BotControls
        running={data?.bot.status === 'running'}
        emergency={data?.bot.emergency_stop ?? false}
        mode={data?.bot.mode ?? 'paper'}
        onRefresh={status.refresh}
      />

      <PortfolioSection summary={summary.data} />
      <EquitySection />
      <SignalsSection />
      <ErrorsSection />

      <section className="card">
        <h2 className="mb-3 text-sm font-semibold text-zinc-200">Стан системи</h2>
        <dl className="space-y-2 text-xs">
          <div className="flex justify-between border-b border-zinc-800/60 pb-2">
            <dt className="text-zinc-500">Emergency stop</dt>
            <dd className={data?.bot.emergency_stop ? 'text-rose-400' : 'text-zinc-400'}>
              {data?.bot.emergency_stop ? 'активований' : 'не активований'}
            </dd>
          </div>
          <div className="flex justify-between border-b border-zinc-800/60 pb-2">
            <dt className="text-zinc-500">Остання синхронізація</dt>
            <dd className="font-mono text-zinc-400">{data?.bot.last_sync_at ?? '-'}</dd>
          </div>
          <div className="flex justify-between">
            <dt className="text-zinc-500">Остання помилка</dt>
            <dd className="max-w-xs truncate text-zinc-400">{data?.bot.last_error ?? '-'}</dd>
          </div>
        </dl>
      </section>
    </div>
  )
}
