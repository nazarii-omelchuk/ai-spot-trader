import { Navigate, Outlet } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'

export function Splash() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-zinc-950">
      <div className="animate-pulse font-mono text-sm text-zinc-500">
        AI SPOT TRADER // ініціалізація...
      </div>
    </div>
  )
}

export default function ProtectedRoute() {
  const { phase } = useAuth()
  if (phase === 'loading') return <Splash />
  if (phase !== 'authed') return <Navigate to="/login" replace />
  return <Outlet />
}
