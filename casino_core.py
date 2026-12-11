"""Казино-модуль WANEIRU: краш, міни, плінко, кейси. Валюта — Telegram Stars (цілі числа).

Модуль не залежить від aiogram/aiohttp: приймає sqlite3-з'єднання (row_factory=sqlite3.Row)
і повертає прості dict. Уся логіка раундів — на сервері; клієнт лише показує результат.
Налаштування зберігаються в таблиці settings (ключ casino_cfg) і змінюються з адмін-панелі.
"""
import copy
import json
import math
import secrets
import time
from datetime import datetime

_rng = secrets.SystemRandom()

# Фіксовані стелі множників (не налаштовуються в адмінці)
CRASH_CAP = 5.0         # макс. множник ракети
MINES_CAP = 3.0         # макс. множник мін
PLINKO_CAP = 3.0        # макс. множник плінко
# Розподіл точок краху ракети (%, сума = 100). Показується гравцям у грі.
CRASH_BANDS = [   # (від, до, шанс %)
    (1.00, 1.00, 33),   # крах на старті
    (1.00, 1.99, 50),
    (2.00, 3.00, 10),
    (3.00, 4.00, 6),
    (5.00, 5.00, 1),    # максимум
]
BET_WINDOW = 8.0        # сек: відлік перед стартом ракети (приймаємо ставки)
CRASH_PAUSE = 3.5       # сек: пауза після краху до нового відліку
CRASH_K = 0.09          # швидкість росту множника: m(t) = exp(K * t)
CRASH_LAG = 0.15        # допуск на затримку мережі (сек) при cash out
MINES_CELLS = 25

# Таблиці множників плінко (форма). Фактичний RTP підганяється під налаштування адміна.
PLINKO_BASE = {
    8: {
        "low": [5.6, 2.1, 1.1, 1, 0.5, 1, 1.1, 2.1, 5.6],
        "med": [13, 3, 1.3, 0.7, 0.4, 0.7, 1.3, 3, 13],
        "high": [29, 4, 1.5, 0.3, 0.2, 0.3, 1.5, 4, 29],
    },
    12: {
        "low": [10, 3, 1.6, 1.4, 1.1, 1, 0.5, 1, 1.1, 1.4, 1.6, 3, 10],
        "med": [33, 11, 4, 2, 1.1, 0.6, 0.3, 0.6, 1.1, 2, 4, 11, 33],
        "high": [170, 24, 8.1, 2, 0.7, 0.2, 0.2, 0.2, 0.7, 2, 8.1, 24, 170],
    },
    16: {
        "low": [16, 9, 2, 1.4, 1.4, 1.2, 1.1, 1, 0.5, 1, 1.1, 1.2, 1.4, 1.4, 2, 9, 16],
        "med": [110, 41, 10, 5, 3, 1.5, 1, 0.5, 0.3, 0.5, 1, 1.5, 3, 5, 10, 41, 110],
        "high": [1000, 130, 26, 9, 4, 2, 0.2, 0.2, 0.2, 0.2, 0.2, 2, 4, 9, 26, 130, 1000],
    },
}

DEFAULT_CFG = {
    "enabled": True,
    "min_deposit": 10,
    "max_deposit": 10000,
    "deposit_presets": [25, 50, 100, 250, 500],
    "wager_mult": 1.0,          # скільки разів треба прокрутити поповнення перед переказом на основний баланс
    "to_main": True,            # дозволити переказ виграшу на основний баланс (звідти вже вивід)
    "min_to_main": 50,
    "from_main": True,          # дозволити грати з основного (реферального) балансу
    "max_win": 20000,           # стеля виплати за один раунд
    "ref_pct": 3,               # % від поповнень друга, що йде рефереру на баланс гри
    "crash": {"enabled": True, "rtp": 90, "min_bet": 1, "max_bet": 150, "max_mult": 100},
    "mines": {"enabled": True, "rtp": 90, "min_bet": 1, "max_bet": 150,
              "min_mines": 1, "max_mines": 20, "default_mines": 3},
    "plinko": {"enabled": True, "rtp": 90, "min_bet": 1, "max_bet": 150, "max_mult": 26},
    "cases": [
        {"id": 1, "name": "Бронзовий", "emoji": "🥉", "price": 10, "enabled": True,
         "prizes": [{"stars": 2, "w": 35}, {"stars": 5, "w": 30}, {"stars": 10, "w": 21},
                    {"stars": 20, "w": 9}, {"stars": 50, "w": 4}, {"stars": 100, "w": 1}]},
        {"id": 2, "name": "Срібний", "emoji": "🥈", "price": 50, "enabled": True,
         "prizes": [{"stars": 10, "w": 35}, {"stars": 25, "w": 30}, {"stars": 50, "w": 21},
                    {"stars": 100, "w": 9}, {"stars": 250, "w": 4}, {"stars": 500, "w": 1}]},
        {"id": 3, "name": "Золотий", "emoji": "🥇", "price": 200, "enabled": True,
         "prizes": [{"stars": 50, "w": 35}, {"stars": 100, "w": 31}, {"stars": 200, "w": 20},
                    {"stars": 400, "w": 9}, {"stars": 1000, "w": 4.5}, {"stars": 2500, "w": 0.5}]},
    ],
}


class CasinoError(Exception):
    pass


def game_cap(base, game_max=None):
    return min(float(base), float(game_max)) if game_max else float(base)


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ----------------------------------------------------------------- схема

