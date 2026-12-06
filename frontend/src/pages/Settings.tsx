import { useEffect, useRef, useState } from 'react'
import { fetchBotSettings, fetchSystemStatus, saveBotSettings, switchBotMode } from '../api'
import { usePolling } from '../hooks/usePolling'
import type { BotSettings, StrategySettings } from '../types'

const CONFIRM_PHRASE = 'I UNDERSTAND'

const TIMEFRAMES = [
  '1m',
  '3m',
  '5m',
  '15m',
  '30m',
  '1h',
  '2h',
  '4h',
  '6h',
  '8h',
  '12h',
  '1d',
] as const
const STRATEGY_DEFAULTS = {
  pullback_lookback_bars: 20,
  pullback_min_atr: 1,
  pullback_max_atr: 3,
  pullback_rsi_max: 40,
  pullback_rsi_recovery: 40,
  pullback_stop_atr: 0.5,
  pullback_target_buffer_atr: 0.25,
  signal_expiry_bars: 3,
  reentry_cooldown_bars: 3,
  max_holding_bars: 24,
  max_entry_chase_atr: 0.5,
  max_spread_bps: 20,
  break_even_trigger_rr: 1,
  trailing_start_rr: 1.5,
  trailing_distance_atr: 1,
}

type StrategyNumber = Exclude<
  keyof StrategySettings,
  'name' | 'entry_timeframe' | 'confirm_timeframe' | 'trend_timeframe' | 'regime_timeframe'
>
const PULLBACK_FIELDS: {
  key: StrategyNumber
  label: string
  min: number
  max: number
  step: number
  hint: string
}[] = [
  {
    key: 'pullback_lookback_bars',
    label: 'Пошук максимуму, свічок',
    min: 5,
    max: 100,
    step: 1,
    hint: 'Завершені свічки таймфрейму підтвердження.',
  },
  {
    key: 'pullback_min_atr',
    label: 'Мін. глибина відкату, ATR',
    min: 0.1,
    max: 10,
    step: 0.1,
    hint: 'Відступ від попереднього максимуму.',
  },
  {
    key: 'pullback_max_atr',
    label: 'Макс. глибина відкату, ATR',
    min: 0.1,
    max: 15,
    step: 0.1,
    hint: 'Глибші падіння не допускаються до входу.',
  },
  {
    key: 'pullback_rsi_max',
    label: 'RSI під час відкату',
    min: 5,
    max: 60,
    step: 1,
    hint: 'RSI має опуститися нижче цього рівня.',
  },
  {
    key: 'pullback_rsi_recovery',
    label: 'RSI підтвердження відновлення',
    min: 10,
    max: 70,
    step: 1,
    hint: 'Потрібне повернення RSI вище рівня.',
  },
  {
    key: 'pullback_stop_atr',
    label: 'Буфер стопа, ATR',
    min: 0.1,
    max: 5,
    step: 0.05,
    hint: 'Відстань нижче мінімуму відкату.',
  },
  {
    key: 'pullback_target_buffer_atr',
    label: 'Буфер перед ціллю, ATR',
    min: 0,
    max: 3,
    step: 0.05,
    hint: 'Продаж перед попереднім максимумом.',
  },
  {
    key: 'max_holding_bars',
    label: 'Макс. утримання, свічок',
    min: 1,
    max: 500,
    step: 1,
    hint: 'На таймфреймі підтвердження; потім вихід за поточною ціною.',
  },
  {
    key: 'break_even_trigger_rr',
    label: 'Беззбитковість після, R',
    min: 0.25,
    max: 10,
    step: 0.05,
    hint: 'Підняти стоп з урахуванням очікуваних витрат.',
  },
  {
    key: 'trailing_start_rr',
    label: 'Рухомий стоп після, R',
    min: 0.25,
    max: 20,
    step: 0.05,
    hint: 'Має бути не нижче порога беззбитковості.',
  },
  {
    key: 'trailing_distance_atr',
    label: 'Відстань рухомого стопа, ATR',
    min: 0.1,
    max: 10,
    step: 0.1,
    hint: 'Від максимуму після входу; стоп не знижується.',
  },
]

