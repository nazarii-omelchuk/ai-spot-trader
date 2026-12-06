import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'
import * as api from '../api'
import { ApiError, tokenStore } from '../api/client'
import type { UserMe } from '../types'

type Phase = 'loading' | 'setup' | 'login' | 'authed' | 'error'

interface AuthContextValue {
  phase: Phase
  username: string | null
  authError: string | null
  retryAuthStatus: () => void
  login: (username: string, password: string) => Promise<void>
  setup: (username: string, password: string) => Promise<void>
  logout: () => Promise<void>
}

const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [phase, setPhase] = useState<Phase>('loading')
  const [username, setUsername] = useState<string | null>(null)
  const [authError, setAuthError] = useState<string | null>(null)
  const [statusAttempt, setStatusAttempt] = useState(0)
  const retryAuthStatus = useCallback(() => {
    setAuthError(null)
    setPhase('loading')
    setStatusAttempt((attempt) => attempt + 1)
  }, [])

  const loadMe = useCallback(async () => {
    const me: UserMe = await api.fetchMe()
    setUsername(me.username)
    setPhase('authed')
  }, [])

  useEffect(() => {
    let cancelled = false
    void (async () => {
      try {
        const status = await api.fetchAuthStatus()
        if (cancelled) return
        if (!status.configured) {
          setPhase('setup')
          return
        }
        if (status.authenticated && tokenStore.get()) {
          try {
            const me = await api.fetchMe()
            if (cancelled) return
            setUsername(me.username)
            setPhase('authed')
            return
          } catch (err) {
            if (!(err instanceof ApiError) || err.status !== 401) throw err
          }
        }
        if (!cancelled) setPhase('login')
      } catch (err) {
        if (!cancelled) {
          setAuthError(err instanceof Error ? err.message : 'Помилка з’єднання із сервером')
          setPhase('error')
        }
      }
    })()

    const onUnauthorized = () => {
      setUsername(null)
      setPhase('login')
    }
    window.addEventListener('ast:unauthorized', onUnauthorized)
    return () => {
      cancelled = true
      window.removeEventListener('ast:unauthorized', onUnauthorized)
    }
  }, [statusAttempt])

  const login = useCallback(
    async (user: string, pass: string) => {
      const res = await api.login(user, pass)
      tokenStore.set(res.token)
      await loadMe()
    },
    [loadMe],
  )

  const setup = useCallback(
    async (user: string, pass: string) => {
      const res = await api.setupAuth(user, pass)
      tokenStore.set(res.token)
      await loadMe()
    },
    [loadMe],
  )

  const logout = useCallback(async () => {
    try {
      await api.logout()
    } catch {
      /* ignore network errors on logout */
    }
    tokenStore.clear()
    setUsername(null)
    setPhase('login')
  }, [])

  const value = useMemo(
    () => ({ phase, username, authError, retryAuthStatus, login, setup, logout }),
    [phase, username, authError, retryAuthStatus, login, setup, logout],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used within AuthProvider')
  return ctx
}
