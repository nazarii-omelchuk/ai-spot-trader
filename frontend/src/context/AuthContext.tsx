import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import * as api from '../api'
import { tokenStore } from '../api/client'
import type { UserMe } from '../types'

type Phase = 'loading' | 'setup' | 'login' | 'authed'

interface AuthContextValue {
  phase: Phase
  username: string | null
  login: (username: string, password: string) => Promise<void>
  setup: (username: string, password: string) => Promise<void>
  logout: () => Promise<void>
}

const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [phase, setPhase] = useState<Phase>('loading')
  const [username, setUsername] = useState<string | null>(null)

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
            await loadMe()
            return
          } catch {
            /* fall through to login */
          }
        }
        setPhase('login')
      } catch {
        if (!cancelled) setPhase('login')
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
  }, [loadMe])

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
    () => ({ phase, username, login, setup, logout }),
    [phase, username, login, setup, logout],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used within AuthProvider')
  return ctx
}
