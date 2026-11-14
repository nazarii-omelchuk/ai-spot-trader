# PROJECT STATUS — AI Spot Trader

> Оновлено: 2026-11-14 · Поточний етап: **PHASE 1 ✅ + PHASE 2 ✅ завершено** → PHASE 3 (Trading Engine) наступна

## Поточний етап

**PHASE 2 — Binance Integration: ЗАВЕРШЕНО.** Реальні дані підтверджені:
ping/time/24h-ticker/klines/exchangeInfo працюють, WebSocket kline-стрім підключено
(10 пар), REST-клієнт покритий тестами через MockTransport. Жодних угод не виконується.

**PHASE 1 — Foundation: ЗАВЕРШЕНО.**

## Створені файли

```
backend/
├── .env                        # локальні налаштування (не коммітиться)
├── .env.example                # шаблон конфігурації
├── requirements.txt            # залежності (fastapi, sqlalchemy[asyncio], httpx, pandas, ...)
├── pyproject.toml              # конфіг pytest
├── app/
│   ├── __init__.py
│   ├── main.py                 # FastAPI app factory, lifespan, CORS, 500-handler
│   ├── config.py               # pydantic-settings; ключі як SecretStr
│   ├── database.py             # async engine (aiosqlite), init_db, get_db
│   ├── models.py               # User, AuthSession, Setting, BotState, Position, Trade, SignalRecord, EquitySnapshot, BacktestResult, ErrorLog
│   ├── schemas.py              # Pydantic: health/system/auth/settings (валідація меж ризику)
│   ├── core/
│   │   ├── security.py         # PBKDF2 паролі, bearer-токени (зберігається лише SHA-256 хеш)
│   │   └── logging.py          # SecretFilter: секрети не потрапляють у логи
│   ├── services/
│   │   └── settings.py         # bot_settings (JSON) + bot_state singleton
│   └── api/
│       ├── deps.py             # DBSession, CurrentUser (401 без валідного токена)
│       ├── health.py           # GET /api/health (публічний)
│       ├── auth.py             # GET /status, POST /setup|/login|/logout, GET /me
│       ├── system.py           # GET /api/system/status (захищений)
│       └── settings.py         # GET/PUT /api/settings (live-mode заблоковано)
└── tests/                      # 26 тестів pytest (усі зелені)
    ├── conftest.py             # env override до імпорту app, ізоляція БД
    ├── test_health.py, test_config.py, test_logging_*.py (у test_config),
    ├── test_auth.py, test_settings_api.py, test_models.py

frontend/
├── package.json, vite.config.ts (port 5273, proxy /api → :8000), tsconfig.json
├── tailwind.config.js, postcss.config.js, index.html
└── src/
    ├── main.tsx (роутинг), index.css (dark terminal theme)
    ├── api/client.ts (fetch + Bearer + 401 handling), api/index.ts
    ├── context/AuthContext.tsx (setup/login/logout flow)
    ├── hooks/usePolling.ts
    ├── components/ (Layout, ProtectedRoute, Stat, PhasePlaceholder)
    ├── pages/ (Login, Dashboard, Positions, History, Scanner, Analytics, Settings, NotFound)

README.md, PROJECT_STATUS.md, .gitignore
```

## Реалізовані функції

- FastAPI backend на 127.0.0.1:8000, SQLite (async) з автостворенням схеми.
- Локальна авторизація: перше налаштування через UI, PBKDF2 (240k iter), bearer-сесії з TTL 24г, logout/revoke.
- Защищені ендпоінти (401 без токена), CORS лише localhost.
- Налаштування бота: ризик (риск/угода 0.75%, 3 позиції, денний ліміт 2%, просадка 10%, RR 1:2, резерв 20%), стратегія (Score 70/80, таймфрейми 5m/15m/1h/4h), сканер (USDT, мін. обсяг 5M, watchlist 50), комісії 10 bps. Валідація меж.
- **Live mode заблокований на рівні API** (`PUT /api/settings` mode=live → 400; потрібно LIVE_TRADING_ENABLED=true + Phase 7).
- Логування у logs/app.log + консоль; SecretFilter редагує ключ/секрет.
- Dashboard: статус бота/режим/uptime/БД/Binance API/версія, статус системи, polling 10с.
- Settings UI: редагування всіх параметрів ризику/стратегії/сканера/комісій, збереження в БД.
- Login/Setup UI, 401 → авто-редірект на /login.

