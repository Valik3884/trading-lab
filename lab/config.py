"""Trading Lab — усі правила в одному місці. Код бере числа лише звідси.

Віртуальний тест: жодних реальних грошей, жодних ключів біржі.
"""

# ---------- активи (category: core = крипта, test = акції США / ETF) ----------
ASSETS = [
    # key, category, тип, тікер у джерелі даних, біржовий символ для деривативів, еталон категорії
    dict(key="BTC", category="core", kind="crypto", candles="BTC-USD", perp="BTC", enabled=True),
    dict(key="ETH", category="core", kind="crypto", candles="ETH-USD", perp="ETH", enabled=True),
    dict(key="SOL", category="core", kind="crypto", candles="SOL-USD", perp="SOL", enabled=True),
    dict(key="BNB", category="core", kind="crypto", candles="BNB-USD", perp="BNB", enabled=True),
    dict(key="XRP", category="core", kind="crypto", candles="XRP-USD", perp="XRP", enabled=True),
    dict(key="SPY", category="test", kind="stock", candles="SPY", enabled=True),
    dict(key="QQQ", category="test", kind="stock", candles="QQQ", enabled=True),
    dict(key="NVDA", category="test", kind="stock", candles="NVDA", enabled=True),
    dict(key="AAPL", category="test", kind="stock", candles="AAPL", enabled=True),
    dict(key="MSFT", category="test", kind="stock", candles="MSFT", enabled=True),
]
BENCHMARK = {"core": "BTC", "test": "SPY"}      # «купив і тримай» для порівняння на графіку

# ---------- розклад ----------
RUN_LOCAL_HOUR = 9           # 09:00 Europe/Warsaw (крипто-свічка доби вже закрита о 01:00)
HISTORY_DAYS = 180           # глибина історії для бази

# ---------- банк ----------
START_BALANCE = 100.0        # віртуальних $ на КОЖЕН рахунок: 3 стратегії × 2 категорії = 6 рахунків
CURRENCY = "$"               # усі суми на дашборді — у віртуальних доларах
MAX_TOTAL_NOTIONAL = 1.0     # без плеча: СУМА всіх відкритих позицій портфеля ≤ 100% балансу (правка 2 A/B/C)

# ---------- 3 стратегії на одних сигналах (A/B/C-тест) ----------
# Розмір позиції = ризик ÷ відстань до стопу; ризик рахується від СТАРТОВОГО балансу $100 (фіксовано).
# Стоп спільний (STOP_ATR × ATR), ціль у кожної стратегії своя: вхід ± rr × відстань до стопу.
STRATEGIES = {
    "conservative": dict(
        label="Надійна",
        directions={"crypto": ("LONG",), "stock": ("LONG",)},
        risk_per_trade=0.01,           # $1.00 — як у balanced: порівнюємо відбір і вето, а не розмір ставки
        max_category_risk=0.03,        # ≤ 3% = $3.00 у core і окремо в test
        max_open=3,
        rr=2.5,
        min_strength=7,
        veto_on=("MEDIUM", "HIGH", "CRITICAL"),
        max_hold_days=10,              # крипта — календарні, акції — торгові дні
        extreme_vol_mult=1.8,
    ),
    "balanced": dict(
        label="Збалансована",
        directions={"crypto": ("LONG", "SHORT"), "stock": ("LONG",)},
        risk_per_trade=0.01,           # $1.00
        max_category_risk=0.03,        # ≤ 3% = $3.00
        max_open=3,
        rr=2.0,
        min_strength=5,
        veto_on=("HIGH", "CRITICAL"),
        max_hold_days=10,
        extreme_vol_mult=2.0,
    ),
    "aggressive": dict(
        label="Ризикова",
        directions={"crypto": ("LONG", "SHORT"), "stock": ("LONG",)},
        risk_per_trade=0.03,           # $3.00
        max_category_risk=0.09,        # ≤ 9% = $9.00 → до 3 позицій за ризиком
        max_open=3,
        rr=2.0,
        min_strength=4,
        veto_on=("CRITICAL",),
        max_hold_days=14,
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
STOP_ATR = 1.5               # стоп = 1.5 × ATR від входу
VOL_MEDIAN_DAYS = 90         # медіана ATR% для фільтра волатильності (множник — у кожної стратегії свій)

# ---------- ШІ (правки 3, 4, 5, 12) ----------
MODEL = "claude-sonnet-5-5"
AI_ONLY_ON_SIGNAL = True     # ШІ — ОДИН виклик на сигнал із силою ≥ AI_TRIGGER_STRENGTH; вердикт спільний для 3 стратегій
AI_SEES_STRATEGY = False     # ШІ не знає, яка стратегія і скільки їх
AI_SEES_PORTFOLIO = False    # ШІ не бачить балансу, минулих угод і поточного P&L (без «відігрaшу»)
SHADOW_TRADES = True         # вето → тіньова угода, окремо для КОЖНОЇ стратегії
AI_BACKTEST = False          # ШІ не тестується на історії — модель знає минуле (витік), лише наперед
MONTHLY_AI_CAP = 5.00        # $ на місяць — окремо від Betting Lab
DAILY_AI_CAP = 0.25          # $ на день — запобіжник (~22 аналізи)
