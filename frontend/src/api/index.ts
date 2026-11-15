import { api } from './client'
import type {
  AuthStatus,
  BacktestResultListItem,
  BacktestRunRequest,
  BacktestRunResponse,
  BotSettings,
  BotSettingsResponse,
  Health,
  SystemStatus,
  TokenResponse,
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
