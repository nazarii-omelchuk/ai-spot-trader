import { useState, type FormEvent } from 'react'
import { Navigate } from 'react-router-dom'
import Icon from '../components/Icon'
import { useAuth } from '../context/AuthContext'

function Brand() {
  return (
    <div className="flex items-center gap-3">
      <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-[#c8f36a] text-[#101211]">
        <Icon name="activity" size={24} />
      </span>
      <div>
        <div className="text-base font-semibold tracking-tight text-zinc-100">
          AI Spot Trader<span className="text-[#c8f36a]">.</span>
        </div>
        <div className="mt-0.5 text-[10px] uppercase tracking-[0.2em] text-zinc-500">
          Binance Spot Terminal
        </div>
      </div>
    </div>
  )
}

export default function Login() {
  const { phase, authError, retryAuthStatus, login, setup } = useAuth()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const isSetup = phase === 'setup'

  if (phase === 'authed') return <Navigate to="/" replace />
  if (phase === 'loading') {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-6 bg-[#101211] p-6">
        <Brand />
        <p role="status" className="animate-pulse text-sm text-zinc-400">
          Перевіряємо доступ до термінала…
        </p>
      </div>
    )
  }

  if (phase === 'error') {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#101211] px-6 py-12">
        <div className="w-full max-w-md">
          <Brand />
          <section className="card mt-8 space-y-4">
            <h1 className="text-xl font-semibold">Не вдалося перевірити доступ</h1>
            <p className="text-sm leading-relaxed text-zinc-400">
              Переконайтеся, що backend запущений, і повторіть перевірку. Після з’єднання з’явиться
              форма входу або реєстрації локального акаунта.
            </p>
            <p className="feedback-error break-words" role="alert">
              {authError}
            </p>
            <button type="button" className="btn btn-primary w-full" onClick={retryAuthStatus}>
              <Icon name="refresh" size={16} />
              Повторити перевірку
            </button>
          </section>
        </div>
      </main>
    )
  }

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    if (username.trim().length < 3) {
      setError('Ім’я користувача має містити щонайменше 3 символи.')
      return
    }
    if (isSetup && password !== confirm) {
      setError('Паролі не збігаються. Перевірте підтвердження пароля.')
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
    <div className="min-h-screen bg-[#101211] text-zinc-100 lg:grid lg:grid-cols-[1.1fr_1fr]">
      <aside className="relative hidden min-h-screen flex-col justify-between overflow-hidden border-r border-white/[0.06] bg-[#171a18] px-12 py-10 lg:flex xl:px-16">
        <Brand />
        <div className="relative my-14 max-w-xl">
          <div className="mb-6 flex items-center gap-2 text-xs font-medium tracking-wide text-[#c8f36a]">
            <span className="h-1.5 w-1.5 rounded-full bg-[#c8f36a]" />
            ВАШ ПРОСТІР ДЛЯ ТОРГІВЛІ
          </div>
          <h1 className="text-5xl font-medium leading-[1.13] tracking-[-0.045em] xl:text-6xl">
            Менше шуму.
            <br />
            <span className="text-[#c8f36a]">Більше контролю.</span>
          </h1>
          <p className="mt-6 max-w-sm text-base leading-relaxed text-zinc-400">
            Портфель, торгові сигнали та ризики — в одному продуманому інтерфейсі.
          </p>

          <div className="relative mt-12 rounded-2xl border border-white/[0.07] bg-[#101211]/60 p-6">
            <div className="flex items-center justify-between text-xs text-zinc-400">
              <span className="flex items-center gap-2">
                <Icon name="chart" size={16} /> Огляд портфеля
              </span>
              <span className="text-[10px] text-zinc-500">Ілюстрація інтерфейсу</span>
            </div>
            <svg viewBox="0 0 440 145" className="mt-6 w-full" fill="none" aria-hidden="true">
              <defs>
                <linearGradient id="login-chart-fill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#c8f36a" stopOpacity=".18" />
                  <stop offset="100%" stopColor="#c8f36a" stopOpacity="0" />
                </linearGradient>
              </defs>
              {[35, 75, 115].map((y) => (
                <path
                  key={y}
                  d={`M0 ${y}H440`}
                  stroke="white"
                  strokeOpacity=".06"
                  strokeDasharray="3 5"
                />
              ))}
              <path
                d="M0 105L28 98L46 108L72 87L96 93L122 70L147 81L172 61L196 68L221 46L243 56L268 37L289 47L314 29L338 40L365 18L390 28L415 13L440 20V145H0Z"
                fill="url(#login-chart-fill)"
              />
              <path
                d="M0 105L28 98L46 108L72 87L96 93L122 70L147 81L172 61L196 68L221 46L243 56L268 37L289 47L314 29L338 40L365 18L390 28L415 13L440 20"
                stroke="#c8f36a"
                strokeWidth="2.5"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
            <div className="mt-3 flex items-center gap-4 border-t border-white/[0.06] pt-4 text-[11px] text-zinc-400">
              <span className="flex items-center gap-1.5">
                <Icon name="scan" size={14} /> Аналіз ринку
              </span>
              <span className="flex items-center gap-1.5">
                <Icon name="shield" size={14} /> Контроль ризиків
              </span>
              <span className="ml-auto flex items-center gap-1.5 text-[#c8f36a]">
                <Icon name="layers" size={14} /> Paper & Live
              </span>
            </div>
          </div>
        </div>
        <p className="flex items-center gap-2 text-xs text-zinc-500">
          <Icon name="shield" size={15} /> Локальний доступ до вашого торгового термінала
        </p>
      </aside>

      <main className="flex min-h-screen flex-col px-6 py-8 sm:px-12">
        <div className="lg:hidden">
          <Brand />
        </div>
        <div className="m-auto w-full max-w-[380px] py-16">
          <span className="mb-7 inline-flex h-12 w-12 items-center justify-center rounded-2xl border border-[#c8f36a]/15 bg-[#c8f36a]/[0.06] text-[#c8f36a]">
            <Icon name={isSetup ? 'shield' : 'arrow-up-right'} size={23} />
          </span>
          <p className="mb-3 text-[11px] font-medium uppercase tracking-[0.18em] text-zinc-500">
            {isSetup ? 'Почнімо з головного' : 'Ваш торговий простір'}
          </p>
          <h1 className="text-3xl font-medium tracking-tight sm:text-4xl">
            {isSetup ? 'Створіть акаунт' : 'З поверненням'}
          </h1>
          <p className="mt-4 text-sm leading-relaxed text-zinc-400">
            {isSetup
              ? 'Налаштуйте локальний обліковий запис, щоб перейти до вашого термінала.'
              : 'Увійдіть, щоб переглянути портфель і керувати торговим ботом.'}
          </p>

          {!isSetup && (
            <p className="mt-5 rounded-xl border border-[#c8f36a]/15 bg-[#c8f36a]/[0.04] px-4 py-3 text-xs leading-relaxed text-zinc-400">
              Локальний акаунт уже створено. Увійдіть з його ім’ям і паролем. Цей термінал підтримує
              одного користувача, тому реєстрація доступна лише під час першого налаштування.
            </p>
          )}

          <form onSubmit={onSubmit} className="mt-9 space-y-5" aria-busy={busy}>
            <label className="block">
              <span className="mb-2 block text-xs font-medium text-zinc-300">Ім’я користувача</span>
              <input
                className="input !py-3"
                placeholder="Введіть ім’я користувача"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                autoComplete="username"
                autoCapitalize="none"
                spellCheck={false}
                disabled={busy}
                required
                minLength={3}
              />
            </label>
            <div>
              <label
                htmlFor="login-password"
                className="mb-2 block text-xs font-medium text-zinc-300"
              >
                Пароль
              </label>
              <div className="relative">
                <input
                  id="login-password"
                  className="input !py-3 !pr-12"
                  type={showPassword ? 'text' : 'password'}
                  placeholder={isSetup ? 'Щонайменше 8 символів' : 'Введіть пароль'}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete={isSetup ? 'new-password' : 'current-password'}
                  disabled={busy}
                  required
                  minLength={isSetup ? 8 : 1}
                />
                <button
                  type="button"
                  className="absolute inset-y-0 right-0 flex w-12 items-center justify-center rounded-r-lg text-zinc-500 transition-colors hover:text-zinc-200"
                  onClick={() => setShowPassword((shown) => !shown)}
                  aria-label={showPassword ? 'Приховати пароль' : 'Показати пароль'}
                  aria-pressed={showPassword}
                >
                  <Icon name={showPassword ? 'eye-off' : 'eye'} size={18} />
                </button>
              </div>
            </div>
            {isSetup && (
              <label className="block">
                <span className="mb-2 block text-xs font-medium text-zinc-300">
                  Повторіть пароль
                </span>
                <input
                  className="input !py-3"
                  type={showPassword ? 'text' : 'password'}
                  placeholder="Введіть пароль ще раз"
                  value={confirm}
                  onChange={(e) => setConfirm(e.target.value)}
                  autoComplete="new-password"
                  disabled={busy}
                  required
                />
              </label>
            )}
            {error && (
              <div
                role="alert"
                className="rounded-xl border border-rose-400/20 bg-rose-400/5 px-4 py-3 text-xs leading-relaxed text-rose-300"
              >
                {error}
              </div>
            )}
            <button
              type="submit"
              disabled={busy}
              className="btn btn-primary !mt-7 w-full gap-2 !py-3"
            >
              {busy ? 'Зачекайте…' : isSetup ? 'Зареєструватися' : 'Увійти в термінал'}
              {!busy && <Icon name="arrow-right" size={17} />}
            </button>
          </form>
          <p className="mt-7 flex items-start justify-center gap-2 text-center text-[11px] leading-relaxed text-zinc-500">
            <Icon name="shield" size={14} />
            <span>
              Доступ лише до вашого локального термінала.
              <br />
              API-ключі не потрібні для Paper Trading.
            </span>
          </p>
        </div>
        <p className="text-center text-[10px] tracking-wide text-zinc-600">
          AI SPOT TRADER · BINANCE SPOT
        </p>
      </main>
    </div>
  )
}
