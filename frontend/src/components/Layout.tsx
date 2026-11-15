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
          <div className="font-mono text-sm font-bold tracking-wider text-zinc-100">AI SPOT TRADER</div>
          <div className="mt-0.5 text-[10px] uppercase tracking-widest text-zinc-600">Binance Spot Terminal</div>
        </div>
        <nav className="flex-1 space-y-1 px-3 py-4">
          {NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) =>
                `flex items-center gap-2 rounded px-3 py-2 text-sm ${
                  isActive ? 'bg-emerald-500/10 text-emerald-400' : 'text-zinc-400 hover:bg-zinc-800/60 hover:text-zinc-200'
                }`
              }
            >
              <span className="text-xs">{item.icon}</span>
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="space-y-2 border-t border-zinc-800 px-5 py-4 text-xs">
          <div className="flex items-center justify-between">
            <span className="text-zinc-500">{username}</span>
            <button className="text-zinc-500 hover:text-rose-400" onClick={() => void logout()}>
              Вийти
            </button>
          </div>
          <div className="font-mono text-[10px] text-zinc-700">v{system.data?.app_version ?? '…'}</div>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center justify-between border-b border-zinc-800 px-6 py-3 text-xs">
          <div className="flex items-center gap-3">
            <span className={`flex items-center gap-1.5 ${backendOk ? 'text-emerald-400' : 'text-rose-400'}`}>
              <span className={`inline-block h-1.5 w-1.5 rounded-full ${backendOk ? 'bg-emerald-400' : 'bg-rose-400'}`} />
              {backendOk ? 'Backend online' : 'Backend offline'}
            </span>
            {mode && (
              <span
                className={`rounded border px-2 py-0.5 font-mono text-[10px] uppercase tracking-wider ${
                  mode === 'live' ? 'border-rose-800 text-rose-400' : 'border-sky-800 text-sky-400'
                }`}
              >
                {mode.toUpperCase()}
              </span>
            )}
          </div>
          <span className="font-mono text-zinc-600">{new Date().toISOString().slice(0, 16).replace('T', ' ')}</span>
        </header>

        <main className="flex-1 overflow-y-auto px-6 py-6">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
