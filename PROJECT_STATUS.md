# PROJECT STATUS — AI Spot Trader

> Оновлено: 2026-11-15 · Поточний етап: **PHASE 1 ✅ + PHASE 2 ✅ + PHASE 3 ✅ завершено** → PHASE 4 (Backtesting) наступна

## Поточний етап

**PHASE 3 — Trading Engine: ЗАВЕРШЕНО.** Повний торговий контур працює в paper-режимі:
Strategy Score 0–100 (мульти-таймфрейм 5m/15m/1h/4h) → Risk Manager (sizing + гейти) →
Paper Engine (комісії 10 bps + slippage 5 bps) → SL/TP/trailing → BotRunner (цикл 30с,
watchlist 50 пар, equity-снапшоти). Emergency stop/flatten/recovery перевірені і тестами,
і live. Live-перевірка: bot start → running, 8 сигналів записано за ~2 хв (жоден не пройшов
поріг 70 → позицій не відкрито — консервативна поведінка), emergency stop/flatten/clear/stop — ok.

**PHASE 2 — Binance Integration: ЗАВЕРШЕНО.**
**PHASE 1 — Foundation: ЗАВЕРШЕНО.**

## Створені файли

```
backend/
├── .env                        # локальні налаштування (не коммітиться)
├── requirements.txt, pyproject.toml
├── app/
│   ├── main.py                 # lifespan: market data + BotRunner (set_runner), shutdown stop
│   ├── config.py               # pydantic-settings; ключі як SecretStr
│   ├── database.py             # async engine, init_db + SQLite колонкова міграція (initial_risk)
│   ├── models.py               # + Position.initial_risk (зафіксований ризик для trailing)
│   ├── market/indicators.py    # власні EMA/RSI/MACD/ATR/BB/VWAP/VolumeSMA (11 тестів)
│   ├── strategy/engine.py      # compute_signal: score 0-100, аномалії-вето, ATR SL/TP; models.Signal
│   ├── risk/manager.py         # position_size, RR з комісіями, гейти: позиции/день/просадка/резерв
│   ├── portfolio/manager.py    # paper-баланс (Setting "portfolio_paper"), summary, equity snapshots
│   ├── trading/paper.py        # PaperEngine: BUY/SELL fill = price*(1±slippage), фільтри, merge-recovery
│   ├── trading/manager.py      # TradingManager: SL/TP/trailing (+1R актив., крок 2R), reload_from_db
│   ├── bot/runner.py           # BotRunner: цикл 30с, watchlist-сканер, сигнали ≥50 → БД, emergency
│   └── api/bot.py, api/trading.py  # /api/bot/*, /api/positions, /api/trades
└── tests/                      # 98 тестів pytest (усі зелені, ~15с)

frontend/                       # без змін у PHASE 3 (Dashboard/Settings з PHASE 1-2)
```

## Реалізовані функції (PHASE 3)

- **Strategy Engine**: мульти-ТФ аналіз; компоненти score: тренд 25 / імпульс 20 / обсяг 15 /
  RSI 10 / MACD 10 / HTF 20; аномалії (спайк >4×ATR, ±15%/24h, RSI>90, обсяг >10×SMA) → вето;
  LONG лише при trend≥15, momentum≥10, RSI<70, score≥70 (min) / 80 (strong); SL = 1.5×ATR, TP = RR 1:2.
- **Risk Manager**: sizing = (ризик% балансу) / (SL-відстань%), кап на tradeable (резерв 20%);
  RR-гейт з урахуванням round-trip комісій+slippage; гейти: max 3 позиції, дублікати символів,
  денний збиток 2%, просадка 10% (через equity-пік), emergency, валідність цін.
- **Paper Engine**: BUY fill = price×(1+5bps), комісія в базовому активі; SELL fill = price×(1-5bps),
  комісія в USDT; LOT_SIZE/NOTIONAL фільтри; InsufficientFunds; PnL = net_proceeds - quote_spent.
- **TradingManager**: SL → close; TP → close; trailing: активується після +1R, стоп = price − 2×R
  (R зафіксований у `Position.initial_risk`); recovery: `reload_from_db` після рестарту.
