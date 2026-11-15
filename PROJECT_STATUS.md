# PROJECT STATUS — AI Spot Trader

> Оновлено: 2026-11-15 · Поточний етап: **PHASE 1–6 ✅ завершено** → PHASE 7 (Live Trading, вимкнено за замовчуванням) наступна

## Поточний етап

**PHASE 6 — Error journal + Scanner: ЗАВЕРШЕНО.** `GET /api/system/errors` (журнал
ErrorLog з фільтром за рівнем) та `GET /api/scan/latest` (останній сигнальний скоринг
по кожній парі з журналу + жива ціна). Сторінка /scanner з фільтром «мін. score» і
тонуванням score; на Dashboard додано секцію «Журнал помилок» з чистим станом
(«помилок немає — система працює чисто»). Live-верифікація: сканер показує реальні
оцінки (DODOUSDT score 80 generated — RR-гейт 1.75<2.0 коректно заблокував вхід),
0 консольних помилок. Тести: **120 passed**.

**PHASE 5 — Paper 24/7 + Dashboard: ЗАВЕРШЕНО.**
**PHASE 4 — Backtesting: ЗАВЕРШЕНО.**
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

## Реалізовані функції (PHASE 5)

- **Portfolio API** (`app/api/portfolio.py`): `GET /api/portfolio/summary` — повна
  вартість (USDT + відкриті позиції), unrealized/realized PnL (сьогодні/7д/30д),
  ROI %, просадка від піка equity-снапшотів, win rate; ціни відкритих позицій —
  з market data з fallback на entry (не падає без Binance). `GET /api/portfolio/equity`
  — снапшоти (нові → старі reversal, limit 10–2000).
- **Signals journal** (`app/api/signals.py`): `GET /api/signals?limit=&min_score=&symbol=`
  — усі оцінені сигнали (включно з відхиленими) для аналітики.
- **Dashboard**: статус-картки (бот/режим/uptime/БД/Binance API/угоди), портфель-секція
  з живими даними, equity-графік, останні 8 сигналів, стан системи (emergency/sync/помилка).
- **Positions**: tabs відкриті/закриті/всі, SL/TP, unrealized PnL для відкритих,
  realized для закритих, кнопка «закрити» (POST /api/positions/{id}/close).
- **History**: журнал виконаних BUY/SELL ордерів з комісіями й причинами.
- **Analytics**: агрегати портфеля (ROI, PnL 7д/30д, win rate, DD), велика equity-крива,
  активність за днями (bar-діаграма SELL-угод).
- **Спільний компонент** `EquityChart.tsx` — SVG-лінія, використовується Dashboard,
  Analytics і Backtest (зелена/червона залежно від результату).

## Результати тестів (PHASE 5)

- Backend: **118 passed** (+5): portfolio summary математика (баланс 9500 + позиція
  1000 → total 10500, realized −50, ROI 5%, win rate 0%), деградація без market data
  (дефолти замість 500), equity order/capping (новіші 10 з 12, oldest→newest),
  сигнали фільтри (min_score, symbol), порожній журнал.
- Live: бот стартував, перший equity-снапшот записано, /api/portfolio/summary
  повертає реальні 100 USDT, /api/signals віддає журнал (score 52–57, rejected —
  коректно, нижче порогу 70). Браузер: Dashboard/Positions/History/Analytics
  рендеряться з даними, 0 консольних помилок.

## Реалізовані функції (PHASE 6)

- **Error journal API** (`app/api/errors.py`): `GET /api/system/errors?limit=&level=`
  — останні записич ErrorLog (новіші першими), фільтр `level=ERROR|WARNING`.
- **Scanner API** (`app/api/scan.py`): `GET /api/scan/latest?limit=&min_score=`
  — останній сигнал по кожній парі з журналу (вікно 600 записів) + жива ціна з
  market data (null-safe при офлайні), сортування за score.
- **Сторінка /scanner**: таблиця Пара/Ціна/Score/Напрям/Статус/Оцінено/Причина,
  фільтр «мін. score», тонування score (≥80 зелений, ≥55 амбер), polling 30с.
- **Dashboard**: нова секція «Журнал помилок» (останні 10, рівень кольором,
  чистий стан замість порожньої таблиці).
- **Живий приклад захисту**: DODOUSDT score 80 → сигнал generated, але fees-aware
  RR-гейт (1.75 < 2.0) заблокував вхід — ризик-контроль працює як задумано.

## Результати тестів (PHASE 6)

- Backend: **120 passed** (+2): журнал помилок (новіші першими, фільтр level,
  detail-поле), сканер (останній запис перемагає — тест сіяв 40→85, сортування
  за score спаданням, фільтр min_score).
- Live: `/api/system/errors` → пусто (система чиста), `/api/scan/latest` → 5 пар
  з реальними цінами; браузер: /scanner з даними, Dashboard-секція «Журнал
  помилок», 0 консольних помилок.

## Наступні завдання (PHASE 7 — Live Trading, вимкнено за замовчуванням)

1. `LIVE_TRADING_ENABLED=false` у config (вже є) — перша лінія захисту.
2. Друга лінія: ендпоінт перемикання режиму вимагає `confirm="I UNDERSTAND"`
   (дослівна фраза) + повторний виклик протягом 60с (подвійне підтвердження).
3. Live-режим використовує ту саму математику: StrategyEngine → RiskManager →
   Binance spot ордери MARKET з LOT_SIZE/PRICE_FILTER/NOTIONAL; SL/TP тримаються
   в БД і виставляються як OCO/stop-limit (або моніторяться циклом, якщо OCO
   недоступний на spot API тестнету).
4. UI: перемикач режиму в Settings з червоним banner'ом, support-текст
   «живі гроші, ризик втрати коштів», обов'язкова згода з дисклеймером.
5. Тести: live-блок без confirm, подвійне підтвердження, відмова при вимкненому
   LIVE_TRADING_ENABLED, ціна/фільтри з exchangeInfo.
6. Оновити README + PROJECT_STATUS, коміт. Тривалий paper-прогін продовжується
   паралельно як стабільність-перевірка.

> Дисклеймер: проєкт не гарантує прибутку. Live-режим — реальні гроші на Binance
> Spot; увімкнення — винятково свідоме рішення користувача.