SCHEMA = """
CREATE TABLE IF NOT EXISTS casino_balances (
    user_id INTEGER PRIMARY KEY,
    balance INTEGER NOT NULL DEFAULT 0,
    wager_left INTEGER NOT NULL DEFAULT 0,
    total_dep INTEGER NOT NULL DEFAULT 0,
    total_bet INTEGER NOT NULL DEFAULT 0,
    total_won INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS casino_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    amount INTEGER NOT NULL,
    balance_after INTEGER NOT NULL,
    meta TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_casino_log_user ON casino_log(user_id, id);
CREATE TABLE IF NOT EXISTS casino_skins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id TEXT NOT NULL,
    uniq TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    rot INTEGER NOT NULL DEFAULT 0,
    created INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS casino_kv (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS casino_deposits (
    charge_id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    amount INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS casino_rounds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    game TEXT NOT NULL,
    bet INTEGER NOT NULL,
    state TEXT,
    status TEXT NOT NULL,
    payout INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_casino_rounds_user ON casino_rounds(user_id, game, status);
"""


UNIFY_TRIGGER = """
CREATE TRIGGER IF NOT EXISTS trg_orders_to_game_balance
AFTER UPDATE OF status ON orders
WHEN NEW.status='completed' AND OLD.status!='completed' AND NEW.to_balance=1 AND NEW.order_type='buy_stars'
BEGIN
  UPDATE users SET balance_stars=COALESCE(balance_stars,0)+CAST(NEW.quantity AS INTEGER) WHERE id=NEW.user_id;
  INSERT OR IGNORE INTO casino_deposits(charge_id,user_id,amount,created_at)
    VALUES('order:'||NEW.id, NEW.user_id, CAST(NEW.quantity AS INTEGER), datetime('now','localtime'));
  INSERT INTO casino_log(user_id,kind,amount,balance_after,meta,created_at)
    SELECT NEW.user_id,'deposit',CAST(NEW.quantity AS INTEGER),balance_stars,'{"order":'||NEW.id||'}',datetime('now','localtime')
    FROM users WHERE id=NEW.user_id;
  UPDATE users SET balance_stars=COALESCE(balance_stars,0)+
      CAST(CAST(NEW.quantity AS INTEGER)*COALESCE(CAST(json_extract((SELECT value FROM settings WHERE key='casino_cfg'),'$.ref_pct') AS INTEGER),3)/100 AS INTEGER)
    WHERE id=(SELECT referrer_id FROM users WHERE id=NEW.user_id AND referrer_id IS NOT NULL AND referrer_id!=0 AND referrer_id!=NEW.user_id)
      AND CAST(NEW.quantity AS INTEGER)*COALESCE(CAST(json_extract((SELECT value FROM settings WHERE key='casino_cfg'),'$.ref_pct') AS INTEGER),3)/100>0;
  INSERT INTO casino_log(user_id,kind,amount,balance_after,meta,created_at)
    SELECT u.referrer_id,'ref',
      CAST(NEW.quantity AS INTEGER)*COALESCE(CAST(json_extract((SELECT value FROM settings WHERE key='casino_cfg'),'$.ref_pct') AS INTEGER),3)/100,
      r.balance_stars,'{"friend":'||NEW.user_id||',"order":'||NEW.id||'}',datetime('now','localtime')
    FROM users u JOIN users r ON r.id=u.referrer_id
    WHERE u.id=NEW.user_id AND u.referrer_id IS NOT NULL AND u.referrer_id!=0 AND u.referrer_id!=NEW.user_id
      AND CAST(NEW.quantity AS INTEGER)*COALESCE(CAST(json_extract((SELECT value FROM settings WHERE key='casino_cfg'),'$.ref_pct') AS INTEGER),3)/100>0;
END;
"""


def init_db(db):
    db.executescript(SCHEMA)
    cols = {r["name"] for r in db.execute("PRAGMA table_info(orders)").fetchall()}
    if cols:
        if "to_balance" not in cols:
            db.execute("ALTER TABLE orders ADD COLUMN to_balance INTEGER NOT NULL DEFAULT 0")
        db.executescript(UNIFY_TRIGGER)
    # одноразова міграція: окремий баланс гри -> єдиний баланс магазину
    if not db.execute("SELECT 1 FROM casino_kv WHERE k='unified'").fetchone():
        for r in db.execute("SELECT user_id, balance FROM casino_balances WHERE balance>0").fetchall():
            db.execute("UPDATE users SET balance_stars=COALESCE(balance_stars,0)+? WHERE id=?", (int(r["balance"]), r["user_id"]))
        db.execute("UPDATE casino_balances SET balance=0, wager_left=0")
        db.execute("INSERT INTO casino_kv(k,v) VALUES('unified','1')")
    db.commit()


class _Tx:
    """Транзакція: BEGIN IMMEDIATE, якщо ще не відкрита; commit/rollback на виході."""

    def __init__(self, db):
        self.db = db
        self.own = False

    def __enter__(self):
        if not self.db.in_transaction:
            self.db.execute("BEGIN IMMEDIATE")
            self.own = True
        return self.db

    def __exit__(self, et, ev, tb):
        if self.own:
            if et is None:
                self.db.commit()
            else:
                self.db.rollback()
        return False


# ----------------------------------------------------------------- конфіг

def _merge(base, over):
    out = copy.deepcopy(base)
    if not isinstance(over, dict):
        return out
    for k, v in over.items():
        if k == "cases" and isinstance(v, list):
            out["cases"] = v
        elif isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def _num(v, lo, hi, default, integer=True):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    if math.isnan(x) or math.isinf(x):
        return default
    x = max(lo, min(hi, x))
    return int(round(x)) if integer else round(x, 4)


