"""SMMFlow 1.2.0 for FunPay Cardinal.

Use a single copy of this plugin. Requires cryptography in Cardinal's Python.
The first launch imports legacy JSON once. Back up the entire UUID directory,
including secret.key. Old JSON files may contain plaintext panel credentials.
No automatic resubmission after an ambiguous provider response.
"""
import json
import logging
import os
import re
import time
import threading
from datetime import datetime, timedelta
from urllib.parse import urlparse

import requests
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

from FunPayAPI.types import MessageTypes
from tg_bot.utils import load_authorized_users

logger = logging.getLogger("FPC.SMMFlow")

NAME        = "SMMFlow"
VERSION     = "1.2.0"
CREDITS     = "@DzhantDev"
UUID        = "9349ba96-c7cc-444a-8465-c886260cd183"
DESCRIPTION = "Автонакрутка для FunPay! Поддерживаемые сервисы: TwiBoost, OptSMM и любые SMM-панели со стандартным API"
SETTINGS_PAGE = False

TWIBOOST_API_URL = "https://twiboost.com/api/v2"
_BASE          = f"storage/plugins/{UUID}"
SERVICES_FILE  = f"{_BASE}/services.json"
LOTS_FILE      = f"{_BASE}/lots.json"
PENDING_FILE   = f"{_BASE}/pending.json"
ACTIVE_FILE    = f"{_BASE}/active.json"
SETTINGS_FILE  = f"{_BASE}/settings.json"
TEMPLATES_FILE = f"{_BASE}/templates.json"
STATS_FILE     = f"{_BASE}/stats.json"
UNCONFIRMED_FILE = f"{_BASE}/unconfirmed.json"
KNOWN_SVC_FILE   = f"{_BASE}/known_services.json"

DEFAULT_SETTINGS = {
    "notify_new_order": True,
    "notify_order_done": True,
    "notify_error":     True,
    "notify_balance":   False,
    "auto_refund":      False,
    "start_message":    True,
    "usd_rub_rate":     95.0,
}

_DIV = "━━━━━━━━━━━━━━"

DEFAULT_TEMPLATES = {
    "ask_link": (
        "🆕 Новый заказ · #$funpay_id\n"
        f"{_DIV}\n"
        "📦 $service × $quantity\n"
        "👤 $buyer\n"
        f"{_DIV}\n\n"
        "📎 Пришлите ссылку на объект накрутки\n"
        "(страница, пост, канал и т.д.)"
    ),
    "ask_answer": (
        "🔢 Нужен номер варианта ответа\n"
        f"{_DIV}\n\n"
        "Эта услуга — опрос/голосование. Сервису накрутки\n"
        "нужно знать, за какой вариант голосовать.\n\n"
        "Пришлите цифрой номер варианта (например: 1)"
    ),
    "ask_comments": (
        "💬 Пришлите комментарии\n"
        f"{_DIV}\n\n"
        "Нужно $quantity шт. — по одному комментарию в каждом\n"
        "сообщении, один за другим.\n\n"
        "Допишите все комментарии — их должно быть ровно столько,\n"
        "сколько вы купили. Как только наберётся нужное количество,\n"
        "я сразу пришлю их на подтверждение."
    ),
    "ask_confirm": (
        "📋 Проверьте детали заказа\n"
        f"{_DIV}\n"
        "📦 Услуга: $service\n"
        "🔢 Количество: $quantity шт.\n"
        "🔗 Ссылка: $link\n"
        "🆔 Заказ: #$funpay_id\n"
        f"{_DIV}\n\n"
        "Всё верно?\n"
        "✅ !да — запустить заказ\n"
        "❌ !нет — отменить и вернуть средства"
    ),
    "order_created": (
        "▶️ Заказ #$order_id запущен\n"
        f"{_DIV}\n"
        "📦 $service × $quantity\n"
        "👤 $buyer\n"
        "🔗 $link\n"
        f"{_DIV}\n\n"
        "📊 Проверить статус: !статус $order_id$refill_line\n"
        "⏳ Выполнение — от пары минут до 48 часов"
    ),
    "order_done": (
        "✅ Заказ #$order_id выполнен\n"
        f"{_DIV}\n"
        "📦 $service × $quantity\n"
        "👤 $buyer\n"
        f"{_DIV}\n\n"
        "Пожалуйста, подтвердите получение на FunPay 🙏"
    ),
    "order_partial": (
        "⚠️ Заказ выполнен частично\n"
        f"{_DIV}\n"
        "📦 Услуга: $service\n"
        "🆔 Id: $order_id\n"
        "🆔 Заказ: #$funpay_id\n"
        "📉 Остаток: $remains\n"
        f"{_DIV}\n"
        "SMMFlow"
    ),
    "order_cancelled": (
        "❌ Заказ отменён сервисом накрутки\n"
        f"{_DIV}\n"
        "🆔 Id: $order_id\n"
        "🆔 Заказ: #$funpay_id\n"
        f"{_DIV}\n\n"
        "Средства будут возвращены в ближайшее время.\n"
        f"{_DIV}\n"
        "SMMFlow"
    ),
    "order_error": (
        "🔴 Не удалось создать заказ\n"
        f"{_DIV}\n"
        "🆔 Заказ: #$funpay_id\n"
        f"{_DIV}\n\n"
        "Обратитесь к продавцу — средства будут возвращены.\n"
        f"{_DIV}\n"
        "SMMFlow"
    ),
    "wait_confirm": (
        "⚪️ Ждём подтверждения\n"
        f"{_DIV}\n\n"
        "✅ !да — подтвердить\n"
        "❌ !нет — отменить и вернуть средства\n"
        "🔄 Или пришлите другую ссылку\n"
        f"{_DIV}\n"
        "SMMFlow"
    ),
    "refill_ok": (
        "♻️ Рефилл запрошен\n"
        f"{_DIV}\n"
        "🆔 Id: $order_id\n"
        f"{_DIV}\n\n"
        "Запрос отправлен, ожидайте выполнения.\n"
        f"{_DIV}\n"
        "SMMFlow"
    ),
    "refill_fail": (
        "⚠️ Рефилл сейчас недоступен\n"
        f"{_DIV}\n"
        "🆔 Id: $order_id\n"
        f"{_DIV}\n\n"
        "Для этого заказа рефилл временно невозможен.\n"
        "Попробуйте повторить запрос позже.\n"
        f"{_DIV}\n"
        "SMMFlow"
    ),
    "refill_unsupported": (
        "ℹ️ Рефилл не предусмотрен услугой\n"
        f"{_DIV}\n"
        "📦 Тип: $service\n"
        "🆔 Id: $order_id\n"
        f"{_DIV}\n\n"
        "Сервис накрутки не даёт гарантию и не поддерживает\n"
        "рефилл для этой услуги — это особенность самой услуги,\n"
        "а не ошибка. Повторный запрос смысла не имеет.\n"
        f"{_DIV}\n"
        "SMMFlow"
    ),
    "status_reply": (
        "📊 Статус заказа\n"
        f"{_DIV}\n"
        "📦 Услуга: $service\n"
        "🔢 Количество: $quantity шт.\n"
        "🆔 Id: $order_id\n"
        "🆔 Заказ: #$funpay_id\n"
        "📍 Статус: $status\n"
        "📉 Остаток: $remains\n"
        f"{_DIV}\n"
        "SMMFlow"
    ),
    "order_cancelled_buyer": (
        "🚫 Заказ отменён\n"
        f"{_DIV}\n"
        "🆔 Заказ: #$funpay_id\n"
        f"{_DIV}\n\n"
        "Средства будут возвращены в течение нескольких минут.\n"
        f"{_DIV}\n"
        "SMMFlow"
    ),
}

TEMPLATE_LABELS = {
    "ask_link":            "📎 Запрос ссылки",
    "ask_answer":          "🔢 Запрос номера ответа (опросы)",
    "ask_comments":        "💬 Запрос кастомных комментариев",
    "ask_confirm":         "📋 Подтверждение заказа",
    "order_created":       "🚀 Заказ создан",
    "order_done":          "✅ Заказ выполнен",
    "order_partial":       "⚠️ Частичное выполнение",
    "order_cancelled":     "❌ Отменён сервисом",
    "order_error":         "🔴 Ошибка создания",
    "wait_confirm":        "⏳ Ожидание !да/!нет",
    "refill_ok":           "♻️ Рефилл успешен",
    "refill_fail":         "🚫 Рефилл недоступен",
    "refill_unsupported":  "ℹ️ Рефилл не предусмотрен услугой",
    "status_reply":        "📊 Статус заказа",
    "order_cancelled_buyer": "🚫 Отмена покупателем",
}

TYPE_META = {
    "like":               {"emoji": "❤️",   "ru": "Лайки"},
    "subscribe":          {"emoji": "👤",   "ru": "Подписчики"},
    "comment":            {"emoji": "💬",   "ru": "Комментарии"},
    "like_to_comment":    {"emoji": "❤️💬", "ru": "Лайки к комментариям"},
    "dislike":            {"emoji": "👎",   "ru": "Дизлайки"},
    "dislike_to_comment": {"emoji": "👎💬", "ru": "Дизлайки к комментариям"},
    "repost":             {"emoji": "🔁",   "ru": "Репосты"},
    "friend":             {"emoji": "🤝",   "ru": "Друзья"},
    "vote":               {"emoji": "🗳",   "ru": "Голоса"},
    "retweet":            {"emoji": "🔄",   "ru": "Ретвиты"},
    "follow":             {"emoji": "➕",   "ru": "Подписки"},
    "favorite":           {"emoji": "⭐",   "ru": "Избранное"},
    "view":               {"emoji": "👁",   "ru": "Просмотры"},
    "poll":               {"emoji": "🗳️",  "ru": "Опросы"},
}

import base64
import csv
import html
import io
import secrets
import sqlite3
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from contextlib import contextmanager
from urllib.parse import parse_qs

try:
    from cryptography.fernet import Fernet
except ImportError:
    Fernet = None

DEFAULT_SETTINGS.update(
    custom_types={}, protect=False, loss_refund=False, disable_loss=True,
    markup=0, auto_price=False, strict=True, match="standard", auto_fx=False,
    reminder=False, stock=False, stock_min=1000, stock_to=100000,
    price_alert=True, links=True, max_retries=2)
DEFAULT_TEMPLATES.update(
    order_error="⚠️ Заказ #$funpay_id требует проверки. Продавец уведомлён. Повторно оплачивать не нужно.",
    order_cancelled_buyer="↩️ Возврат по заказу #$funpay_id оформлен на FunPay.",
    order_partial="⚠️ Заказ #$funpay_id выполнен частично. Осталось $remains.",
    order_cancelled="❌ Панель отменила заказ #$funpay_id.")
PROVIDERS = {"TwiBoost": TWIBOOST_API_URL, "OptSMM": "https://optsmm.ru/api/v2"}
ROOT = Path(_BASE)
DB = ROOT / "flow.sqlite3"
KEY = ROOT / "secret.key"
# Separate lock families keep Telegram, account polling and buyer events independent.
_OPERATORS = [threading.RLock() for _i in range(31)]
_CATALOG = [threading.RLock() for _i in range(31)]
_WATCH = [threading.RLock() for _i in range(31)]
_LOCKS = [threading.RLock() for _i in range(71)]
_TRADES = threading.RLock()
_LOTS = threading.RLock()
_INIT = threading.RLock()
_ready = False
_box = None
_stop = threading.Event()
_cache = {}
_net = threading.local()
SESSION = {}
WAIT = "sf120_input"
FINAL = {"done", "refunded", "resolved"}
STAGES = dict(link="Ждём ссылку", comments="Ждём комментарии", answer="Ждём ответ",
              confirm="Ждём подтверждение", sending="Отправка", active="Выполняется",
              partial="Выполнено частично", cancelled="Отменено панелью", check="Нужна проверка",
              delivered="Ждём подтверждение FunPay", done="Завершён", refunded="Возврат",
              refunding="Возврат в процессе", resolved="Решено вручную", cancelling="Отмена в панели")
INPUT = {"link", "comments", "answer", "confirm"}
PROBLEM = {"check", "partial", "cancelled"}
TAG = re.compile(r"(?<!\w)#(sf[a-z0-9]{6})(?![a-z0-9])", re.I)
def token():
    return secrets.token_hex(7)

def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def clean(value):
    return " ".join(unicodedata.normalize("NFKC", html.unescape(str(value or "")))
                    .replace("\u200b", "").replace("\ufeff", "").split())

def num(x):
    try:
        n = Decimal(str(x).strip().replace(",", "."))
        if not n.is_finite() or n < 0 or n > 10**15 or n.as_tuple().exponent < -32:
            raise ValueError
        return n
    except (ValueError, InvalidOperation):
        raise ValueError("Нужно неотрицательное число") from None

def integer(x, minimum=1):
    n = num(x)
    if n < minimum or n != int(n):
        raise ValueError(f"Нужно целое число от {minimum}")
    return int(n)

def fmt(x):
    return format(num(x).normalize(), "f")

def money(x):
    return f"{float(x):,.2f}".replace(",", " ") + " ₽"

def flag(x):
    return str(x).lower().strip() in {"yes", "true", "1", "on"}

def curr(x):
    v = str(getattr(x, "name", x)).upper().split(".")[-1]
    return {"₽":"RUB", "RUR":"RUB", "$":"USD", "€":"EUR"}.get(v, v)

def fx(unit, cfg=None):
    unit = curr(unit)
    cfg = cfg or config()
    if unit == "RUB":
        return Decimal(1)
    rate = num(cfg.get("usd_rub_rate") if unit == "USD" else cfg.get("rates", {}).get(unit, 0))
    if not rate:
        raise ValueError("Нет курса " + unit)
    return rate

def dump(v):
    return json.dumps(v, ensure_ascii=False, allow_nan=False, separators=(",", ":"))

# One writer per transaction. Network calls are always outside the transaction.
@contextmanager
def tx(write=True):
    db = sqlite3.connect(str(DB), timeout=20, isolation_level=None)
    try:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

