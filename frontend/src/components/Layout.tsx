import { NavLink, Outlet } from 'react-router-dom'
import { fetchHealth, fetchSystemStatus } from '../api'
import { usePolling } from '../hooks/usePolling'
import { useAuth } from '../context/AuthContext'

const NAV = [
  { to: '/', label: 'Дашборд', icon: '◆' },
  { to: '/positions', label: 'Позиції', icon: '▤' },
  { to: '/history', label: 'Історія', icon: '≡' },
  { to: '/scanner', label: 'Сканер', icon: '◎' },
  { to: '/backtest', label: 'Бектест', icon: '◂' },
  { to: '/analytics', label: 'Аналітика', icon: '◫' },
  { to: '/settings', label: 'Налаштування', icon: '⚙' },
]

export default function Layout() {
  const { username, logout } = useAuth()
  const health = usePolling(fetchHealth, 15000)
  const system = usePolling(fetchSystemStatus, 10000)

  const backendOk = health.data?.status === 'ok'
  const mode = system.data?.bot.mode ?? null

  return (
    <div className="flex min-h-screen">
      <aside className="flex w-60 shrink-0 flex-col border-r border-zinc-800 bg-zinc-900/40">
        <div className="border-b border-zinc-800 px-5 py-4">
          <div className="font-mono text-sm font-bold tracking-widest text-zinc-100">
            AI SPOT TRADER
          </div>
          <div className="mt-0.5 text-[10px] uppercase tracking-wider text-zinc-600">
            Binance Spot Terminal
          </div>
        </div>
        <nav className="flex-1 space-y-1 p-3">
          {NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === '/'}
              className={({ isActive }) =>
                `flex items-center gap-2 rounded-md px-3 py-2 text-sm transition-colors ${
                  isActive
                    ? 'bg-emerald-600/10 text-emerald-400'
                    : 'text-zinc-400 hover:bg-zinc-800/60 hover:text-zinc-200'
                }`
              }
            >
              <span className="w-4 text-xs text-zinc-600">{item.icon}</span>
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="border-t border-zinc-800 p-4 text-xs text-zinc-500">
          {username && <div className="mb-1 font-mono text-zinc-400">{username}</div>}
          <button onClick={() => void logout()} className="text-rose-400/80 hover:text-rose-400">
            Вийти
          </button>
          <div className="mt-2 text-[10px] text-zinc-700">
            v{system.data?.app_version ?? health.data?.version ?? '—'}
          </div>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center justify-between border-b border-zinc-800 px-6 py-3">
          <div className="flex items-center gap-4 text-xs">
            <span className="flex items-center gap-1.5">
              <span
                className={`h-2 w-2 rounded-full ${backendOk ? 'bg-emerald-500' : 'bg-rose-500'}`}
              />
              <span className="text-zinc-400">Backend {backendOk ? 'online' : 'offline'}</span>
            </span>
            {mode && (
              <span
                className={`rounded border px-1.5 py-0.5 font-mono uppercase ${
                  mode === 'paper'
                    ? 'border-sky-700/50 bg-sky-900/20 text-sky-400'
                    : 'border-rose-700/50 bg-rose-900/20 text-rose-400'
                }`}
              >
                {mode === 'paper' ? 'PAPER' : 'LIVE'}
              </span>
            )}
          </div>
          <div className="font-mono text-xs text-zinc-600">{health.data?.time ?? ''}</div>
        </header>
        <main className="min-w-0 flex-1 overflow-y-auto p-6">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
