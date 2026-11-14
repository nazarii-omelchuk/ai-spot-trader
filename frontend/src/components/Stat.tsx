import type { ReactNode } from 'react'

interface StatProps {
  label: string
  value: ReactNode
  sub?: string
  tone?: 'up' | 'down' | 'neutral'
}

const TONE_CLASS: Record<NonNullable<StatProps['tone']>, string> = {
  up: 'text-emerald-400',
  down: 'text-rose-400',
  neutral: 'text-zinc-100',
}

export function Stat({ label, value, sub, tone = 'neutral' }: StatProps) {
  return (
    <div className="card">
      <div className="stat-label">{label}</div>
      <div className={`stat-value mt-1 ${TONE_CLASS[tone]}`}>{value}</div>
      {sub !== undefined && <div className="mt-1 text-[10px] text-zinc-600">{sub}</div>}
    </div>
  )
}

export default Stat
