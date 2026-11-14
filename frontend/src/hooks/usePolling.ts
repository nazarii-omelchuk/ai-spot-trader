import { useCallback, useEffect, useRef, useState } from 'react'

interface PollingState<T> {
  data: T | null
  error: string | null
  loading: boolean
}

/**
 * Polls an async fetcher on an interval. `intervalMs <= 0` fetches once.
 * Keeps the last successful data on errors so the UI can degrade gracefully.
 */
export function usePolling<T>(fetcher: () => Promise<T>, intervalMs: number, enabled = true) {
  const [state, setState] = useState<PollingState<T>>({ data: null, error: null, loading: true })
  const fetcherRef = useRef(fetcher)
  fetcherRef.current = fetcher
  const [tick, setTick] = useState(0)

  const refresh = useCallback(() => setTick((t) => t + 1), [])

  useEffect(() => {
    if (!enabled) return
    let cancelled = false

    const run = async () => {
      try {
        const data = await fetcherRef.current()
        if (!cancelled) setState({ data, error: null, loading: false })
      } catch (err) {
        if (!cancelled) {
          setState((prev) => ({
            data: prev.data,
            error: err instanceof Error ? err.message : 'Помилка запиту',
            loading: false,
          }))
        }
      }
    }

    void run()
    let id: number | null = null
    if (intervalMs > 0) id = window.setInterval(run, intervalMs)
    return () => {
      cancelled = true
      if (id !== null) window.clearInterval(id)
    }
  }, [intervalMs, enabled, tick])

  return { ...state, refresh }
}