def put(db, group, key, value):
    db.execute("INSERT OR REPLACE INTO items VALUES(?,?,?)", (group, str(key), dump(value)))

def delete(db, group, key):
    db.execute("DELETE FROM items WHERE kind=? AND id=?", (group, str(key)))

def get(group, key, default=None, db=None):
    if db is None:
        with tx(False) as con:
            return get(group, key, default, con)
    row = db.execute("SELECT data FROM items WHERE kind=? AND id=?", (group, str(key))).fetchone()
    return json.loads(row[0]) if row else default

def items(group, db=None):
    if db is None:
        with tx(False) as con:
            return items(group, con)
    return {k:json.loads(v) for k,v in db.execute("SELECT id,data FROM items WHERE kind=? ORDER BY id", (group,))}

def config(db=None):
    return {**DEFAULT_SETTINGS, **get("meta", "settings", {}, db)}

def setting(**values):
    with tx() as db:
        put(db, "meta", "settings", {**config(db), **values})

def audit(db, msg):
    db.execute("INSERT INTO journal(stamp,msg) VALUES(?,?)", (now(), str(msg)[:350]))
    db.execute("DELETE FROM journal WHERE id <= last_insert_rowid()-3000")

def save_order(db, o):
    assert "api_key" not in o
    db.execute("INSERT OR REPLACE INTO orders VALUES(?,?,?,?,?,?)",
               (o["id"], o["state"], o.get("tag",""), str(o.get("buyer","")).casefold(), o["created_at"], dump(o)))

def order(fid, db=None):
    if db is None:
        with tx(False) as con:
            return order(fid, con)
    row = db.execute("SELECT data FROM orders WHERE id=?", (str(fid),)).fetchone()
    return json.loads(row[0]) if row else None

def orders(states=None, buyer=None, tag=None, db=None, after=None):
    if db is None:
        with tx(False) as con:
            return orders(states, buyer, tag, con, after)
    sql, args = "SELECT data FROM orders WHERE 1", []
    if states:
        sql += " AND state IN (" + ",".join("?" for _ in states) + ")"
        args.extend(states)
    if buyer is not None:
        sql += " AND buyer=?"
        args.append(str(buyer).casefold())
    if tag is not None:
        sql += " AND account=?"
        args.append(tag)
    if after:
        sql += " AND created>=?"
        args.append(after)
    return [json.loads(v) for v, in db.execute(sql+" ORDER BY created DESC,id DESC", args)]

def change(fid, expected=None, **fields):
    with tx() as db:
        o = order(fid, db)
        if not o or (expected and o["state"] not in expected):
            return None
        if fields.get("state") and fields["state"] != o["state"]:
            audit(db, f"#{fid} · {STAGES[fields['state']]} {fields.get('reason','')}")
        o.update(fields)
        save_order(db, o)
        return o

def categories(cfg=None):
    return {**TYPE_META, **(cfg or config())["custom_types"]}

def label(key, types=None):
    m = (types or categories()).get(key, {})
    return (m.get("emoji","🏷")+" "+m.get("ru",key or "Другое")).strip()

def platform(row):
    s = clean(row.get("category") or row.get("platform") or row.get("name"))
    for name, rx in [("Telegram",r"telegram|телеграм|\btg\b"),("TikTok",r"tik\s?tok|тикток"),
                     ("YouTube",r"youtube|ютуб"),("Instagram",r"instagram|инстаграм"),
                     ("VK",r"\bvk\b|вконтакте"),("Twitch",r"twitch|твич"),("Discord",r"discord|дискорд")]:
        if re.search(rx, s, re.I):
            return name
    return re.split(r"[-–—/|:➜→]",s)[0].strip()[:28] or "Другое"

def panel_key(acc):
    return _box.decrypt(acc["key"].encode()).decode()

def old_secret(s):
    if s.startswith("F1:"):
        return _box.decrypt(s[3:].encode()).decode()
    if s.startswith("X1:"):  # read legacy records only
        raw, key = base64.urlsafe_b64decode(s[3:]), KEY.read_bytes().strip()
        return bytes(b ^ key[i % len(key)] for i,b in enumerate(raw)).decode()
    return s

def seal(s):
    return _box.encrypt(s.encode()).decode()

def backup():
    dest = ROOT / ("backup-"+datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+token()[:4]+".sqlite3")
    with sqlite3.connect(str(DB)) as src, sqlite3.connect(str(dest)) as dst:
        src.backup(dst)
    src.close()
    dst.close()
    return dest.name

def migrate(db):
    files = [Path(p) for p in (SERVICES_FILE, LOTS_FILE, PENDING_FILE, ACTIVE_FILE, SETTINGS_FILE,
                                STATS_FILE, UNCONFIRMED_FILE, TEMPLATES_FILE, KNOWN_SVC_FILE) if Path(p).exists()]
    old = {p.stem:json.loads(p.read_text(encoding="utf-8-sig")) for p in files}
    if old:
        # Keep an encrypted, recoverable snapshot before importing any old orders.
        archive = ROOT / ("legacy-"+token()+".json.fernet")
        archive.write_bytes(_box.encrypt(dump(old).encode()))
    cfg = {**DEFAULT_SETTINGS, **old.get("settings",{})}
    put(db, "meta", "settings", cfg)
    for k,v in old.get("templates",{}).items():
        if v != DEFAULT_TEMPLATES.get(k):
            put(db,"tpl",k,v)
    refs, by_service, credentials = {}, {}, {}
    for tag,a in old.get("services",{}).items():
        key = old_secret(a["key"])
        a["currency"]=curr(a.get("currency") or "USD")
        a.setdefault("name",tag)
        credentials[(a.get("url",TWIBOOST_API_URL),key)] = tag
        for i,row in enumerate(a.pop("lots",[])):
            sid = str(row["service_id"])
            uid = by_service.setdefault((tag,sid),token())
            refs[tag,i] = uid
            if get("svc", uid, db=db):
                continue
            row.update(uid=uid, tag=tag, service_id=sid, mult=1, platform=platform(row))
            for option in ("refill","cancel","needs_answer","needs_custom_comments"):
                row[option]=flag(row.get(option,False))
            # The last observed values, not the original price, form the baseline.
            for field in ("rate","name","min","max"):
                if row.get("chk_"+field) not in (None,""):
                    row[field] = row["chk_"+field]
            put(db,"svc",uid,row)
        a.update(tag=tag,key=seal(key),url=a.get("url",TWIBOOST_API_URL))
        put(db,"acc",tag,a)
    for lid,l in old.get("lots",{}).items():
        uid = refs.get((l.get("svc_tag"),l.get("svc_idx")))
        l.update(uid=uid,lot_id=lid)
        l.setdefault("match_tag","sf"+secrets.token_hex(3))
        if not uid:
            l.update(enabled=False, error="Проверьте привязку после переноса")
        elif lid in old["services"][l["svc_tag"]].get("_auto_disabled_lots",[]):
            l.update(enabled=False, paused="balance")
        put(db,"lot",lid,l)
    stats = old.get("stats",{})
    previous = {}
    for h in stats.get("history",[]):
        fid = str(h.get("funpay_id") or "")
        if not fid:
            continue
        st = {"completed":"done","cancelled":"refunded","partial":"check"}.get(h.get("status"),"check")
        previous[fid] = dict(id=fid, state=st, created_at=h.get("created_at") or now(), buyer=h.get("buyer",""),
                             type=h.get("type",""), name=h.get("label",""), earned=h.get("earned",0),
                             spent=h.get("spent",0), sid=str(h.get("smm_id","")), legacy=True,
                             reason="Импорт истории. Проверьте результат" if st=="check" else "",
                             settled=h.get("profit_applied",False), previous_profit=h.get("profit",0))
    ready = old.get("unconfirmed",{})
    for fid,v in ready.items():
        o = previous.setdefault(fid,dict(id=fid,created_at=now(),legacy=True))
        o.update(state="delivered",sid=o.get("sid") or (v.get("smm_id") if isinstance(v,dict) else ""))
    for sid,e in list(old.get("active",{}).items())+[(None,r) for r in old.get("pending",[])]:
        fid = str(e["funpay_id"])
        o = previous.setdefault(fid,dict(id=fid, created_at=e.get("created_at") or now()))
        if o.get("imported") or o.get("state") in FINAL or fid in ready:
            continue
        tag = credentials.get((e.get("api_url",TWIBOOST_API_URL),e.get("api_key","")))
        if not tag and not e.get("api_key"):
            tag = e.get("tag")
        service = e.get("lot",{})
        uid = by_service.get((tag,str(e.get("service_id", service.get("service_id")))))
        st = (e.get("awaiting_action") or "active") if sid else "link"
        o.update(imported=True, tag=tag or "", uid=uid, buyer=e.get("buyer",""), chat=e.get("chat_id"),
                 sid=sid or "", root=e.get("root_smm_id",sid), state=st, link=e.get("link"),
                 amount=e.get("amount",0), total=int(e.get("amount",0))+int(e.get("delivered_before",0)),
                 earned=o.get("earned",e.get("price_rub",e.get("price",0))),
                 type=e.get("svc_type",service.get("type","")), name=e.get("svc_name",service.get("name","")),
                 comments=e.get("comments") or [], answer=e.get("answer"), remains=e.get("awaiting_remains"),
                 refill=e.get("refill",False), needs_answer=service.get("needs_answer",False),
                 needs_custom_comments=service.get("needs_custom_comments",False))
        if not tag or not get("acc",tag,db=db) or not sid:
            o.update(state="check",reason="Проверьте перенесённый заказ и количество", uncertain=True)
        if uid:
            svc=get("svc",uid,db=db)
            for k in ("cancel","refill","needs_answer","needs_custom_comments"):
                o[k]=flag(svc.get(k,False))
            if not sid and tag and o.get("amount") and o.get("earned"):
                # 1.1.0 silently clamped quantities. Re-read the sale before requesting buyer input.
                o["needs_verify"]=True
    for o in previous.values():
        save_order(db,o)
    if stats:
        put(db,"meta","legacy_stats",{k:v for k,v in stats.items() if k != "history"})
    audit(db, "Перенос завершён" if old else "Создана база SMMFlow")
    put(db,"meta","schema",120)

