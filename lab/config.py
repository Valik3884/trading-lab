"""Trading Lab — усі правила в одному місці. Код бере числа лише звідси.

Віртуальний тест: жодних реальних грошей, жодних ключів біржі.
"""

# ---------- активи (category: core = крипта, test = акції США / ETF) ----------
ASSETS = [
    # key, категорія, тип, OKX (основне джерело свічок крипти), Coinbase (резерв), Hyperliquid (funding в історії), Yahoo (акції)
    dict(key="BTC", category="core", kind="crypto", okx="BTC-USDT", coinbase="BTC-USD", hl="BTC",
         swap="BTC-USDT-SWAP", news="Bitcoin"),
    dict(key="ETH", category="core", kind="crypto", okx="ETH-USDT", coinbase="ETH-USD", hl="ETH",
         swap="ETH-USDT-SWAP", news="Ethereum"),
    dict(key="SOL", category="core", kind="crypto", okx="SOL-USDT", coinbase="SOL-USD", hl="SOL",
         swap="SOL-USDT-SWAP", news="Solana crypto"),
    dict(key="BNB", category="core", kind="crypto", okx="BNB-USDT", coinbase="BNB-USD", hl="BNB",
         swap="BNB-USDT-SWAP", news="BNB Binance coin"),
    dict(key="XRP", category="core", kind="crypto", okx="XRP-USDT", coinbase="XRP-USD", hl="XRP",
         swap="XRP-USDT-SWAP", news="XRP Ripple"),
    dict(key="SPY", category="test", kind="stock", yahoo="SPY", news="S&P 500 SPY"),
    dict(key="QQQ", category="test", kind="stock", yahoo="QQQ", news="Nasdaq QQQ"),
    dict(key="NVDA", category="test", kind="stock", yahoo="NVDA", news="Nvidia stock"),
    dict(key="AAPL", category="test", kind="stock", yahoo="AAPL", news="Apple stock"),
    dict(key="MSFT", category="test", kind="stock", yahoo="MSFT", news="Microsoft stock"),
]
BENCHMARK = {"core": "BTC", "test": "SPY"}      # «купив і тримай» для порівняння на графіку

# ---------- розклад ----------
RUN_LOCAL_HOUR = 9           # 09:00 Europe/Warsaw (крипто-свічка доби вже закрита о 01:00, сесія США — о 22:00)
HISTORY_DAYS = 320           # глибина історії для бази (EMA200 + розгін)

# ---------- банк ----------
START_BALANCE = 100.0        # віртуальних $ на КОЖЕН рахунок: 3 стратегії × 2 категорії = 6 рахунків
CURRENCY = "$"               # усі суми на дашборді — у віртуальних доларах
MAX_TOTAL_NOTIONAL = 1.0     # без плеча: СУМА всіх відкритих позицій ≤ 100% ПОТОЧНОГО балансу
RISK_FROM = "current"        # ризик і ліміти — від поточного балансу рахунку (просідання → менші позиції)

# ---------- 3 стратегії на одних сигналах (A/B/C-тест) ----------
# Розмір позиції = ризик ÷ відстань до стопу; ризик = % від ПОТОЧНОГО балансу рахунку.
# Моделі входу/виходу спільні (MODELS нижче): крипта — тренд без фіксованої цілі, акції — купівля відкату.
# Стратегії відрізняються відбором (сила, напрямок, волатильність, вето ШІ) і розміром ризику.
STRATEGIES = {
    "conservative": dict(
        label="Надійна",
        directions={"crypto": ("LONG",), "stock": ("LONG",)},
        risk_per_trade=0.01,           # 1% поточного балансу — як у balanced: порівнюємо відбір і вето
        max_category_risk=0.03,        # ≤ 3% поточного балансу
        max_open=3,
        min_strength=7,
        veto_on=("MEDIUM", "HIGH", "CRITICAL"),
        max_hold_days={"crypto": 60, "stock": 10},   # крипта — запобіжник для тренду; акції — торгові дні
        extreme_vol_mult=1.8,
    ),
    "balanced": dict(
        label="Збалансована",
        directions={"crypto": ("LONG", "SHORT"), "stock": ("LONG",)},
        risk_per_trade=0.01,
        max_category_risk=0.03,
        max_open=3,
        min_strength=5,
        veto_on=("HIGH", "CRITICAL"),
        max_hold_days={"crypto": 60, "stock": 10},
        extreme_vol_mult=2.0,
    ),
    "aggressive": dict(
        label="Ризикова",
        directions={"crypto": ("LONG", "SHORT"), "stock": ("LONG",)},
        risk_per_trade=0.03,
        max_category_risk=0.09,        # → до 3 позицій за ризиком
        max_open=3,
        min_strength=4,
        veto_on=("CRITICAL",),
        max_hold_days={"crypto": 60, "stock": 14},
        extreme_vol_mult=2.5,
    ),
}
RISK_LEVELS = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
AI_TRIGGER_STRENGTH = min(s["min_strength"] for s in STRATEGIES.values())   # 4 — поріг найактивнішої
STRENGTH_CALIBRATION = True  # пороги сили перекалібровуються за бектестом (правка 5)