def sanitize_cfg(raw):
    """Приводить конфіг до безпечного вигляду (межі, типи). Викликається при читанні й збереженні."""
    c = _merge(DEFAULT_CFG, raw if isinstance(raw, dict) else {})
    out = {}
    out["enabled"] = bool(c["enabled"])
    out["min_deposit"] = _num(c["min_deposit"], 1, 100000, 10)
    out["max_deposit"] = max(out["min_deposit"], _num(c["max_deposit"], 1, 100000, 10000))
    presets = c.get("deposit_presets") if isinstance(c.get("deposit_presets"), list) else DEFAULT_CFG["deposit_presets"]
    out["deposit_presets"] = [p for p in (_num(x, 1, 100000, 0) for x in presets[:8]) if p > 0] or [25, 50, 100]
    out["wager_mult"] = _num(c["wager_mult"], 0, 100, 1.0, integer=False)
    out["to_main"] = bool(c["to_main"])
    out["min_to_main"] = _num(c["min_to_main"], 1, 1000000, 50)
    out["from_main"] = bool(c["from_main"])
    out["max_win"] = _num(c["max_win"], 1, 10 ** 9, 20000)
    out["ref_pct"] = _num(c.get("ref_pct", 3), 0, 50, 3, integer=False)

    for g, extra in (("crash", ("max_mult",)), ("mines", ("min_mines", "max_mines", "default_mines")), ("plinko", ())):
        s = c[g]
        d = {"enabled": bool(s["enabled"]), "rtp": _num(s["rtp"], 1, 100, 90, integer=False)}
        d["min_bet"] = _num(s["min_bet"], 1, 10 ** 7, 1)
        d["max_bet"] = max(d["min_bet"], _num(s["max_bet"], 1, 10 ** 7, 150))
        if g == "crash":
            d["max_mult"] = _num(s["max_mult"], 2, 10000, 100)
        if g == "plinko":
            d["max_mult"] = _num(s.get("max_mult", 26), 3, 1000, 26)
        if g == "mines":
            d["min_mines"] = _num(s["min_mines"], 1, MINES_CELLS - 1, 1)
            d["max_mines"] = max(d["min_mines"], _num(s["max_mines"], 1, MINES_CELLS - 1, 20))
            d["default_mines"] = max(d["min_mines"], min(d["max_mines"], _num(s["default_mines"], 1, MINES_CELLS - 1, 3)))
        out[g] = d

    cases = []
    for i, k in enumerate((c.get("cases") if isinstance(c.get("cases"), list) else [])[:3]):
        if not isinstance(k, dict):
            continue
        prizes = []
        for p in (k.get("prizes") if isinstance(k.get("prizes"), list) else [])[:20]:
            if not isinstance(p, dict):
                continue
            stars = _num(p.get("stars"), 0, 10 ** 7, 0)
            w = _num(p.get("w"), 0, 10 ** 6, 0, integer=False)
            if w > 0:
                prizes.append({"stars": stars, "w": w})
        if not prizes:
            prizes = [{"stars": 1, "w": 1}]
        cases.append({
            "id": i + 1,
            "name": str(k.get("name") or f"Кейс {i + 1}")[:24],
            "emoji": str(k.get("emoji") or "🎁")[:4],
            "price": _num(k.get("price"), 1, 10 ** 7, 10),
            "enabled": bool(k.get("enabled", True)),
            "prizes": sorted(prizes, key=lambda p: p["stars"]),
        })
    while len(cases) < 3:
        cases.append(copy.deepcopy(DEFAULT_CFG["cases"][len(cases)]))
    out["cases"] = cases
    return out


def get_cfg(db):
    row = db.execute("SELECT value FROM settings WHERE key='casino_cfg'").fetchone()
    raw = None
    if row and row["value"]:
        try:
            raw = json.loads(row["value"])
        except ValueError:
            raw = None
    return sanitize_cfg(raw)


def set_cfg(db, raw):
    cfg = sanitize_cfg(raw)
    db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('casino_cfg',?)", (json.dumps(cfg, ensure_ascii=False),))
    db.commit()
    return cfg


def case_rtp(case):
    tot = sum(p["w"] for p in case["prizes"])
    ev = sum(p["stars"] * p["w"] for p in case["prizes"]) / tot if tot else 0
    return ev / case["price"] * 100 if case["price"] else 0


def plinko_table(rows, risk, rtp, cap=0):
    """Множники плінко під цільовий RTP. cap — стеля множника: значення вище cap обрізаються,
    решта підтягується вгору, щоб RTP лишився цільовим."""
    base = PLINKO_BASE[rows][risk]
    n = rows
    probs = [math.comb(n, i) / 2 ** n for i in range(n + 1)]
    target = rtp / 100.0
    tbl = [m * target / sum(p * x for p, x in zip(probs, base)) for m in base]
    if cap and cap > 0:
        for _ in range(60):
            capped = [min(m, cap) for m in tbl]
            fixed = sum(p * m for p, m in zip(probs, capped) if m >= cap)
            free = sum(p * m for p, m in zip(probs, capped) if m < cap)
            if free <= 0:
                break
            k = (target - fixed) / free
            nt = [cap if m >= cap else m * k for m in capped]
            if all(abs(a - b) < 1e-9 for a, b in zip(nt, tbl)):
                tbl = nt
                break
            tbl = nt
    return [round(m, 2) for m in tbl]


def plinko_real_rtp(rows, risk, rtp, cap=0):
    tbl = plinko_table(rows, risk, rtp, cap)
    return sum(math.comb(rows, i) / 2 ** rows * m for i, m in enumerate(tbl)) * 100


def mines_mult(mines, picks, rtp):
    """Множник після `picks` безпечних відкриттів (rtp — у відсотках)."""
    if picks <= 0:
        return 1.0
    safe = MINES_CELLS - mines
    if picks > safe:
        return 0.0
    prob = math.comb(safe, picks) / math.comb(MINES_CELLS, picks)
    return max(1.0, math.floor((rtp / 100.0) / prob * 100) / 100)


def crash_mult(elapsed):
    return math.floor(math.exp(CRASH_K * max(0.0, elapsed)) * 100) / 100


