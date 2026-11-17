# PROJECT STATUS — AI Spot Trader

> Оновлено: 2026-11-17 · Поточний етап: **PHASE 1–7 ✅ завершено — усі 7 фаз готові**. Live Trading реалізований і вимкнений за замовчуванням.

## Поточний етап

**PHASE 7 — Live Trading: ЗАВЕРШЕНО.** Реальні Binance Spot market-ордери
(`LiveEngine` у `app/trading/live.py`): fills беруться з відповіді біржі
(`executedQty`/`cummulativeQuoteQty`/комісії з `newOrderRespType=FULL`), без
симульованого прослизання. SELL-кількість перед відправкою повторно округлюється
вниз до LOT_SIZE (fetch exchangeInfo у момент закриття); пил-позиції (< minQty)
відмовляються з поясненням. Перемикання на LIVE — лише через
`POST /api/bot/mode` з подвійним підтвердженням: два окремі виклики, обидва з
дослівною фразою `I UNDERSTAND`, другий протягом 60 с (`app/services/confirm.py`,
pending-стан тримається в БД). Додаткові жорсткі гейти: `LIVE_TRADING_ENABLED=true`
в оточенні (kill-switch повертає 400), наявність API-ключів, бот зупинений,
нуль відкритих позицій. `PUT /api/settings` не може увімкнути live — лише
редагувати параметри вже в live-режимі. Портфель у live оцінює РЕАЛЬНИЙ баланс
USDT з Binance (0.0 при збої — розмірування тоді відмовляє входи). Live-верифікація
з фейковими ключами: повний API-flow (armed → switched → live → назад на paper)
та UI-flow (модальне вікно з фразою → червоний banner LIVE → повернення на PAPER);
kill-switch повертається коректно після відновлення безпечного `.env`.
Тести: **132 passed** (+12). В БД лишається один audit-запис ErrorLog WARNING
«LIVE trading ACTIVATED» з верифікаційного прогону.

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
│   ├── config.py               # pydantic-settings; ключі як SecretStr; LIVE_TRADING_ENABLED
│   ├── database.py             # async engine, init_db + SQLite колонкова міграція (initial_risk)
│   ├── models.py               # + Position.initial_risk (зафіксований ризик для trailing)
│   ├── market/indicators.py    # власні EMA/RSI/MACD/ATR/BB/VWAP/VolumeSMA (11 тестів)
│   ├── market/universe.py      # спільний фільтр стабкоїнів (runner/api/market/main)
│   ├── strategy/engine.py      # compute_signal: score 0-100, аномалії-вето, ATR SL/TP; models.Signal
│   ├── risk/manager.py         # position_size, RR з комісіями, гейти: позиции/день/просадка/резерв
│   ├── portfolio/manager.py    # paper-баланс, summary (+ live usdt_balance/initial), equity snapshots
│   ├── trading/paper.py        # PaperEngine: BUY/SELL fill = price*(1±slippage), фільтри, merge-recovery
│   ├── trading/live.py         # LiveEngine: реальні MARKET-ордери, parse_market_fill, LOT_SIZE re-round, dust
│   ├── trading/manager.py      # TradingManager: SL/TP/trailing (+1R актив., крок 2R), reload_from_db
│   ├── bot/runner.py           # BotRunner: цикл 30с, engine-factory (paper/live), _live_usdt_balance, гейти
│   ├── backtest/engine.py      # walk-forward: resample 15m/1h/4h, gates, метрики, equity curve
│   ├── backtest/service.py     # fetch_5m_history (пагінація по 1000) + run_and_save (BacktestResult)
│   ├── exchange/client.py      # + place_market_order (signed POST /api/v3/order, FULL-відповідь)
│   ├── services/confirm.py     # подвійне підтвердження live (armed 60с у Setting)
│   └── api/bot.py, settings.py, portfolio.py, errors.py, scan.py, ... # + POST /api/bot/mode
└── tests/                      # 132 тести pytest (усі зелені, ~1 хв)