# ---------- облік і висновки ----------
MIN_TRADES_FOR_VERDICT = 30  # лічильник «угод до значущого висновку» на дашборді
TRACK_MARGINAL_TRADES = True # окремо P&L угод, які взяла активніша стратегія, а спокійніша — ні
BACKTEST_YEARS = 3           # бектест 3 стратегій БЕЗ ШІ (правка 4)
IN_SAMPLE = ("2024-01-01", "2025-12-31")      # ТІЛЬКИ тут підбираються параметри
OUT_OF_SAMPLE = ("2026-01-01", None)          # «сліпий» рік: запуск один раз, без підгонки

# ---------- базові моделі (baseline v2) ----------
# Значення підібрані 29.12.2026 на IN_SAMPLE за правилом, заданим наперед (backtest.tune → data/backtest/tuning.json).
MODELS = {
    "crypto": dict(model="trend",           # вхід на пробої N-денного діапазону за трендом EMA200
                   breakout=55,             # N днів
                   trail_atr=4.5),          # початковий і рухомий стоп: найкраще закриття − k × ATR; без цілі
    "stock": dict(model="pullback",         # купівля відкату у висхідному тренді (ціна > SMA200)
                  rsi2_entry=10,            # RSI(2) < 10
                  exit_rule="rsi2>65",      # вихід: RSI(2) > 65 на закритті → продаж на наступному відкритті
                  stop_atr=2.0),            # аварійний стоп: вхід − k × ATR (від нього рахується розмір)
}

# ---------- вхід, вихід, витрати (правки 6, 7, 8, 11) ----------
ENTRY = {"crypto": "price_at_run",            # крипта: ціна в момент запуску
         "stock": "next_session_open"}        # акції: ціна відкриття наступної сесії (о 09:00 біржа США закрита)
FEE = {"crypto": 0.001, "stock": 0.0005}      # комісія на кожну сторону (вхід і вихід окремо)
SLIPPAGE = {"crypto": 0.0005, "stock": 0.0005}
APPLY_FUNDING = True                          # funding perp-контракту щодня додається / віднімається
GAP_RULE = True                               # якщо відкриття вже за стопом — вихід за ціною відкриття, не стопу
SAME_BAR_BOTH = "stop"                        # свічка зачепила і стоп, і ціль → рахуємо стоп

# ---------- фільтри (виключно Python) ----------
ATR_PERIOD = 14
VOL_MEDIAN_DAYS = 90         # медіана ATR% для фільтра волатильності (множник — у кожної стратегії свій)

# ---------- ШІ (правки 3, 4, 5, 12) ----------
MODEL = "claude-sonnet-5-5"
EFFORT = "medium"            # як у Betting Lab: заміряно ~$0.008 за аналіз
EST_COST_PER_SIGNAL = 0.012  # $ — оцінка з запасом (пакет трейдингу більший); уточнюється за фактом
NEWS_LIMIT = 8               # заголовків за 48 год у пакеті
AI_ONLY_ON_SIGNAL = True     # ШІ — ОДИН виклик на сигнал із силою ≥ AI_TRIGGER_STRENGTH; вердикт спільний для 3 стратегій
AI_SEES_STRATEGY = False     # ШІ не знає, яка стратегія і скільки їх
AI_SEES_PORTFOLIO = False    # ШІ не бачить балансу, минулих угод і поточного P&L (без «відігрaшу»)
SHADOW_TRADES = True         # вето → тіньова угода, окремо для КОЖНОЇ стратегії
AI_BACKTEST = False          # ШІ не тестується на історії — модель знає минуле (витік), лише наперед
MONTHLY_AI_CAP = 5.00        # $ на місяць — окремо від Betting Lab
DAILY_AI_CAP = 0.25          # $ на день — запобіжник (~22 аналізи)
