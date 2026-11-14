# PROJECT STATUS — AI Spot Trader

> Оновлено: 2026-11-14 · Поточний етап: **PHASE 1 ✅ завершено** → PHASE 2 (Binance Integration) наступна

## Поточний етап

**PHASE 1 — Foundation: ЗАВЕРШЕНО, тести проходять, backend + frontend працюють локально.**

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

- Backend: **26 passed** (`pytest`, ~5с) — health, auth flow, settings CRUD + валідація, models persistence, SecretFilter, config SecretStr.
- Frontend: `tsc --noEmit` **без помилок**; E2E у браузері: setup → login → dashboard (реальні дані з /api/system/status) → settings save → success banner. Console errors: 0.

## Виявлені й виправлені проблеми

1. SQLAlchemy 2.1 потребує `greenlet` → `sqlalchemy[asyncio]` у requirements.
2. pytest збирає тест-модулі до фікстур → env-override перенесено на рівень імпорту conftest (інакше Settings() читав .env з порожніми ключами).
3. Port 5173 заблокований на цій машині (EACCES на ::1 та 127.0.0.1) → vite dev на **port 5273** (5173 залишено у CORS для інших машин).
4. esbuild postinstall заблокований npm allow-scripts → `npm install-scripts approve esbuild` + rebuild.

## Наступні завдання (PHASE 2 — Binance Integration)

1. `app/exchange/client.py`: власний async REST-клієнт Binance на httpx (публічні + signed ендпоінти, HMAC, retry/backoff, timeouts) — повністю покривається тестами через httpx.MockTransport.
2. ExchangeInfo-фільтри: LOT_SIZE, PRICE_FILTER, NOTIONAL, tickSize/stepSize.
3. Klines-завантаження + нормалізація; 24h ticker; баланс акаунта.
4. WebSocket market streams (власний менеджер на websockets: reconnect + backoff + ping).
5. `/api/market/*` ендпоінти + live smoke-тест публічних даних (без угод).
