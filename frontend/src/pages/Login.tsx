import { useState, type FormEvent } from 'react'
import { Navigate } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'

export default function Login() {
  const { phase, login, setup } = useAuth()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const isSetup = phase === 'setup'

  if (phase === 'authed') return <Navigate to="/" replace />
  if (phase === 'loading') {
    return (
      <div className="flex min-h-screen items-center justify-center bg-zinc-950">
        <div className="animate-pulse font-mono text-sm text-zinc-500">перевірка доступу...</div>
      </div>
    )
  }

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    if (isSetup && password !== confirm) {
      setError('Паролі не збігаються')
      return
    }
    setBusy(true)
    try {
      if (isSetup) await setup(username.trim(), password)
      else await login(username.trim(), password)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Помилка авторизації')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-zinc-950 p-4">
      <div className="w-full max-w-sm">
        <div className="mb-6 text-center">
          <div className="font-mono text-lg font-bold tracking-widest text-zinc-100">
            AI SPOT TRADER
          </div>
          <div className="mt-1 text-xs text-zinc-500">
            Локальний термінал автоматичної торгівлі Binance Spot
          </div>
        </div>
        <form onSubmit={onSubmit} className="card space-y-4">
          <div>
            <div className="stat-label">{isSetup ? 'Перше налаштування доступу' : 'Вхід'}</div>
            {isSetup && (
              <p className="mt-2 text-xs text-zinc-500">
                Створіть локальний обліковий запис для доступу до дашборду. Пароль зберігається
                лише у вигляді хешу PBKDF2.
              </p>
            )}
          </div>
          <input
            className="input"
            placeholder="Ім'я користувача"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            autoComplete="username"
            required
            minLength={3}
          />
          <input
            className="input"
            type="password"
            placeholder="Пароль (мін. 8 символів)"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete={isSetup ? 'new-password' : 'current-password'}
            required
            minLength={8}
          />
          {isSetup && (
            <input
              className="input"
              type="password"
              placeholder="Підтвердження пароля"
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              autoComplete="new-password"
              required
            />
          )}
          {error && (
            <div className="rounded border border-rose-900/50 bg-rose-950/30 px-3 py-2 text-xs text-rose-400">
              {error}
            </div>
          )}
          <button type="submit" disabled={busy} className="btn btn-primary w-full">
            {busy ? 'Обробка...' : isSetup ? 'Створити доступ' : 'Увійти'}
          </button>
        </form>
      </div>
    </div>
  )
}
