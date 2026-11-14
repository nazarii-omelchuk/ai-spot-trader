export interface Health {
  status: string
  app: string
  version: string
  time: string
}

export interface BotState {
  status: string
  mode: string
  emergency_stop: boolean
  started_at: string | null
  last_sync_at: string | null
  last_error: string | null
  last_error_at: string | null
}

export interface SystemStatus {
  app_version: string
  uptime_seconds: number
  database: string
  bot: BotState
  binance_configured: boolean
  paper_mode: boolean
  live_trading_enabled: boolean
}

export interface RiskSettings {
  risk_per_trade_pct: number
  max_open_positions: number
  max_daily_loss_pct: number
  max_drawdown_pct: number
  min_risk_reward: number
  usdt_reserve_pct: number
}

export interface StrategySettings {
  name: string
  min_signal_score: number
  strong_signal_score: number
  entry_timeframe: string
  confirm_timeframe: string
  trend_timeframe: string
  regime_timeframe: string
}

export interface ScannerSettings {
  quote_asset: string
  min_quote_volume_24h: number
  max_watchlist: number
}

export interface FeeSettings {
  maker_bps: number
  taker_bps: number
}

export interface BotSettings {
  mode: 'paper' | 'live'
  risk: RiskSettings
  strategy: StrategySettings
  scanner: ScannerSettings
  fees: FeeSettings
}

export interface BotSettingsResponse extends BotSettings {
  updated_at: string | null
}

export interface AuthStatus {
  configured: boolean
  authenticated: boolean
}

export interface TokenResponse {
  token: string
  expires_at: string
}

export interface UserMe {
  username: string
  created_at: string
}
