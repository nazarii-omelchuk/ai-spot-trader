import { fetchSystemStatus } from '../api'
import { usePolling } from '../hooks/usePolling'
import Stat from '../components/Stat'

function formatUptime(seconds: number): string {
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  if (h > 0) return `${h}г ${m}хв`
  if (m > 0) return `${m}хв`
  return `${Math.floor(seconds)}с`
}

const PORTFOLIO_LABELS = [
  'Загальний баланс',
  'Реалізований PnL',
  'Нереалізований PnL',
  'ROI',
] as const

export default function Dashboard() {
  const { data, error, loading } = usePolling(fetchSystemStatus, 10000)

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-lg font-semibold text-zinc-100">Дашборд</h1>
        <p className="text-xs text-zinc-500">Стан системи та портфеля · Binance Spot</p>
      </header>

      {error && (
        <div className="rounded border border-rose-900/50 bg-rose-950/30 px-3 py-2 text-xs text-rose-400">
          {error}
        </div>
      )}

      <section className="grid grid-cols-2 gap-4 lg:grid-cols-3">
        <Stat
          label="Статус бота"
          value={(data?.bot.status ?? '—').toUpperCase()}
          tone={data?.bot.status === 'running' ? 'up' : 'neutral'}
          sub={loading ? 'оновлення...' : undefined}
        />
        <Stat
          label="Режим"
          value={(data?.bot.mode ?? '—').toUpperCase()}
          tone={data?.bot.mode === 'live' ? 'down' : 'neutral'}
          sub={data?.paper_mode ? 'Paper Trading активний' : undefined}
        />
        <Stat label="Uptime" value={data ? formatUptime(data.uptime_seconds) : '—'} />
        <Stat
          label="База даних"
          value={data?.database === 'ok' ? 'OK' : (data?.database ?? '—')}
          tone={data?.database === 'ok' ? 'up' : 'down'}
        />
        <Stat
          label="Binance API"
          value={data?.binance_configured ? 'Ключі налаштовані' : 'Ключі відсутні'}
          tone={data?.binance_configured ? 'up' : 'neutral'}
          sub={data?.binance_configured ? undefined : 'Paper Trading працює без ключів'}
        />
        <Stat label="Версія" value={data?.app_version ?? '—'} />
      </section>

      <section className="card">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-zinc-200">Портфель</h2>
          <span className="font-mono text-[10px] uppercase tracking-wider text-zinc-600">
            Phase 3+
          </span>
        </div>
        <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
          {PORTFOLIO_LABELS.map((label) => (
            <div key={label}>
              <div className="stat-label">{label}</div>
              <div className="stat-value mt-1 text-zinc-600">—</div>
            </div>
          ))}
        </div>
        <p className="mt-4 text-xs text-zinc-600">
          Метрики портфеля з'являться після підключення торгового рушія (Phase 3) та Paper
          Trading (Phase 5). Фейкові значення не показуються.
        </p>
      </section>

      <section className="card">
        <h2 className="mb-3 text-sm font-semibold text-zinc-200">Статус системи</h2>
        <dl className="space-y-2 text-xs">
          <div className="flex justify-between border-b border-zinc-800/60 pb-2">
            <dt className="text-zinc-500">Emergency stop</dt>
            <dd className={data?.bot.emergency_stop ? 'text-rose-400' : 'text-zinc-400'}>
              {data?.bot.emergency_stop ? 'АКТИВНИЙ' : 'не активований'}
            </dd>
          </div>
          <div className="flex justify-between border-b border-zinc-800/60 pb-2">
            <dt className="text-zinc-500">Остання синхронізація</dt>
            <dd className="font-mono text-zinc-400">{data?.bot.last_sync_at ?? '—'}</dd>
          </div>
          <div className="flex justify-between">
            <dt className="text-zinc-500">Остання помилка</dt>
            <dd className="max-w-xs truncate text-zinc-400">{data?.bot.last_error ?? '—'}</dd>
          </div>
        </dl>
      </section>
    </div>
  )
}