# ----------------------------------------------------------------- баланс

def _ensure(db, uid):
    db.execute("INSERT OR IGNORE INTO casino_balances(user_id,balance,wager_left,updated_at) VALUES(?,0,0,?)", (uid, now()))


def _main_bal(db, uid):
    r = db.execute("SELECT balance_stars FROM users WHERE id=?", (uid,)).fetchone()
    return int(r["balance_stars"] or 0) if r else 0


def get_balance(db, uid):
    """Єдиний баланс: той самий, що в магазині (users.balance_stars)."""
    _ensure(db, uid)
    r = db.execute("SELECT * FROM casino_balances WHERE user_id=?", (uid,)).fetchone()
    return {"balance": _main_bal(db, uid), "wager_left": 0, "total_dep": int(r["total_dep"]),
            "total_bet": int(r["total_bet"]), "total_won": int(r["total_won"])}


def _credit(db, uid, amount, kind, meta=None):
    _ensure(db, uid)
    db.execute("UPDATE users SET balance_stars=COALESCE(balance_stars,0)+? WHERE id=?", (amount, uid))
    bal = _main_bal(db, uid)
    db.execute("INSERT INTO casino_log(user_id,kind,amount,balance_after,meta,created_at) VALUES(?,?,?,?,?,?)",
               (uid, kind, amount, bal, json.dumps(meta, ensure_ascii=False) if meta is not None else None, now()))
    return int(bal)


def _debit_bet(db, uid, amount, kind, meta=None):
    _ensure(db, uid)
    cur = db.execute("UPDATE users SET balance_stars=balance_stars-? WHERE id=? AND COALESCE(balance_stars,0)>=?",
                     (amount, uid, amount))
    if cur.rowcount != 1:
        raise CasinoError("Недостатньо зірок на балансі")
    db.execute("UPDATE casino_balances SET total_bet=total_bet+?, updated_at=? WHERE user_id=?", (amount, now(), uid))
    bal = _main_bal(db, uid)
    db.execute("INSERT INTO casino_log(user_id,kind,amount,balance_after,meta,created_at) VALUES(?,?,?,?,?,?)",
               (uid, kind, -amount, bal, json.dumps(meta, ensure_ascii=False) if meta is not None else None, now()))
    return int(bal)


def _pay_win(db, uid, amount, kind, meta=None):
    if amount > 0:
        db.execute("UPDATE casino_balances SET total_won=total_won+? WHERE user_id=?", (amount, uid))
        return _credit(db, uid, amount, kind, meta)
    return get_balance(db, uid)["balance"]


def _payout(cfg, bet, mult):
    return int(min(math.floor(bet * mult + 1e-9), cfg["max_win"]))


def deposit_credit(db, uid, amount, charge_id):  # більше не використовується (баланс єдиний)
    """Зараховує оплату Stars. Ідемпотентно за charge_id. Повертає новий баланс або None, якщо вже було."""
    cfg = get_cfg(db)
    amount = int(amount)
    if amount <= 0:
        raise CasinoError("Некоректна сума")
    with _Tx(db):
        if db.execute("SELECT 1 FROM casino_deposits WHERE charge_id=?", (charge_id,)).fetchone():
            return None
        db.execute("INSERT INTO casino_deposits(charge_id,user_id,amount,created_at) VALUES(?,?,?,?)",
                   (charge_id, uid, amount, now()))
        _ensure(db, uid)
        db.execute("UPDATE casino_balances SET total_dep=total_dep+?, wager_left=wager_left+? WHERE user_id=?",
                   (amount, int(math.ceil(amount * cfg["wager_mult"])), uid))
        return _credit(db, uid, amount, "deposit", {"charge": charge_id})


def transfer_to_main(db, uid, amount):
    raise CasinoError("Баланс єдиний з магазином — переказ не потрібен")
    cfg = get_cfg(db)
    amount = _int(amount)
    if not cfg["to_main"]:
        raise CasinoError("Переказ на основний баланс вимкнено")
    if amount < cfg["min_to_main"]:
        raise CasinoError(f"Мінімум для переказу — {cfg['min_to_main']} ⭐")
    with _Tx(db):
        b = get_balance(db, uid)
        if b["wager_left"] > 0:
            raise CasinoError(f"Спочатку прокрутіть ще {b['wager_left']} ⭐ у іграх (відіграш поповнення)")
        if b["balance"] < amount:
            raise CasinoError("Недостатньо зірок на балансі гри")
        db.execute("UPDATE users SET balance_stars=balance_stars+? WHERE id=?", (amount, uid))
        nb = _credit(db, uid, -amount, "to_main")
    return nb


def transfer_from_main(db, uid, amount):
    raise CasinoError("Баланс єдиний з магазином — переказ не потрібен")
    cfg = get_cfg(db)
    amount = _int(amount)
    if not cfg["from_main"]:
        raise CasinoError("Ігри з основного балансу вимкнено")
    if amount < 1:
        raise CasinoError("Вкажіть суму")
    with _Tx(db):
        cur = db.execute("UPDATE users SET balance_stars=balance_stars-? WHERE id=? AND balance_stars>=?", (amount, uid, amount))
        if cur.rowcount != 1:
            raise CasinoError("Недостатньо зірок на основному балансі")
        return _credit(db, uid, amount, "from_main")


def _int(v):
    try:
        x = int(v)
    except (TypeError, ValueError):
        raise CasinoError("Введіть ціле число")
    return x


def _check_game(cfg, game, bet):
    if not cfg["enabled"]:
        raise CasinoError("Казино тимчасово вимкнено")
    g = cfg[game]
    if not g["enabled"]:
        raise CasinoError("Ця гра тимчасово вимкнена")
    bet = _int(bet)
    if bet < g["min_bet"] or bet > g["max_bet"]:
        raise CasinoError(f"Ставка від {g['min_bet']} до {g['max_bet']} ⭐")
    return g, bet


