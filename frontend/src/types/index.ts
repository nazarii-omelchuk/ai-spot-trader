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

// --- Backtesting (PHASE 4) ---

export interface BacktestRunRequest {
  symbol: string
  days: number
  every_n_bars: number
  initial_balance: number
  name: string
}

export interface BacktestMetrics {
  period_start: string
  period_end: string
  initial_balance: number
  final_equity: number
  total_return_pct: number
  buy_hold_return_pct: number
  total_trades: number
  wins: number
  losses: number
  win_rate_pct: number
  profit_factor: number | null
  avg_rr: number | null
  max_drawdown_pct: number
  sharpe: number | null
  bars_analyzed: number
  signals_generated: number
}

export interface BacktestTrade {
  entry_time: string
  exit_time: string
  entry_price: number
  exit_price: number
  quantity: number
  quote_amount: number
  pnl: number
  pnl_pct: number
  reason: string
  stop_loss: number
  take_profit: number
  score: number
}

export interface EquityPoint {
  t: string
  v: number
}

export interface BacktestRunResponse {
  id: number
  name: string
  symbol: string
  created_at: string
  metrics: BacktestMetrics
  trades: BacktestTrade[]
  equity_curve: EquityPoint[]
  params: Record<string, unknown>
}

export interface BacktestResultListItem {
  id: number
  name: string
  symbol: string
  strategy: string
  start: string
  end: string
  metrics: BacktestMetrics
  created_at: string
}
