"""Щоденне зведення в Telegram після запуску (звичайний Python, без ШІ).

  python -m lab.notify                  зведення останнього запуску → Telegram; оновлює знімок data/telegram.json
  python -m lab.notify --test-telegram  тестове повідомлення (з поточних даних), знімок НЕ змінюється
  python -m lab.notify --print          лише показати текст у консолі, нічого не надсилати
  python -m lab.notify --print <папка>  те саме з іншої папки даних (напр. репетиція tests/replay.py)

Токен і chat_id — ЛИШЕ зі змінних оточення TELEGRAM_BOT_TOKEN і TELEGRAM_CHAT_ID (у GitHub — Secrets).
Немає змінних або Telegram недоступний → пише в лог і завершується успішно: основний запуск не ламається ніколи.
«Сьогодні» = усе, що з'явилося після попереднього зведення; зміна балансу — теж відносно нього.
"""
import csv
import html
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from .config import STRATEGIES

ROOT = Path(__file__).resolve().parents[1]
PAGE = "https://valik3884.github.io/trading-lab/"
CATS = {"core": "Core · крипта", "test": "Test · акції США"}
RISK = {"LOW": "низький", "MEDIUM": "помірний", "HIGH": "високий", "CRITICAL": "критичний"}
VERD = {"CONFIRM": "підтверджує", "WEAKEN": "послаблює", "VETO": "вето"}
MAX_ITEMS = 5


def e(s):
    return html.escape(str(s if s is not None else ""), quote=False)


def money(x, sign=False):
    s = f"${abs(x):,.2f}".replace(",", " ")
    if sign:
        return ("+" if x > 0 else "−" if x < 0 else "±") + s
    return ("−" if x < 0 else "") + s


def change(now, before):
    d = round(now - before, 2)
    if d == 0:
        return "⚪", "без змін"
    p = f" / {'+' if d > 0 else '−'}{abs(d / before * 100):.1f}%" if before else ""
    return ("🟢" if d > 0 else "🔴"), money(d, True) + p


