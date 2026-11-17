import { useEffect, useState } from 'react'
import { fetchBotSettings, fetchSystemStatus, saveBotSettings, switchBotMode } from '../api'
import { usePolling } from '../hooks/usePolling'
import type { BotSettings } from '../types'

const CONFIRM_PHRASE = 'I UNDERSTAND'

const TIMEFRAMES = ['1m', '3m', '5m', '15m', '30m', '1h', '4h', '1d'] as const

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
      {hint && <span className="mt-1 block text-[10px] text-zinc-600">{hint}</span>}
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
      <select
        className="input mt-1"
        value={value}
        onChange={(e) => onChange(e.target.value)}
      >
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

  const liveEnabled = system.data?.live_trading_enabled ?? false
  const keysOk = system.data?.binance_configured ?? false
  const canSwitch = liveEnabled && keysOk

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
    try {
      const resp = await switchBotMode('paper')
      if (resp.status === 'switched' || resp.status === 'unchanged') {
        onModeChanged('paper')
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <section
      className={`card border ${
        mode === 'live' ? 'border-rose-800/60' : ''
      }`}
    >
      <h2 className="mb-3 text-sm font-semibold text-zinc-200">Режим торгівлі</h2>
      {mode === 'live' && (
        <div className="mb-3 rounded border border-rose-900/60 bg-rose-950/40 px-3 py-2 text-xs text-rose-300">
          LIVE Trading активний: бот торгує реальними коштами на Binance Spot.
          SL/TP виконуються ботом як market-ордери. Прибуток не гарантовано.
        </div>
      )}
      <div className="grid grid-cols-2 gap-4 text-xs lg:grid-cols-4">
        <div>
          <div className="stat-label">Поточний режим</div>
          <div className={`mt-1 font-mono text-sm ${mode === 'live' ? 'text-rose-400' : 'text-sky-400'}`}>
            {mode.toUpperCase()}
          </div>
        </div>
        <div>
          <div className="stat-label">LIVE у конфігу (.env)</div>
          <div className={`mt-1 font-mono text-sm ${liveEnabled ? 'text-emerald-400' : 'text-zinc-500'}`}>
            {liveEnabled ? 'ENABLED' : 'DISABLED'}
          </div>
        </div>
        <div>
          <div className="stat-label">Binance API ключі</div>
          <div className={`mt-1 font-mono text-sm ${keysOk ? 'text-emerald-400' : 'text-zinc-500'}`}>
            {keysOk ? 'НАЛАШТОВАНІ' : 'ВІДСУТНІ'}
          </div>
        </div>
        <div className="flex items-end justify-end">
          {mode === 'live' ? (
            <button className="btn btn-secondary" disabled={busy} onClick={() => void backToPaper()}>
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
            <span className="text-[10px] text-zinc-600">
              LIVE вимкнено{!liveEnabled ? ': LIVE_TRADING_ENABLED=false у backend/.env' : ''}
              {!keysOk && liveEnabled ? ': додайте Binance API ключі' : ''}
            </span>
          )}
        </div>
      </div>

      {showModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <div className="w-full max-w-lg rounded border border-rose-900/60 bg-zinc-950 p-5">
            <h3 className="mb-2 text-base font-semibold text-rose-400">
              Увімкнути LIVE Trading?
            </h3>
            <div className="space-y-2 text-xs text-zinc-400">
              <p>
                Це перемикає бота на торгівлю <strong className="text-rose-400">реальними коштами</strong> на
                Binance Spot. Кожна угода виконується як справжній market-ордер з вашого акаунта.
              </p>
              <ul className="list-inside list-disc space-y-1 text-zinc-500">
                <li>Прибуток НЕ гарантовано — можливі збитки, включно з усіма інвестованими коштами</li>
                <li>Ризик-ліміти (0.75%/угода, макс. 3 позиції, 2%/день, 10% просадка) залишаються активними</li>
                <li>SL/TP контролюються ботом (цикл 30с) — при збої мережі позиція може залишитись без захисту</li>
              </ul>
            </div>
            <label className="mt-4 block">
              <span className="stat-label">
                Введіть фразу підтвердження (точно, без лапок): {CONFIRM_PHRASE}
              </span>
              <input
                className="input mt-1 font-mono"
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
  const { data, error, loading, refresh } = usePolling(fetchBotSettings, 0)
  const [form, setForm] = useState<BotSettings | null>(null)
  const [saving, setSaving] = useState(false)
  const [message, setMessage] = useState<{ type: 'ok' | 'err'; text: string } | null>(null)

  useEffect(() => {
    if (data && form === null) {
      setForm({
        mode: data.mode,
        risk: { ...data.risk },
        strategy: { ...data.strategy },
        scanner: { ...data.scanner },
        fees: { ...data.fees },
      })
    }
  }, [data, form])

  const save = async () => {
    if (!form) return
    setSaving(true)
    setMessage(null)
    try {
      const saved = await saveBotSettings(form)
      setMessage({ type: 'ok', text: `Налаштування збережено о ${saved.updated_at ?? ''}` })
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
    return <div className="font-mono text-xs text-zinc-600">завантаження налаштувань...</div>
  }

  if (!form) {
    return (
      <div className="rounded border border-rose-900/50 bg-rose-950/30 px-3 py-2 text-xs text-rose-400">
        {error ?? 'Не вдалося завантажити налаштування'}
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <header className="flex items-center justify-between">
        <div>
          <h1 className="text-lg font-semibold text-zinc-100">Налаштування бота</h1>
          <p className="text-xs text-zinc-500">Ризик-менеджмент, стратегія, сканер, комісії</p>
        </div>
        <span className="rounded border border-sky-700/50 bg-sky-900/20 px-2 py-1 font-mono text-xs uppercase text-sky-400">
          {form.mode}
        </span>
      </header>

      {message && (
        <div
          className={`rounded border px-3 py-2 text-xs ${
            message.type === 'ok'
              ? 'border-emerald-900/50 bg-emerald-950/30 text-emerald-400'
              : 'border-rose-900/50 bg-rose-950/30 text-rose-400'
          }`}
        >
          {message.text}
        </div>
      )}

      <ModeSection
        mode={form.mode}
        onModeChanged={(mode) => setForm({ ...form, mode })}
      />

      <section className="card">
        <h2 className="mb-3 text-sm font-semibold text-zinc-200">Ризик-менеджмент</h2>
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-3">
          <NumberField
            label="Ризик на угоду, %"
            value={form.risk.risk_per_trade_pct}
            min={0.1}
            max={2}
            step={0.05}
            hint="0.5–1% рекомендовано"
            onChange={(v) => setForm({ ...form, risk: { ...form.risk, risk_per_trade_pct: v } })}
          />
          <NumberField
            label="Макс. відкритих позицій"
            value={form.risk.max_open_positions}
            min={1}
            max={10}
            step={1}
            onChange={(v) => setForm({ ...form, risk: { ...form.risk, max_open_positions: v } })}
          />
          <NumberField
            label="Макс. денна втрата, %"
            value={form.risk.max_daily_loss_pct}
            min={0.5}
            max={10}
            step={0.25}
            onChange={(v) => setForm({ ...form, risk: { ...form.risk, max_daily_loss_pct: v } })}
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
            label="Мін. Risk/Reward"
            value={form.risk.min_risk_reward}
            min={1}
            max={20}
            step={0.5}
            hint="1:2 рекомендовано"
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
        <h2 className="mb-3 text-sm font-semibold text-zinc-200">Стратегія / Signal Score</h2>
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-3">
          <NumberField
            label="Мін. Score для входу"
            value={form.strategy.min_signal_score}
            min={0}
            max={100}
            step={1}
            onChange={(v) =>
              setForm({ ...form, strategy: { ...form.strategy, min_signal_score: v } })
            }
          />
          <NumberField
            label="Сильний сигнал (Score)"
            value={form.strategy.strong_signal_score}
            min={0}
            max={100}
            step={1}
            onChange={(v) =>
              setForm({ ...form, strategy: { ...form.strategy, strong_signal_score: v } })
            }
          />
          <SelectField
            label="Таймфрейм входу"
            value={form.strategy.entry_timeframe}
            options={TIMEFRAMES}
            onChange={(v) =>
              setForm({ ...form, strategy: { ...form.strategy, entry_timeframe: v } })
            }
          />
          <SelectField
            label="Підтвердження"
            value={form.strategy.confirm_timeframe}
            options={TIMEFRAMES}
            onChange={(v) =>
              setForm({ ...form, strategy: { ...form.strategy, confirm_timeframe: v } })
            }
          />
          <SelectField
            label="Тренд"
            value={form.strategy.trend_timeframe}
            options={TIMEFRAMES}
            onChange={(v) =>
              setForm({ ...form, strategy: { ...form.strategy, trend_timeframe: v } })
            }
          />
          <SelectField
            label="Режим ринку"
            value={form.strategy.regime_timeframe}
            options={TIMEFRAMES}
            onChange={(v) =>
              setForm({ ...form, strategy: { ...form.strategy, regime_timeframe: v } })
            }
          />
        </div>
      </section>

      <section className="card">
        <h2 className="mb-3 text-sm font-semibold text-zinc-200">Сканер ринку</h2>
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-3">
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
              setForm({ ...form, scanner: { ...form.scanner, min_quote_volume_24h: v } })
            }
          />
          <NumberField
            label="Макс. watchlist"
            value={form.scanner.max_watchlist}
            min={1}
            max={200}
            step={1}
            onChange={(v) =>
              setForm({ ...form, scanner: { ...form.scanner, max_watchlist: v } })
            }
          />
        </div>
      </section>

      <section className="card">
        <h2 className="mb-3 text-sm font-semibold text-zinc-200">Комісії (bps)</h2>
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-3">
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
        </div>
      </section>

      <div className="flex items-center gap-3">
        <button onClick={() => void save()} disabled={saving} className="btn btn-primary">
          {saving ? 'Збереження...' : 'Зберегти налаштування'}
        </button>
        <span className="text-[10px] text-zinc-600">
          Перемикання на LIVE — у секції «Режим торгівлі»: подвійне підтвердження,
          вимкнено за замовчуванням (LIVE_TRADING_ENABLED=false).
        </span>
      </div>
    </div>
  )
}
