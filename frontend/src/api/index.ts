import { api } from './client'
import type {
  AuthStatus,
  BacktestResultListItem,
  BacktestRunRequest,
  BacktestRunResponse,
  BotSettings,
  BotSettingsResponse,
  ErrorLogItem,
  Health,
  ModeSwitchResponse,
  PortfolioSummary,
  PositionItem,
  ScanItem,
  SignalItem,
  SystemStatus,
  TokenResponse,
  TradeItem,
  UserMe,
} from '../types'

// Public
export const fetchHealth = () => api.get<Health>('/health')

// Auth
export const fetchAuthStatus = () => api.get<AuthStatus>('/auth/status')
export const login = (username: string, password: string) =>
  api.post<TokenResponse>('/auth/login', { username, password })
export const setupAuth = (username: string, password: string) =>
  api.post<TokenResponse>('/auth/setup', { username, password })
export const logout = () => api.post<{ status: string }>('/auth/logout')
export const fetchMe = () => api.get<UserMe>('/auth/me')

// System
export const fetchSystemStatus = () => api.get<SystemStatus>('/system/status')

// Settings
export const fetchBotSettings = () => api.get<BotSettingsResponse>('/settings')
export const saveBotSettings = (settings: BotSettings) =>
  api.put<BotSettingsResponse>('/settings', settings)

// Backtesting
export const runBacktest = (req: BacktestRunRequest) =>
  api.post<BacktestRunResponse>('/backtest/run', req)
export const fetchBacktestResults = () =>
  api.get<{ count: number; items: BacktestResultListItem[] }>('/backtest/results')
export const fetchBacktestResult = (id: number) =>
  api.get<BacktestRunResponse & { strategy: string; start: string; end: string; params: Record<string, unknown> }>(
    `/backtest/results/${id}`,
  )
export const deleteBacktestResult = (id: number) =>
  api.delete<{ status: string; deleted: number }>(`/backtest/results/${id}`)

// Portfolio (PHASE 5)
export const fetchPortfolioSummary = () => api.get<PortfolioSummary>('/portfolio/summary')
export const fetchPortfolioEquity = (limit = 500) =>
  api.get<{ count: number; items: { t: string; total: number; usdt: number; unrealized: number; realized: number; mode: string }[] }>(
    `/portfolio/equity?limit=${limit}`,
  )
export const fetchSignals = (limit = 100, minScore = 0) =>
  api.get<{ count: number; items: SignalItem[] }>(`/signals?limit=${limit}&min_score=${minScore}`)
export const fetchPositions = (status: 'open' | 'closed' | 'all' = 'open', limit = 100) =>
  api.get<{ count: number; items: PositionItem[] }>(`/positions?status=${status}&limit=${limit}`)
export const closePosition = (id: number) =>
  api.post<{ status: string; position: PositionItem }>(`/positions/${id}/close`)
export const fetchTrades = (limit = 100) =>
  api.get<{ count: number; items: TradeItem[] }>(`/trades?limit=${limit}`)

// System / scanner (PHASE 6)
export const fetchErrorLogs = (limit = 30, level: '' | 'ERROR' | 'WARNING' = '') =>
  api.get<{ count: number; items: ErrorLogItem[] }>(
    `/system/errors?limit=${limit}${level ? `&level=${level}` : ''}`,
  )
export const fetchScanLatest = (limit = 50, minScore = 0) =>
  api.get<{ count: number; items: ScanItem[] }>(`/scan/latest?limit=${limit}&min_score=${minScore}`)

// Live trading mode (PHASE 7)
export const switchBotMode = (mode: 'paper' | 'live', confirm = '') =>
  api.post<ModeSwitchResponse>('/bot/mode', { mode, confirm })

// Bot control (start / stop / emergency)
export const startBot = () => api.post<{ status: string; message: string }>('/bot/start')
export const stopBot = () => api.post<{ status: string; message: string }>('/bot/stop')
export const emergencyStop = () => api.post<{ status: string; message: string }>('/bot/emergency')
export const clearEmergencyStop = () => api.post<{ status: string; message: string }>('/bot/emergency-clear')
