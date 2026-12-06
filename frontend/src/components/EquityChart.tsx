import { useId, useState, type KeyboardEvent, type PointerEvent } from 'react'
import type { EquityPoint } from '../types'
import Icon from './Icon'

interface EquityChartProps {
  points: EquityPoint[]
  height?: number
  emptyText?: string
}

function formatValue(value: number) {
  return value.toLocaleString('uk-UA', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

// The API's naive ISO timestamps are UTC, regardless of the browser's timezone.
function parseTimestamp(timestamp: string) {
  return new Date(/(?:Z|[+-]\d{2}:?\d{2})$/i.test(timestamp) ? timestamp : `${timestamp}Z`)
}

function formatTime(timestamp: string, full = false) {
  const date = parseTimestamp(timestamp)
  if (!Number.isFinite(date.getTime())) return timestamp
  return date.toLocaleString(
    'uk-UA',
    full
      ? {
          day: '2-digit',
          month: 'short',
          hour: '2-digit',
          minute: '2-digit',
          timeZone: 'Europe/Kyiv',
        }
      : { day: '2-digit', month: '2-digit', timeZone: 'Europe/Kyiv' },
  )
}

/** Dependency-free equity chart with pointer and keyboard inspection. */
export default function EquityChart({
  points,
  height = 240,
  emptyText = 'Історії балансу поки недостатньо для графіка.',
}: EquityChartProps) {
  const id = useId().replace(/:/g, '')
  const [activeIndex, setActiveIndex] = useState<number | null>(null)
  const [focused, setFocused] = useState(false)
  const validPoints = points.filter((point) => Number.isFinite(point.v))
  const chartHeight = Math.max(height, 120)

  if (validPoints.length < 2) {
    return (
      <div
        className="flex flex-col items-center justify-center rounded-xl border border-dashed border-white/[0.06] px-6 text-center"
        style={{ minHeight: chartHeight }}
      >
        <span className="mb-4 flex h-11 w-11 items-center justify-center rounded-xl bg-white/[0.03] text-zinc-500">
          <Icon name="chart" size={22} />
        </span>
        <p className="max-w-sm text-xs leading-relaxed text-zinc-400">{emptyText}</p>
      </div>
    )
  }

  const W = 800
  const left = 12
  const right = W - 12
  const top = 14
  const bottom = chartHeight - 12
  const values = validPoints.map((point) => point.v)
  const min = Math.min(...values)
  const max = Math.max(...values)
  const padding = (max - min) * 0.15 || Math.max(Math.abs(max) * 0.005, 1)
  const domainMin = min - padding
  const domainMax = max + padding
  const span = domainMax - domainMin
  const times = validPoints.map((point) => parseTimestamp(point.t).getTime())
  const firstTime = times[0]
  const lastTime = times[times.length - 1]
  const useTimeScale =
    lastTime > firstTime &&
    times.every((time, i) => Number.isFinite(time) && (i === 0 || time >= times[i - 1]))
  const coordinates = validPoints.map((point, index) => ({
    x:
      left +
      (useTimeScale
        ? (times[index] - firstTime) / (lastTime - firstTime)
        : index / (validPoints.length - 1)) *
        (right - left),
    y: bottom - ((point.v - domainMin) / span) * (bottom - top),
  }))
  const line = coordinates.map((point) => `${point.x.toFixed(2)},${point.y.toFixed(2)}`).join(' ')
  const color = values[values.length - 1] >= values[0] ? '#c8f36a' : '#fb7185'
  const selectedIndex = activeIndex === null ? null : Math.min(activeIndex, validPoints.length - 1)
  const selected = selectedIndex === null ? null : validPoints[selectedIndex]
  const selectedPosition = selectedIndex === null ? null : coordinates[selectedIndex]
  const ticks = Array.from({ length: 4 }, (_, index) => ({
    value: domainMax - (span * index) / 3,
    y: top + ((bottom - top) * index) / 3,
  }))
  const timeIndices = Array.from(
    new Set([0, Math.floor((validPoints.length - 1) / 2), validPoints.length - 1]),
  )

  const inspectPoint = (event: PointerEvent<SVGSVGElement>) => {
    const bounds = event.currentTarget.getBoundingClientRect()
    const x = ((event.clientX - bounds.left) / bounds.width) * W
    const nearest = coordinates.reduce(
      (best, point, index) =>
        Math.abs(point.x - x) < Math.abs(coordinates[best].x - x) ? index : best,
      0,
    )
    setActiveIndex(nearest)
  }

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
    event.preventDefault()
    if (event.key === 'Home') setActiveIndex(0)
    else if (event.key === 'End') setActiveIndex(validPoints.length - 1)
    else
      setActiveIndex((index) =>
        Math.min(
          validPoints.length - 1,
          Math.max(0, (index ?? validPoints.length - 1) + (event.key === 'ArrowRight' ? 1 : -1)),
        ),
      )
  }

  return (
    <div
      className="rounded-lg outline-none focus-visible:ring-1 focus-visible:ring-[#c8f36a]/60"
      tabIndex={0}
      role="group"
      aria-label="Графік вартості портфеля в USDT"
      aria-describedby={`${id}-instructions`}
      onKeyDown={onKeyDown}
      onFocus={() => {
        setFocused(true)
        setActiveIndex(validPoints.length - 1)
      }}
      onBlur={() => {
        setFocused(false)
        setActiveIndex(null)
      }}
    >
      <p id={`${id}-instructions`} className="sr-only">
        Стрілки вліво та вправо — перегляд значень. Home — перша точка, End — остання.
      </p>
      <div className="mb-2 flex min-h-5 items-center justify-between gap-3 text-[11px]">
        <span className="text-zinc-500">USDT</span>
        <span aria-live="polite" aria-atomic="true" className="text-right text-zinc-400">
          {selected ? (
            <>
              {formatTime(selected.t, true)}{' '}
              <span className="ml-3 font-mono text-zinc-200">{formatValue(selected.v)}</span>
            </>
          ) : (
            <span className="text-zinc-500">Наведіть на графік, щоб переглянути значення</span>
          )}
        </span>
      </div>
      <div className="relative pr-16">
        <svg
          viewBox={`0 0 ${W} ${chartHeight}`}
          className="block w-full"
          style={{ height: chartHeight }}
          preserveAspectRatio="none"
          role="img"
          aria-label={`Вартість портфеля: від ${formatValue(values[0])} до ${formatValue(values[values.length - 1])} USDT. ${validPoints.length} точок.`}
          onPointerMove={inspectPoint}
          onPointerDown={inspectPoint}
          onPointerLeave={(event) => {
            if (!focused && event.pointerType !== 'touch') setActiveIndex(null)
          }}
        >
          <defs>
            <linearGradient id={`${id}-fill`} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={color} stopOpacity="0.17" />
              <stop offset="100%" stopColor={color} stopOpacity="0.005" />
            </linearGradient>
          </defs>
          {ticks.map((tick, index) => (
            <line
              key={index}
              x1={left}
              x2={right}
              y1={tick.y}
              y2={tick.y}
              stroke="#ffffff"
              strokeOpacity="0.065"
              strokeDasharray="3 5"
            />
          ))}
          <polygon
            points={`${left},${bottom} ${line} ${right},${bottom}`}
            fill={`url(#${id}-fill)`}
          />
          <polyline
            points={line}
            fill="none"
            stroke={color}
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
            vectorEffect="non-scaling-stroke"
          />
          {selectedPosition && (
            <g>
              <line
                x1={selectedPosition.x}
                x2={selectedPosition.x}
                y1={top}
                y2={bottom}
                stroke={color}
                strokeOpacity="0.35"
                strokeDasharray="4 4"
              />
              <circle
                cx={selectedPosition.x}
                cy={selectedPosition.y}
                r="5"
                fill="#171a18"
                stroke={color}
                strokeWidth="2"
              />
            </g>
          )}
        </svg>
        <div className="pointer-events-none absolute inset-y-0 right-0 w-14" aria-hidden="true">
          {ticks.map((tick, index) => (
            <span
              key={index}
              className="absolute right-0 -translate-y-1/2 text-[10px] tabular-nums text-zinc-500"
              style={{ top: tick.y }}
            >
              {tick.value.toLocaleString('uk-UA', { maximumFractionDigits: span < 2 ? 2 : 0 })}
            </span>
          ))}
        </div>
      </div>
      <div
        className="mt-2 flex justify-between gap-2 pr-16 text-[10px] tabular-nums text-zinc-500"
        aria-hidden="true"
      >
        {timeIndices.map((index) => (
          <span key={index}>
            {useTimeScale && lastTime - firstTime < 86400000
              ? parseTimestamp(validPoints[index].t).toLocaleTimeString('uk-UA', {
                  hour: '2-digit',
                  minute: '2-digit',
                  timeZone: 'Europe/Kyiv',
                })
              : formatTime(validPoints[index].t)}
          </span>
        ))}
      </div>
    </div>
  )
}