def short(s, n=150):
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def _csv(p):
    if not p.exists():
        return []
    with open(p, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _json(p, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def summary(data=ROOT / "data", snap=None, test=False):
    """→ (текст повідомлення, новий знімок)."""
    from . import site
    D = site.collect(data)
    snap = snap or {}
    prev = snap.get("balances", {})
    day = (D.get("last_run") or "")[:10] or max((s["run_date"] for s in _csv(data / "signals.csv")), default="")
    dmy = ".".join(reversed(day.split("-"))) if day else "—"
    b = D["budget"]
    L = [f"<b>📈 Trading Lab</b> · {dmy}" + (" · <i>тест</i>" if test else ""),
         f"ШІ: {money(b['month'])} / {money(b['monthly_cap'])} за місяць"]
    new_bal = {}
    for cat, title in CATS.items():
        L += ["", f"<b>{title}</b>"]
        for a in D["cats"][cat]["accounts"]:
            key = f"{a['strategy']}|{cat}"
            eq = round(a["equity"], 2)
            new_bal[key] = eq
            ic, ch = change(eq, prev.get(key, D["start_balance"]))
            L.append(f"{ic} {e(a['label'])}: <b>{money(eq)}</b> ({ch})")

    trades = _csv(data / "trades.csv")
    signals = [s for s in _csv(data / "signals.csv") if s.get("run_date") == day] if day else []
    new_trades = trades[snap.get("trades", 0):]
    real_closed = [t for t in new_trades if t["book"] == "real"]
    shadow_closed = [t for t in new_trades if t["book"] != "real"]
    opened = sum(1 for s in signals for n in STRATEGIES if str(s.get(n, "")).startswith(("відкрито", "заявка")))
    vetoed = sum(1 for s in signals for n in STRATEGIES if "вето" in str(s.get(n, "")))

    L += ["", "<b>Події за день</b>"]
    if not signals and not new_trades:
        L.append("Сьогодні нових сигналів немає — чекаємо.")
    else:
        if real_closed:
            pnl = sum(float(t["pnl"]) for t in real_closed)
            wins = sum(float(t["pnl"]) > 0 for t in real_closed)
            L.append(f"• Закрито угод: {len(real_closed)} ({wins} у плюсі) · разом {money(pnl, True)}")
            for t in real_closed[:MAX_ITEMS]:
                L.append(f"   {e(t['asset'])} {e(t['side'])} · {e(STRATEGIES[t['strategy']]['label'])}: "
                         f"{money(float(t['pnl']), True)} ({e(t['exit_reason'])})")
            if len(real_closed) > MAX_ITEMS:
                L.append(f"   … і ще {len(real_closed) - MAX_ITEMS}")
        if shadow_closed:
            sp = sum(float(t["pnl"]) for t in shadow_closed)
            L.append(f"• Тіньових закрито: {len(shadow_closed)} · вето {'вберегло' if sp <= 0 else 'коштувало'} {money(abs(sp))}")
        if signals:
            L.append(f"• Нових сигналів: {len(signals)} · відкрито/заявок: {opened}" + (f" · вето ШІ: {vetoed}" if vetoed else ""))
            for s in sorted(signals, key=lambda s: -int(s["strength"]))[:MAX_ITEMS]:
                line = f"   {e(s['asset'])} {e(s['direction'])} · сила {e(s['strength'])}/10"
                if s.get("ai_status") == "ok" and s.get("risk_level"):
                    line += f" · ШІ: ризик {RISK.get(s['risk_level'], e(s['risk_level']))}, {VERD.get(s['verdict'], e(s['verdict']))}"
                    L.append(line)
                    if s.get("devils_advocate"):
                        L.append(f"   <i>Адвокат диявола: {e(short(s['devils_advocate']))}</i>")
                else:
                    L.append(line)
        elif not real_closed and not shadow_closed:
            L.append("Сьогодні нових сигналів немає — чекаємо.")
    L += ["", f'<a href="{PAGE}">Відкрити дашборд →</a>']
    text = "\n".join(L)
    if len(text) > 4000:  # ліміт Telegram — 4096 символів
        text = text[:3900].rsplit("\n", 1)[0] + f'\n…\n\n<a href="{PAGE}">Повністю — на дашборді →</a>'
    return text, dict(balances=new_bal, trades=len(trades), day=day)


def send(text):
    """True — надіслано. Будь-яка проблема → повідомлення в лог і False (без винятків)."""
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(), os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat:
        print("Telegram: TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID не задано — відправку пропущено")
        return False
    body = json.dumps(dict(chat_id=chat, text=text, parse_mode="HTML", disable_web_page_preview=True)).encode()
    for attempt in range(3):
        try:
            req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=body,
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=20) as r:
                if json.loads(r.read().decode()).get("ok"):
                    print("Telegram: зведення надіслано")
                    return True
        except urllib.error.HTTPError as err:
            try:
                why = json.loads(err.read().decode()).get("description", "")
            except Exception:  # noqa: BLE001
                why = ""
            print(f"Telegram: помилка {err.code} {why}".replace(token, "***"))
            if err.code in (400, 401, 403, 404):  # неправильний токен/chat_id — повтор не допоможе
                return False
        except Exception as err:  # noqa: BLE001 — мережа/таймаут: не ламаємо запуск
            print(f"Telegram: недоступний ({type(err).__name__})")
        time.sleep(3 * (attempt + 1))
    return False


def main(argv):
    test, only_print = "--test-telegram" in argv, "--print" in argv
    rest = [a for a in argv if not a.startswith("--")]
    data = Path(rest[0]) if rest else ROOT / "data"
    snap_path = data / "telegram.json"
    try:
        snap = _json(snap_path, {})
        text, new = summary(data, snap, test)
    except Exception as err:  # noqa: BLE001 — збій зведення не має ламати запуск
        print(f"Telegram: не вдалося скласти зведення ({type(err).__name__}: {err})")
        return
    if only_print:
        print(text)
        return
    send(text)
    if not test:  # знімок оновлюємо завжди (і без токена), щоб «сьогодні» не накопичувалось
        snap_path.write_text(json.dumps(new, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main(sys.argv[1:])