## Результати тестів

- Backend: **37 passed** (`pytest`, ~8с) — Phase 1 (health/auth/settings/models/logging) + Phase 2 (клієнт: HMAC-підпис, retry, rate-limit, klines→DataFrame, фільтри LOT_SIZE/PRICE_FILTER/NOTIONAL; candle cache TTL; market API).
- Live-перевірка (без угод): ping 200 (~297ms), BTCUSDT price 65117+, top-5 за обсягом, filters BTCUSDT (step 1e-05, tick 0.01, minNotional 5), 10 real 5m-свічок, WS connected (10 streams).
- Frontend: `tsc --noEmit` без помилок; E2E: setup → login → dashboard → settings save. Console errors: 0.

## Виявлені й виправлені проблеми

1. SQLAlchemy 2.1 потребує `greenlet` → `sqlalchemy[asyncio]` у requirements.
2. pytest збирає тест-модулі до фікстур → env-override перенесено на рівень імпорту conftest.
3. Port 5173 заблокований на цій машині (EACCES) → vite dev на **port 5273**.
4. esbuild postinstall заблокований npm allow-scripts → `npm install-scripts approve esbuild`.
5. httpx двічі енкодував pre-encoded query (`symbols`) → params тепер передаються напряму в httpx (один рівень енкодингу); Binance вимагає формат `["BTCUSDT",...]` з лапками.
6. FastAPI: параметр без default після параметра з default → SyntaxError; переупорядковано (`_user: CurrentUser` першим).

## Створені файли (PHASE 2)

```
backend/app/exchange/client.py   # REST v3: ping/time/exchangeInfo/klines/ticker/price/account, HMAC, retry/backoff, RateLimit/Unavailable/APIError
backend/app/exchange/filters.py  # SymbolInfo, LOT_SIZE/PRICE_FILTER/NOTIONAL parsing, validate_and_round_quantity/price/notional
backend/app/market/data.py       # CandleCache (TTL-рест), KlineStream (websockets, reconnect+backoff), MarketDataService
backend/app/services/runtime.py  # process-wide singleton (market data, binance_online)
backend/app/api/market.py        # /api/market/status|ticker|price|top|filters|candles
backend/app/api/account.py       # /api/account/balances (signed, 400 без ключів)
backend/tests/test_exchange_client.py, test_market_api.py
```

main.py: lifespan створює MarketDataService, перевіряє Binance, запускає WS-стрім для топ-10 USDT-пар; graceful shutdown закриває WS+REST.

## Наступні завдання (PHASE 3 — Trading Engine)

1. `app/market/indicators.py`: власні реалізації EMA 9/21/50/200, RSI 14, MACD, ATR 14, Bollinger Bands, VWAP, Volume SMA (+ юніт-тести на еталонних значеннях).
2. `app/market/scanner.py`: фільтр USDT-пар за ліквідністю/волатильністю/аномаліями, оновлення watchlist.
3. `app/strategy/engine.py`: багатофакторний Signal Score (0–100: тренд 25, імпульс 20, обсяг 15, RSI 10, MACD 10, HTF 20) + опис причини (reason).
4. `app/risk/manager.py`: position sizing через SL, денний ліміт збитку, max просадка, RR≥1:2, резерв, комісії+slippage у математиці, блокування небезпечних угод.
5. `app/portfolio/manager.py`: USDT/активи, realized/unrealized PnL, equity snapshots.
6. `app/trading/paper.py` + `app/trading/executor.py`: Paper Engine (реальні ціни, комісії, slippage), відкриття/закриття позицій, SL/TP/trailing.
7. API: /api/bot/start|stop|emergency|status, /api/positions, /api/trades, /api/signals.
8. Тести: risk manager (критично), paper engine (комісії/часткове виконання), indicators vs еталони, повний цикл сигналу.
