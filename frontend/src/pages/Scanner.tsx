import { useEffect, useState } from 'react'
import { fetchScanLatest } from '../api'
import { usePolling } from '../hooks/usePolling'
import type { ScanItem } from '../types'
import { formatDateTime, statusLabel } from '../utils/format'

function fmt(v: number | null | undefined, digits = 4): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—'
  // Sub-cent prices (LUNC, PEPE...) need significant digits, not fixed decimals.
  if (v > 0 && Math.abs(v) < 0.01) {
    return v.toLocaleString('uk-UA', { maximumSignificantDigits: 4 })
  }
  return v.toLocaleString('uk-UA', { maximumFractionDigits: digits })
}

function scoreTone(score: number, strength?: string | null): string {
  if (strength === 'strong') return 'text-emerald-400'
  if (strength === 'standard') return 'text-emerald-400/80'
  if (strength === 'weak') return 'text-zinc-500'
  if (score >= 80) return 'text-emerald-400'
  if (score >= 70) return 'text-emerald-400/80'
  if (score >= 55) return 'text-amber-400/80'
  return 'text-zinc-500'
}

const phaseLabels: Record<string, string> = {
  waiting: 'Очікування',
  regime: 'Перевірка тренду',
  pullback: 'Відкат',
  confirmation: 'Очікування відскоку',
  confirmed: 'Відскок підтверджено',
  ready: 'Готовий до перевірки ризику',
  rejected: 'Пропуск',
  expired: 'Строк дії минув',
  cooldown: 'Пауза після виходу',
  watching: 'Очікування відновлення',
  blocked: 'Вхід заблоковано',
  executed: 'Позицію відкрито',
}

