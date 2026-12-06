import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  clearEmergencyStop,
  emergencyStop,
  fetchErrorLogs,
  fetchPortfolioEquity,
  fetchPortfolioSummary,
  fetchPositions,
  fetchSignals,
  fetchSystemStatus,
  startBot,
  stopBot,
} from '../api'
import { usePolling } from '../hooks/usePolling'
import EquityChart from '../components/EquityChart'
import Icon, { type IconName } from '../components/Icon'
import type { PortfolioSummary, SystemStatus } from '../types'

const fmt = (value: number | null | undefined, digits = 2) =>
  value == null || !Number.isFinite(value)
    ? '—'
    : value.toLocaleString('uk-UA', {
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      })
const signed = (value: number | null | undefined) =>
  value == null ? '—' : `${value > 0 ? '+' : ''}${fmt(value)}`
const tone = (value: number | null | undefined) =>
  !value ? '' : value > 0 ? 'metric-positive' : 'metric-negative'
const timestamp = (value: string) =>
  Date.parse(/(?:Z|[+-]\d{2}:?\d{2})$/.test(value) ? value : `${value}Z`)
const time = (value: string | null | undefined) =>
  value
    ? new Date(timestamp(value)).toLocaleString('uk-UA', {
        day: '2-digit',
        month: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        timeZone: 'Europe/Kyiv',
      })
    : '—'
const statusLabel = (value: string) =>
  ({
    accepted: 'Прийнято',
    rejected: 'Відхилено',
    executed: 'Виконано',
    pending: 'Очікування',
    skipped: 'Пропущено',
    new: 'Новий',
  })[value] ?? value

function DataMessage({
  loading,
  error,
  empty,
  children,
}: {
  loading: boolean
  error: string | null
  empty: boolean
  children: React.ReactNode
}) {
  if (loading)
    return (
      <div className="empty-state loading-sheen" role="status">
        Завантажуємо дані…
      </div>
    )
  if (error)
    return (
      <div className="feedback-error" role="alert">
        Не вдалося оновити дані: {error}
      </div>
    )
  if (empty) return <div className="empty-state">{children}</div>
  return null
}

function Metrics({ summary, loading }: { summary: PortfolioSummary | null; loading: boolean }) {
  const metrics: {
    label: string
    icon: IconName
    value: string
    unit: string
    sub: React.ReactNode
    color?: string
  }[] = [
    {
      label: 'Вартість портфеля',
      icon: 'wallet',
      value: fmt(summary?.total_value),
      unit: 'USDT',
      sub: (
        <>
          <span className={tone(summary?.roi_pct)}>{signed(summary?.roi_pct)}%</span> від
          початкового балансу
        </>
      ),
    },
    {
      label: 'Реалізований PnL',
      icon: 'chart',
      value: signed(summary?.realized_pnl),
      unit: 'USDT',
      color: tone(summary?.realized_pnl),
      sub: (
        <>
          Сьогодні{' '}
          <span className={tone(summary?.realized_pnl_today)}>
            {signed(summary?.realized_pnl_today)} USDT
          </span>
        </>
      ),
    },
    {
      label: 'Відкриті позиції',
      icon: 'layers',
      value: summary ? String(summary.open_positions).padStart(2, '0') : '—',
      unit: 'ПОЗИЦІЙ',
      sub: (
        <>
          Поточний PnL{' '}
          <span className={tone(summary?.unrealized_pnl)}>
            {signed(summary?.unrealized_pnl)} USDT
          </span>
        </>
      ),
    },
    {
      label: 'Успішні угоди',
      icon: 'activity',
      value: fmt(summary?.win_rate_pct, 1),
      unit: '%',
      sub: summary
        ? `${summary.total_trades} закритих угод за весь час`
        : 'Статистика після закриття угод',
    },
  ]
  return (
    <section className="metric-grid" aria-label="Показники портфеля">
      {metrics.map((m) => (
        <div key={m.label} className={`card metric-card ${loading ? 'loading-sheen' : ''}`}>
          <div className="metric-top">
            <span>{m.label}</span>
            <Icon name={m.icon} size={17} />
          </div>
          <div className={`metric-number ${m.color ?? ''}`}>
            {m.value}
            <small>{m.unit}</small>
          </div>
          <div className="metric-sub">{m.sub}</div>
        </div>
      ))}
    </section>
  )
}

