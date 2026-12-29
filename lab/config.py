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

# ---------- банк і ризик (правки 10, «дрібниці») ----------
START_BALANCE = 1000.0       # віртуальних одиниць на кожну категорію окремо
RISK_PER_TRADE = 0.01        # 1% від СТАРТОВОГО балансу = 10 од. ризику (фіксовано, без складних відсотків)
MAX_CATEGORY_RISK = 0.03     # сумарний відкритий ризик у категорії ≤ 3% (правка 9: крипта корелює ~0.8)
MAX_POSITION_NOTIONAL = 1.0  # розмір позиції ≤ 100% стартового балансу — без плеча (правка 10)
MAX_OPEN = {"core": 3, "test": 2}
MIN_RR = 2.0                 # тейк-профіт ≥ 2 × відстань до стопу

# ---------- вхід, вихід, витрати (правки 6, 7, 8, 11) ----------
ENTRY = {"crypto": "price_at_run",            # крипта: ціна в момент запуску
         "stock": "next_session_open"}        # акції: ціна відкриття наступної сесії (о 09:00 біржа США закрита)
DIRECTIONS = {"crypto": ("LONG", "SHORT"),    # крипта: обидва напрямки (через perp, з funding)
              "stock": ("LONG",)}             # акції: лише LONG
FEE = {"crypto": 0.001, "stock": 0.0005}      # комісія на кожну сторону (вхід і вихід окремо)
SLIPPAGE = {"crypto": 0.0005, "stock": 0.0005}
APPLY_FUNDING = True                          # funding perp-контракту щодня додається / віднімається
GAP_RULE = True                               # якщо відкриття вже за стопом — вихід за ціною відкриття, не стопу
SAME_BAR_BOTH = "stop"                        # свічка зачепила і стоп, і ціль → рахуємо стоп
MAX_HOLD_DAYS = {"crypto": 10, "stock": 10}   # крипта — календарні дні, акції — торгові дні

# ---------- фільтри (виключно Python) ----------
ATR_PERIOD = 14
STOP_ATR = 1.5               # стоп = 1.5 × ATR від входу
EXTREME_VOL_MULT = 2.0       # блок, якщо ATR% > 2 × медіана ATR% за 90 днів
MIN_SIGNAL_STRENGTH = 5      # сила сигналу бази 0–10

# ---------- ШІ (правки 3, 4, 5, 12) ----------
MODEL = "claude-sonnet-5-5"
AI_ONLY_ON_SIGNAL = True     # ШІ викликається лише коли база дала LONG/SHORT
AI_SEES_PORTFOLIO = False    # ШІ не бачить балансу, минулих угод і поточного P&L (без «відігрaшу»)
SHADOW_TRADES = True         # сигнал, на який ШІ наклав вето, віртуально доводиться до кінця
AI_BACKTEST = False          # ШІ не тестується на історії — модель знає минуле (витік), лише наперед
MONTHLY_AI_CAP = 3.00        # $ на місяць — окремо від Betting Lab
DAILY_AI_CAP = 0.15          # $ на день — запобіжник
