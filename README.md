# AI Spot Trader

Автоматизований трейдинг-термінал для **Binance Spot** з веб-дашбордом,
ризик-менеджментом, Paper Trading та backtesting.

> ⚠️ **Дисклеймер.** Криптотрейдинг пов'язаний з ризиком повної втрати коштів.
> Проєкт **не гарантує прибуток**. За замовчуванням увімкнено Paper Trading
> (симуляція на реальних ринкових даних). Live Trading вимкнено та потребує
> явного підтвердження користувача (PHASE 7). Заборонено: Futures, Margin,
> Leverage, Short, неконтрольований Martingale.

## Технологічний стек

| Шар | Технології |
|---|---|
| Backend | Python 3.12, FastAPI, asyncio, SQLAlchemy 2 + SQLite (готово до PostgreSQL), pandas/numpy |
| Exchange | Binance REST API v3 (spot), WebSocket market streams |
| Frontend | React 18, TypeScript, Vite, Tailwind CSS, Lightweight Charts |
| Інфраструктура | Локальний запуск на Windows 10/11, Docker — опційно |

## Структура проєкту

```
ai-spot-trader/
├── backend/
│   ├── app/
│   │   ├── main.py            # FastAPI app factory + lifespan
│   │   ├── config.py          # pydantic-settings (.env), SecretStr для ключів
│   │   ├── database.py        # async engine/session (aiosqlite)
│   │   ├── models.py          # ORM: trades, positions, signals, snapshots, errors
│   │   ├── schemas.py         # Pydantic моделі API
│   │   ├── core/              # security (PBKDF2), logging з редагуванням секретів
│   │   ├── services/          # settings/state persistence
│   │   ├── api/               # REST: auth, health, system, settings
│   │   ├── exchange/          # PHASE 2: Binance REST/WS клієнт
│   │   ├── market/            # PHASE 2/3: свічки, індикатори, сканер
│   │   ├── strategy/          # PHASE 3: Strategy Engine + Signal Score
│   │   ├── risk/              # PHASE 3: Risk Manager
│   │   ├── portfolio/         # PHASE 3: Portfolio Manager
│   │   ├── trading/           # PHASE 3/5: Executor, Paper Engine, Bot Runner
│   │   ├── backtest/          # PHASE 4: Backtesting Engine
│   │   └── ai/                # PHASE 6+: AI-аналітика
│   └── tests/                 # pytest (async, без реальних угод)
├── frontend/                  # React + TS + Vite + Tailwind (темний термінал)
├── PROJECT_STATUS.md          # живий статус реалізації
└── README.md
```

## Швидкий старт (Windows)

### Backend