function EquitySection({
  mode,
  refreshKey,
  modeError,
}: {
  mode?: string
  refreshKey: number
  modeError: boolean
}) {
  const equity = usePolling(async () => (await fetchPortfolioEquity(2000)).items, 60000)
  useEffect(() => {
    if (refreshKey > 0) equity.refresh()
  }, [refreshKey, equity.refresh])
  const [period, setPeriod] = useState('all')
  // The API retains a bounded history, so the caption states the available sample.
  const cutoff = period === 'all' ? 0 : Date.now() - Number(period) * 86400000
  const points = (equity.data ?? [])
    .filter((p) => p.mode === mode && timestamp(p.t) >= cutoff)
    .map((p) => ({ t: p.t, v: p.total }))
  const last = points[points.length - 1]?.v
  return (
    <section className="card chart-card">
      <div className="panel-heading">
        <div>
          <h2>Динаміка портфеля</h2>
          <p className="mt-1.5 text-[10px] text-zinc-500">
            {mode?.toUpperCase() ?? '—'} · доступна історія балансу
          </p>
        </div>
        <div className="segmented" aria-label="Період графіка">
          {[
            ['1', '1Д'],
            ['7', '7Д'],
            ['30', '30Д'],
            ['all', 'Усе'],
          ].map(([value, label]) => (
            <button key={value} aria-pressed={period === value} onClick={() => setPeriod(value)}>
              {label}
            </button>
          ))}
        </div>
      </div>
      <div className="chart-summary">
        <strong>{fmt(last)}</strong> USDT
      </div>
      {equity.error && (
        <div className="feedback-error mb-3" role="alert">
          {equity.error} · Історію не оновлено.
        </div>
      )}
      {modeError ? (
        <div className="empty-state" style={{ minHeight: 260 }}>
          Історія недоступна: не вдалося підтвердити режим портфеля.
        </div>
      ) : equity.loading || !mode ? (
        <div className="empty-state loading-sheen" style={{ minHeight: 260 }} role="status">
          Завантажуємо історію балансу…
        </div>
      ) : (
        <EquityChart
          points={points}
          height={230}
          emptyText={
            equity.error
              ? 'Історія балансу тимчасово недоступна.'
              : 'За цей період ще немає історії. Під час роботи бота баланс зберігається кожні 5 хвилин.'
          }
        />
      )}
      <p className="mt-3 border-t border-[#2a302b] pt-3 text-[10px] text-zinc-500">
        {points.length} записів · до 2 000 останніх збережень · оновлення щохвилини
      </p>
    </section>
  )
}

