# PROJECT STATUS — AI Spot Trader

> Оновлено: 2026-11-15 · Поточний етап: **PHASE 1 ✅ + PHASE 2 ✅ + PHASE 3 ✅ + PHASE 4 ✅ завершено** → PHASE 5 (Paper 24/7 + Dashboard) наступна

## Поточний етап

**PHASE 4 — Backtesting: ЗАВЕРШЕНО.** Walk-forward рушій на реальних 5m-свічках Binance:
рішення на закритті бару, fill на відкритті наступного (без lookahead), SL перемагає TP
в одному барі (песимістично), ті ж `compute_signal` + `RiskManager.position_size` +
комісії/slippage, що й у live. Результати зберігаються в БД разом із повним payload
(trades + equity curve). Live-верифікація: BTCUSDT 14 днів (buy-hold −21.2%) →
ROI −1.6%, max DD 1.6%, 8 угод, PF 0.08 — гейти ризику стримали збитки в даунтренді.
UI /backtest перевірено в браузері: форма, список прогонів, метрики, equity-графік,
таблиця угод.

**PHASE 3 — Trading Engine: ЗАВЕРШЕНО.**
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
│   ├── market/universe.py      # спільний фільтр стабкоїнів (runner/api/market/main)
│   ├── strategy/engine.py      # compute_signal: score 0-100, аномалії-вето, ATR SL/TP; models.Signal
│   ├── risk/manager.py         # position_size, RR з комісіями, гейти: позиции/день/просадка/резерв
│   ├── portfolio/manager.py    # paper-баланс (Setting "portfolio_paper"), summary, equity snapshots
│   ├── trading/paper.py        # PaperEngine: BUY/SELL fill = price*(1±slippage), фільтри, merge-recovery
│   ├── trading/manager.py      # TradingManager: SL/TP/trailing (+1R актив., крок 2R), reload_from_db
│   ├── bot/runner.py           # BotRunner: цикл 30с, watchlist-сканер, сигнали ≥50 → БД, emergency
│   ├── backtest/engine.py      # walk-forward: resample 15m/1h/4h, gates, метрики, equity curve
│   ├── backtest/service.py     # fetch_5m_history (пагінація по 1000) + run_and_save (BacktestResult)
│   └── api/bot.py, trading.py, backtest.py  # /api/bot/*, /api/positions, /api/trades, /api/backtest/*
└── tests/                      # 113 тестів pytest (усі зелені, ~1 хв)

frontend/
├── src/pages/Backtest.tsx      # форма прогону, список результатів, метрики, SVG equity, угоди
└── src/api, types              # backtest-ендпоінти + типи; api.delete у client.ts
```

## Реалізовані функції (PHASE 4)

- **Backtest Engine** (`app/backtest/engine.py`): вхід — один 5m OHLCV-фрейм; 15m/1h/4h
  ресемплляться всередині (`resample_ohlcv`, label = час відкриття бару). Walk-forward:
  рішення на закритті бару t, fill на відкритті t+1 (без lookahead); SL/TP по high/low
  кожного бару, при обох у одному барі SL перемагає (песимістично); геп через стоп →
  fill = min(open, SL). Trailing як у live: активується після +1R, стоп = close − 2R
  (R зафіксований). Гейти ризику на єдиній equity-лінії: денний збиток 2%, просадка 10%,
  одна позиція одночасно. Комісія taker_bps + slippage 5 bps з обох сторін.
- **Метрики**: ROI %, buy-hold %, кількість угод (wins/losses), win rate, profit factor,
  avg RR (реалізований), max drawdown, Sharpe (анюйтезований на 5m барах), equity curve
  (≤500 точок), повний список угод з причинами виходу.
- **API**: `POST /api/backtest/run` (symbol, days 1–90, every_n_bars 1–60 (дефолт 10 ≈
  частота live-скану), initial_balance, name), `GET /api/backtest/results` (заголовки
  без важкого payload), `GET /api/backtest/results/{id}` (повний payload: trades +
  equity), `DELETE /api/backtest/results/{id}`.
- **UI /backtest**: форма прогону (пара/дні/N/баланс/назва), таблиця результатів з
  відкриттям/видаленням, картки метрик, SVG-крива балансу, таблиця угод.
- **Universe refactor**: спільний `app/market/universe.py` (STABLE_BASES + is_stable_quote)
  замість дубльованих списків у runner.py, api/market.py, main.py; стартовий WS-watchlist
  більше не включає стабкоїни (USDC/USD1/RWUSD/BFUSD тощо).

## Результати тестів (PHASE 4)

- Backend: **113 passed** (98 з PHASE 3 + 15 нових): engine 10 (resample-агрегація,
  uptrend → прибуткові угоди, no-lookahead fill = open×(1+slip) на наступному барі,
  точна математика TP/SL виходів, downtrend → 0 або лише збиткові, консистентність
  метрик, insufficient data, cap equity curve, flat → 0 угод) + API 5 (persist +
  list-strip/detail-payload, 503 без market data, валідація 422, порожній список, 404).
- Live: BTCUSDT 14 днів → 6312 барів (7 пагінованих fetch-ів), ROI −1.59% проти
  buy-hold −21.06%, 8 угод, max DD 1.59%; результат id=3 у БД; detail ендпоінт
  повертає 8 угод + 488 точок equity. Спам «insufficient candle data» у ранніх барах
  усунутий шорт-катом по довжинах зрізаних вікон (0 warnings).

## Виявлені й виправлені проблеми (PHASE 4)

1. **Lookahead-спам і марні evals**: шорт-кат перевіряв довжини повних фреймів, а не
   зрізаних вікон → ~90 марних compute_signal на ранніх барах + warning-спам у live.
   Виправлено: зрізи будуються спочатку, гейт `min(len(15m), len(1h), len(4h)) >= 50`.
2. **pnl_today не оновлювався** у першій чернетці двигуна → денний гейт не працював.
   Виправлено: `_close_position` повертає (usdt, pnl), гейт бачить збиток дня.
3. **Reopen результату показував порожні trades/equity**: у БД зберігалися лише
   заголовні метрики. Виправлено: повний payload у рядку BacktestResult; detail
   ендпоінт повертає його, list ендпоінт strips trades/equity_curve.
4. **Стабкоїни у watchlist** (USDCUSDT, USD1USDT, RWUSDUSDT, BFUSDUSDT тощо) — списки
   дублювалися й розсинхронізувалися. Винесено в `market/universe.py`, розширено.
5. `compute_signal` ≈ 33.7 ms/eval (константний pandas-overhead ~8 ms/ТФ) → дефолт
   API every_n_bars=10 задокументовано як «≈ частота live-скану»; N=1 на 90 днів
   повільний (попередження в UI).

## Наступні завдання (PHASE 5 — Paper 24/7 + Dashboard)

1. `GET /api/portfolio/summary` (зараз 404): баланс, equity (баланс + відкриті позиції),
   unrealized PnL, денний PnL, статистика угод, останні equity-снапшоти.
2. Dashboard: реальні дані замість скелета — статус бота, portfolio summary,
   останні сигнали/позиції; графік equity-снапшотів.
3. Positions/History/Analytics сторінки: реальні таблиці з /api/positions, /api/trades.
4. Тривалий paper-прогін: бот працює годинами (перевірка memory/stability, помилки циклу
   → ErrorLog, відновлення після рестарту процесу).
5. Оновити README + PROJECT_STATUS, коміт.

Після PHASE 5: PHASE 6 (полірування Dashboard, error-логи UI, сканер-деталі), PHASE 7
(Live Trading — за замовчуванням вимкнено, подвійне підтвердження, ліміти).