frontend/
├── src/pages/Settings.tsx      # + ModeSection: червоний banner у live, модалка з фразою I UNDERSTAND
├── src/api, types              # + switchBotMode, ModeSwitchResponse
└── ...                         # Dashboard / Positions / History / Analytics / Scanner / Backtest
```

## Реалізовані функції (PHASE 7)

- **LiveEngine** (`app/trading/live.py`): та сама бухгалтерія Position/Trade, що
  PaperEngine, але fill-дані з реальної відповіді біржі. BUY: `entry_price =
  cummulativeQuoteQty / executedQty`, комісія з `fills[].commission` (домінантний
  asset; base → зменшує кількість, USDT → враховується у вартість, інший актив
  (BNB) → кількість повна, USDT-еквівалент не трекається). SELL: кількість
  повторно округлюється вниз до step_size з актуального exchangeInfo, пил →
  `LiveOrderError` з порадою закрити вручну. Ордер, що відмовив, не створює
  жодних записів (Position/Trade з'являються лише після успішного fill).
- **Подвійне підтвердження** (`app/services/confirm.py` + `POST /api/bot/mode`):
  перший виклик з фразою → `status=armed` (60 с TTL у Setting-рядку), другий у
  вікно → `switched`. Гейти (env-прапорець → ключі → бот зупинений 409 → 0
  позицій 409 → фраза) виконуються ДО підтвердження. Назад на PAPER — без
  підтвердження. У live-режимі в журнал пишеться WARNING «LIVE trading ACTIVATED».
- **Runner**: `_build_engine` для live без env-прапорця/ключів кидає RuntimeError
  (гучна відмова, ніколи не деградує мовчки до симуляції); `start()` перевіряє
  гейт повторно (defense in depth); equity-снапшоти в live оцінюють реальний USDT.
- **UI Settings → «Режим торгівлі»**: статус ENABLED/DISABLED + ключі
  НАЛАШТОВАНІ/ВІДСУТНІ з `/api/system/status`; у live — червоний banner;
  модальне вікно з дисклеймером (можливі збитки, ризик-ліміти активні, SL/TP
  тримає цикл бота), кнопка активна лише після точного введення `I UNDERSTAND`,
  два послідовні `switchBotMode`; повернення на PAPER — проста кнопка.
- **Обмеження (задокументовано)**: SL/TP виставляє бот-цикл market-ордерами в
  обох режимах; біржовий OCO — майбутнє вдосконалення. При збої мережі позиція
  може залишитися без захисту до відновлення циклу.

## Результати тестів (PHASE 7)

- Backend: **132 passed** (+12). LiveEngine 6: реальні fill-дані (ціна 1000/9.9,
  комісія в base зменшує qty, paper-гаманець недоторканий), NOTIONAL-гейт,
  ордер-відмова → нуль записів, pnl з реальних proceeds (1089 − 1.089 − 1000),
  пил-SELL відмовлений (позиція відкрита), parse без fills → estimate.
  Live-mode 6: kill-switch 400, неточна фраза відмовлена, armed→switched→live,
  назад на paper без підтвердження (зі скиданням stale-підтвердження),
  PUT /settings не вводить live, 409 з відкритими позиціями.
- Live (фейкові ключі, тимчасовий `.env`): POST /api/bot/mode → armed →
  switched, mode=live, повернення на paper; UI: модалка → фраза → LIVE
  (червоний banner, скриншот зафіксовано) → «Повернутись на PAPER» → paper.
  Після відновлення `LIVE_TRADING_ENABLED=false`: kill-switch 400, бот у paper
  запущений (loop_alive=True), консоль чиста (єдиний 400 — сам kill-switch тест).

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

## Виправлення після PHASE 7 (керування ботом у UI + SQLite WAL)

- **Кнопки Стартувати / Зупинити / Emergency stop на Dashboard**: endpoінти існували
  з PHASE 3, але UI їх не викликав. Додано панель «Керування ботом» (кнопки
  дизейбляться за станом, повідомлення про результат, Emergency — двокроковий
  support «Підтвердити Emergency?» з авто-скиданням 4 с).
- **Знайдено і виправлено реальний баг**: перший клік «Зупинити» дав 500 —
  `sqlite3.OperationalError: database is locked` (`UPDATE bot_state` racing з
  комітом циклу бота). Виправлення: `PRAGMA journal_mode=WAL` + `busy_timeout=10000`
  + `synchronous=NORMAL` на кожне з'єднання (event listener у `app/database.py`) —
  читачі не блокують письменника, конкуруючі записи чекають у черзі; `_set_status`
  у runner робить 3 спроби, тож stop/emergency не падають на зайнятій БД.
  Тести: **134 passed** (+2: прагми застосовуються, 50×2 конкурентних інсертів
  без 'database is locked').
- Live-верифікація через UI: Стартувати → RUNNING, Зупинити → «Bot stopped»
  (stop чекає до 10 с завершення поточного циклу скану — потім гарантований
  cancel), повторний Стартувати → RUNNING; консоль чиста.

## Виправлення 2: бот ніколи не торкається стабкоїнів

- **Проблема**: на живому Binance стабкоїни-кандидати потрапляли у журнал і
  сканер (BFUSDUSDT — зі старого запису журналу, XUSDUSDT — нове лістинг 2026,
  якого не було у явному списку `STABLE_BASES`). Стабкоїн для спот-бота —
  безкрайній актив без волатильності: жодного edge, а вхід лише спалив би
  комісії.
- **Виправлення (три шари захисту)**:
  1. Юніверс: `app/market/universe.py` — явний список доповнено (XUSD, USDE,
     USDEB, USDS, USDSOLD, USDSB, SUSD, EURI) ПЛЮС майбутньо-стійке правило
     `is_stable_base()`: будь-який базовий актив з "USD" у назві —
     долар-пегований за визначенням, тож новий лістинг ловиться автоматично.
     Золото-токени PAXG/XAUT НЕ стабкоїни і лишаються торгівельними.
  2. Жорсткий бар'єр: `RiskManager.check_entry` відмовляє будь-який
     стабкоїн-символ («stablecoin pair — never traded») — остання лінія
     оборони, навіть якщо символ якось прослизне у watchlist.
  3. Сканер: `app/api/scan.py` фільтрує стабкоїни при читанні журналу —
     застарілі записи (BFUSDUSDT) не показуються.
- Watchlist бота (`bot/runner.py`) і startup-стрім (`main.py`) користуються
  `is_stable_quote()`.
- **Тест**: **141 passed** (+7): test_universe (5 — включно з ловлею
  2026-лістингів за підстрокої "USD" і золотом), ризик-гейт стабкоїнів,
  сканер-фільтр на застарілих записах журналу.
- **Live-верифікація**: `/api/scan/latest` — 11 → 9 символів, BFUSDUSDT і
  XUSDUSDT зникли; watchlist-стрім (топ-10 за обігом) без жодного стабкоїна;
  сторінка /scanner — чиста, консоль без помилок.
- Побічно виправлено: дрібні ціни (LUNC ~0.00004) показувались як «0» у
  Scanner/Positions/History — тепер 4 значущих цифри для цін < 0.01.

## Наступні кроки (після 7 фаз)

1. **Тривалий paper-прогін 24/7** як стабільність-перевірка: стежити
   `loop_alive`, equity-снапшоти, чистоту ErrorLog, відновлення після рестарту.
2. **Біржовий OCO** для SL/TP замість циклу бота (усуває вікно без захисту).
3. За бажанням: favicon/title, деплой (Docker), weight-бюджет Binance
   (rate-ліміти), повідомлення (Telegram-бот) про угоди в live.

> Дисклеймер: проєкт не гарантує прибутку. Live-режим — реальні гроші на Binance
> Spot; увімкнення — винятково свідоме рішення користувача після подвійного
> підтвердження.