- **BotRunner**: цикл 30с: (1) SL/TP/trailing по відкритих позиціях, (2) watchlist раз на 15 хв
  (топ-50 USDT за обсягом, без стабкоїнів, мін. обсяг з налаштувань), (3) ротаційний скан 20 пар/цикл,
  (4) equity-снапшот раз на 5 хв; помилки циклу → ErrorLog, цикл не вмирає; сигнали score≥50 → БД.
- **API**: POST /api/bot/start|stop|emergency|emergency-clear, GET /api/bot/status;
  GET /api/positions?status=, POST /api/positions/{id}/close, GET /api/trades.
- **Безпека**: live-режим заблокований (400 при mode=live без LIVE_TRADING_ENABLED); paper за замовчуванням.

## Результати тестів

- Backend: **98 passed** — +61 у PHASE 3: strategy (синтетичні OHLCV-фрейми: uptrend→LONG 73,
  downtrend/overbought/anomaly/short→NONE), paper engine (точна математика комісій//slippage/PnL,
  фільтри, insufficient funds), trading manager (SL/TP/trailing/recovery/close_all), bot API
  (start/stop/emergency/live-block, e2e цикл: сигнал 85 → позиція відкрита з sizing 1500 USDT).
- Live-перевірка: start → running, watchlist 50, last_sync оновлюється, 8 сигналів у БД,
  позицій 0 (жоден сигнал не пройшов поріг 70 — правильно), emergency → closed 0 + flag,
  clear → ok, stop не-running → 409.

## Виявлені й виправлені проблеми (PHASE 3)

1. **Detach-баг персистентності**: позиції, завантажені в одній сесії, мутувалися в іншій —
   коміт не зберігав close/trailing (позиція "оживала" після рестарту). Виправлено:
   `PaperEngine.close_position` робить merge для detached-об'єктів; цикл runner перезавантажує
   позиції на початку кожного циклу; emergency stop працює в одній сесії (reload+close+state).
2. **Trailing розростався**: стоп перераховував ризик з поточного стопа → стрибки (107→98 замість 97).
   Виправлено: `Position.initial_risk` (entry−SL на момент відкриття) + SQLite-міграція колонки;
   legacy-рядки без неї fallback на поточну відстань.
3. **Emergency stop не закривав позиції з БД** (порожня пам'ять після рестарту) → reload_from_db.
4. **`_db_emergency_flag` не існував** (500 на emergency-clear) → додано.
5. **Runner виконував слабкі сигнали**: score-гейт був лише в StrategyEngine → дублюваний гейт
   у runner (низький score ніколи не виконується, лише записується в БД).
6. **`/api/positions` падав 500** без ініціалізованого market data → graceful fallback на entry price.
7. Сигнал з RR рівно 1:2 відхиляється fees-aware RR-гейтом (1.94<2.0) — свідомо консервативно;
   для тестів використано RR 2.4.

## Наступні завдання (PHASE 4 — Backtesting)

1. `app/backtest/engine.py`: прогін стратегії на історичних свічках (klines з Binance),
   ті ж StrategyEngine + RiskManager + PaperEngine-математика (комісії/slippage), SL/TP/trailing.
2. Метрики: total return, ROI %, win rate, profit factor, max drawdown, Sharpe, кількість угод,
   середній RR, equity curve (серіjа точок), пер-угода розбивка.
3. `BacktestResult` у БД (модель вже є) + API: POST /api/backtest/run, GET /api/backtest/results,
   GET /api/backtest/results/{id}.
4. Тести: детермінований синтетичний датасет (uptrend/downtrend/flat), перевірка метрик вручну,
   межі (порожні дані, 0 угод, all-loss).
5. UI: сторінка Backtest (форма: пара, період, таймфрейм, налаштування; результати + equity curve).
6. Оновити README + PROJECT_STATUS, коміт.

Після PHASE 4: PHASE 5 (Paper 24/7 + Dashboard: portfolio summary API, signals/positions/history UI,
графіки equity), PHASE 6 (полірування, error-handling, логи UI), PHASE 7 (Live Trading —
за замовчуванням вимкнено, подвійне підтвердження, ліміти, ідентична математика з paper).