function BotControls({
  data,
  unavailable,
  onRefresh,
}: {
  data: SystemStatus | null
  unavailable: boolean
  onRefresh: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState<'stop' | 'emergency' | null>(null)
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null)
  const stopping = data?.bot.status === 'stopping'
  const starting = data?.bot.status === 'starting'
  const running = data?.bot.status === 'running' || stopping || starting
  const emergency = data?.bot.emergency_stop
  const run = async (fn: () => Promise<{ message?: string; status?: string }>) => {
    setBusy(true)
    setFeedback(null)
    setConfirm(null)
    try {
      const response = await fn()
      setFeedback({ ok: response.status !== 'error', text: response.message ?? 'Виконано' })
    } catch (err) {
      setFeedback({ ok: false, text: err instanceof Error ? err.message : 'Помилка запиту' })
    } finally {
      setBusy(false)
      onRefresh()
    }
  }
  return (
    <section id="bot-controls" className="card">
      <div className="bot-orb">
        <Icon name="bolt" size={23} />
      </div>
      <div className="bot-title">
        <h2>Торговий бот</h2>
        <span
          className={`badge ${unavailable ? 'badge-neutral' : emergency ? 'badge-danger' : running ? 'badge-positive' : 'badge-neutral'}`}
        >
          <span className="status-dot" />
          {unavailable
            ? 'Невідомо'
            : emergency
              ? 'Блокування'
              : stopping
                ? 'Зупиняється'
                : starting
                  ? 'Запускається'
                  : running
                    ? 'Працює'
                    : 'Зупинено'}
        </span>
      </div>
      <p className="bot-description">
        Автоматична торгівля.
        <br />
        Ваші правила — під контролем.
      </p>
      <dl className="detail-list">
        <div>
          <dt>Режим торгівлі</dt>
          <dd>{data?.bot.mode?.toUpperCase() ?? '—'}</dd>
        </div>
        <div>
          <dt>Остання синхронізація</dt>
          <dd>{time(data?.bot.last_sync_at)}</dd>
        </div>
        <div>
          <dt>Час роботи системи</dt>
          <dd>
            {data
              ? `${Math.floor(data.uptime_seconds / 3600)} год ${Math.floor((data.uptime_seconds % 3600) / 60)} хв`
              : '—'}
          </dd>
        </div>
      </dl>
      <div className="bot-controls">
        {running ? (
          <button
            className="btn btn-secondary"
            disabled={busy || unavailable || stopping || starting}
            onClick={() => setConfirm('stop')}
          >
            <Icon name="pause" size={15} />
            {stopping ? 'Зупинка…' : starting ? 'Запуск…' : 'Зупинити бота'}
          </button>
        ) : (
          <button
            className="btn btn-primary"
            disabled={busy || unavailable || emergency}
            onClick={() => void run(startBot)}
          >
            <Icon name="play" size={15} />
            {busy ? 'Виконуємо…' : 'Запустити бота'}
          </button>
        )}
        {emergency ? (
          <>
            <button
              className="btn btn-danger"
              disabled={busy || unavailable}
              onClick={() => setConfirm('emergency')}
            >
              <Icon name="refresh" size={15} />
              Повторити закриття позицій
            </button>
            <button
              className="btn btn-ghost"
              disabled={busy || unavailable}
              onClick={() => void run(clearEmergencyStop)}
            >
              <Icon name="shield" size={15} />
              Зняти блокування
            </button>
          </>
        ) : (
          <button
            className="btn btn-danger"
            disabled={busy || unavailable}
            onClick={() => setConfirm('emergency')}
          >
            <Icon name="alert" size={15} />
            Аварійна зупинка
          </button>
        )}
      </div>
      {confirm && (
        <div className="mt-4 rounded-lg border border-rose-400/25 bg-rose-400/5 p-3" role="alert">
          <p className="text-xs leading-relaxed text-rose-200">
            {confirm === 'emergency'
              ? 'Закрити всі відкриті позиції та заблокувати торгівлю? У Live це реальні ринкові ордери.'
              : 'Зупинити бота? Позиції залишаться відкритими. Локальний контроль, рухомий стоп і часові виходи припиняться; підтверджені біржові SL/TP залишаться активними.'}
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <button
              className="btn btn-danger"
              disabled={busy || unavailable}
              onClick={() => void run(confirm === 'emergency' ? emergencyStop : stopBot)}
            >
              Підтвердити
            </button>
            <button className="btn btn-ghost" onClick={() => setConfirm(null)}>
              Скасувати
            </button>
          </div>
        </div>
      )}
      <p className="bot-note">
        {data?.bot.mode === 'live'
          ? 'Live Trading використовує реальні кошти.'
          : data?.bot.mode === 'paper'
            ? 'Paper Trading використовує віртуальний баланс.'
            : 'Керування доступне після отримання стану системи.'}
      </p>
      {feedback && (
        <div
          className={`mt-3 text-xs leading-relaxed ${feedback.ok ? 'text-emerald-400' : 'text-rose-300'}`}
          role="status"
        >
          {feedback.text}
        </div>
      )}
    </section>
  )
}

function Allocation({ summary }: { summary: PortfolioSummary | null }) {
  const cash =
    summary && summary.total_value > 0
      ? Math.max(0, Math.min(100, (summary.usdt_balance / summary.total_value) * 100))
      : 0
  return (
    <section className="card">
      <h2 className="risk-heading">
        <Icon name="wallet" size={17} />
        Розподіл коштів
      </h2>
      <div
        className="allocation-bar"
        aria-label={summary ? `Вільний USDT: ${fmt(cash, 1)}%` : 'Дані ще не завантажені'}
      >
        {summary && (
          <>
            <span style={{ width: `${cash}%`, background: '#c8f36a' }} />
            <span style={{ width: `${100 - cash}%`, background: '#74836b' }} />
          </>
        )}
      </div>
      <dl className="detail-list">
        <div>
          <dt>
            <span className="allocation-key">
              <i style={{ background: '#c8f36a' }} />
              Вільний USDT
            </span>
          </dt>
          <dd>{fmt(summary?.usdt_balance)}</dd>
        </div>
        <div>
          <dt>
            <span className="allocation-key">
              <i style={{ background: '#74836b' }} />У позиціях
            </span>
          </dt>
          <dd>{fmt(summary?.open_positions_value)}</dd>
        </div>
        <div>
          <dt>Поточна просадка</dt>
          <dd>{fmt(summary?.drawdown_pct)}%</dd>
        </div>
      </dl>
      <Link to="/analytics" className="section-link">
        Детальна аналітика <Icon name="arrow-up-right" size={14} />
      </Link>
    </section>
  )
}