export default function Scanner() {
  const [minScore, setMinScore] = useState(0)
  const [query, setQuery] = useState('')
  const scan = usePolling(async () => (await fetchScanLatest(50, minScore)).items, 30000)
  const items: ScanItem[] = (scan.data ?? []).filter(
    (item) =>
      item.symbol.toLowerCase().includes(query.trim().toLowerCase()) && item.score >= minScore,
  )
  const refresh = scan.refresh
  useEffect(() => {
    refresh()
  }, [minScore, refresh])

  return (
    <div className="space-y-6">
      <header className="page-header">
        <div>
          <div className="page-eyebrow">Огляд ринку</div>
          <h1 className="page-title">Сканер сигналів</h1>
          <p className="page-description">
            Знаходьте торгові пари та оцінюйте силу останніх сигналів.
          </p>
        </div>
        <button className="btn btn-ghost" onClick={scan.refresh}>
          Оновити дані
        </button>
      </header>

      {scan.error && (
        <div className="feedback-error" role="alert">
          {scan.error}
          {scan.data && ' · Показано останні отримані дані.'}
        </div>
      )}

      <p className="max-w-4xl text-sm leading-relaxed text-zinc-400">
        «Купівля» означає сигнал стратегії. Статус «Виконано» з’являється після відкриття позиції;
        «Сформовано» ще не означає угоду. Причина показує, що підтверджено або чому бот пропустив
        вхід.
      </p>

      <section className="card">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <label className="block w-full sm:max-w-xs sm:flex-1">
            <span className="stat-label">Пошук торгової пари</span>
            <input
              className="input mt-2"
              type="search"
              placeholder="Наприклад, BTC або ETH"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </label>
          <label className="block w-36">
            <span className="stat-label">Мін. оцінка / 100</span>
            <input
              type="number"
              className="input mt-2"
              min={0}
              max={100}
              value={minScore}
              onChange={(e) => setMinScore(Math.min(100, Math.max(0, e.target.valueAsNumber || 0)))}
            />
          </label>
        </div>
        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-zinc-800 pt-4 text-xs text-zinc-400">
          <span>
            {scan.data ? `${items.length} пар за вашим фільтром` : 'Очікуємо дані сканера'}
          </span>
          <span>Оновлення кожні 30 с · останні 50 сигналів</span>
        </div>
      </section>

      <div className="card overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="text-zinc-400">
            <tr className="border-b border-zinc-800">
              <th className="px-3 py-2">Пара</th>
              <th className="px-3 py-2 text-right">Ціна</th>
              <th className="px-3 py-2 text-right">Сила сигналу</th>
              <th className="px-3 py-2">Напрям</th>
              <th className="px-3 py-2">Статус</th>
              <th className="px-3 py-2">Оцінено · Київ</th>
              <th className="px-3 py-2">Сценарій та причина</th>
            </tr>
          </thead>
          <tbody>
            {scan.loading && (
              <tr>
                <td colSpan={7} className="empty-state">
                  Завантажуємо сигнали…
                </td>
              </tr>
            )}
            {!scan.loading && !scan.error && items.length === 0 && (
              <tr>
                <td colSpan={7} className="empty-state">
                  {query || minScore
                    ? 'Пар за цими фільтрами немає. Спробуйте інший запит або нижчу оцінку.'
                    : 'Сигнали з’являться після запуску бота на сторінці огляду.'}
                </td>
              </tr>
            )}
            {items.map((s) => (
              <tr key={s.symbol} className="border-b border-zinc-900 text-zinc-300">
                <td className="px-3 py-3 font-semibold text-zinc-100">
                  {s.symbol}
                  <div className="mt-1 text-xs font-normal text-zinc-500">
                    {s.mode?.toUpperCase()} · {s.timeframe}
                  </div>
                </td>
                <td className="px-3 py-3 text-right font-mono">{fmt(s.price)}</td>
                <td className={`px-3 py-3 text-right font-mono ${scoreTone(s.score, s.strength)}`}>
                  <div className="ml-auto w-24">
                    <span>
                      {fmt(s.score, 0)}
                      <span className="text-zinc-500"> / 100</span>
                    </span>
                    <div className="mt-1.5 h-1 rounded-full bg-zinc-800">
                      <div
                        className="h-1 rounded-full bg-current"
                        style={{
                          width: `${Math.min(100, Math.max(0, s.score))}%`,
                        }}
                      />
                    </div>
                  </div>
                </td>
                <td className="px-3 py-1.5">
                  {s.direction.toLowerCase() === 'long'
                    ? 'Купівля'
                    : ['neutral', 'none'].includes(s.direction.toLowerCase())
                      ? 'Нейтральний'
                      : s.direction}
                </td>
                <td className="px-3 py-1.5 text-zinc-500">{statusLabel(s.status)}</td>
                <td className="px-3 py-1.5 text-zinc-500">{formatDateTime(s.signal_at)}</td>
                <td
                  className="min-w-64 max-w-[30rem] px-3 py-3 text-zinc-400"
                  title={s.reason ?? ''}
                >
                  {s.strategy && (
                    <div className="mb-1 font-medium text-zinc-200">
                      {s.strategy === 'trend_pullback_v1'
                        ? 'Купівля на відкаті'
                        : 'Тренд та імпульс'}
                      {s.phase && ` · ${phaseLabels[s.phase] ?? s.phase}`}
                    </div>
                  )}
                  <p className="text-xs leading-relaxed">{s.reason ?? '—'}</p>
                  {(s.stop_loss != null || s.take_profit != null) && (
                    <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 font-mono text-xs text-zinc-300">
                      <span>Вхід {fmt(s.entry_price)}</span>
                      <span>SL {fmt(s.stop_loss)}</span>
                      <span>TP {fmt(s.take_profit)}</span>
                      <span>Чистий R/R {fmt(s.net_rr, 2)}</span>
                      {s.dip_atr != null && <span>Відкат {fmt(s.dip_atr, 2)} ATR</span>}
                    </div>
                  )}
                  {s.candle_time && (
                    <div className="mt-1 text-xs text-zinc-500">
                      Свічка · {formatDateTime(s.candle_time)}
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