def _round_new(db, uid, game, bet, state):
    cur = db.execute("INSERT INTO casino_rounds(user_id,game,bet,state,status,created_at) VALUES(?,?,?,?,'active',?)",
                     (uid, game, bet, json.dumps(state), now()))
    return cur.lastrowid


def _round_done(db, rid, payout, status, state=None):
    if state is not None:
        db.execute("UPDATE casino_rounds SET state=?, status=?, payout=?, finished_at=? WHERE id=?",
                   (json.dumps(state), status, payout, now(), rid))
    else:
        db.execute("UPDATE casino_rounds SET status=?, payout=?, finished_at=? WHERE id=?", (status, payout, now(), rid))


def _round_instant(db, uid, game, bet, payout, state):
    db.execute("INSERT INTO casino_rounds(user_id,game,bet,state,status,payout,created_at,finished_at) VALUES(?,?,?,?,?,?,?,?)",
               (uid, game, bet, json.dumps(state), "won" if payout >= bet else "lost", payout, now(), now()))


def _active(db, uid, game):
    r = db.execute("SELECT * FROM casino_rounds WHERE user_id=? AND game=? AND status='active' ORDER BY id DESC LIMIT 1",
                   (uid, game)).fetchone()
    if not r:
        return None
    return {"id": r["id"], "bet": int(r["bet"]), "state": json.loads(r["state"] or "{}")}


# ----------------------------------------------------------------- CRASH
# Раунди спільні для всіх: відлік -> політ -> крах -> пауза -> новий відлік. Ракета літає й без ставок.

def _crash_point(rtp, max_mult):
    e = 1.0 - rtp / 100.0
    u = _rng.random()
    cp = math.floor(100.0 * (1.0 - e) / (1.0 - u)) / 100.0
    return max(1.0, min(float(max_mult), cp))


def _crash_band_point():
    r = _rng.random() * sum(b[2] for b in CRASH_BANDS)
    acc = 0.0
    for lo, hi, w in CRASH_BANDS:
        acc += w
        if r < acc:
            return round(lo + (hi - lo) * _rng.random(), 2) if hi > lo else float(lo)
    return 1.0


def crash_global(db, cfg=None):
    """Поточний спільний раунд; за потреби створює наступний. Викликати всередині транзакції."""
    cfg = cfg or get_cfg(db)
    t = time.time()
    row = db.execute("SELECT v FROM casino_kv WHERE k='crash_g'").fetchone()
    g = None
    if row:
        try:
            g = json.loads(row["v"])
        except ValueError:
            g = None
    if g is None or t >= g["end"] + CRASH_PAUSE:
        cap = game_cap(CRASH_CAP, cfg["crash"]["max_mult"])
        raw = _crash_band_point()
        capped = raw >= cap
        cp = min(raw, cap)
        hist = ([g["cp"]] + g.get("hist", []))[:12] if g else []
        start = t + BET_WINDOW
        dur = math.log(max(cp, 1.000001)) / CRASH_K if cp > 1.0 else 0.0
        g = {"gid": (g["gid"] + 1) if g else 1, "cp": cp, "capped": capped, "cap": cap,
             "start": start, "end": start + dur, "hist": hist}
        db.execute("INSERT OR REPLACE INTO casino_kv(k,v) VALUES('crash_g',?)", (json.dumps(g),))
    return g


def _crash_settle(db, uid, act, cfg):
    """Розраховує раунд гравця, якщо він уже закінчився (крах / авто-вивід / стеля). Повертає dict або None."""
    st = act["state"]
    m = crash_mult(time.time() - st["t0"])
    cp, auto = st["cp"], st.get("auto")
    if auto and cp >= auto and m >= auto:
        res = ("won", auto)
    elif m >= cp:
        res = ("won", cp) if st.get("capped") else ("lost", cp)
    else:
        return None
    if res[0] == "won":
        pay = _payout(cfg, act["bet"], res[1])
        st["mult"] = res[1]
        bal = _pay_win(db, uid, pay, "win_crash", {"mult": res[1]})
        _round_done(db, act["id"], pay, "won", st)
        return {"state": "won", "mult": res[1], "payout": pay, "balance": bal}
    _round_done(db, act["id"], 0, "lost", st)
    return {"state": "lost"}


def crash_start(db, uid, bet, auto=None):
    cfg = get_cfg(db)
    g, bet = _check_game(cfg, "crash", bet)
    cap = game_cap(CRASH_CAP, g["max_mult"])
    auto_v = None
    if auto not in (None, "", 0, "0"):
        try:
            auto_v = round(float(auto), 2)
        except (TypeError, ValueError):
            raise CasinoError("Некоректний авто-вивід")
        if auto_v < 1.01 or auto_v > cap:
            raise CasinoError(f"Авто-вивід від 1.01x до {cap:g}x")
    with _Tx(db):
        gl = crash_global(db, cfg)
        act = _active(db, uid, "crash")
        if act:
            if _crash_settle(db, uid, act, cfg) is None:
                raise CasinoError("У вас вже є ставка в цьому раунді")
        if time.time() >= gl["start"]:
            raise CasinoError("Раунд уже стартував — зроби ставку під час відліку")
        bal = _debit_bet(db, uid, bet, "bet_crash")
        st = {"gid": gl["gid"], "cp": gl["cp"], "capped": gl["capped"], "t0": gl["start"]}
        if auto_v is not None:
            st["auto"] = auto_v
        rid = _round_new(db, uid, "crash", bet, st)
        return {"round_id": rid, "bet": bet, "gid": gl["gid"], "balance": bal}


