import { useEffect, useState } from 'react'
import { fetchBotSettings, saveBotSettings } from '../api'
import { usePolling } from '../hooks/usePolling'
import type { BotSettings } from '../types'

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
          Перемикання на LIVE буде доступне у Phase 7 після явного підтвердження.
        </span>
      </div>
    </div>
  )
}
