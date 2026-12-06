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
  binance_online: boolean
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
  name: 'trend_momentum' | 'trend_pullback_v1'
  min_signal_score: number
  strong_signal_score: number
  entry_timeframe: string
  confirm_timeframe: string
  trend_timeframe: string
  regime_timeframe: string
  pullback_lookback_bars: number
  pullback_min_atr: number
  pullback_max_atr: number
  pullback_rsi_max: number
  pullback_rsi_recovery: number
  pullback_stop_atr: number
  pullback_target_buffer_atr: number
  signal_expiry_bars: number
  reentry_cooldown_bars: number
  max_holding_bars: number
  max_entry_chase_atr: number
  max_spread_bps: number
  break_even_trigger_rr: number
  trailing_start_rr: number
  trailing_distance_atr: number
}

export interface ScannerSettings {
  quote_asset: string
  min_quote_volume_24h: number
  max_watchlist: number
}

export interface FeeSettings {
  maker_bps: number
  taker_bps: number
  slippage_bps: number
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

// --- Portfolio / dashboard (PHASE 5) ---

export interface PortfolioSummary {
  mode: string
  usdt_balance: number
  initial_balance: number
  open_positions_value: number
  total_value: number
  unrealized_pnl: number
  realized_pnl: number
  realized_pnl_today: number
  pnl_7d: number
  pnl_30d: number
  roi_pct: number
  drawdown_pct: number
  open_positions: number
  total_trades: number
  win_rate_pct: number | null
  max_drawdown_pct: number | null
}

export interface PortfolioEquityPoint {
  t: string
  total: number
  usdt: number
  unrealized: number
  realized: number
  mode: string
}

export interface SignalItem {
  id: number
  symbol: string
  direction: string
  score: number
  timeframe: string
  mode: string
  status: string
  reason: string | null
  created_at: string
}

export interface PositionItem {
  id: number
  symbol: string
  mode: string
  status: string
  quantity: number
  entry_price: number
  quote_spent: number
  fees_paid: number
  remaining_cost_basis?: number
  realized_pnl?: number
  protection_status?: string
  execution_error?: string | null
  strategy_state?: Record<string, unknown>
  stop_loss: number | null
  take_profit: number | null
  trailing_active: boolean
  reason_open: string | null
  reason_close: string | null
  pnl: number | null
  current_price: number | null
  price_available?: boolean
  unrealized_pnl: number | null
  opened_at: string | null
  closed_at: string | null
}

export interface TradeItem {
  id: number
  position_id: number | null
  symbol: string
  side: string
  order_type: string
  quantity: number
  price: number
  quote_quantity: number
  fee: number
  fee_asset: string
  mode: string
  status: string
  reason: string | null
  executed_at: string | null
}

// --- System / scanner (PHASE 6) ---

export interface ErrorLogItem {
  id: number
  level: string
  source: string
  message: string
  detail: string | null
  created_at: string
}

export interface ScanItem {
  symbol: string
  direction: string
  score: number
  status: string
  reason: string | null
  timeframe: string
  price: number | null
  signal_at: string
  mode?: string
  strategy?: string | null
  phase?: string | null
  strength?: string | null
  candle_time?: string | null
  dip_atr?: number | null
  entry_price?: number | null
  stop_loss?: number | null
  take_profit?: number | null
  net_rr?: number | null
}

// --- Live trading mode (PHASE 7) ---

export interface ModeSwitchResponse {
  mode: string
  status: 'switched' | 'armed' | 'unchanged' | 'confirmation_required'
  message: string
  confirmation_required: boolean
  confirm_phrase: string
}
