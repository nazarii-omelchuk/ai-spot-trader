import { useState } from 'react'
import { fetchScanLatest } from '../api'
import { usePolling } from '../hooks/usePolling'
import type { ScanItem } from '../types'

function fmt(v: number | null | undefined, digits = 4): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—'
  // Sub-cent prices (LUNC, PEPE...) need significant digits, not fixed decimals.
  if (v > 0 && Math.abs(v) < 0.01) {
    return v.toLocaleString('uk-UA', { maximumSignificantDigits: 4 })
  }
  return v.toLocaleString('uk-UA', { maximumFractionDigits: digits })
}

function scoreTone(score: number): string {
  if (score >= 80) return 'text-emerald-400'
  if (score >= 70) return 'text-emerald-400/80'
  if (score >= 55) return 'text-amber-400/80'
  return 'text-zinc-500'
}

export default function Scanner() {
  const [minScore, setMinScore] = useState(0)
  const scan = usePolling(async () => (await fetchScanLatest(50, minScore)).items, 30000)
  const items: ScanItem[] = scan.data ?? []

  return (
    <div className="space-y-6">
      <header className="flex items-end justify-between">
        <div>
          <h1 className="text-lg font-semibold text-zinc-100">Сканер</h1>
          <p className="text-xs text-zinc-500">
            Останній сигнальний скоринг по кожній парі з журналу бота (оновлення 30с)
          </p>
        </div>
        <label className="flex items-center gap-2 text-xs text-zinc-500">
          Мін. score
          <input
            type="number"
            className="input w-20"
            min={0}
            max={100}
            value={minScore}
            onChange={(e) => setMinScore(Math.min(100, Math.max(0, e.target.valueAsNumber || 0)))}
          />
        </label>
      </header>

      <div className="card overflow-x-auto">
        <table className="w-full text-left font-mono text-xs">
          <thead className="text-zinc-600">
            <tr className="border-b border-zinc-800">
              <th className="px-3 py-2">Пара</th>
              <th className="px-3 py-2 text-right">Ціна</th>
              <th className="px-3 py-2 text-right">Score</th>
              <th className="px-3 py-2">Напрям</th>
              <th className="px-3 py-2">Статус</th>
              <th className="px-3 py-2">Оцінено</th>
              <th className="px-3 py-2">Причина</th>
            </tr>
          </thead>
          <tbody>
            {scan.loading && (
              <tr>
                <td colSpan={7} className="px-3 py-4 text-center text-zinc-600">
                  завантаження...
                </td>
              </tr>
            )}
            {!scan.loading && items.length === 0 && (
              <tr>
                <td colSpan={7} className="px-3 py-4 text-center text-zinc-600">
                  немає сигналів у журналі — запустіть бота
                </td>
              </tr>
            )}
            {items.map((s) => (
              <tr key={s.symbol} className="border-b border-zinc-900 text-zinc-300">
                <td className="px-3 py-1.5">{s.symbol}</td>
                <td className="px-3 py-1.5 text-right">{fmt(s.price)}</td>
                <td className={`px-3 py-1.5 text-right ${scoreTone(s.score)}`}>{fmt(s.score, 0)}</td>
                <td className="px-3 py-1.5">{s.direction}</td>
                <td className="px-3 py-1.5 text-zinc-500">{s.status}</td>
                <td className="px-3 py-1.5 text-zinc-500">{s.signal_at.slice(5, 16).replace('T', ' ')}</td>
                <td className="max-w-[24rem] truncate px-3 py-1.5 text-zinc-500" title={s.reason ?? ''}>
                  {s.reason ?? '—'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