def crash_round(db, uid):
    cfg = get_cfg(db)
    with _Tx(db):
        gl = crash_global(db, cfg)
        t = time.time()
        mine = None
        act = _active(db, uid, "crash")
        if act:
            r = _crash_settle(db, uid, act, cfg)
            mine = ({**r, "bet": act["bet"]} if r else {"state": "active", "bet": act["bet"]})
        else:
            row = db.execute("SELECT * FROM casino_rounds WHERE user_id=? AND game='crash' ORDER BY id DESC LIMIT 1",
                             (uid,)).fetchone()
            if row:
                stt = json.loads(row["state"] or "{}")
                if stt.get("gid") == gl["gid"]:
                    mine = {"state": row["status"], "bet": int(row["bet"]), "payout": int(row["payout"] or 0),
                            "mult": stt.get("mult", 0)}
        phase = "bet" if t < gl["start"] else ("fly" if t < gl["end"] else "crash")
        res = {"now": t, "gid": gl["gid"], "phase": phase, "start": gl["start"], "k": CRASH_K, "cap": gl["cap"],
               "hist": gl["hist"], "mine": mine, "balance": get_balance(db, uid)["balance"]}
        if phase == "crash":
            res["cp"] = gl["cp"]
            res["capped"] = gl["capped"]
        return res


def crash_cashout(db, uid):
    cfg = get_cfg(db)
    with _Tx(db):
        act = _active(db, uid, "crash")
        if not act:
            raise CasinoError("Немає активної ставки")
        r = _crash_settle(db, uid, act, cfg)
        if r:
            if r["state"] == "won":
                return {"win": True, "mult": r["mult"], "payout": r["payout"], "balance": r["balance"]}
            return {"win": False, "balance": get_balance(db, uid)["balance"]}
        st = act["state"]
        if time.time() < st["t0"]:
            raise CasinoError("Ракета ще не стартувала")
        m = max(1.0, crash_mult(time.time() - st["t0"] - CRASH_LAG))
        pay = _payout(cfg, act["bet"], m)
        st["mult"] = m
        bal = _pay_win(db, uid, pay, "win_crash", {"mult": m})
        _round_done(db, act["id"], pay, "won", st)
        return {"win": True, "mult": m, "payout": pay, "balance": bal}


# ----------------------------------------------------------------- MINES

def mines_start(db, uid, bet, mines):
    cfg = get_cfg(db)
    g, bet = _check_game(cfg, "mines", bet)
    mines = _int(mines)
    if mines < g["min_mines"] or mines > g["max_mines"]:
        raise CasinoError(f"Мін: від {g['min_mines']} до {g['max_mines']}")
    if mines_mult(mines, 1, g["rtp"]) > MINES_CAP:
        raise CasinoError(f"Максимум x{MINES_CAP:g}: оберіть менше мін")
    with _Tx(db):
        if _active(db, uid, "mines"):
            raise CasinoError("У вас вже є активна гра в міни")
        bal = _debit_bet(db, uid, bet, "bet_mines")
        pos = sorted(_rng.sample(range(MINES_CELLS), mines))
        rid = _round_new(db, uid, "mines", bet, {"mines": pos, "open": [], "m": mines})
        return {"round_id": rid, "bet": bet, "mines": mines, "open": [], "mult": 1.0,
                "next": mines_mult(mines, 1, g["rtp"]), "balance": bal}


def mines_state(db, uid):
    cfg = get_cfg(db)
    act = _active(db, uid, "mines")
    if not act:
        return None
    st = act["state"]
    k = len(st["open"])
    return {"round_id": act["id"], "bet": act["bet"], "mines": st["m"], "open": st["open"],
            "mult": mines_mult(st["m"], k, cfg["mines"]["rtp"]),
            "next": mines_mult(st["m"], k + 1, cfg["mines"]["rtp"])}


def mines_pick(db, uid, idx):
    cfg = get_cfg(db)
    idx = _int(idx)
    if idx < 0 or idx >= MINES_CELLS:
        raise CasinoError("Некоректна клітинка")
    with _Tx(db):
        act = _active(db, uid, "mines")
        if not act:
            raise CasinoError("Немає активної гри")
        st = act["state"]
        if idx in st["open"]:
            raise CasinoError("Клітинка вже відкрита")
        if idx in st["mines"]:
            st["open"].append(idx)
            _round_done(db, act["id"], 0, "lost", st)
            return {"boom": True, "mines": st["mines"], "open": st["open"], "payout": 0,
                    "balance": get_balance(db, uid)["balance"]}
        st["open"].append(idx)
        k = len(st["open"])
        mult = mines_mult(st["m"], k, cfg["mines"]["rtp"])
        if k >= MINES_CELLS - st["m"] or mines_mult(st["m"], k + 1, cfg["mines"]["rtp"]) > MINES_CAP:
            pay = _payout(cfg, act["bet"], mult)
            bal = _pay_win(db, uid, pay, "win_mines", {"mult": mult})
            _round_done(db, act["id"], pay, "won", st)
            return {"boom": False, "done": True, "mult": mult, "payout": pay, "mines": st["mines"],
                    "open": st["open"], "balance": bal}
        db.execute("UPDATE casino_rounds SET state=? WHERE id=?", (json.dumps(st), act["id"]))
        return {"boom": False, "done": False, "open": st["open"], "mult": mult,
                "next": mines_mult(st["m"], k + 1, cfg["mines"]["rtp"]), "potential": _payout(cfg, act["bet"], mult)}


def mines_cashout(db, uid):
    cfg = get_cfg(db)
    with _Tx(db):
        act = _active(db, uid, "mines")
        if not act:
            raise CasinoError("Немає активної гри")
        st = act["state"]
        k = len(st["open"])
        if k < 1:
            raise CasinoError("Відкрийте хоча б одну клітинку")
        mult = mines_mult(st["m"], k, cfg["mines"]["rtp"])
        pay = _payout(cfg, act["bet"], mult)
        bal = _pay_win(db, uid, pay, "win_mines", {"mult": mult})
        _round_done(db, act["id"], pay, "won", st)
        return {"done": True, "mult": mult, "payout": pay, "mines": st["mines"], "open": st["open"], "balance": bal}