```powershell
cd backend
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env        # заповнити BINANCE_API_KEY/SECRET для live-даних акаунта
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Swagger: http://127.0.0.1:8000/docs

### Frontend

```powershell
cd frontend
npm install
npm install-scripts approve esbuild   # дозволити postinstall esbuild (npm >= 11)
npm run dev                   # http://127.0.0.1:5273 (proxy /api -> :8000)
```

### Тести

```powershell
cd backend
.venv\Scripts\python.exe -m pytest
```

## API (стисло)

Публічні: `GET /api/health`. Захищені (Bearer-токен після `POST /api/auth/login`):

| Група | Ендпоінти |
|---|---|
| Auth | `GET /api/auth/status`, `POST /api/auth/setup`, `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me` |
| Система | `GET /api/system/status`, `GET /api/market/status` |
| Ринок | `GET /api/market/ticker/{symbol}`, `/price/{symbol}`, `/top`, `/filters/{symbol}`, `/candles/{symbol}` |
| Акаунт | `GET /api/account/balances` (signed) |
| Налаштування | `GET /api/settings`, `PUT /api/settings` (введення в live через `POST /api/bot/mode`) |
| Бот | `GET /api/bot/status`, `POST /api/bot/start`, `/api/bot/stop`, `/api/bot/emergency`, `/api/bot/emergency-clear`, `POST /api/bot/mode` (paper ↔ live, live — подвійне підтвердження) |
| Торівля | `GET /api/positions?status=`, `POST /api/positions/{id}/close`, `GET /api/trades` |
| Портфель | `GET /api/portfolio/summary`, `GET /api/portfolio/equity`, `GET /api/signals?limit=&min_score=&symbol=` |
| Система | `GET /api/system/status`, `GET /api/system/errors?limit=&level=` |
| Сканер | `GET /api/scan/latest?limit=&min_score=` — останній сигнальний скоринг по кожній парі + жива ціна |
| Бектест | `POST /api/backtest/run` (symbol, days 1–90, every_n_bars), `GET /api/backtest/results`, `GET /api/backtest/results/{id}` (повний payload), `DELETE /api/backtest/results/{id}` |

## Безпека

- API-ключі — тільки в `backend/.env` (не коммітиться), поля `SecretStr`.
- Логічно: ключ Binance з правами **Read + Spot Trading** без Withdrawals, IP whitelist.
- Локальна авторизація дашборду: PBKDF2-хеш пароля, bearer-сесії з TTL.
- `SecretFilter` у логуванні редагує ключі/секрети з будь-яких лог-записів.
- Live Trading вимкнено за замовчуванням (`LIVE_TRADING_ENABLED=false`).

## Live Trading (як увімкнути)

1. У `backend/.env`: `LIVE_TRADING_ENABLED=true` + реальні `BINANCE_API_KEY/SECRET`
   (права Read + Spot Trading, без Withdrawals), перезапустити backend.
2. У UI: Налаштування → «Режим торгівлі» → перевірити статуси `ENABLED` і
   `НАЛАШТОВАНІ`, зупинити бот і переконатися, що немає відкритих позицій.
3. «Увімкнути LIVE» → у модальному вікні ввести дослівно `I UNDERSTAND` →
   кнопка виконує **два** послідовні підтвердження (другий — протягом 60 с).
4. Стартувати бот. SL/TP тримає цикл бота market-ордерами; ризик-ліміти
   (0.75%/угода, ≤3 позиції, 2%/день, 10% просадка, резерв USDT) діють як у paper.
5. Повернення: «Повернутись на PAPER» — підтвердження не потрібне.

## Roadmap

- **PHASE 1 — Foundation** ✅ структура, конфіг, БД, auth, health/system/settings API, UI-скелет (порт 5273)
- **PHASE 2 — Binance Integration** ✅ REST клієнт, баланс, котирування, klines, WebSocket
- **PHASE 3 — Trading Engine** ✅ індикатори, strategy + Signal Score 0–100, risk gates, paper engine (комісії/slippage), SL/TP/trailing, bot runner (старт/стоп/emergency), /api/positions, /api/trades
- **PHASE 4 — Backtesting** ✅ walk-forward прогін на історичних 5m-свічках (без lookahead, комісії + slippage), метрики (ROI, PF, DD, Sharpe), збереження результатів, UI-сторінка з equity-кривою
- **PHASE 5 — Paper Trading + Dashboard** ✅ бот 24/7 на реальних даних, portfolio summary API, equity-графік, реальні Positions/History/Analytics, журнал сигналів
- **PHASE 6 — Dashboard** ✅ журнал помилок (API + UI), сторінка Сканер з живими скорингами, чисті стани
- **PHASE 7 — Live Trading** ✅ реальні Binance Spot market-ордери (fills з відповіді біржі), подвійне підтвердження `I UNDERSTAND` (два виклики ≤ 60 с), kill-switch `LIVE_TRADING_ENABLED=false` за замовчуванням, ті самі ліміти ризику, що й у paper; вимкнено за замовчуванням

Актуальний стан: [PROJECT_STATUS.md](PROJECT_STATUS.md)