def boot():
    global _ready, _box
    with _INIT:
        if _ready:
            return
        if Fernet is None:
            raise RuntimeError("Установите cryptography в окружении Cardinal и перезапустите его")
        ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
        if not KEY.exists():
            if DB.exists() or (Path(SERVICES_FILE).exists() and re.search(r'"(?:F1|X1):',Path(SERVICES_FILE).read_text("utf8"))):
                raise RuntimeError("Нужен исходный secret.key. Восстановите его из копии")
            with os.fdopen(os.open(KEY,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as file:
                file.write(Fernet.generate_key())
        _box = Fernet(KEY.read_bytes().strip())
        with tx() as db:
            db.execute("CREATE TABLE IF NOT EXISTS items(kind TEXT,id TEXT,data TEXT,PRIMARY KEY(kind,id))")
            db.execute("CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,state TEXT,account TEXT,buyer TEXT,created TEXT,data TEXT)")
            db.execute("CREATE INDEX IF NOT EXISTS by_state ON orders(state,account)")
            db.execute("CREATE INDEX IF NOT EXISTS by_buyer ON orders(buyer,created)")
            db.execute("CREATE TABLE IF NOT EXISTS journal(id INTEGER PRIMARY KEY,stamp TEXT,msg TEXT)")
            version=get("meta","schema",db=db)
            if version is None:
                migrate(db)
            elif version!=120:
                raise RuntimeError("Неподдерживаемая версия базы. Восстановите совместимую копию")
            # Earlier 1.2.0 builds saved the old default even on untouched installs.
            if not get("meta","loss_opt_in_v1",db=db):
                settings=config(db)
                settings["protect"]=False
                put(db,"meta","settings",settings)
                put(db,"meta","loss_opt_in_v1",True)
                audit(db,"Защита от убытка по умолчанию выключена")
            for a in items("acc",db).values():
                panel_key(a)
            for o in orders({"sending","refunding","cancelling"},db=db):
                o.update(state="check",uncertain=True,reason="Перезапуск во время операции. Сверьте результат вручную")
                save_order(db,o)
        _ready = True


class PanelError(Exception):
    pass

def api(a, action, **params):
    url = a["url"]
    if urlparse(url).scheme != "https" or not urlparse(url).hostname:
        raise PanelError("Для панели нужен HTTPS")
    if not hasattr(_net, "session"):
        _net.session = requests.Session()
    try:
        r = _net.session.post(url, data=dict(params, action=action, key=panel_key(a)),
                              timeout=(5,18),allow_redirects=False)
        if r.status_code != 200:
            raise PanelError("HTTP "+str(r.status_code))
        return r.json()
    except PanelError:
        raise
    except Exception:
        raise PanelError("Нет надёжного ответа от панели") from None

def normalize(r):
    row = {k:clean(r.get(k)) for k in ("category","name")}
    row.update(service_id=str(integer(r["service"])),rate=fmt(r["rate"]),
               min=integer(r["min"],0), max=integer(r["max"],0),
               refill=flag(r.get("refill")),cancel=flag(r.get("cancel")))
    if not row["name"] or (row["max"] and row["min"]>row["max"]):
        raise ValueError("Неполные данные")
    row["platform"] = platform(row)
    return row

def catalog(a, ttl=600):
    key = ("services",a["tag"])
    with _CATALOG[hash(key)%len(_CATALOG)]:
        ts, data = _cache.get(key,(0,{}))
        if data and time.monotonic()-ts < ttl:
            return data
        raw = api(a,"services")
        if not isinstance(raw,list) or not raw:
            raise PanelError("Каталог недоступен или пуст")
        result = {}
        complete = True
        for r in raw:
            try:
                row = normalize(r)
            except (TypeError,KeyError,ValueError,AttributeError):
                complete = False
                continue
            sid = row["service_id"]
            if sid in result and result[sid] != row:
                raise PanelError("Противоречивые данные каталога")
            result[sid] = row
        if not result:
            raise PanelError("Нет корректных услуг")
        if not complete:
            raise PanelError("Панель вернула неполный каталог. Привязки сохранены")
        _cache[key] = time.monotonic(), result
        return result

def balance(a, ttl=90):
    key = ("bal",a["tag"])
    ts,data = _cache.get(key,(0,None))
    if data and time.monotonic()-ts < ttl:
        return data
    r = api(a,"balance")
    if not isinstance(r,dict) or "balance" not in r:
        raise PanelError("Панель не подтвердила доступ. Проверьте адрес и ключ")
    data = fmt(r["balance"]),curr(r.get("currency") or a.get("currency") or "USD")
    _cache[key] = time.monotonic(),data
    return data

def update_fx():
    try:
        resp = requests.get("https://www.cbr.ru/scripts/XML_daily.asp", timeout=(5,12))
        resp.raise_for_status()
        root = ET.fromstring(resp.content)
        rates = {node.findtext("CharCode"):float(num(node.findtext("Value"))/integer(node.findtext("Nominal")))
                 for node in root.findall("Valute")}
        if not rates.get("USD"):
            raise ValueError
        setting(rates=rates,usd_rub_rate=rates["USD"],fx_date=root.attrib.get("Date"),fx_ts=time.time())
    except Exception:
        raise PanelError("Курс ЦБ недоступен. Сохранён прежний курс") from None

def tell(c, text, menu=False):
    if not getattr(c,"telegram",None):
        return
    kb = None
    if menu:
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("Открыть заказы",callback_data="sf120_orders"))
    for user in load_authorized_users():
        try:
            c.telegram.bot.send_message(user,html.escape(str(text)[:4000]),parse_mode="HTML", reply_markup=kb,
                                        disable_web_page_preview=True)
        except Exception as ex:
            logger.warning("SMMFlow Telegram: %s",type(ex).__name__)

def send(c,chat,text):
    if not chat:
        return False
    try:
        return bool(c.send_message(chat,str(text)[:3900]))
    except Exception as ex:
        logger.warning("SMMFlow FunPay: %s",type(ex).__name__)
        return False

def template(k, o, **kwargs):
    text = get("tpl",k,DEFAULT_TEMPLATES.get(k,""))
    sid = o.get("root") or o.get("sid") or "—"
    vals = dict(o, service=label(o.get("type","")),quantity=o.get("total",0),order_id=sid,
                funpay_id=o["id"],price=o.get("earned",0), status=STAGES[o["state"]],
                refill_line=f"\n♻️ !рефилл {sid}" if o.get("refill") else "")
    vals.update(kwargs)
    return re.sub(r"\$([a-z_]+)",lambda m:str(vals.get(m[1]) if vals.get(m[1]) is not None else "—"),text)

def bound(uid,db=None):
    return [l for l in items("lot",db).values() if l.get("uid")==uid]

def lot_info(lf):
    sub = getattr(lf,"subcategory",None)
    return dict(lot_id=str(lf.lot_id),short_description=lf.title_ru or lf.title_en or "",
                description=lf.description_ru or lf.description_en or "",
                subcategory_id=getattr(sub,"id",None) or getattr(lf,"subcategory_id",None),
                subcategory_name=getattr(sub,"name",""), enabled=bool(lf.active))

def attach(c,lid,uid,regenerate=False):
    with _LOTS:
        if not get("svc",uid):
            raise ValueError("Услуга уже удалена")
        lf = c.account.get_lot_fields(int(lid))
        l = lot_info(lf)
        old = get("lot",lid,{})
        used = {v.get("match_tag") for v in items("lot").values()}
        match = None if regenerate else old.get("match_tag")
        while not match or (match in used and (regenerate or match != old.get("match_tag"))):
            match = "sf"+secrets.token_hex(3)
        changed = False
        for lang in ("description_ru","description_en"):
            text = getattr(lf,lang,"") or ""
            if text or (lang=="description_ru" and not lf.description_en):
                new = TAG.sub("",text).rstrip()+"\n#"+match
                if text != new:
                    setattr(lf,lang,new)
                    changed = True
        if changed:
            c.account.save_lot(lf)
        l.update(uid=uid,match_tag=match)
        with tx() as db:
            put(db,"lot",lid,l)
            delete(db,"dirty",lid)
            audit(db,f"Лот {lid} привязан к {uid}")

def switch(c,lid,on,cause="",expected=None):
    with _LOTS:
        l = get("lot",lid)
        if not l or (expected and l.get("uid")!=expected):
            return False
        s = get("svc",l.get("uid"))
        a = get("acc",s["tag"]) if s else None
        if on and (not a or not a.get("enabled",True) or s.get("missing")):
            return False
        try:
            lf = c.account.get_lot_fields(int(lid))
            if cause=="balance" and not on and (not lf.active or not l.get("enabled",True)):
                return False
            if bool(lf.active)!=on:
                lf.active = on
                c.account.save_lot(lf)
        except Exception:
            return False
        l.update(enabled=on,paused=cause if not on else "")
        with tx() as db:
            put(db,"lot",lid,l)
            audit(db, f"Лот {lid} · "+("включён" if on else "выключен "+cause))
        return True

def detach_service(c,uid,missing=False):
    # Commit the unlink before sending the single notification. Never delete a FunPay offer.
    with _LOTS:
        with tx() as db:
            s = get("svc",uid,db=db)
            if not s or (missing and not s.get("missing")):
                return None
            linked = bound(uid,db)
            for l in linked:
                delete(db,"lot",l["lot_id"])
                put(db,"dirty",l["lot_id"],dict(name=s["name"],uid=uid))
            delete(db,"svc",uid)
            audit(db,f"Удалена услуга №{s['service_id']} · отвязано {len(linked)}")
        bad = [l["lot_id"] for l in linked if not disable_orphan(c,l["lot_id"])]
        return len(linked),bad

def disable_orphan(c,lid):
    with _LOTS:
        if not get("dirty",lid):
            return True
        if not get("lot",lid):
            try:
                f = c.account.get_lot_fields(int(lid))
                if f.active:
                    f.active=False
                    c.account.save_lot(f)
            except Exception:
                return False
        with tx() as db:
            delete(db,"dirty",lid)
        return True

def cost(s,a,qty,cfg):
    return num(s["rate"])*fx(a["currency"],cfg)*num(qty)/1000

def reprice(c,s,a,cfg,one=None):
    changed, failed = [],[]
    with _LOTS:
        for l in bound(s["uid"]):
            lid = l["lot_id"]
            if one and lid!=one:
                continue
            try:
                f = c.account.get_lot_fields(int(lid))
                target = cost(s,a,s.get("mult",1),cfg)*(1+num(cfg["markup"])/100)/fx(f.currency,cfg)
                price = target.quantize(Decimal("0.01"), rounding=ROUND_CEILING)
                if price<=0:
                    raise ValueError
                if num(f.price)<price:  # Never lower a seller's higher price.
                    f.price=float(price)
                    c.account.save_lot(f)
                    changed.append(lid)
                    with tx() as db:
                        audit(db,f"Лот {lid} · новая цена {price} {curr(f.currency)}")
            except Exception:
                failed.append(lid)
    return changed,failed

def observe(c,a,remote,stamp=None):
    stamp = stamp or time.time()
    cfg = config()
    alerts, gone, prices = [],[],[]
    if not remote:
        return
    with tx() as db:
        current = get("acc",a["tag"],db=db)
        if not current or current["key"]!=a["key"]:
            return
        for uid,s in items("svc",db).items():
            if s["tag"]!=a["tag"]:
                continue
            sid = str(s["service_id"])
            r = remote.get(sid)
            head = f"{a['name'][:28]} · №{sid}"
            if not r:
                if not s.get("missing"):
                    s["missing"]=stamp
                    put(db,"svc",uid,s)
                elif stamp-s["missing"]>=55:
                    gone.append((uid,head,s["name"]))
                continue
            was_missing = s.pop("missing",None)
            delta=[]
            try:
                old,new = num(s["rate"]),num(r["rate"])
                if abs(old-new)>Decimal("0.000000001"):
                    if cfg["price_alert"]:
                        delta.append(f"{fmt(old)} → {fmt(new)} {a['currency']}/1000")
                    prices.append(uid)
                for k,icon in (("min","мин."),("max","макс.")):
                    if num(s[k])!=num(r[k]):
                        delta.append(f"{icon} {s[k]} → {r[k]}")
                if clean(s["name"]).casefold()!=clean(r["name"]).casefold():
                    delta.append("название → "+r["name"][:65])
            except (ValueError,KeyError):
                continue
            updated = {**s, **r}
            if abs(old-new)<=Decimal("0.000000001"):
                updated["rate"]=fmt(old)
            if updated!=s or was_missing:
                put(db,"svc",uid,updated)
            if delta:
                line=f"{head} · "+", ".join(delta)
                audit(db,line)
                alerts.append("🔔 "+line)
    for uid,head,name in gone:
        result = detach_service(c,uid,True)
        if result is not None:
            count,bad=result
            alerts.append(f"🗑 {head} · {name[:55]} удалена. Отвязано лотов: {count}."+
                          (" Не выключены на FunPay: "+", ".join(bad) if bad else ""))
    if cfg["protect"] and cfg["auto_price"]:
        for uid in prices:
            s = get("svc",uid)
            if s:
                changed,bad = reprice(c,s,a,cfg)
                if bad:
                    alerts.append("⚠️ Проверьте цены лотов "+", ".join(bad))
    for i in range(0,len(alerts),10):
        tell(c,"\n".join(alerts[i:i+10]))

def sync_catalog(c,tag):
    with _WATCH[hash(tag)%len(_WATCH)]:
        a = get("acc",tag)
        remote = catalog(a,0)
        # A sharply truncated page is not evidence that the whole catalogue was withdrawn.
        previous=get("meta","size:"+tag,0)
        if previous>=6 and len(remote)*2<previous:
            raise PanelError("Каталог стал короче более чем вдвое. Привязки сохранены")
        observe(c,a,remote)
        if len(remote)!=previous:
            with tx() as db:
                put(db,"meta","size:"+tag,len(remote))

def check_balance(c,a,manual=False):
    tag=a["tag"]
    threshold = num(a.get("min_balance",0))
    if threshold and not manual:
        amount,unit=balance(a,0)
        enable=num(amount)*fx(unit)>=threshold
    else:
        enable=True
    with tx() as db:
        record=get("acc",tag,db=db)
        if not record or record["key"]!=a["key"] or record.get("min_balance")!=a.get("min_balance"):
            return
        changed=record.get("enabled",True)!=enable
        record["enabled"]=enable
        if changed:
            put(db,"acc",tag,record)
            audit(db,record["name"]+(" · включён" if enable else " · низкий баланс"))
    linked={uid for uid,s in items("svc").items() if s["tag"]==tag}
    for l in items("lot").values():
        if l.get("uid") not in linked:
            continue
        if enable and l.get("paused")=="balance":
            switch(c,l["lot_id"],True,expected=l["uid"])
        if not enable and l.get("enabled",True):
            switch(c,l["lot_id"],False,"balance",l["uid"])
    if changed:
        tell(c,a["name"]+(" · баланс восстановлен" if enable else " · низкий баланс, продажи приостановлены"))


def match_saved_lot(full):
    lots=items("lot")
    lid=str(getattr(full,"offer_id",None) or "")
    if lid and lid!="0":
        return lots.get(lid)
    short=clean(getattr(full,"short_description","") or getattr(full,"title",""))
    long=clean(getattr(full,"full_description",""))
    tags={v.lower() for v in TAG.findall(short+"\n"+long)}
    if tags:
        found=[l for l in lots.values() if l.get("match_tag","").lower() in tags]
        return found[0] if len(found)==len(tags)==1 else None
    if config()["match"]=="strict":
        return None
    sub=getattr(getattr(full,"subcategory",None),"id",None)
    exact=[l for l in lots.values() if sub and str(l.get("subcategory_id"))==str(sub) and
           ((short and short.casefold()==clean(l.get("short_description")).casefold()) or
            (long and long.casefold()==clean(l.get("description")).casefold()))]
    return exact[0] if len(exact)==1 else None

def fpstate(full):
    st=getattr(full,"status",None)
    return str(getattr(st,"name",st)).split(".")[-1].upper()

def fpcheck(c,fid):
    try:
        return fpstate(c.account.get_order(fid))
    except Exception:
        return "UNKNOWN"

def valid_link(link,s):
    try:
        p=urlparse(link)
        if p.scheme not in ("https","http") or not p.hostname or p.username or len(link)>1500:
            return False
        host=p.hostname.lower().rstrip(".")
    except ValueError:
        return False
    domains={"Telegram":("t.me","telegram.me","telegram.org"),"TikTok":("tiktok.com",),
             "YouTube":("youtu.be","youtube.com"),"Instagram":("instagram.com",),
             "VK":("vk.com","vk.ru","vkvideo.ru","vk.cc"),"Twitch":("twitch.tv",),
             "Discord":("discord.gg","discord.com")}
    allowed=domains.get(s.get("platform"))
    return not config()["links"] or not allowed or any(host==d or host.endswith("."+d) for d in allowed)

def confirm_text(o):
    msg=template("ask_confirm",o)
    if o.get("answer"):
        msg+=f"\nОтвет №{o['answer']}"
    if o.get("comments"):
        msg+="\n"+"\n".join(f"{i}. {v[:140]}" for i,v in enumerate(o["comments"][:5],1))
        msg+=f"\nВсего {len(o['comments'])}. Для правки отправьте !редактировать 1"
    return msg

def problem(c,o,reason,uncertain=False):
    rec=change(o["id"],{o["state"]},state="check",reason=reason,uncertain=uncertain)
    if rec:
        if config()["notify_error"]:
            tell(c,f"⚠️ #{o['id']} · {reason}",True)
        send(c,o.get("chat"),template("order_error",rec))
    return rec

def finish_refund(c,o):
    rec=change(o["id"],set(STAGES)-{"refunded"},state="refunded",earned_final=0,
               settled=True,closed_at=now(),reason="",uncertain=False)
    if rec:
        send(c,rec.get("chat"),template("order_cancelled_buyer",rec))
        if rec.get("sid") and o["state"] in {"active","sending","cancelling"}:
            tell(c,f"⚠️ #{rec['id']} возвращён на FunPay. Проверьте незавершённую операцию у поставщика.",True)

def refund(c,o):
    with _TRADES:
        o=order(o["id"])
        if not o or o["state"] not in INPUT|PROBLEM or o.get("uncertain"):
            return False
        state=fpcheck(c,o["id"])
        if state=="REFUNDED":
            finish_refund(c,o)
            return True
        if state!="PAID":
            problem(c,o,"FunPay не подтвердил возможность возврата")
            return False
        rec=change(o["id"],{o["state"]},state="refunding")
        if not rec:
            return False
        try:
            if c.account.refund(o["id"]) is False:
                raise ValueError
        except Exception:
            if fpcheck(c,o["id"])!="REFUNDED":
                problem(c,rec,"Результат возврата неизвестен. Сверьте FunPay",True)
                return False
        finish_refund(c,rec)
        return True

def limit_reason(s,qty):
    hi=[int(v) for v in (s.get("max"),s.get("max_order")) if v and int(v)>0]
    if qty<max(1,int(s["min"])) or (hi and qty>min(hi)):
        return f"Количество {qty} за пределами {s['min']}–{min(hi) if hi else '∞'}"
    return ""

def create_event(c,full,short):
    fid=str(short.id)
    if order(fid) or fpstate(full)=="REFUNDED":
        return
    if getattr(full,"seller_id",None) and str(full.seller_id)!=str(c.account.id):
        return
    l=match_saved_lot(full)
    if not l:
        if TAG.search(str(getattr(full,"full_description",""))):
            tell(c,f"⚠️ #{fid} · не удалось однозначно определить лот",True)
        return
    s=get("svc",l.get("uid"),{})
    a=get("acc",s.get("tag"),{})
    cfg=config()
    reason=""
    try:
        raw_amount=getattr(full,"amount",None)
        units=integer(raw_amount if raw_amount is not None else getattr(short,"amount",None))
        qty=units*integer(s.get("mult",1))
        p=getattr(full,"price",None)
        if p is None:
            p=getattr(full,"sum",None)
        if p is None:
            p=short.price
        earned=float(num(p)*fx(getattr(full,"currency",None) or short.currency,cfg))
        if not earned:
            raise ValueError
    except (ValueError,TypeError,AttributeError):
        units=qty=earned=0
        reason="Проверьте количество, сумму и валюту FunPay"
    if not s or not a or not l.get("enabled",True) or not a.get("enabled",True):
        reason="Лот, услуга или аккаунт отключены"
    buyer=full.buyer_username
    o=dict(id=fid, state="link",created_at=now(),buyer=buyer, buyer_id=getattr(full,"buyer_id",None),
           chat=getattr(full,"chat_id",None),tag=s.get("tag",""),uid=l.get("uid"),lot_id=l["lot_id"],
           type=s.get("type",""),name=s.get("name",""),units=units,total=qty,amount=qty,earned=earned,
           spent=0,comments=[],needs_answer=s.get("needs_answer"),needs_custom_comments=s.get("needs_custom_comments"),
           refill=s.get("refill",False),cancel=s.get("cancel",False),sid="",root="",tries=0)
    with tx() as db:
        if order(fid,db):
            return
        save_order(db,o)
        audit(db,f"#{fid} · оплачен · {qty} шт.")
    if not o["chat"]:
        try:
            chat=c.account.get_chat_by_name(buyer,make_request=True)
            if chat:
                o=change(fid,{"link"},chat=chat.id) or o
        except Exception:
            pass
    if reason:
        return problem(c,o,reason)
    if cfg["notify_new_order"]:
        text=f"🛒 #{fid} · {buyer} · {qty} шт. · {money(earned)}"
        if cfg["notify_balance"]:
            try:
                value,unit=balance(a)
                text+=f"\nБаланс {a['name']} · {value} {unit}"
            except Exception:
                text+="\nБаланс недоступен"
        tell(c,text)
    if not o.get("chat") or not send(c,o["chat"],template("ask_link",o)+f"\nПри нескольких заказах укажите #{fid} перед ссылкой."):
        problem(c,o,"Не удалось связаться с покупателем")

def bind_to_new_order(c,e):
    if not _ready:
        return
    fid=str(e.order.id)
    if order(fid):
        return
    try:
        create_event(c,c.account.get_order(fid),e.order)
    except Exception as ex:
        logger.error("SMMFlow new #%s: %s",fid,type(ex).__name__)
        tell(c,f"⚠️ Проверьте оплату #{fid}. Не удалось прочитать заказ FunPay")

def stock(c,o,cfg):
    if not cfg["stock"] or not o.get("lot_id"):
        return
    with _LOTS:
        if get("lot",o["lot_id"],{}).get("uid")!=o["uid"]:
            return
        lf=c.account.get_lot_fields(int(o["lot_id"]))
        if lf.amount is not None and not lf.auto_delivery and int(lf.amount)<cfg["stock_min"]:
            lf.amount=cfg["stock_to"]
            c.account.save_lot(lf)

def place(c,fid,retry=False):
    with _TRADES:
        o=order(fid)
        if not o or o["state"] not in ({"partial","cancelled"} if retry else {"confirm"}):
            return
        try:
            _place(c,o,retry)
        except Exception as ex:
            logger.warning("SMMFlow place #%s: %s",fid,type(ex).__name__)
            current=order(fid)
            if current["state"]=="sending":
                problem(c,current,"Ответ на создание не подтверждён. Сверьте панель",True)
            elif current["state"]==o["state"]:
                problem(c,o,"Проверьте доступность панели, валюту и параметры услуги")

def _place(c,o,retry):
    fid=o["id"]
    cfg=config()
    a=get("acc",o["tag"])
    s=get("svc",o["uid"])
    if not a or not s or s["tag"]!=o["tag"] or not a.get("enabled",True):
        return problem(c,o,"Аккаунт или услуга недоступны")
    if o.get("lot_id"):
        l=get("lot",o["lot_id"],{})
        if l.get("uid")!=o["uid"] or not l.get("enabled",True):
            return problem(c,o,"Изменилась привязка или отключён лот")
    if retry and o.get("tries",0)>=cfg["max_retries"]:
        return problem(c,o,"Достигнут лимит повторов")
    r=catalog(a,0).get(str(s["service_id"]))
    if not r:
        return problem(c,o,"Услуга отсутствует в свежем каталоге")
    if s.get("missing"):
        return problem(c,o,"Панель недавно скрывала услугу. Обновите каталог")
    s={**s, **r}
    qty=integer(o.get("remains") if o["state"]=="partial" else o["amount"])
    bad=limit_reason(s,qty)
    if bad:
        rec=problem(c,o,bad)
        if rec and cfg["auto_refund"] and not retry:
            refund(c,rec)
        return
    if not valid_link(o.get("link") or "",s):
        return problem(c,o,"Проверьте тип ссылки")
    params=dict(service=s["service_id"],link=o["link"],quantity=qty)
    if o.get("needs_answer"):
        params["answer_number"]=integer(o.get("answer"))
    if o.get("needs_custom_comments"):
        if len(o["comments"])!=o["total"]:
            return problem(c,o,"Количество комментариев не совпало")
        if retry and qty!=o["total"]:
            return problem(c,o,"Нужно вручную проверить опубликованные комментарии")
        params["comments"]="\n".join(o["comments"])
    price=cost(s,a,qty,cfg)
    total=num(o.get("spent",0))+price
    if cfg["protect"] and total*(1+num(cfg["markup"])/100)>num(o["earned"]):
        rec=problem(c,o,f"Ниже наценки {cfg['markup']}% · оплата {money(o['earned'])}, расход {money(total)}")
        if not rec:
            return
        lid=o.get("lot_id")
        if lid and cfg["disable_loss"] and not switch(c,lid,False,"loss",o["uid"]):
            tell(c,f"⚠️ Не удалось выключить лот {lid}")
        if lid and cfg["auto_price"]:
            _,failed=reprice(c,s,a,cfg,lid)
            if failed:
                tell(c,f"⚠️ Проверьте цену лота {lid}")
        if cfg["loss_refund"] and not retry:
            refund(c,rec)
        return
    bal,unit=balance(a,0)
    if unit!=curr(a["currency"]) or num(bal)*fx(unit,cfg)<max(price,num(a.get("min_balance",0))):
        return problem(c,o,"Проверьте валюту и баланс панели")
    st=fpcheck(c,fid)
    if st=="REFUNDED":
        return finish_refund(c,o)
    if st!="PAID":
        return problem(c,o,"FunPay не подтвердил статус оплаты")
    rec=change(fid,{o["state"]},state="sending",reason="",sent_at=now())
    if not rec:
        return
    result=api(a,"add",**params)
    if isinstance(result,dict) and result.get("error") and not result.get("order"):
        err=str(result["error"]).replace(panel_key(a),"***")[:140]
        explicit=re.search(r"invalid (?:service|quantity|link|url)|incorrect (?:link|quantity)|not enough funds|insufficient (?:funds|balance)|quantity (?:must|less|more)|неверн|недостаточно средств|услуга недоступна",err,re.I)
        if not explicit or re.search(r"timeout|timed out|unknown|internal|gateway|already|duplicate|неизвест|повтор|уже|времени",err,re.I):
            return problem(c,rec,"Неоднозначный ответ. Проверьте заказы панели · "+err,True)
        rejected=problem(c,rec,"Панель отклонила заказ · "+err)
        if rejected and cfg["auto_refund"] and not retry:
            refund(c,rejected)
        return
    if not isinstance(result,dict) or not re.fullmatch(r"[1-9]\d*",str(result.get("order",""))):
        return problem(c,rec,"Панель не подтвердила ID. Проверьте списание",True)
    sid=str(result["order"])
    attempts=o.get("attempts",[])+[dict(sid=sid,qty=qty,estimate=float(price),cost=float(price),verified=False,
                                       factor=float(fx(unit,cfg)),currency=unit)]
    active=change(fid,{"sending"},state="active",sid=sid,root=o.get("root") or sid,amount=qty,
                  tries=o.get("tries",0)+int(retry),attempts=attempts,spent=float(total),remains=qty,
                  refill=r["refill"],cancel=r["cancel"],uncertain=False)
    if not active:
        tell(c,f"⚠️ Сверьте заказ #{fid} с панелью №{sid}")
        return
    _cache.pop(("bal",a["tag"]),None)
    send(c,o["chat"],template("order_created",active,quantity=qty))
    try:
        stock(c,active,cfg)
    except Exception:
        tell(c,f"⚠️ Проверьте наличие по заказу #{fid}")

def settle(c,o):
    if o["state"]=="delivered":
        change(o["id"],{"delivered"},state="done",closed_at=now(),settled=True)
    elif o["state"] in INPUT:
        problem(c,o,"FunPay закрыт до запуска. Сверьте заказ",True)
    elif o["state"] in {"active","sending","partial","cancelled","cancelling"}:
        change(o["id"],{o["state"]},fp_closed=True)

def bind_to_order_status_changed(c,e):
    if not _ready:
        return
    with _TRADES:
        o=order(str(e.order.id))
        if not o:
            return
        st=fpstate(e.order)
        if st=="REFUNDED":
            finish_refund(c,o)
        elif st=="PARTIALLY_REFUNDED" and o["state"]!="check":
            problem(c,o,"Частичный возврат FunPay. Сверьте фактическую сумму",True)
        elif st=="CLOSED":
            settle(c,o)

def panel_update(c,o,res):
    if not isinstance(res,dict) or not res.get("status"):
        return
    st=clean(res["status"]).casefold()
    fields={"panel_status":st}
    attempts=[dict(t) for t in o.get("attempts",[])]
    if attempts and "charge" in res:
        try:
            last=attempts[-1]
            unit=curr(res.get("currency") or last["currency"])
            factor=num(last["factor"]) if unit==last["currency"] else fx(unit)
            new=float(num(res["charge"])*factor)
            fields.update(spent=round(o["spent"]-last["cost"]+new,8),attempts=attempts)
            last.update(cost=new,verified=True)
        except (ValueError,KeyError):
            pass
    if st in {"partial","partially completed","partially_completed"}:
        try:
            remains=integer(res.get("remains"))
            if remains>o["amount"]:
                raise ValueError
        except ValueError:
            return problem(c,o,"Недостоверный остаток. Сверьте частичное выполнение",True)
        fields.update(state="partial",remains=remains)
    elif st in {"canceled","cancelled","failed","refunded","fail"}:
        fields.update(state="cancelled",remains=o["amount"])
    elif st in {"completed","complete","success","finished"}:
        fields.update(state="delivered",remains=0,delivered_at=now())
    else:
        if res.get("remains") is not None:
            fields["remains"]=str(res["remains"])[:30]
    if all(o.get(k)==v for k,v in fields.items()):
        return
    updated=change(o["id"],{"active","cancelling"},**fields)
    if not updated or "state" not in fields:
        return
    if updated["state"]=="delivered":
        send(c,o["chat"],template("order_done",updated))
        if config()["notify_order_done"]:
            tell(c,f"✅ #{o['id']} · {o['buyer']} · выполнено")
        if updated.get("fp_closed"):
            settle(c,updated)
    else:
        partial=updated["state"]=="partial"
        message=template("order_partial" if partial else "order_cancelled",updated)
        message+=f"\n!повторить #{o['id']} — повторить\n!нет #{o['id']} — "+("позвать продавца" if partial else "запросить возврат")
        send(c,o["chat"],message)
        tell(c,f"⚠️ #{o['id']} · {STAGES[updated['state']]}",True)

def poll(c,tag):
    a=get("acc",tag)
    if not a:
        return
    rows=orders({"active","cancelling"},tag=tag)
    for i in range(0,len(rows),50):
        batch=rows[i:i+50]
        result=api(a,"status",orders=",".join(r["sid"] for r in batch))
        if not isinstance(result,dict) or result.get("error"):
            raise PanelError("Статусы панели недоступны")
        for r in batch:
            with _TRADES:
                current=order(r["id"])
                if current and current["sid"]==r["sid"] and current["state"] in {"active","cancelling"}:
                    panel_update(c,current,result.get(r["sid"],result if len(batch)==1 else {}))


def refill(o):
    if not o.get("refill"):
        return "refill_unsupported"
    if not o.get("sid") or o["state"] not in {"delivered","done","active"}:
        return "refill_fail"
    a=get("acc",o["tag"])
    if not a:
        return "refill_fail"
    with tx() as db:
        current=order(o["id"],db)
        if current["state"]!=o["state"] or time.time()-current.get("refill_at",0)<300:
            return "refill_fail"
        current["refill_at"]=time.time()
        save_order(db,current)
        audit(db,f"#{o['id']} · запрос рефилла")
    try:
        r=api(a,"refill",order=o["sid"])
        if isinstance(r,dict) and r.get("refill") and not r.get("error"):
            return "refill_ok"
    except PanelError:
        pass
    return "refill_fail"

def owned(o,msg):
    if o.get("buyer_id") and str(o["buyer_id"])!=str(msg.author_id):
        return False
    if not o.get("buyer_id") and o.get("chat") and str(o["chat"])!=str(msg.chat_id):
        return False
    return bool(o.get("buyer_id") or o.get("chat") or
                (o.get("buyer") and o["buyer"].casefold()==str(msg.chat_name).casefold()))

def reply(c,msg):
    chat=msg.chat_id
    text=(msg.text or "").strip()
    if not text:
        return
    parts=text.split()
    cmd=parts[0].lower()
    status=cmd in {"!статус","!рефилл"}
    rows=[o for o in orders(None if status else INPUT|{"partial","cancelled"},buyer=msg.chat_name or getattr(msg,"author",None))
          if owned(o,msg)]
    def say(t):
        send(c,chat,t)
    if status:
        if len(parts)>1:
            key=parts[1].lstrip("#")
            exact=[o for o in rows if o["id"].casefold()==key.casefold()]
            rows=exact or [o for o in rows if key in (o.get("root"),o.get("sid"))]
        else:
            rows=[o for o in rows if o["state"] not in FINAL]
        if not rows:
            return say("Заказ не найден.")
        if len(rows)>1 or (cmd=="!рефилл" and len(parts)==1):
            return say("Укажите номер FunPay после команды\n"+"\n".join(
                f"#{o['id']} · {o.get('name','')[:50]} · {STAGES[o['state']]}" for o in rows[:25]))
        o=rows[0]
        if cmd=="!рефилл":
            return say(template(refill(o),o))
        return say(template("status_reply",o,status=o.get("panel_status") if o["state"]=="active" and o.get("panel_status") else STAGES[o["state"]]))
    if not rows:
        return
    key=None
    if parts[0].startswith("#"):
        key=parts.pop(0)[1:]
    elif len(parts)==2 and parts[1].startswith("#") and parts[0].startswith("!"):
        key=parts.pop()[1:]
    if key:
        rows=[o for o in rows if o["id"].casefold()==key.casefold()]
        text=" ".join(parts)
    if len(rows)!=1:
        return say("Укажите номер перед сообщением, например #ID !да\n"+"\n".join(
            f"#{o['id']} · {o['name'][:45]} · {STAGES[o['state']]}" for o in rows[:15]))
    o=rows[0]
    fid=o["id"]
    st=o["state"]
    cmd=text.lower()
    strict=config()["strict"]
    yes=cmd in ("!да","!yes") or (not strict and cmd in ("да","yes","ок","ok"))
    no=cmd in ("!нет","!no") or (not strict and cmd in ("нет","no"))
    if str(o.get("chat"))!=str(chat):
        o=change(fid,{st},chat=chat)
        if not o:
            return
    if st in {"partial","cancelled"}:
        if cmd in ("!повторить","!retry"):
            return place(c,fid,True)
        if no and st=="partial":
            return problem(c,o,"Покупатель отказался от повтора остатка")
        if no:
            return refund(c,o)
        return
    if no:
        return refund(c,o)
    if cmd=="!отмена" and o.get("edit"):
        return say(confirm_text(change(fid,{st},edit=None)))
    if st=="confirm" and yes and not o.get("edit"):
        return place(c,fid)
    def advance(**fields):
        record={**o,**fields}
        if record.get("needs_custom_comments") and len(record["comments"])<record["total"]:
            step="comments"
        elif record.get("needs_answer") and not record.get("answer"):
            step="answer"
        else:
            step="confirm"
        saved=change(fid,{st},state=step,**fields)
        if saved:
            say(confirm_text(saved) if step=="confirm" else template("ask_"+step,saved))
    if cmd.startswith("!редактировать") and st=="confirm":
        if len(parts)!=2 or not parts[1].isdigit() or not 1<=int(parts[1])<=len(o["comments"]):
            return say("Проверьте номер комментария.")
        change(fid,{st},edit=int(parts[1]))
        return say("Пришлите исправленный текст или !отмена")
    if st=="comments" or o.get("edit"):
        if not text or text.startswith("!") or "\n" in text or len(text)>1000:
            return say("Пришлите один комментарий без переноса строк или !нет для отмены.")
        comments=o["comments"]
        if o.get("edit"):
            comments[o["edit"]-1]=text
        else:
            comments.append(text)
        if len(comments)<o["total"]:
            change(fid,{st},comments=comments)
            return
        return advance(comments=comments,edit=None)
    link=re.search(r"https?://\S+",text,re.I)
    if link:
        link=link[0].rstrip(".,")
        if not valid_link(link,get("svc",o.get("uid"),{})):
            return say("Проверьте ссылку и платформу услуги.")
        return advance(link=link)
    if st=="answer":
        if text.isdecimal() and 1<=int(text)<=100:
            return advance(answer=int(text))
        return say("Введите номер от 1 до 100.")
    return say(template("ask_link" if st=="link" else "wait_confirm",o))

def bind_to_new_message(c,e):
    if not _ready or e.message.type!=MessageTypes.NON_SYSTEM or e.message.author_id==c.account.id:
        return
    try:
        with _LOCKS[hash(str(e.message.chat_id))%len(_LOCKS)]:
            reply(c,e.message)
    except Exception as ex:
        logger.error("SMMFlow message: %s",type(ex).__name__)

def periodic_orders(c):
    cfg=config()
    for o in orders(INPUT|{"delivered","check"}):
        if o.get("legacy") and o["state"]=="check" and not o.get("tag"):
            continue
        if o["state"]=="check" and o.get("needs_verify"):
            try:
                sale=c.account.get_order(o["id"])
                if fpstate(sale)=="PAID" and sale.buyer_username==o["buyer"] and integer(sale.amount)==integer(o["amount"]):
                    if o.get("chat"):
                        rec=change(o["id"],{"check"},state="link",reason="",uncertain=False,needs_verify=False)
                        if rec:
                            send(c,o["chat"],template("ask_link",rec))
                        continue
            except Exception:
                pass
        st=fpcheck(c,o["id"])
        if st=="REFUNDED":
            finish_refund(c,o)
        elif st=="CLOSED" and o["state"] in INPUT|{"delivered"}:
            settle(c,o)
        elif st=="PAID" and cfg["reminder"] and o["state"]=="delivered" and not o.get("reminded"):
            if (datetime.now()-datetime.fromisoformat(o.get("delivered_at",o["created_at"]))).total_seconds()>86400:
                if change(o["id"],{"delivered"},reminded=True):
                    tell(c,f"⏳ #{o['id']} · ожидает подтверждения больше суток",True)

def reconcile_loop(c):
    while not _stop.is_set():
        try:
            periodic_orders(c)
        except Exception as ex:
            logger.warning("SMMFlow reconciliation: %s",type(ex).__name__)
        _stop.wait(300)

def scheduler(c):
    due,errors={},{}
    def run(key,seconds,fn):
        if time.monotonic()<due.get(key,0):
            return
        try:
            fn()
            errors.pop(key,None)
        except Exception as ex:
            errors[key]=errors.get(key,0)+1
            if errors[key]==1:
                logger.warning("SMMFlow %s: %s",key,type(ex).__name__)
            if errors[key]==3 and config()["notify_error"]:
                tell(c,"⚠️ Повторная ошибка проверки · "+key)
            seconds=min(1800,30*2**min(6,errors[key]))
        due[key]=time.monotonic()+seconds
    while not _stop.is_set():
        try:
            cfg=config()
            if cfg["auto_fx"] and time.time()-cfg.get("fx_ts",0)>21600:
                run("курс",21600,update_fx)
            for tag,a in items("acc").items():
                run("статусы "+tag,60,lambda:poll(c,tag))
                run("баланс "+tag,300,lambda:check_balance(c,a))
                services=[s for s in items("svc").values() if s["tag"]==tag]
                if services:
                    key="каталог "+tag
                    if any(s.get("missing") for s in services):
                        due[key]=min(due.get(key,0),time.monotonic()+60)
                    run(key,1800,lambda:sync_catalog(c,tag))
                    if any(s.get("missing") for s in items("svc").values() if s["tag"]==tag):
                        due[key]=min(due[key],time.monotonic()+60)

        except Exception as ex:
            logger.warning("SMMFlow loop: %s",type(ex).__name__)
        _stop.wait(10)

def checkbox(cardinal,*args):
    with _INIT:
        if _ready and not getattr(checkbox,"running",False):
            checkbox.running=True
            threading.Thread(target=scheduler,args=(cardinal,),daemon=True,name="SMMFlow").start()
            threading.Thread(target=reconcile_loop,args=(cardinal,),daemon=True,name="SMMFlow-FunPay").start()

def stats(rows):
    revenue=spent=profit=pending=0
    completed=cancelled=estimated=0
    for o in rows:
        paid=float(o.get("earned",0))
        cost_value=float(o.get("spent",0))
        if o["state"] in ("done","refunded","resolved"):
            if o["state"]=="refunded":
                cancelled+=1
                paid=0
            else:
                completed+=1
            revenue+=paid
            spent+=cost_value
            profit+=paid-cost_value
            estimated+=int(any(not t.get("verified") for t in o.get("attempts",[])))
        elif o["state"] in {"active","delivered"}:
            pending+=paid-cost_value
    return (f"Заказов {len(rows)} · закрыто {completed} · возвратов {cancelled}\n"
            f"Оборот {money(revenue)}\nРасходы {money(spent)}\nПрибыль {money(profit)}\n"
            f"Ожидается {money(pending)}"+(f"\nС расчётным расходом · {estimated}" if estimated else ""))

def extract_id(txt,lot=False):
    txt=txt.strip()
    if txt.isdecimal():
        return str(integer(txt))
    p=urlparse(txt)
    if lot and p.hostname not in ("funpay.com","www.funpay.com"):
        raise ValueError("Нужна ссылка FunPay или числовой ID")
    for k in (("offer","id") if lot else ("service","id")):
        v=parse_qs(p.query).get(k)
        if v:
            return str(integer(v[0]))
    return str(integer(p.path.rstrip("/").split("/")[-1]))

def new_type(name,emoji="🏷",key=None):
    name=clean(name)
    if not 1<=len(name)<=40:
        raise ValueError("Название должно содержать от 1 до 40 символов")
    with tx() as db:
        cfg=config(db)
        for t,m in categories(cfg).items():
            if clean(m["ru"]).casefold()==name.casefold() and key!=t:
                if key:
                    raise ValueError("Название уже занято")
                return t
        key=key or "c_"+token()
        cfg["custom_types"][key]={**cfg["custom_types"].get(key,{}),"ru":name,"emoji":emoji}
        put(db,"meta","settings",cfg)
        return key

def move_type(old,new=None):
    with tx() as db:
        cfg=config(db)
        if old not in cfg["custom_types"] or new==old or (new and new not in categories(cfg)):
            raise ValueError("Проверьте категории")
        for uid,s in items("svc",db).items():
            if s["type"]==old:
                if not new:
                    raise ValueError("Сначала перенесите услуги")
                s["type"]=new
                put(db,"svc",uid,s)
        del cfg["custom_types"][old]
        put(db,"meta","settings",cfg)

def save_service(tag,r,t,mode,uid=None):
    with tx() as db:
        a=get("acc",tag,db=db)
        if not a or t not in categories(config(db)):
            raise ValueError("Аккаунт или категория отсутствует")
        if any(s["tag"]==tag and str(s["service_id"])==r["service_id"] and k!=uid for k,s in items("svc",db).items()):
            raise ValueError("Такая услуга уже есть")
        data=get("svc",uid,{},db) if uid else {}
        if uid and not data:
            raise ValueError("Услуга была удалена")
        uid=uid or token()
        data.update(r,uid=uid,tag=tag,type=t,needs_answer=mode in ("answer","both"),
                    needs_custom_comments=mode in ("comments","both"))
        data.setdefault("mult",1)
        put(db,"svc",uid,data)
        audit(db,f"{a['name']} · сохранена услуга №{data['service_id']}")
        return uid


TOGGLES={
    "notify_new_order":"Новый заказ","notify_order_done":"Услуга выполнена",
    "notify_error":"Ошибки","notify_balance":"Баланс при оплате","start_message":"Запуск",
    "price_alert":"Изменения цены","reminder":"Напоминание продавцу через сутки",
    "protect":"Защита от убытка","disable_loss":"Снять лот ниже наценки","loss_refund":"Возврат ниже наценки",
    "auto_price":"Повышать цену до наценки","auto_refund":"Возврат при отказе или лимитах",
    "stock":"Пополнять наличие","strict":"Только !да и !нет","links":"Проверять платформу ссылки",
    "auto_fx":"Курс ЦБ автоматически"}
GROUPS={"all":("История",None),"input":("Ожидают данных",INPUT),"active":("В работе",{"sending","active","cancelling","refunding"}),
        "delivered":("Ожидают FunPay",{"delivered"}),"issues":("Требуют проверки",PROBLEM),
        "done":("Завершены",{"done","resolved"}),"refund":("Возвраты",{"refunded"})}
MODES={"link":"Только ссылка","answer":"Ссылка и ответ","comments":"Ссылка и комментарии","both":"Ответ и комментарии"}
def mode_of(s):
    return ("both" if s.get("needs_custom_comments") else "answer") if s.get("needs_answer") else ("comments" if s.get("needs_custom_comments") else "link")

def btn(title,*route):
    return (title,route)

def page(rows,idx,route,n=7):
    pages=max(1,(len(rows)+n-1)//n)
    idx=min(max(idx,0),pages-1)
    result=[[item] for item in rows[idx*n:(idx+1)*n]]
    if pages>1:
        nav=[]
        if idx:
            nav.append(btn("‹",*route,idx-1))
        nav.append(btn(f"{idx+1} / {pages}",*route,idx))
        if idx+1<pages:
            nav.append(btn("›",*route,idx+1))
        result.append(nav)
    return result

def field_update(group,key,**fields):
    with tx() as db:
        data=get(group,key,db=db)
        if not data:
            raise ValueError("Запись удалена")
        data.update(fields)
        put(db,group,key,data)
        audit(db,f"{group} {key} · изменено {', '.join(fields)}")

class Menu:
    """Routes are held per operator. Old keyboards cannot submit a newer form."""
    def __init__(self,c,chat,uid,mid=None):
        self.c=c
        self.tg=c.telegram
        self.bot=self.tg.bot
        self.chat,self.uid,self.mid=chat,uid,mid
        self.key=(chat,uid)
        self.note=""
        self.cfg=config()
        self.a=items("acc")
        self.s=items("svc")
        self.l=items("lot")
        self.types=categories(self.cfg)

    def show(self,title,rows,back=("home",),wait=None):
        if back:
            rows.append([btn("‹ Назад",*back)] + ([btn("⌂ Главная","home")] if back!=("home",) else []))
        actions={}
        prefix="sf120_"+token()+"_"
        kb=InlineKeyboardMarkup()
        for row in rows:
            keys=[]
            for title_btn,route in row:
                cb=prefix+str(len(actions))
                actions[cb]=route
                keys.append(InlineKeyboardButton(str(title_btn)[:60],callback_data=cb))
            if keys:
                kb.row(*keys)
        text=((self.note+"\n\n" if self.note else "")+title)[:3950]
        if self.tg.check_state(self.chat,self.uid,WAIT):
            self.tg.clear_state(self.chat,self.uid)
        opts=dict(reply_markup=kb,disable_web_page_preview=True,parse_mode="HTML")
        text=html.escape(text)
        if self.mid:
            try:
                self.bot.edit_message_text(text,self.chat,self.mid,**opts)
            except Exception:
                self.mid=None
        if not self.mid:
            self.mid=self.bot.send_message(self.chat,text,**opts).message_id
        SESSION[self.key]=dict(actions=actions,wait=wait,mid=self.mid,ts=time.time())
        if wait:
            self.tg.set_state(self.chat,self.mid,self.uid,WAIT)

    def ask(self,prompt,route,back):
        self.show(prompt,[[btn("✕ Отмена",*back)]],None,(prompt,route,back))

    def confirm(self,text,route,back):
        self.show(text,[[btn("Подтвердить",*route),btn("Отмена",*back)]],None)

    def go(self,*route,note=""):
        self.note=note
        self.cfg=config()
        self.a,self.s,self.l=items("acc"),items("svc"),items("lot")
        self.types=categories(self.cfg)
        self.route(*route)

    def pick(self,target,idx=0):
        mode=target[0]
        recent=self.cfg.get("recent",[])
        types=sorted(self.types,key=lambda k:(k not in recent, k in TYPE_META, self.types[k]["ru"]))
        if mode=="merge":
            types=[k for k in types if k!=target[1]]
        choices=[btn(label(k,self.types),"chosen",target,k) for k in types]
        rows=page(choices,idx,("pick",target),10)
        nav=rows.pop() if rows and len(choices)>10 else []
        buttons=[r[0] for r in rows]
        rows=[buttons[i:i+2] for i in range(0,len(buttons),2)]
        if nav:
            rows.append(nav)
        if mode=="merge":
            return self.show("Куда перенести услуги?",rows,("category",target[1]))
        back=("svc",target[1]) if mode=="edit" else ("account",target[1])
        rows.append([btn("＋ Своя категория","newcat",target)])
        if mode=="edit":
            title="Изменить категорию · "+self.s[target[1]]["name"]
        else:
            r=target[2][0]
            title=(f"📦 {r['name'][:120]} · №{r['service_id']}\n{r['platform']} · {r['min']}–{r['max'] or '∞'} шт."
                   f"\n{r['rate']} {self.a[target[1]]['currency']} / 1000 · рефилл {'да' if r['refill'] else 'нет'}")
            if len(target[2])>1:
                title=f"📦 Услуг в группе · {len(target[2])}\n"+"\n".join(f"№{x['service_id']} · {x['name'][:52]}" for x in target[2][:12])
        self.show(title+"\n\nВыберите категорию",rows,back)

    def route(self,action,*p):
        b=btn
        cfg=self.cfg
        c=self.c
        if action=="home":
            with tx(False) as db:
                counts=dict(db.execute("SELECT state,count(*) FROM orders GROUP BY state"))
            issues=sum(counts.get(k,0) for k in PROBLEM)
            daily=stats(orders(after=now()[:10])).splitlines()[3]
            rows=[[b("📦 Услуги","accounts"),b("🗂 Лоты","lots")],
                  [b("📋 Заказы","orders"),b("📊 Статистика","stats")],
                  [b("💰 Баланс","balance"),b("⚙️ Настройки","settings")]]
            if issues:
                rows.append([b(f"⚠️ Требуют проверки · {issues}","list","issues")])
            rows.append([b("ℹ️ Помощь","help"),b("🔄 Обновить","home")])
            self.show(f"🌊 SMMFlow  {VERSION}\n\nАккаунтов {len(self.a)} · услуг {len(self.s)}\n"
                      f"Лотов включено {sum(l.get('enabled',True) for l in self.l.values())} из {len(self.l)}\n"
                      f"В работе {counts.get('active',0)} · требуют проверки {issues}\n\n{daily} за сегодня",rows,None)
        elif action=="help":
            self.show(f"SMMFlow {VERSION} · {CREDITS}\n\n1. Подключите панель в «Услугах» и отправьте ID услуг.\n"
                      "2. Выберите категорию, тип ввода и количество за штуку.\n3. В «Лотах» вставьте ссылку и выберите услугу. "
                      "При подтверждении в описание добавится тег.\n\nКоманды FunPay\n!статус · !рефилл ID · !да · !нет · !повторить"
                      "\nНесколько оплат — укажите #ID перед сообщением.\n\n"
                      "При неизвестном ответе сверяйте заказ в панели и на FunPay. Автоматического повтора нет.",[])
        elif action=="accounts":
            rows=[[b(("🟢 " if a.get("enabled",True) else "🔴 ")+a["name"]+f" · {sum(s['tag']==k for s in self.s.values())}","account",k)] for k,a in self.a.items()]
            rows+=[[b("＋ Подключить панель","providers")],[b("🔍 Поиск","search",""),b("📂 Категории","cats")]]
            self.show("📦 Услуги\nВыберите аккаунт или подключите панель.",rows)
        elif action=="providers":
            self.show("Подключение панели",[[b(k,"key",v,"")] for k,v in PROVIDERS.items()]+[[b("Другая панель","custom")]],("accounts",))
        elif action=="custom":
            self.ask("Пришлите полный HTTPS-адрес API v2.",("url",),("providers",))
        elif action=="key":
            url,tag=p
            self.ask(f"🔐 API-ключ для {urlparse(url).hostname}\nСообщение с ключом будет удалено. Используйте личный чат.",
                     ("key",url,tag),("account",tag) if tag else ("providers",))
        elif action=="account":
            tag=p[0]
            a=self.a[tag]
            group={}
            for s in self.s.values():
                if s["tag"]==tag:
                    group[s["platform"]]=group.get(s["platform"],0)+1
            rows=page([b(f"📂 {k} · {v}","groups",tag,k,"") for k,v in sorted(group.items())],p[1] if len(p)>1 else 0,("account",tag))
            rows+=[[b("＋ Добавить услуги","add",tag),b("🔍 Найти","search",tag)],
                   [b("🔄 Проверить каталог","sync",tag),b("⚙️ Аккаунт","accopts",tag)]]
            self.show(f"🔌 {a['name']}\n{urlparse(a['url']).hostname} · {a['currency']}\n"
                      +("Активен" if a.get("enabled",True) else "Приостановлен по балансу"),rows,("accounts",))
        elif action=="accopts":
            tag=p[0]
            a=self.a[tag]
            rows=[[b("Имя","accname",tag),b("Изменить API-ключ","key",a["url"],tag)],
                  [b("Порог баланса","minbal",tag)],[b("🗑 Удалить аккаунт","delacc",tag)]]
            self.show(f"{a['name']} · минимальный баланс {money(a.get('min_balance',0))}",rows,("account",tag))
        elif action in ("accname","minbal","add"):
            self.ask({"accname":"Новое имя аккаунта","minbal":"Порог в рублях. 0 отключает проверку.",
                      "add":"Пришлите ссылку или до 50 ID через пробел, запятую или с новой строки. Для группы задаётся одна категория."}[action],(action,p[0]),("account",p[0]))
        elif action=="sync":
            sync_catalog(c,p[0])
            self.go("account",p[0],note="Каталог проверен. Отсутствие услуги проверяем повторно.")
        elif action=="delacc":
            self.confirm("Удалить аккаунт? Сначала удалите услуги и завершите заказы. Рефилл старых заказов станет недоступен.",
                         ("dropacc",p[0]),("account",p[0]))
        elif action=="dropacc":
            with tx() as db:
                if any(s["tag"]==p[0] for s in items("svc",db).values()) or orders(set(STAGES)-FINAL,tag=p[0],db=db):
                    raise ValueError("Остались услуги или незакрытые заказы")
                delete(db,"acc",p[0])
                audit(db,"Удалён аккаунт "+p[0])
            self.go("accounts",note="Аккаунт удалён")
        elif action=="search":
            self.ask("Название или ID услуги",("search",p[0],p[1] if len(p)>1 else ""),("accounts",) if not p[0] else ("account",p[0]))
        elif action=="groups":
            tag,plat,lid=p[:3]
            counts={}
            for s in self.s.values():
                if tag and s["tag"]!=tag or plat and s["platform"]!=plat:
                    continue
                t=s["type"]
                counts[t]=counts.get(t,0)+1
            choices=[b(f"{label(t,self.types)} · {n}","browse",tag,plat,(t,),lid)
                     for t,n in sorted(counts.items(),key=lambda x:label(x[0],self.types))]
            rows=page(choices,p[3] if len(p)>3 else 0,("groups",tag,plat,lid))
            rows.append([b("Все услуги","browse",tag,plat,"",lid),b("🔍 Поиск","search",tag,lid)])
            self.show((plat or "Услуги")+" · категории",rows,("account",tag) if tag else ("lots",))
        elif action=="browse":
            tag,plat,q,lid=p[:4]
            idx=p[4] if len(p)>4 else 0
            choices=[]
            for k,s in sorted(self.s.items(),key=lambda x:x[1]["name"]):
                if (tag and tag!=s["tag"]) or (plat and plat!=s["platform"]):
                    continue
                if isinstance(q,tuple):
                    if s["type"]!=q[0]:
                        continue
                elif q and q.casefold() not in (str(s["service_id"])+" "+s["name"]+" "+label(s["type"],self.types)).casefold():
                    continue
                text=f"№{s['service_id']} · {s['name'][:33]}"
                if not tag:
                    text=self.a[s["tag"]]["name"][:12]+" · "+text
                choices.append(b(text,"bind",lid,k) if lid else b(text,"svc",k))
            rows=page(choices,idx,("browse",tag,plat,q,lid))
            rows+=[[b("🔍 Найти","search",tag,lid)]]
            if lid and not isinstance(q,tuple):
                rows.append([b("По категориям","groups",tag,plat,lid)])
            back=("groups",tag,plat,lid) if isinstance(q,tuple) else (("lots",) if lid else (("account",tag) if tag else ("accounts",)))
            self.show(("К какой услуге привязать лот "+lid+"?" if lid else plat or "Поиск")+f"\nНайдено {len(choices)}",rows,back)
        elif action=="pick":
            self.pick(*p)
        elif action=="newcat":
            self.ask("Название категории, до 40 символов",("newcat",*p),("pick",p[0]) if p else ("cats",))
        elif action=="chosen":
            target,t=p
            if target[0]=="merge":
                return self.confirm("Перенести услуги и удалить старую категорию?",("movecat",target[1],t),("category",target[1]))
            if target[0]=="edit":
                field_update("svc",target[1],type=t)
                return self.go("svc",target[1],note="Категория изменена")
            preferred=self.types[t].get("mode",{"poll":"answer","vote":"answer"}.get(t,"link"))
            self.go("mode",target,t,preferred)
        elif action=="mode":
            target,t,mode=p
            rows=[[b(("✓ " if k==mode else "")+v,"mode",target,t,k)] for k,v in MODES.items()]
            rows.append([b("✅ Сохранить","savesvc",target,t,mode)])
            self.show(f"{label(t,self.types)} · что запросить у покупателя?",rows,
                      ("svc",target[1]) if target[0]=="edit" else ("pick",target))
        elif action=="savesvc":
            target,t,mode=p
            if target[0]=="edit":
                k=target[1]
                field_update("svc",k,needs_answer=mode in ("answer","both"),needs_custom_comments=mode in ("comments","both"))
                return self.go("svc",k,note="Тип ввода обновлён")
            saved=[]
            for r in target[2]:
                try:
                    saved.append(save_service(target[1],r,t,mode))
                except ValueError:
                    continue
            with tx() as db:
                current=config(db)
                current["recent"]=([t]+[k for k in current.get("recent",[]) if k!=t])[:5]
                if t in current["custom_types"]:
                    current["custom_types"][t]["mode"]=mode
                put(db,"meta","settings",current)
            note=f"Добавлено {len(saved)} · пропущено {len(target[2])-len(saved)}"
            if len(saved)==1:
                return self.go("svc",saved[0],note=note)
            self.go("account",target[1],note=note)
        elif action=="svc":
            uid=p[0]
            s=self.s[uid]
            rows=[[b("Категория","pick",("edit",uid)),b("Тип ввода","mode",("edit",uid),s["type"],mode_of(s))],
                  [b("Лимит","limit",uid),b("За 1 шт.","mult",uid)],
                  [b("🧪 Проверить расчёт","test",uid),b("Привязать лот","addlot",uid)],
                  [b("🗑 Удалить","delsvc",uid)]]
            self.show(f"{label(s['type'],self.types)} · №{s['service_id']}\n{s['name']}\n\n"
                      f"{s['platform']} · {MODES[mode_of(s)]}\n{ s['rate']} {self.a[s['tag']]['currency']} / 1000\n"
                      f"Мин. {s['min']} · макс. {s.get('max_order') or s['max'] or '∞'}\n"
                      f"За 1 шт. · {s.get('mult',1)}\nЛотов {len(bound(uid))}"+
                      ("\n⚠️ Проверяем доступность" if s.get("missing") else ""),rows,("account",s["tag"]))
        elif action in ("limit","mult","test"):
            self.ask({"limit":"Свой максимум или 0 для сброса","mult":"Количество единиц услуги за 1 шт. товара",
                      "test":"Тест без покупки. Пришлите количество штук FunPay и сумму в рублях через пробел, например 2 150"}[action],
                     (action,*p),("svc",p[0]))
        elif action=="delsvc":
            self.confirm(f"Удалить услугу и снять с продажи связанные лоты ({len(bound(p[0]))})? Объявления сохранятся.",
                         ("dropsvc",p[0]),("svc",p[0]))
        elif action=="dropsvc":
            n,bad=detach_service(c,p[0])
            self.go("accounts",note=f"Отвязано {n} · не удалось выключить {len(bad)}")
        elif action=="cats":
            choices=[b(f"{label(k,self.types)} · {sum(s['type']==k for s in self.s.values())}","category",k) for k in cfg["custom_types"]]
            self.show("📂 Мои категории\nСтандартные категории доступны при выборе услуги.",
                      page(choices,p[0] if p else 0,("cats",))+[[b("＋ Создать","newcat")]],("settings",))
        elif action=="category":
            t=p[0]
            self.show(label(t,self.types),[[b("Название","renamecat",t),b("Эмодзи","emoji",t)],
                [b("Объединить и перенести услуги","pick",("merge",t))],[b("Удалить","delcat",t)]],("cats",))
        elif action in ("renamecat","emoji"):
            self.ask("Введите новое название" if action=="renamecat" else "Отправьте эмодзи",(action,*p),("category",p[0]))
        elif action=="delcat":
            self.confirm("Удалить пустую категорию?",("movecat",p[0],None),("category",p[0]))
        elif action=="movecat":
            move_type(*p)
            self.go("cats",note="Готово")


        elif action=="lots":
            choices=[b(("🟢 " if v.get("enabled",True) else "🔴 ")+k+" · "+v.get("short_description","")[:35],"lot",k) for k,v in self.l.items()]
            rows=page(choices,p[0] if p else 0,("lots",))
            rows+=[[b("＋ Привязать лот","addlot",""),b("🔍 Поиск лота","findlot")]]
            if self.l:
                rows.append([b("Включить все","mass",True),b("Выключить все","mass",False)])
            if items("dirty"):
                rows.append([b("⚠️ Повторить снятие отвязанных лотов","dirty")])
            self.show(f"🗂 Лоты FunPay · {len(self.l)}",rows)
        elif action=="findlot":
            self.ask("Укажите ID лота, название, платформу или категорию",("findlot",),("lots",))
        elif action=="resultlots":
            q=p[0]
            choices=[]
            for lid,l in self.l.items():
                s=self.s.get(l.get("uid"),{})
                text=" ".join([lid,l.get("short_description",""),s.get("platform",""),label(s.get("type",""),self.types)])
                if q.casefold() in text.casefold():
                    choices.append(b(f"#{lid} · {text[len(lid):][:47]}","lot",lid))
            self.show(f"Лотов найдено {len(choices)}",page(choices,p[1] if len(p)>1 else 0,("resultlots",q)),("lots",))
        elif action=="dirty":
            bad=[lid for lid in items("dirty") if not disable_orphan(c,lid)]
            self.go("lots",note="Не сняты "+", ".join(bad) if bad else "Снято с продажи")
        elif action=="mass":
            self.confirm(("Включить" if p[0] else "Выключить")+f" все лоты ({len(self.l)})?",("domass",*p),("lots",))
        elif action=="domass":
            n=sum(switch(c,lid,p[0]) for lid in self.l)
            self.go("lots",note=f"Обновлено {n} из {len(self.l)}")
        elif action=="addlot":
            if not self.s:
                return self.go("accounts",note="Сначала добавьте услугу")
            self.ask("Пришлите ссылку или ID лота FunPay",("addlot",*p),("svc",p[0]) if p[0] else ("lots",))
        elif action=="bind":
            lid,k=p
            info=lot_info(c.account.get_lot_fields(int(lid)))
            self.confirm(f"Лот #{lid} · {info['short_description']}\n→ {self.s[k]['name']}\n"
                         "В описание будет добавлен тег SMMFlow. Старая привязка будет заменена.",
                         ("dobind",lid,k),("lots",))
        elif action=="dobind":
            attach(c,*p)
            self.go("lot",p[0],note="Лот привязан")
        elif action=="lot":
            lid=p[0]
            l=self.l[lid]
            s=self.s.get(l.get("uid"),{})
            active=l.get("enabled",True)
            try:
                f=c.account.get_lot_fields(int(lid))
                actual="включён" if f.active else "выключен"
                if bool(f.active)!=active:
                    actual+=" · статусы различаются"
            except Exception:
                actual="нет связи"
            rows=[[b("Выключить" if active else "Включить","switch",lid,not active),b("🏷 Авто ID","dobind",lid,l.get("uid"))],
                  [b("Создать новый тег","regentag",lid,l.get("uid"))],
                  [b("Перепривязать","browse","","","",lid),b("Отвязать","unlink",lid)]]
            self.show(f"Лот #{lid} · {l.get('short_description','')}\n"
                      f"{s.get('name','Привязка нарушена')}\n#{l.get('match_tag','')}\n"
                      +("Включён" if active else "Выключен")+f" в плагине · FunPay {actual}",rows,("lots",))
        elif action=="regentag":
            self.confirm("Заменить прежний тег SMMFlow в описании лота?",("dobind",*p,True),("lot",p[0]))
        elif action=="switch":
            ok=switch(c,*p)
            self.go("lot",p[0],note="Обновлено" if ok else "Не удалось изменить. Проверьте лот и аккаунт.")
        elif action=="unlink":
            self.confirm("Отвязать лот? Продажа на FunPay останется без автоматической обработки.",
                         ("dounlink",*p),("lot",p[0]))
        elif action=="dounlink":
            with _LOTS, tx() as db:
                delete(db,"lot",p[0])
                audit(db,"Отвязан лот "+p[0])
            self.go("lots",note="Лот отвязан")
        elif action=="balance":
            lines=[]
            for a in self.a.values():
                try:
                    value,unit=balance(a,0 if p else 90)
                    lines.append(f"{a['name']} · {value} {unit}")
                except Exception:
                    lines.append(a["name"]+" · недоступен")
            self.show("💰 Баланс\n\n"+("\n".join(lines) or "Нет аккаунтов")+f"\n\nUSD · {cfg['usd_rub_rate']} ₽"
                      +("\nКурс ЦБ на "+str(cfg.get("fx_date","—")) if cfg["auto_fx"] else "\nРучной курс"),
                      [[b("Обновить","balance",True),b("Курс вручную","number","usd_rub_rate")],
                       [b(("🟢" if cfg["auto_fx"] else "⚪")+" Курс ЦБ","toggle","auto_fx","balance")]])
        elif action=="orders":
            with tx(False) as db:
                counts=dict(db.execute("SELECT state,count(*) FROM orders GROUP BY state"))
            choices=[b(f"{v} · {sum(n for st,n in counts.items() if not states or st in states)}","list",k)
                     for k,(v,states) in GROUPS.items()]
            choices.append(b("🔍 Найти","findorder"))
            self.show("📋 Заказы", [choices[i:i+2] for i in range(0,len(choices),2)]+[[b("🔄 Сверить статусы","refresh")]])
        elif action=="refresh":
            for tag in self.a:
                poll(c,tag)
            self.go("orders",note="Активные заказы проверены")
        elif action=="findorder":
            self.ask("Номер FunPay, ID панели или ник покупателя",("findorder",),("orders",))
        elif action=="list":
            group=p[0]
            title,states=GROUPS.get(group,("Результаты",None))
            rows=orders(states)
            if group.startswith("?"):
                q=group[1:].casefold()
                rows=[o for o in rows if q in (o["id"]+" "+str(o.get("sid") or "")+" "+str(o.get("buyer",""))).casefold()]
            choices=[b(f"#{o['id']} · {o.get('buyer','')} · {STAGES[o['state']]}","order",o["id"]) for o in rows]
            self.show(f"{title} · {len(choices)}",page(choices,p[1] if len(p)>1 else 0,("list",group)),("orders",))
        elif action=="order":
            fid=p[0]
            o=order(fid)
            if not o:
                raise ValueError("Заказ не найден")
            st=o["state"]
            rows=[[b("🔄 Проверить","inspect",fid)]]
            if st in {"done","active","delivered"} and o.get("refill"):
                rows.append([b("♻️ Рефилл","request","refill",fid)])
            if st=="active" and o.get("cancel"):
                rows.append([b("Отменить в панели","request","cancel",fid)])
            if st in PROBLEM|INPUT and not o.get("uncertain"):
                rows.append([b("Вернуть на FunPay","request","refund",fid)])
            if st in PROBLEM:
                rows.append([b("Закрыть вручную","resolve",fid)])
                if st=="check" and not o.get("uncertain") and not o.get("sid") and o.get("total"):
                    rows.append([b("Снова запросить данные","request","restart",fid)])
            self.show(f"#{fid} · {STAGES[st]}\n{o.get('reason','')}\n"
                      f"{o.get('buyer','—')} · {o.get('name','')}\nПанель №{o.get('sid') or '—'} · {o.get('panel_status','—')}\n"
                      f"Количество {o.get('total','—')} · остаток {o.get('remains','—')}\n"
                      f"Оплата {money(o.get('earned',0))} · расход {money(o.get('spent',0))}\n"
                      f"{o.get('link') or ''}\nhttps://funpay.com/orders/{fid}/",rows,("orders",))
        elif action=="inspect":
            o=order(p[0])
            if o.get("sid") and o["state"] in {"active","cancelling"}:
                poll(c,o["tag"])
            state=fpcheck(c,p[0])
            if state=="REFUNDED":
                finish_refund(c,o)
            elif state=="CLOSED":
                settle(c,order(p[0]))
            self.go("order",p[0],note="FunPay · "+state)
        elif action=="resolve":
            self.ask("После ручной сверки пришлите фактическую выручку и расходы в рублях через пробел. Действие только для учёта.",
                     ("resolve",p[0]),("order",p[0]))
        elif action=="request":
            text={"cancel":"Отменить только в панели? После ответа потребуется решение о возврате.",
                  "refund":"Вернуть всю сумму покупателю на FunPay?", "refill":"Запросить рефилл?",
                  "restart":"Повторно запросить данные у покупателя?"}[p[0]]
            self.confirm(text,("execute",*p),("order",p[1]))
        elif action=="execute":
            op,fid=p
            o=order(fid)
            note="Действие недоступно"
            if op=="refund":
                note="Возврат оформлен" if refund(c,o) else "Проверьте статус возврата"
            elif op=="refill":
                note=template(refill(o),o)
            elif op=="restart" and o["state"]=="check" and not o.get("uncertain") and not o.get("sid") and fpcheck(c,fid)=="PAID":
                rec=change(fid,{"check"},state="link",comments=[],link=None,answer=None,reason="",edit=None)
                if rec:
                    send(c,o["chat"],template("ask_link",rec))
                    note="Данные запрошены"
            elif op=="cancel" and o.get("cancel"):
                rec=change(fid,{"active"},state="cancelling")
                if rec:
                    try:
                        r=api(self.a[o["tag"]],"cancel",order=o["sid"])
                        if isinstance(r,dict) and r.get("error"):
                            change(fid,{"cancelling"},state="active")
                            note="Панель отклонила отмену"
                        else:
                            note="Запрос отправлен. Ожидается подтверждение статуса."
                    except PanelError:
                        note="Ответ не получен. Продолжаем проверку."
            self.go("order",fid,note=note)
        elif action=="stats":
            days,tag=p or (1,"")
            after=(datetime.now()-timedelta(days=days-1)).strftime("%Y-%m-%d") if days else None
            rows=orders(tag=tag or None,after=after)
            account=self.a[tag]["name"] if tag else "Все аккаунты"
            title="📊 "+account+" · "+(f"{days} дн." if days else "вся история")+"\n\n"+stats(rows)
            saved=get("meta","legacy_stats")
            if saved and not tag and not days:
                title+=f"\n\nАрхив до перехода · {saved.get('total_orders',0)} заказов, прибыль {money(saved.get('total_profit',0))}.\nСводка выше учитывает только доступную историю."
            buttons=[[b("Сегодня","stats",1,tag),b("7 дней","stats",7,tag)],[b("30 дней","stats",30,tag),b("Всё время","stats",0,tag)],
                     [b("По аккаунтам","statacc",days),b("Экспорт CSV","csv",days,tag)],[b("История","list","all")]]
            self.show(title+"\n\nПериод по дате оплаты. Расходы могут быть расчётными.",buttons)
        elif action=="statacc":
            self.show("Статистика по аккаунтам",[[b(a["name"],"stats",p[0],tag)] for tag,a in self.a.items()]+[[b("Все аккаунты","stats",p[0],"")]],("stats",))
        elif action=="csv":
            days,tag=p
            after=(datetime.now()-timedelta(days=days-1)).strftime("%Y-%m-%d") if days else None
            stream=io.StringIO()
            w=csv.writer(stream,delimiter=";")
            w.writerow(["Дата","FunPay","Панель","Покупатель","Услуга","Статус","Оплата ₽","Расход ₽"])
            for o in orders(tag=tag or None,after=after):
                row=[o.get(k,"") for k in ("created_at","id","sid","buyer","name")]+[STAGES[o["state"]],0 if o["state"]=="refunded" else o.get("earned",0),o.get("spent",0)]
                w.writerow(["'"+str(v) if str(v).lstrip().startswith(("=","+","-","@")) else v for v in row])
            doc=io.BytesIO(stream.getvalue().encode("utf-8-sig"))
            doc.name="SMMFlow.csv"
            self.bot.send_document(self.chat,doc)
            self.go("stats",*p,note="CSV отправлен")
        elif action=="settings":
            self.show("⚙️ Настройки",[[b("🛡 Прибыль и возвраты","protect")],[b("📂 Категории","cats"),b("💬 Шаблоны","templates")],
                [b("🔔 Уведомления","notices"),b("📦 Наличие","stock")],
                [b("Обработка заказов","logic")],[b("📜 Журнал","log"),b("💾 Копия","backup")]])
        elif action in ("protect","notices","stock","logic"):
            title,toggles,numbers={
                "protect":("🛡 Прибыль и возвраты\n\nЗащита включена. Заказы ниже заданной наценки приостанавливаются. При 0% блокируются только продажи в минус. Наценка считается от себестоимости.",
                           ["protect","disable_loss","loss_refund","auto_price","auto_refund"],{"markup":"Наценка, %"}),
                "notices":("🔔 Уведомления",list(TOGGLES)[:7],{}),
                "stock":("📦 Наличие\nТолько для купленного лота без встроенной автовыдачи.",["stock"],{"stock_min":"Ниже","stock_to":"Пополнить до"}),
                "logic":("Обработка заказов\nСначала ID лота, затем тег. Стандартный режим допускает точное совпадение описания в подкатегории.",
                         ["strict","links"],{"max_retries":"Максимум повторов"})}[action]
            if action=="protect" and not cfg["protect"]:
                title=("🛡 Прибыль и возвраты\n\nЗащита выключена. Продажи в минус разрешены. "
                       "Из-за убытка бот не остановит заказ, не снимет лот, не изменит цену и не вернёт деньги. "
                       "Убыток будет виден в статистике.\n\nВозвраты при отказе панели или нарушении лимитов настраиваются отдельно.")
                toggles,numbers=["protect","auto_refund"],{}
            rows=[[b(("🟢 " if cfg[k] else "⚪ ")+TOGGLES[k],"toggle",k,action)] for k in toggles]
            rows.extend([[b(f"{v} · {cfg[k]}","number",k)] for k,v in numbers.items()])
            if action=="logic":
                rows.append([b("Режим · "+("строгий" if cfg["match"]=="strict" else "стандартный"),"match")])
            self.show(title,rows,("settings",))
        elif action=="match":
            setting(match="strict" if cfg["match"]!="strict" else "standard")
            self.go("logic")
        elif action=="toggle":
            key,target=p
            if key=="auto_fx" and not cfg[key]:
                update_fx()
            setting(**{key:not cfg[key]})
            self.go(target)
        elif action=="number":
            key=p[0]
            back={"usd_rub_rate":"balance","markup":"protect","max_retries":"logic"}.get(key,"stock")
            self.ask(f"Текущее значение · {cfg[key]}\nПришлите новое число.",("number",key,back),(back,))
        elif action=="templates":
            self.show("💬 Тексты для покупателя",page([b(v,"tpl",k) for k,v in TEMPLATE_LABELS.items()],p[0] if p else 0,("templates",)),("settings",))
        elif action=="tpl":
            k=p[0]
            self.show(TEMPLATE_LABELS[k]+"\n\n"+get("tpl",k,DEFAULT_TEMPLATES[k])+
                      "\n\n$service · $quantity · $link · $order_id · $funpay_id · $status · $remains · $buyer · $answer · $price",
                      [[b("Изменить","edittpl",k),b("Сбросить","resettpl",k)]],("templates",))
        elif action=="edittpl":
            self.ask("Отправьте новый текст.",("edittpl",*p),("tpl",*p))
        elif action=="resettpl":
            self.confirm("Восстановить стандартный текст?",("doreset",*p),("tpl",*p))
        elif action=="doreset":
            with tx() as db:
                delete(db,"tpl",p[0])
            self.go("tpl",p[0])
        elif action=="log":
            n=p[0] if p else 0
            with tx(False) as db:
                lines=db.execute("SELECT stamp,msg FROM journal ORDER BY id DESC LIMIT 10 OFFSET ?",(9*n,)).fetchall()
            nav=([b("‹ Новее","log",n-1)] if n else [])+([b("Старее ›","log",n+1)] if len(lines)>9 else [])
            self.show("📜 Журнал\n\n"+"\n".join(ts+" · "+msg for ts,msg in lines[:9]),[nav],("settings",))
        elif action=="backup":
            self.show("💾 Копия базы создана\n"+str(ROOT/backup())+"\nДля восстановления также сохраните исходный secret.key отдельно.",[],("settings",))


    def text(self,route,text):
        action,*p=route
        if not text:
            raise ValueError("Введите значение")
        if action=="url":
            url=urlparse(text)
            if url.scheme!="https" or not url.hostname or url.username or url.password or url.query or url.fragment:
                raise ValueError("Нужен HTTPS-адрес API без параметров")
            self.go("key",text,"")
        elif action=="key":
            url,tag=p
            a=dict(tag=token(),url=url,key=seal(text),enabled=True,min_balance=0)
            amount,unit=balance(a,0)
            a.update(currency=unit)
            if tag:
                if self.a[tag]["currency"]!=unit:
                    raise ValueError("Валюта нового аккаунта отличается")
                if orders(set(STAGES)-FINAL,tag=tag):
                    raise ValueError("Сначала завершите открытые заказы этого аккаунта")
                field_update("acc",tag,key=a["key"])
                _cache.pop(("bal",tag),None)
                _cache.pop(("services",tag),None)
                self.go("account",tag,note="Ключ обновлён")
            else:
                self.ask(f"Баланс {amount} {unit}\nВведите название аккаунта",("newaccount",a),("providers",))
        elif action=="newaccount":
            a=p[0]
            a["name"]=clean(text)[:40]
            with tx() as db:
                if any(v["url"]==a["url"] and panel_key(v)==panel_key(a) for v in items("acc",db).values()):
                    raise ValueError("Аккаунт уже подключён")
                put(db,"acc",a["tag"],a)
                audit(db,"Подключён аккаунт "+a["name"])
            self.go("account",a["tag"])
        elif action=="minbal":
            field_update("acc",p[0],min_balance=float(num(text)))
            check_balance(self.c,get("acc",p[0]))
            self.go("account",p[0])
        elif action=="accname":
            field_update("acc",p[0],name=clean(text)[:40])
            self.go("account",p[0])
        elif action=="add":
            tag=p[0]
            ids=list(dict.fromkeys(extract_id(v) for v in re.split(r"[\s,;]+",text) if v))
            if not 1<=len(ids)<=50:
                raise ValueError("От 1 до 50 услуг")
            remote=catalog(self.a[tag])
            exists={str(s["service_id"]) for s in self.s.values() if s["tag"]==tag}
            selected=[remote[k] for k in ids if k in remote and k not in exists]
            absent=[k for k in ids if k not in remote]
            info=f"Уже добавлено {len(exists.intersection(ids))}"+(" · нет в каталоге "+", ".join(absent) if absent else "")
            if not selected:
                raise ValueError(info+". Проверьте ID или обновите каталог")
            self.go("pick",("add",tag,selected),note=info if len(selected)!=len(ids) else "")
        elif action=="search":
            self.go("browse",p[0],"",text,p[1])
        elif action=="findorder":
            self.go("list","?"+text.lstrip("#"))
        elif action=="findlot":
            self.go("resultlots",text.lstrip("#"))
        elif action=="addlot":
            lid=extract_id(text,True)
            if p[0]:
                self.go("bind",lid,p[0])
            else:
                self.go("browse","","","",lid)
        elif action=="newcat":
            t=new_type(text)
            if p:
                self.go("chosen",p[0],t)
            else:
                self.go("category",t)
        elif action in ("renamecat","emoji"):
            k=p[0]
            m=self.types[k]
            if action=="emoji" and len(text)>12:
                raise ValueError("Слишком длинная подпись")
            new_type(text if action=="renamecat" else m["ru"],text if action=="emoji" else m["emoji"],k)
            self.go("category",k)
        elif action in ("limit","mult","test"):
            s=self.s[p[0]]
            if action=="limit":
                n=integer(text,0)
                if n and limit_reason({**s,"max_order":None},n):
                    raise ValueError("Максимум должен попадать в диапазон панели")
                field_update("svc",p[0],max_order=n or None)
            elif action=="mult":
                n=integer(text)
                if int(s["max"]) and n>int(s["max"]):
                    raise ValueError("Множитель выше максимума")
                field_update("svc",p[0],mult=n)
            else:
                if len(text.split())!=2:
                    raise ValueError("Нужны два числа")
                count,amount=text.split()
                qty=integer(count)*s["mult"]
                spent=cost(s,self.a[s["tag"]],qty,self.cfg)
                result=limit_reason(s,qty)
                if not result:
                    if not self.cfg["protect"]:
                        result="Лимиты соблюдены. Продажи в минус разрешены."
                    elif num(amount)<spent*(1+num(self.cfg["markup"])/100):
                        result="Ниже наценки. Заказ будет приостановлен."
                    else:
                        result="Лимиты и наценка соблюдены"
                return self.go("svc",p[0],note=f"Тест · {qty} шт.\nРасход {money(spent)} · прибыль {money(num(amount)-spent)}\n{result}")
            self.go("svc",p[0],note="Настройка сохранена")
        elif action=="number":
            k,back=p
            value=float(num(text)) if k in {"markup","usd_rub_rate"} else integer(text,0)
            if (k=="usd_rub_rate" and value<=0) or (k=="max_retries" and value>10) or (k=="stock_min" and value>=self.cfg["stock_to"]) or (k=="stock_to" and value<=self.cfg["stock_min"]):
                raise ValueError("Значение вне диапазона")
            setting(**{k:value},**({"auto_fx":False} if k=="usd_rub_rate" else {}))
            self.go(back)
        elif action=="resolve":
            if len(text.split())!=2:
                raise ValueError("Укажите две суммы")
            paid,spent=map(num,text.split())
            change(p[0],PROBLEM,state="resolved",earned=float(paid),spent=float(spent),settled=True,closed_at=now(),reason="Ручная сверка")
            self.go("order",p[0])
        elif action=="edittpl":
            if len(text)>2500:
                raise ValueError("До 2500 символов")
            with tx() as db:
                put(db,"tpl",p[0],text)
            self.go("tpl",p[0])

def init_commands(cardinal,*args):
    try:
        boot()
    except Exception as ex:
        reason=str(ex) if isinstance(ex,RuntimeError) else "Проверьте старые файлы, ключ и доступ к каталогу"
        logger.error("SMMFlow: %s (%s)",reason,type(ex).__name__)
        tell(cardinal,"⛔ SMMFlow не запущен. "+reason)
        return
    tg=cardinal.telegram
    if not tg:
        return

    def dispatch(msg,call=None,command=False):
        uid=call.from_user.id if call else msg.from_user.id
        cid=msg.chat.id
        if uid not in load_authorized_users() or cid!=uid:
            return
        with _OPERATORS[hash(uid)%len(_OPERATORS)]:
            data=SESSION.get((cid,uid),{})
            if time.time()-data.get("ts",0)>3600:
                data={}
            menu=Menu(cardinal,cid,uid,msg.message_id if call else data.get("mid") if not command else None)
            wait=data.get("wait")
            if call:
                route=data.get("actions",{}).get(call.data)
                if call.data=="sf120_orders":
                    route=("orders",)
                try:
                    tg.bot.answer_callback_query(call.id, "" if route else "Меню устарело. Откройте /smmflow")
                except Exception:
                    pass
                if not route:
                    return
            try:
                if command:
                    menu.route("home")
                elif call:
                    menu.route(*route)
                elif wait:
                    text=(msg.text or "").strip()
                    try:
                        tg.bot.delete_message(cid,msg.message_id)
                    except Exception:
                        if wait[1][0]=="key":
                            raise ValueError("Не удалось удалить ключ из чата. Удалите сообщение и замените ключ.")
                    if text in ("/cancel","/smmflow"):
                        menu.go("home")
                    else:
                        menu.text(wait[1],text)
                else:
                    menu.go("home",note="Сессия истекла")
            except Exception as ex:
                logger.warning("SMMFlow menu: %s",type(ex).__name__)
                menu.note="⚠️ "+(str(ex)[:180] if type(ex) in (PanelError,ValueError) else "Не удалось выполнить действие. Проверьте данные и соединение.")
                if wait and not call and not command:
                    menu.ask(*wait)
                else:
                    menu.show("Выберите раздел.",[])
    tg.cbq_handler(lambda call: dispatch(call.message,call),lambda call:(call.data or "").startswith("sf120_"))
    tg.msg_handler(lambda m:dispatch(m,command=True),commands=["smmflow"])
    tg.msg_handler(lambda m:dispatch(m),func=lambda m:bool(m.text) and tg.check_state(m.chat.id,m.from_user.id,WAIT))
    cardinal.add_telegram_commands(UUID,[("smmflow","Открыть SMMFlow",True)])
    if config()["start_message"]:
        tell(cardinal,f"🌊 SMMFlow {VERSION} · /smmflow")

def shutdown(*args):
    _stop.set()

BIND_TO_PRE_INIT=[init_commands]
BIND_TO_POST_INIT=[checkbox]
BIND_TO_NEW_ORDER=[bind_to_new_order]
BIND_TO_ORDER_STATUS_CHANGED=[bind_to_order_status_changed]
BIND_TO_NEW_MESSAGE=[bind_to_new_message]
BIND_TO_DELETE=shutdown
