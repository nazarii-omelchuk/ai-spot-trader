import type { EquityPoint } from '../types'

interface EquityChartProps {
  points: EquityPoint[]
  height?: number
  emptyText?: string
}

/** Minimal SVG line chart for a value series (used by Backtest and Dashboard). */
export default function EquityChart({ points, height = 180, emptyText = 'недостатньо точок для графіка' }: EquityChartProps) {
  if (points.length < 2) {
    return <div className="text-xs text-zinc-600">{emptyText}</div>
  }
  const values = points.map((p) => p.v)
  const min = Math.min(...values)
  const max = Math.max(...values)
  const span = max - min || 1
  const W = 800
  const H = height
  const coords = points.map((p, i) => {
    const x = (i / (points.length - 1)) * W
    const y = H - ((p.v - min) / span) * (H - 10) - 5
    return `${x.toFixed(1)},${y.toFixed(1)}`
  })
  const last = values[values.length - 1]
  const first = values[0]
  const stroke = last >= first ? '#34d399' : '#fb7185'
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" style={{ height }} preserveAspectRatio="none">
      <polyline points={coords.join(' ')} fill="none" stroke={stroke} strokeWidth="2" />
    </svg>
  )
}