# ----------------------------------------------------------------- PLINKO

def plinko_drop(db, uid, bet, rows, risk):
    cfg = get_cfg(db)
    g, bet = _check_game(cfg, "plinko", bet)
    rows = _int(rows)
    if rows not in PLINKO_BASE or risk not in ("low", "med", "high"):
        raise CasinoError("Некоректні параметри")
    table = plinko_table(rows, risk, g["rtp"], game_cap(PLINKO_CAP, g.get("max_mult")))
    path = [_rng.randrange(2) for _ in range(rows)]
    slot = sum(path)
    mult = table[slot]
    with _Tx(db):
        _debit_bet(db, uid, bet, "bet_plinko")
        exact = min(bet * mult, cfg["max_win"])
        pay = int(math.floor(exact)) + (1 if _rng.random() < exact - math.floor(exact) else 0)
        bal = _pay_win(db, uid, pay, "win_plinko", {"mult": mult, "rows": rows, "risk": risk})
        _round_instant(db, uid, "plinko", bet, pay, {"rows": rows, "risk": risk, "slot": slot, "mult": mult})
    return {"path": path, "slot": slot, "mult": mult, "payout": pay, "balance": bal, "table": table}


# ----------------------------------------------------------------- CASES

def case_open(db, uid, case_id):
    cfg = get_cfg(db)
    if not cfg["enabled"]:
        raise CasinoError("Казино тимчасово вимкнено")
    case = next((c for c in cfg["cases"] if c["id"] == _int(case_id)), None)
    if not case or not case["enabled"]:
        raise CasinoError("Кейс недоступний")
    total = sum(p["w"] for p in case["prizes"])
    r = _rng.random() * total
    acc = 0.0
    idx = len(case["prizes"]) - 1
    for i, p in enumerate(case["prizes"]):
        acc += p["w"]
        if r < acc:
            idx = i
            break
    prize = case["prizes"][idx]
    pay = int(min(prize["stars"], cfg["max_win"]))
    with _Tx(db):
        _debit_bet(db, uid, case["price"], "bet_case", {"case": case["id"]})
        bal = _pay_win(db, uid, pay, "win_case", {"case": case["id"]})
        _round_instant(db, uid, "case", case["price"], pay, {"case": case["id"], "prize": prize["stars"]})
    return {"prize": pay, "index": idx, "balance": bal}


# ----------------------------------------------------------------- публічний стан

def public_state(db, uid):
    cfg = get_cfg(db)
    bal = get_balance(db, uid)
    main = db.execute("SELECT balance_stars FROM users WHERE id=?", (uid,)).fetchone()
    total = lambda c: sum(p["w"] for p in c["prizes"])
    pub = {
        "enabled": cfg["enabled"],
        "min_deposit": cfg["min_deposit"], "max_deposit": cfg["max_deposit"], "deposit_presets": cfg["deposit_presets"],
        "to_main": cfg["to_main"], "min_to_main": cfg["min_to_main"], "from_main": cfg["from_main"],
        "crash": cfg["crash"], "mines": cfg["mines"], "plinko": cfg["plinko"],
        "caps": {"crash": min(CRASH_CAP, cfg["crash"]["max_mult"]), "mines": MINES_CAP, "plinko": PLINKO_CAP},
        "crash_odds": [{"lo": b[0], "hi": b[1], "p": b[2]} for b in CRASH_BANDS],
        "plinko_tables": {str(r): {k: plinko_table(r, k, cfg["plinko"]["rtp"], game_cap(PLINKO_CAP, cfg["plinko"]["max_mult"])) for k in ("low", "med", "high")}
                          for r in PLINKO_BASE},
        "cases": [{"id": c["id"], "name": c["name"], "emoji": c["emoji"], "price": c["price"], "enabled": c["enabled"],
                   "prizes": [{"stars": p["stars"]} for p in c["prizes"]]}
                  for c in cfg["cases"]],
    }
    crash = _active(db, uid, "crash")
    return {"cfg": pub, "wallet": bal, "main_balance": int(main["balance_stars"]) if main else 0,
            "mines_active": mines_state(db, uid), "crash_active": bool(crash), "k": CRASH_K, "skins": skins_public(db), "ref": ref_stats(db, uid)}


# ----------------------------------------------------------------- реферали

def ref_bonus(db, friend_uid, amount):
    """Нараховує реферу % від поповнення друга на баланс гри. Повертає (ref_id, bonus) або None."""
    return None  # реферальний % тепер нараховується тригером БД при підтвердженні покупки Stars
    cfg = get_cfg(db)
    pct = cfg["ref_pct"]
    if pct <= 0:
        return None
    r = db.execute("SELECT referrer_id FROM users WHERE id=?", (friend_uid,)).fetchone()
    ref = int(r["referrer_id"]) if r and r["referrer_id"] else 0
    if not ref or ref == friend_uid:
        return None
    bonus = int(math.floor(int(amount) * pct / 100.0))
    if bonus <= 0:
        return None
    with _Tx(db):
        _ensure(db, ref)
        db.execute("UPDATE casino_balances SET wager_left=wager_left+? WHERE user_id=?",
                   (int(math.ceil(bonus * cfg["wager_mult"])), ref))
        _credit(db, ref, bonus, "ref", {"friend": friend_uid, "dep": int(amount)})
    return ref, bonus