interface NumberFieldProps {
  label: string
  value: number
  min: number
  max: number
  step?: number
  hint?: string
  onChange: (value: number) => void
}

function NumberField({ label, value, min, max, step = 0.05, hint, onChange }: NumberFieldProps) {
  return (
    <label className="block">
      <span className="stat-label">{label}</span>
      <input
        type="number"
        className="input mt-1"
        value={Number.isFinite(value) ? value : min}
        min={min}
        max={max}
        step={step}
        onChange={(e) => {
          const num = e.target.valueAsNumber
          onChange(Number.isNaN(num) ? min : num)
        }}
      />
      {hint && <span className="mt-2 block text-xs text-zinc-500">{hint}</span>}
    </label>
  )
}

interface SelectFieldProps {
  label: string
  value: string
  options: readonly string[]
  onChange: (value: string) => void
}

function SelectField({ label, value, options, onChange }: SelectFieldProps) {
  return (
    <label className="block">
      <span className="stat-label">{label}</span>
      <select className="input mt-1" value={value} onChange={(e) => onChange(e.target.value)}>
        {options.map((opt) => (
          <option key={opt} value={opt}>
            {opt}
          </option>
        ))}
      </select>
    </label>
  )
}

function ModeSection({
  mode,
  onModeChanged,
}: {
  mode: 'paper' | 'live'
  onModeChanged: (mode: 'paper' | 'live') => void
}) {
  const system = usePolling(fetchSystemStatus, 15000)
  const [showModal, setShowModal] = useState(false)
  const [phrase, setPhrase] = useState('')
  const [busy, setBusy] = useState(false)
  const [modalError, setModalError] = useState<string | null>(null)
  const [modeError, setModeError] = useState<string | null>(null)
  const modalRef = useRef<HTMLDivElement>(null)
  const busyRef = useRef(busy)
  busyRef.current = busy

  useEffect(() => {
    if (!showModal) return
    const previousFocus =
      document.activeElement instanceof HTMLElement ? document.activeElement : null
    const modal = modalRef.current
    modal?.querySelector<HTMLInputElement>('input')?.focus()
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !busyRef.current) {
        setShowModal(false)
        setPhrase('')
      }
      if (event.key !== 'Tab' || !modal) return
      const controls = Array.from(
        modal.querySelectorAll<HTMLElement>('input:not(:disabled), button:not(:disabled)'),
      )
      const first = controls[0]
      const last = controls[controls.length - 1]
      if (!controls.length) {
        event.preventDefault()
        return
      }
      if (!modal.contains(document.activeElement)) {
        event.preventDefault()
        first?.focus()
      } else if (event.shiftKey && document.activeElement === first) {
        event.preventDefault()
        last?.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first?.focus()
      }
    }
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      previousFocus?.focus()
    }
  }, [showModal])

  const liveEnabled = system.data?.live_trading_enabled ?? false
  const keysOk = system.data?.binance_configured ?? false
  const canSwitch = liveEnabled && keysOk && !system.error

  const switchToLive = async () => {
    setBusy(true)
    setModalError(null)
    try {
      // Double confirmation: two separate calls, both with the exact phrase.
      const first = await switchBotMode('live', phrase)
      if (first.status === 'armed') {
        const second = await switchBotMode('live', phrase)
        if (second.status === 'switched') {
          onModeChanged('live')
          setShowModal(false)
          setPhrase('')
        } else {
          setModalError(second.message)
        }
      } else if (first.status === 'switched') {
        onModeChanged('live')
        setShowModal(false)
        setPhrase('')
      } else {
        setModalError(first.message)
      }
    } catch (err) {
      setModalError(err instanceof Error ? err.message : 'Помилка перемикання режиму')
    } finally {
      setBusy(false)
    }
  }

  const backToPaper = async () => {
    setBusy(true)
    setModeError(null)
    try {
      const resp = await switchBotMode('paper')
      if (resp.status === 'switched' || resp.status === 'unchanged') {
        onModeChanged('paper')
      } else {
        setModeError(resp.message)
      }
    } catch (err) {
      setModeError(err instanceof Error ? err.message : 'Не вдалося повернутися до Paper Trading')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section
      id="trading-mode"
      className={`card scroll-mt-6 border ${mode === 'live' ? 'border-rose-800/60' : ''}`}
    >
      <div className="panel-heading">
        <h2>Режим торгівлі</h2>
        <span
          className={`badge ${mode === 'live' ? 'border-rose-400/20 bg-rose-400/10 text-rose-300' : 'badge-neutral'}`}
        >
          {mode.toUpperCase()}
        </span>
      </div>
      {(modeError || system.error) && (
        <div className="feedback-error mb-4" role="alert">
          {modeError || system.error}
        </div>
      )}
      {mode === 'live' && (
        <div className="mb-3 rounded border border-rose-900/60 bg-rose-950/40 px-3 py-2 text-xs text-rose-300">
          LIVE Trading активний: бот торгує реальними коштами на Binance Spot. Стан біржового
          захисту SL/TP перевіряйте на сторінці «Позиції».
        </div>
      )}
      <div className="grid grid-cols-2 gap-4 text-xs lg:grid-cols-4">
        <div>
          <div className="stat-label">Поточний режим</div>
          <div
            className={`mt-1 font-mono text-sm ${mode === 'live' ? 'text-rose-400' : 'text-sky-400'}`}
          >
            {mode.toUpperCase()}
          </div>
        </div>
        <div>
          <div className="stat-label">Дозвіл на Live Trading</div>
          <div
            className={`mt-1 font-mono text-sm ${liveEnabled ? 'text-emerald-400' : 'text-zinc-500'}`}
          >
            {system.data ? (liveEnabled ? 'Увімкнено' : 'Вимкнено') : '—'}
          </div>
        </div>
        <div>
          <div className="stat-label">Binance API ключі</div>
          <div
            className={`mt-1 font-mono text-sm ${keysOk ? 'text-emerald-400' : 'text-zinc-500'}`}
          >
            {system.data ? (keysOk ? 'Підключені' : 'Не підключені') : '—'}
          </div>
        </div>
        <div className="flex items-end justify-end">
          {mode === 'live' ? (
            <button
              className="btn btn-secondary"
              disabled={busy}
              onClick={() => void backToPaper()}
            >
              {busy ? '...' : 'Повернутись на PAPER'}
            </button>
          ) : canSwitch ? (
            <button
              className="btn border-rose-800/60 bg-rose-950/40 text-rose-300 hover:bg-rose-900/40"
              onClick={() => {
                setModalError(null)
                setShowModal(true)
              }}
            >
              Увімкнути LIVE
            </button>
          ) : (
            <span className="text-xs leading-relaxed text-zinc-500">
              {system.error
                ? 'Не вдалося перевірити доступність Live Trading.'
                : !system.data
                  ? 'Перевіряємо доступність Live Trading…'
                  : !liveEnabled
                    ? 'Для Live Trading потрібен дозвіл у конфігурації сервера.'
                    : 'Для Live Trading підключіть ключі Binance API.'}
            </span>
          )}
        </div>
      </div>

      {showModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <div
            ref={modalRef}
            role="dialog"
            aria-modal="true"
            aria-labelledby="live-confirmation-title"
            className="max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-2xl border border-rose-900/60 bg-zinc-950 p-6 shadow-2xl"
          >
            <h3 id="live-confirmation-title" className="mb-3 text-xl font-semibold text-rose-300">
              Увімкнути LIVE Trading?
            </h3>
            <div className="space-y-2 text-xs text-zinc-400">
              <p>
                Це перемикає бота на торгівлю{' '}
                <strong className="text-rose-400">реальними коштами</strong> на Binance Spot. Кожна
                угода виконується як справжній market-ордер з вашого акаунта.
              </p>
              <ul className="list-inside list-disc space-y-1 text-zinc-500">
                <li>
                  Прибуток НЕ гарантовано — можливі збитки, включно з усіма інвестованими коштами
                </li>
                <li>Збережені ризик-ліміти залишаються активними</li>
                <li>
                  Після купівлі встановлюються біржові SL/TP. Між виконанням купівлі та
                  підтвердженням захисту є проміжок; помилки захисту відображаються в позиціях.
                </li>
              </ul>
            </div>
            <label className="mt-4 block">
              <span className="stat-label">
                Введіть фразу підтвердження (точно, без лапок): {CONFIRM_PHRASE}
              </span>
              <input
                className="input mt-1 font-mono"
                disabled={busy}
                value={phrase}
                placeholder={CONFIRM_PHRASE}
                onChange={(e) => setPhrase(e.target.value)}
              />
            </label>
            {modalError && (
              <div className="mt-2 rounded border border-rose-900/50 bg-rose-950/30 px-2 py-1.5 text-[11px] text-rose-400">
                {modalError}
              </div>
            )}
            <div className="mt-4 flex items-center justify-end gap-2">
              <button
                className="btn btn-secondary"
                disabled={busy}
                onClick={() => {
                  setShowModal(false)
                  setPhrase('')
                }}
              >
                Скасувати
              </button>
              <button
                className="btn border-rose-800 bg-rose-950/60 text-rose-300 hover:bg-rose-900/60 disabled:opacity-40"
                disabled={busy || phrase !== CONFIRM_PHRASE}
                onClick={() => void switchToLive()}
              >
                {busy ? 'підтвердження...' : 'Активувати LIVE (2 підтвердження)'}
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  )
}

export default function Settings() {
  const formRef = useRef<HTMLDivElement>(null)
  const { data, error, loading, refresh } = usePolling(fetchBotSettings, 0)
  const [form, setForm] = useState<BotSettings | null>(null)
  const [saving, setSaving] = useState(false)
  const [message, setMessage] = useState<{
    type: 'ok' | 'err'
    text: string
  } | null>(null)

  useEffect(() => {
    if (data && form === null) {
      setForm({
        mode: data.mode,
        risk: { ...data.risk },
        strategy: { ...STRATEGY_DEFAULTS, ...data.strategy },
        scanner: { ...data.scanner },
        fees: { ...data.fees, slippage_bps: data.fees.slippage_bps ?? 5 },
      })
    }
  }, [data, form])

  const save = async () => {
    if (!form) return
    const invalidInput = formRef.current?.querySelector<HTMLInputElement>('input:invalid')
    if (invalidInput) {
      invalidInput.reportValidity()
      invalidInput.focus()
      return
    }
    const strategy = form.strategy
    const validationError =
      strategy.pullback_max_atr < strategy.pullback_min_atr
        ? 'Максимальна глибина відкату має бути не меншою за мінімальну.'
        : strategy.pullback_rsi_recovery < strategy.pullback_rsi_max
          ? 'Рівень відновлення RSI має бути не нижчим за рівень під час відкату.'
          : strategy.trailing_start_rr < strategy.break_even_trigger_rr
            ? 'Рухомий стоп має вмикатися не раніше перенесення стопа до беззбитковості.'
            : null
    if (validationError) {
      setMessage({ type: 'err', text: validationError })
      return
    }
    const durations = [
      strategy.entry_timeframe,
      strategy.confirm_timeframe,
      strategy.trend_timeframe,
      strategy.regime_timeframe,
    ].map(
      (value) => Number.parseInt(value, 10) * ({ m: 60, h: 3600, d: 86400 }[value.slice(-1)] ?? 0),
    )
    if (
      strategy.name === 'trend_pullback_v1' &&
      durations.some((duration, index) => index > 0 && duration <= durations[index - 1])
    ) {
      setMessage({
        type: 'err',
        text: 'Для купівлі на відкаті таймфрейми мають зростати: вхід → підтвердження → тренд → режим ринку.',
      })
      return
    }
    setSaving(true)
    setMessage(null)
    try {
      const saved = await saveBotSettings(form)
      setMessage({
        type: 'ok',
        text: `Налаштування збережено о ${saved.updated_at ?? ''}`,
      })
      refresh()
    } catch (err) {
      setMessage({
        type: 'err',
        text: err instanceof Error ? err.message : 'Помилка збереження',
      })
    } finally {
      setSaving(false)
    }
  }

  if (loading && !form) {
    return (
      <div className="card empty-state" role="status">
        Завантажуємо ваші налаштування…
      </div>
    )
  }

  if (!form) {
    return (
      <div className="feedback-error" role="alert">
        {error ?? 'Не вдалося завантажити налаштування'}
        <button className="btn btn-ghost ml-3" onClick={refresh}>
          Спробувати ще
        </button>
      </div>
    )
  }

  return (
    <div className="space-y-6" ref={formRef}>
      <header className="page-header">
        <div>
          <div className="page-eyebrow">Центр керування</div>
          <h1 className="page-title">Налаштування</h1>
          <p className="page-description">
            Налаштуйте ризик, стратегію та параметри торгового бота.
          </p>
        </div>
        <button onClick={() => void save()} disabled={saving} className="btn btn-primary">
          {saving ? 'Збереження…' : 'Зберегти зміни'}
        </button>
      </header>

      {message && (
        <div
          role="status"
          className={`rounded border px-3 py-2 text-xs ${
            message.type === 'ok'
              ? 'border-emerald-900/50 bg-emerald-950/30 text-emerald-400'
              : 'border-rose-900/50 bg-rose-950/30 text-rose-400'
          }`}
        >
          {message.text}
        </div>
      )}

      <ModeSection mode={form.mode} onModeChanged={(mode) => setForm({ ...form, mode })} />

      <section className="card">
        <div className="panel-heading">
          <h2>Ризик-менеджмент</h2>
          <span className="badge badge-neutral">Захист капіталу</span>
        </div>
        <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 xl:grid-cols-3">
          <NumberField
            label="Ризик на угоду, %"
            value={form.risk.risk_per_trade_pct}
            min={0.1}
            max={2}
            step={0.05}
            hint="Розрахунок враховує очікувану втрату до стопа та витрати."
            onChange={(v) =>
              setForm({
                ...form,
                risk: { ...form.risk, risk_per_trade_pct: v },
              })
            }
          />
          <NumberField
            label="Макс. відкритих позицій"
            value={form.risk.max_open_positions}
            min={1}
            max={10}
            step={1}
            onChange={(v) =>
              setForm({
                ...form,
                risk: { ...form.risk, max_open_positions: v },
              })
            }
          />
          <NumberField
            label="Макс. денна втрата, %"
            value={form.risk.max_daily_loss_pct}
            min={0.5}
            max={10}
            step={0.25}
            onChange={(v) =>
              setForm({
                ...form,
                risk: { ...form.risk, max_daily_loss_pct: v },
              })
            }
          />
          <NumberField
            label="Макс. загальна просадка, %"
            value={form.risk.max_drawdown_pct}
            min={1}
            max={50}
            step={1}
            onChange={(v) => setForm({ ...form, risk: { ...form.risk, max_drawdown_pct: v } })}
          />
          <NumberField
            label="Мін. чистий Risk/Reward"
            value={form.risk.min_risk_reward}
            min={1}
            max={20}
            step={0.5}
            hint="Очікуваний прибуток / збиток після комісій та прослизання."
            onChange={(v) => setForm({ ...form, risk: { ...form.risk, min_risk_reward: v } })}
          />
          <NumberField
            label="Резерв USDT, %"
            value={form.risk.usdt_reserve_pct}
            min={0}
            max={90}
            step={5}
            onChange={(v) => setForm({ ...form, risk: { ...form.risk, usdt_reserve_pct: v } })}
          />
        </div>
      </section>

      <section className="card">
        <div className="panel-heading">
          <h2>Стратегія та сигнали</h2>
        </div>
        <label className="mb-4 block max-w-lg">
          <span className="stat-label">Алгоритм торгівлі</span>
          <select
            className="input mt-1"
            value={form.strategy.name}
            onChange={(event) =>
              setForm({
                ...form,
                strategy: {
                  ...form.strategy,
                  name: event.target.value as StrategySettings['name'],
                },
              })
            }
          >
            <option value="trend_momentum">Тренд та імпульс</option>
            <option value="trend_pullback_v1">Купівля на відкаті</option>
          </select>
        </label>
        <p className="mb-6 max-w-3xl text-sm leading-relaxed text-zinc-400">
          {form.strategy.name === 'trend_pullback_v1'
            ? 'Висхідний тренд → відкат → підтверджений відскок → купівля. Ціль продажу — перед попереднім максимумом. За недостатнього чистого Risk/Reward угода пропускається. Параметри початкові: перевірте їх у бектесті та PAPER.'
            : 'Шукає висхідний тренд і посилення імпульсу за EMA, RSI, MACD та обсягом. Ціль враховує задане співвідношення прибутку до ризику після витрат.'}
        </p>
        <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 xl:grid-cols-3">
          <NumberField
            label="Мін. Score для входу"
            value={form.strategy.min_signal_score}
            min={0}
            max={100}
            step={1}
            onChange={(v) =>
              setForm({
                ...form,
                strategy: { ...form.strategy, min_signal_score: v },
              })
            }
          />
          <NumberField
            label="Сильний сигнал (Score)"
            value={form.strategy.strong_signal_score}
            min={0}
            max={100}
            step={1}
            onChange={(v) =>
              setForm({
                ...form,
                strategy: { ...form.strategy, strong_signal_score: v },
              })
            }
          />
          <SelectField
            label="Таймфрейм входу"
            value={form.strategy.entry_timeframe}
            options={TIMEFRAMES}
            onChange={(v) =>
              setForm({
                ...form,
                strategy: { ...form.strategy, entry_timeframe: v },
              })
            }
          />
          <SelectField
            label="Підтвердження"
            value={form.strategy.confirm_timeframe}
            options={TIMEFRAMES}
            onChange={(v) =>
              setForm({
                ...form,
                strategy: { ...form.strategy, confirm_timeframe: v },
              })
            }
          />
          <SelectField
            label="Тренд"
            value={form.strategy.trend_timeframe}
            options={TIMEFRAMES}
            onChange={(v) =>
              setForm({
                ...form,
                strategy: { ...form.strategy, trend_timeframe: v },
              })
            }
          />
          <SelectField
            label="Режим ринку"
            value={form.strategy.regime_timeframe}
            options={TIMEFRAMES}
            onChange={(v) =>
              setForm({
                ...form,
                strategy: { ...form.strategy, regime_timeframe: v },
              })
            }
          />
        </div>
        {form.strategy.name === 'trend_pullback_v1' && (
          <div className="mt-6 border-t border-zinc-800 pt-6">
            <h3 className="mb-4 text-sm font-semibold text-zinc-200">Відкат і вихід із позиції</h3>
            <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 xl:grid-cols-3">
              {PULLBACK_FIELDS.map((field) => (
                <NumberField
                  key={field.key}
                  label={field.label}
                  value={form.strategy[field.key]}
                  min={field.min}
                  max={field.max}
                  step={field.step}
                  hint={field.hint}
                  onChange={(value) =>
                    setForm({
                      ...form,
                      strategy: { ...form.strategy, [field.key]: value },
                    })
                  }
                />
              ))}
            </div>
          </div>
        )}
        <div className="mt-6 border-t border-zinc-800 pt-6">
          <h3 className="mb-4 text-sm font-semibold text-zinc-200">
            Актуальність сигналу та виконання
          </h3>
          <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 xl:grid-cols-4">
            <NumberField
              label="Строк дії сигналу, свічок"
              value={form.strategy.signal_expiry_bars}
              min={1}
              max={20}
              step={1}
              hint="За таймфреймом входу. Прострочені сигнали відхиляються."
              onChange={(v) =>
                setForm({
                  ...form,
                  strategy: { ...form.strategy, signal_expiry_bars: v },
                })
              }
            />
            <NumberField
              label="Пауза після виходу, свічок"
              value={form.strategy.reentry_cooldown_bars}
              min={0}
              max={100}
              step={1}
              hint="Повторний вхід потребує нового сигналу."
              onChange={(v) =>
                setForm({
                  ...form,
                  strategy: { ...form.strategy, reentry_cooldown_bars: v },
                })
              }
            />
            <NumberField
              label="Макс. відхід ціни, ATR"
              value={form.strategy.max_entry_chase_atr}
              min={0}
              max={3}
              step={0.05}
              hint="Пропуск, якщо ціна надто далеко відійшла від сигналу."
              onChange={(v) =>
                setForm({
                  ...form,
                  strategy: { ...form.strategy, max_entry_chase_atr: v },
                })
              }
            />
            <NumberField
              label="Макс. спред, bps"
              value={form.strategy.max_spread_bps}
              min={0.1}
              max={200}
              step={0.1}
              hint="Різниця між найкращою ціною купівлі та продажу."
              onChange={(v) =>
                setForm({
                  ...form,
                  strategy: { ...form.strategy, max_spread_bps: v },
                })
              }
            />
          </div>
        </div>
      </section>

      <section className="card">
        <div className="panel-heading">
          <h2>Сканер ринку</h2>
        </div>
        <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 xl:grid-cols-3">
          <div>
            <span className="stat-label">Квота</span>
            <div className="input mt-1 cursor-default font-mono">{form.scanner.quote_asset}</div>
          </div>
          <NumberField
            label="Мін. обсяг 24г, USDT"
            value={form.scanner.min_quote_volume_24h}
            min={0}
            max={1000000000}
            step={100000}
            onChange={(v) =>
              setForm({
                ...form,
                scanner: { ...form.scanner, min_quote_volume_24h: v },
              })
            }
          />
          <NumberField
            label="Макс. watchlist"
            value={form.scanner.max_watchlist}
            min={1}
            max={200}
            step={1}
            onChange={(v) =>
              setForm({
                ...form,
                scanner: { ...form.scanner, max_watchlist: v },
              })
            }
          />
        </div>
      </section>

      <section className="card">
        <div className="panel-heading">
          <h2>Комісії та прослизання</h2>
          <span className="text-xs text-zinc-500">1 bps = 0,01%</span>
        </div>
        <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 xl:grid-cols-3">
          <NumberField
            label="Maker"
            value={form.fees.maker_bps}
            min={0}
            max={100}
            step={1}
            onChange={(v) => setForm({ ...form, fees: { ...form.fees, maker_bps: v } })}
          />
          <NumberField
            label="Taker"
            value={form.fees.taker_bps}
            min={0}
            max={100}
            step={1}
            onChange={(v) => setForm({ ...form, fees: { ...form.fees, taker_bps: v } })}
          />
          <NumberField
            label="Очікуване прослизання"
            value={form.fees.slippage_bps}
            min={0}
            max={100}
            step={1}
            hint="На кожній стороні угоди; використовується в PAPER, бектесті та оцінці ризику."
            onChange={(v) => setForm({ ...form, fees: { ...form.fees, slippage_bps: v } })}
          />
        </div>
      </section>

      <div className="flex flex-wrap items-center gap-4">
        <button onClick={() => void save()} disabled={saving} className="btn btn-primary">
          {saving ? 'Збереження...' : 'Зберегти налаштування'}
        </button>
        <span className="text-xs text-zinc-500">
          Зміна PAPER / LIVE — у{' '}
          <a href="#trading-mode" className="text-lime-300 underline underline-offset-4">
            секції «Режим торгівлі» ↑
          </a>
          .
        </span>
      </div>
    </div>
  )
}