function PositionsSection() {
  const positions = usePolling(async () => (await fetchPositions('open', 100)).items, 10000)
  const items = positions.data ?? []
  return (
    <section className="card">
      <div className="panel-heading">
        <h2>
          Відкриті позиції{' '}
          <span className="ml-2 text-xs text-zinc-500">
            {positions.data ? String(items.length).padStart(2, '0') : '—'}
          </span>
        </h2>
        <Link to="/positions" className="section-link">
          Усі позиції <Icon name="arrow-up-right" size={14} />
        </Link>
      </div>
      <DataMessage loading={positions.loading} error={positions.error} empty={!items.length}>
        <Icon name="layers" size={26} />
        <span>Поки немає відкритих позицій</span>
        <span className="text-xs">Вони з’являться, коли бот відкриє угоду.</span>
      </DataMessage>
      {items.length > 0 && (
        <div className="table-scroll">
          <table>
            <thead>
              <tr className="border-b border-[#2a302b]">
                <th>Актив</th>
                <th>Ціна входу</th>
                <th>Поточна ціна</th>
                <th>Нереалізований PnL</th>
                <th>Режим</th>
              </tr>
            </thead>
            <tbody>
              {items.slice(0, 5).map((p) => (
                <tr key={p.id} className="border-b border-[#252b25] last:border-0">
                  <td>
                    <div className="asset-label">
                      <span className="asset-icon">
                        {p.symbol.replace(/USDT$/, '').slice(0, 1)}
                      </span>
                      <div>
                        <strong>{p.symbol.replace(/USDT$/, '')}</strong>
                        <small>USDT</small>
                      </div>
                    </div>
                  </td>
                  <td className="tabular-nums text-zinc-400">
                    {p.entry_price.toLocaleString('uk-UA', { maximumSignificantDigits: 8 })}
                  </td>
                  <td className="tabular-nums">
                    {p.current_price?.toLocaleString('uk-UA', { maximumSignificantDigits: 8 }) ??
                      '—'}
                  </td>
                  <td className={`tabular-nums ${tone(p.unrealized_pnl)}`}>
                    {signed(p.unrealized_pnl)}
                  </td>
                  <td>
                    <span
                      className={`badge ${p.mode === 'live' ? 'badge-danger' : 'badge-neutral'}`}
                    >
                      {p.mode.toUpperCase()}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

function SignalsSection() {
  const signals = usePolling(async () => (await fetchSignals(5)).items, 30000)
  const items = signals.data ?? []
  return (
    <section className="card">
      <div className="panel-heading">
        <h2>Останні сигнали</h2>
        <Link to="/scanner" className="section-link">
          Відкрити сканер <Icon name="arrow-up-right" size={14} />
        </Link>
      </div>
      <DataMessage loading={signals.loading} error={signals.error} empty={!items.length}>
        <Icon name="scan" size={26} />
        <span>Очікуємо на торгові сигнали</span>
        <span className="text-xs">Запустіть бота, щоб почати сканування ринку.</span>
      </DataMessage>
      {items.length > 0 && (
        <div className="table-scroll">
          <table>
            <thead>
              <tr className="border-b border-[#2a302b]">
                <th>Торгова пара</th>
                <th>Оцінка</th>
                <th>Статус</th>
                <th>Час · Київ</th>
                <th>Деталі</th>
              </tr>
            </thead>
            <tbody>
              {items.map((s) => (
                <tr key={s.id} className="border-b border-[#252b25] last:border-0">
                  <td className="font-medium">
                    {s.symbol}
                    <span className="ml-2 text-[9px] text-zinc-500">{s.mode.toUpperCase()}</span>
                  </td>
                  <td>
                    <div className="signal-score">
                      <span className={s.score >= 70 ? 'metric-positive' : 'text-zinc-400'}>
                        {fmt(s.score, 0)}
                      </span>
                      <span className="signal-score-track">
                        <span style={{ width: `${Math.max(0, Math.min(100, s.score))}%` }} />
                      </span>
                    </div>
                  </td>
                  <td>
                    <span
                      className={`badge ${s.status === 'executed' || s.status === 'accepted' ? 'badge-positive' : 'badge-neutral'}`}
                    >
                      {statusLabel(s.status)}
                    </span>
                  </td>
                  <td className="text-zinc-500">{time(s.created_at)}</td>
                  <td>
                    <details>
                      <summary className="cursor-pointer text-zinc-400">Причина</summary>
                      <p className="mt-2 max-w-56 whitespace-normal text-xs text-zinc-400">
                        {s.reason ?? 'Додаткових відомостей немає.'}
                      </p>
                    </details>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

function ErrorsSection() {
  const errors = usePolling(async () => (await fetchErrorLogs(10)).items, 30000)
  const items = errors.data ?? []
  return (
    <details className="card error-details">
      <summary>
        <span className="flex items-center gap-2">
          <Icon name="activity" size={16} />
          Журнал системи
        </span>
        <span className="flex items-center gap-3">
          <span className={`badge ${errors.error ? 'badge-danger' : 'badge-neutral'}`}>
            {errors.loading
              ? 'Завантаження…'
              : errors.error
                ? 'Недоступний'
                : `${items.length} записів`}
          </span>
          <Icon name="chevron-down" size={15} />
        </span>
      </summary>
      <DataMessage loading={errors.loading} error={errors.error} empty={!items.length}>
        У журналі немає попереджень і помилок.
      </DataMessage>
      {items.length > 0 && (
        <ul className="space-y-4">
          {items.map((e) => (
            <li key={e.id} className="border-t border-[#2a302b] pt-3">
              <div className="mb-1 flex flex-wrap gap-3 text-[10px]">
                <span className={e.level === 'ERROR' ? 'text-rose-300' : 'text-amber-300'}>
                  {e.level}
                </span>
                <span className="text-zinc-500">
                  {e.source} · {time(e.created_at)}
                </span>
              </div>
              <p className="break-words text-xs text-zinc-300">{e.message}</p>
              {e.detail && (
                <details className="mt-2 text-xs text-zinc-500">
                  <summary className="cursor-pointer">Деталі</summary>
                  <pre className="mt-2 whitespace-pre-wrap break-all">{e.detail}</pre>
                </details>
              )}
            </li>
          ))}
        </ul>
      )}
    </details>
  )
}

export default function Dashboard() {
  const status = usePolling(fetchSystemStatus, 10000)
  const summary = usePolling(fetchPortfolioSummary, 10000)
  const [refreshKey, setRefreshKey] = useState(0)
  const refresh = () => {
    status.refresh()
    summary.refresh()
    setRefreshKey((key) => key + 1)
  }
  const data = status.data
  return (
    <div>
      <header className="page-header">
        <div>
          <div className="page-eyebrow">ВАШ ТОРГОВИЙ ПРОСТІР</div>
          <h1 className="page-title">
            Огляд портфеля<span className="text-[#c8f36a]">.</span>
          </h1>
          <p className="page-description">Усе важливе про ваші активи та роботу бота.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <a href="#bot-controls" className="btn btn-ghost lg:hidden">
            Керування ботом
            <Icon name="chevron-down" size={14} />
          </a>
          <button className="btn btn-ghost" onClick={refresh}>
            <Icon name="refresh" size={14} />
            Оновити дані
          </button>
        </div>
      </header>
      {(status.error || summary.error) && (
        <div className="feedback-error mb-5" role="alert">
          {status.error || summary.error} · Дані можуть бути неактуальними.
        </div>
      )}
      <Metrics summary={summary.data} loading={summary.loading} />
      <div className="dashboard-grid">
        <div className="dashboard-primary">
          <EquitySection
            mode={summary.data?.mode}
            refreshKey={refreshKey}
            modeError={!!summary.error}
          />
          <PositionsSection key={`positions-${refreshKey}`} />
          <SignalsSection key={`signals-${refreshKey}`} />
          <ErrorsSection key={`errors-${refreshKey}`} />
        </div>
        <aside className="dashboard-aside" aria-label="Керування та розподіл коштів">
          <BotControls data={data} unavailable={!data || !!status.error} onRefresh={refresh} />
          <Allocation summary={summary.data} />
          <div className="system-strip">
            <span>
              <span className="status-dot" />
              <b>База даних</b>{' '}
              {!data || status.error ? '—' : data.database === 'ok' ? 'OK' : 'Помилка'}
            </span>
            <span>
              <span className="status-dot" />
              <b>Binance</b>{' '}
              {!data || status.error ? '—' : data.binance_online ? 'Online' : 'Offline'}
            </span>
            <span>
              <Icon name="shield" size={12} />
              API-ключі:{' '}
              {!data || status.error ? '—' : data.binance_configured ? 'налаштовані' : 'відсутні'}
            </span>
          </div>
          {data?.bot.last_error && (
            <div className="feedback-error break-words">{data.bot.last_error}</div>
          )}
        </aside>
      </div>
    </div>
  )
}