def ref_stats(db, uid):
    n = db.execute("SELECT COUNT(*) n FROM users WHERE referrer_id=?", (uid,)).fetchone()["n"]
    e = db.execute("SELECT COALESCE(SUM(amount),0) s FROM casino_log WHERE user_id=? AND kind='ref'", (uid,)).fetchone()["s"]
    return {"pct": get_cfg(db)["ref_pct"], "friends": int(n), "earned": int(e)}


# ----------------------------------------------------------------- скіни ракети

def skins_list(db):
    return [{"id": int(r["id"]), "kind": r["kind"], "rot": int(r["rot"])}
            for r in db.execute("SELECT id, kind, rot FROM casino_skins ORDER BY id").fetchall()]


def skins_builtin(db):
    r = db.execute("SELECT v FROM casino_kv WHERE k='skins_builtin'").fetchone()
    return not r or r["v"] != "0"


def skins_set_builtin(db, on):
    with _Tx(db):
        db.execute("INSERT INTO casino_kv(k,v) VALUES('skins_builtin',?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                   ("1" if on else "0",))


def skin_add(db, file_id, uniq, kind):
    if kind not in ("tgs", "webm", "webp"):
        raise CasinoError("Непідтримуваний тип стікера")
    with _Tx(db):
        if db.execute("SELECT 1 FROM casino_skins WHERE uniq=?", (uniq,)).fetchone():
            raise CasinoError("Такий стікер уже доданий")
        n = db.execute("SELECT COUNT(*) n FROM casino_skins").fetchone()["n"]
        if n >= 30:
            raise CasinoError("Максимум 30 скінів")
        cur = db.execute("INSERT INTO casino_skins(file_id,uniq,kind,created) VALUES(?,?,?,?)",
                         (file_id, uniq, kind, now()))
        return int(cur.lastrowid)


def skin_get(db, sid):
    return db.execute("SELECT * FROM casino_skins WHERE id=?", (_int(sid),)).fetchone()


def skin_delete(db, sid):
    with _Tx(db):
        db.execute("DELETE FROM casino_skins WHERE id=?", (_int(sid),))


def skins_clear(db):
    with _Tx(db):
        db.execute("DELETE FROM casino_skins")


def skin_set_rot(db, sid, rot):
    with _Tx(db):
        db.execute("UPDATE casino_skins SET rot=? WHERE id=?", (_num(rot, -360, 360, 0), _int(sid)))


def skins_public(db):
    return {"custom": skins_list(db), "builtin": skins_builtin(db)}


# ----------------------------------------------------------------- адмінка

def admin_overview(db):
    cfg = get_cfg(db)
    games = {}
    for r in db.execute("SELECT game, COUNT(*) n, COALESCE(SUM(bet),0) bets, COALESCE(SUM(payout),0) pays "
                        "FROM casino_rounds WHERE status!='active' GROUP BY game").fetchall():
        games[r["game"]] = {"rounds": int(r["n"]), "bets": int(r["bets"]), "payouts": int(r["pays"]),
                            "profit": int(r["bets"]) - int(r["pays"])}
    dep = db.execute("SELECT COALESCE(SUM(amount),0) s, COUNT(*) n FROM casino_deposits").fetchone()
    held = db.execute("SELECT COALESCE(SUM(u.balance_stars),0) s, COUNT(*) n FROM casino_balances c JOIN users u ON u.id=c.user_id").fetchone()
    tomain = db.execute("SELECT COALESCE(-SUM(amount),0) s FROM casino_log WHERE kind='to_main'").fetchone()
    frommain = db.execute("SELECT COALESCE(SUM(amount),0) s FROM casino_log WHERE kind='from_main'").fetchone()
    tot_b = sum(g["bets"] for g in games.values())
    tot_p = sum(g["payouts"] for g in games.values())
    return {
        "cfg": cfg,
        "skins": skins_public(db),
        "rtp_info": {
            "cases": [round(case_rtp(c), 2) for c in cfg["cases"]],
            "plinko": {f"{r}_{k}": round(plinko_real_rtp(r, k, cfg["plinko"]["rtp"], game_cap(PLINKO_CAP, cfg["plinko"]["max_mult"])), 2)
                       for r in PLINKO_BASE for k in ("low", "med", "high")},
        },
        "stats": {"games": games, "deposits_sum": int(dep["s"]), "deposits_n": int(dep["n"]),
                  "players": int(held["n"]), "held": int(held["s"]), "to_main": int(tomain["s"]),
                  "from_main": int(frommain["s"]), "bets": tot_b, "payouts": tot_p, "profit": tot_b - tot_p},
    }


def admin_user(db, uid):
    uid = _int(uid)
    u = db.execute("SELECT id, username, first_name, balance_stars FROM users WHERE id=?", (uid,)).fetchone()
    if not u:
        raise CasinoError("Користувача не знайдено")
    b = get_balance(db, uid)
    log = [{"kind": r["kind"], "amount": int(r["amount"]), "balance": int(r["balance_after"]), "at": r["created_at"]}
           for r in db.execute("SELECT * FROM casino_log WHERE user_id=? ORDER BY id DESC LIMIT 15", (uid,)).fetchall()]
    return {"id": uid, "username": u["username"], "name": u["first_name"], "main_balance": int(u["balance_stars"] or 0),
            "wallet": b, "log": log}


def admin_adjust(db, uid, delta, note=""):
    uid = _int(uid)
    delta = _int(delta)
    if delta == 0:
        raise CasinoError("Сума не може бути 0")
    if not db.execute("SELECT 1 FROM users WHERE id=?", (uid,)).fetchone():
        raise CasinoError("Користувача не знайдено")
    with _Tx(db):
        if delta < 0 and get_balance(db, uid)["balance"] < -delta:
            raise CasinoError("На балансі гри менше зірок")
        return _credit(db, uid, delta, "admin_adjust", {"note": str(note)[:100]})