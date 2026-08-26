import json
import logging
import os
import re
import time
import threading
import string
import random
import difflib
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Optional, List, Dict, Tuple, Any
from urllib.parse import urlparse

import requests
import telebot
import telebot.types as tbtypes
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
from cardinal import Cardinal

if TYPE_CHECKING:
    from cardinal import Cardinal

from FunPayAPI.updater.events import *
from FunPayAPI.types import MessageTypes
try:
    from FunPayAPI.common.enums import OrderStatuses
except Exception:
    OrderStatuses = None
from locales.localizer import Localizer
from tg_bot.utils import load_authorized_users
from tg_bot import CBT

logger = logging.getLogger("FPC.SMMFlow")
localizer = Localizer()
_ = localizer.translate

NAME        = "SMMFlow"
VERSION     = "1.1.0"
CREDITS     = "@DzhantDev"
UUID        = "9349ba96-c7cc-444a-8465-c886260cd183"
DESCRIPTION = "Автонакрутка для FunPay! Поддерживаемые сервисы: TwiBoost, OptSMM и любые SMM-панели со стандартным API"
SETTINGS_PAGE = False

TWIBOOST_API_URL = "https://twiboost.com/api/v2"
MAX_ACCOUNTS = 3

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
    "auto_refund":      True,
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

TEMPLATE_VARS_HINT = (
    "<b>Доступные переменные:</b>\n"
    "<code>$service</code> — тип услуги (например «👤 Подписчики»)\n"
    "<code>$quantity</code> — количество\n"
    "<code>$link</code> — ссылка покупателя\n"
    "<code>$order_id</code> — ID заказа в сервисе накрутки (нужен для !статус и !рефилл)\n"
    "<code>$funpay_id</code> — номер заказа на FunPay (чтобы не путать заказы)\n"
    "<code>$tag</code> — внутренний тег привязанного аккаунта\n"
    "<code>$status</code> — статус заказа\n"
    "<code>$remains</code> — остаток\n"
    "<code>$buyer</code> — никнейм покупателя\n"
    "<code>$answer</code> — номер варианта ответа (для услуг типа «Опросы»)\n\n"
    "<i>⚠️ SMMFlow всегда добавляет свой знак — убрать нельзя.</i>"
)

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

def _save_new_lot(tag: str, s: dict, chosen_type: str, needs_answer: bool, needs_custom_comments: bool) -> None:
    services = load_services()
    svc = services.get(tag)
    if not svc:
        return
    svc.setdefault("lots", []).append({
        "service_id":            s["service"],
        "type":                  chosen_type,
        "name":                  s["name"],
        "min":                   s["min"],
        "max":                   s["max"],
        "max_order":             None,
        "rate":                  str(s["rate"]),
        "refill":                s.get("refill", False),
        "cancel":                s.get("cancel", False),
        "category":              s.get("category", ""),
        "platform":              extract_platform(s.get("category", "")),
        "currency":              svc.get("currency", "USD"),
        "needs_answer":          needs_answer,
        "needs_custom_comments": needs_custom_comments,
        "chk_rate":              str(s["rate"]),
        "chk_name":              s["name"],
        "chk_min":               s["min"],
        "chk_max":               s["max"],
        "chk_missing":           False,
    })
    save_services(services)

def type_label(t: str) -> str:
    m = TYPE_META.get(t)
    if not m:
        m = load_settings().get("custom_types", {}).get(t, {})
    return f"{m.get('emoji','🏷')} {m.get('ru', t)}"

def register_custom_type(label: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", label.strip().lower()).strip("_")[:24]
    if not slug:
        slug = "custom_" + "".join(random.choices(string.ascii_lowercase + string.digits, k=5))
    slug = "c_" + slug
    settings = load_settings()
    custom = settings.setdefault("custom_types", {})
    custom[slug] = {"emoji": "🏷", "ru": label.strip()[:40]}
    save_settings(settings)
    return slug

def extract_platform(category: str) -> str:
    if not category:
        return "Другое"
    cleaned = re.split(r"[-–—/|:➜→]", category)[0].strip()
    words = cleaned.split()
    token = words[0] if words else cleaned
    return token[:24] or "Другое"

def slugify_platform(p: str) -> str:
    slug = re.sub(r"[^a-zA-Zа-яА-Я0-9]+", "-", p or "").strip("-").lower()[:20]
    return slug or "other"

pending_confirmations: Dict[int, dict] = {}

def _ensure_dir():
    os.makedirs(_BASE, exist_ok=True)

try:
    from cryptography.fernet import Fernet as _Fernet
    _HAS_FERNET = True
except Exception:
    _HAS_FERNET = False

import base64 as _b64

_SECRET_FILE = f"{_BASE}/secret.key"

def _get_secret() -> bytes:
    _ensure_dir()
    if os.path.exists(_SECRET_FILE):
        with open(_SECRET_FILE, "rb") as f:
            data = f.read().strip()
            if data:
                return data
    key = _Fernet.generate_key() if _HAS_FERNET else _b64.urlsafe_b64encode(os.urandom(32))
    with open(_SECRET_FILE, "wb") as f:
        f.write(key)
    try:
        os.chmod(_SECRET_FILE, 0o600)
    except Exception:
        pass
    return key

def _xor_bytes(data: bytes, key: bytes) -> bytes:
    return bytes(b ^ key[i % len(key)] for i, b in enumerate(data))

def encrypt_str(value: str) -> str:
    if not value:
        return value
    key = _get_secret()
    if _HAS_FERNET:
        try:
            return "F1:" + _Fernet(key).encrypt(value.encode("utf-8")).decode("ascii")
        except Exception:
            pass
    raw = _xor_bytes(value.encode("utf-8"), key)
    return "X1:" + _b64.urlsafe_b64encode(raw).decode("ascii")

def decrypt_str(value: str) -> str:
    if not value:
        return value
    if value.startswith("F1:") and _HAS_FERNET:
        try:
            key = _get_secret()
            return _Fernet(key).decrypt(value[3:].encode("ascii")).decode("utf-8")
        except Exception:
            return value
    if value.startswith("X1:"):
        try:
            key = _get_secret()
            raw = _b64.urlsafe_b64decode(value[3:].encode("ascii"))
            return _xor_bytes(raw, key).decode("utf-8")
        except Exception:
            return value
    return value

def _read(path: str, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return default

def _write(path: str, data) -> None:
    _ensure_dir()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

def load_services() -> dict:
    data = _read(SERVICES_FILE, {})
    for svc in data.values():
        if "key" in svc:
            svc["key"] = decrypt_str(svc["key"])
    return data

def save_services(data: dict) -> None:
    to_write = {}
    for tag, svc in data.items():
        svc_copy = dict(svc)
        if "key" in svc_copy:
            svc_copy["key"] = encrypt_str(svc_copy["key"])
        to_write[tag] = svc_copy
    _write(SERVICES_FILE, to_write)

def load_lots() -> dict:
    return _read(LOTS_FILE, {})

def save_lots(data: dict) -> None:
    _write(LOTS_FILE, data)

def load_pending() -> list:
    return _read(PENDING_FILE, [])

def save_pending(data: list) -> None:
    _write(PENDING_FILE, data)

def load_unconfirmed() -> dict:
    return _read(UNCONFIRMED_FILE, {})

def save_unconfirmed(data: dict) -> None:
    _write(UNCONFIRMED_FILE, data)

def load_known_services() -> dict:
    return _read(KNOWN_SVC_FILE, {})

def save_known_services(data: dict) -> None:
    _write(KNOWN_SVC_FILE, data)

def load_active() -> dict:
    return _read(ACTIVE_FILE, {})

def save_active(data: dict) -> None:
    _write(ACTIVE_FILE, data)

def load_settings() -> dict:
    data = _read(SETTINGS_FILE, {})
    merged = DEFAULT_SETTINGS.copy()
    merged.update(data)
    return merged

def save_settings(data: dict) -> None:
    _write(SETTINGS_FILE, data)

def load_templates() -> dict:
    data = _read(TEMPLATES_FILE, {})
    merged = DEFAULT_TEMPLATES.copy()
    merged.update(data)
    return merged

def save_templates(data: dict) -> None:
    _write(TEMPLATES_FILE, data)

STATS_HISTORY_LIMIT = 300
STATS_DAILY_LIMIT   = 400

def load_stats() -> dict:
    s = _read(STATS_FILE, {
        "total_orders":  0,
        "completed":     0,
        "cancelled":     0,
        "partial":       0,
        "errors":        0,
        "total_rub":     0.0,
        "total_profit":  0.0,
        "by_type":       {},
        "daily":         {},
        "daily_earned":  {},
        "daily_profit":  {},
        "history":       [],
    })
    s.setdefault("total_profit", 0.0)
    s.setdefault("daily_earned", {})
    s.setdefault("daily_profit", {})
    s.setdefault("history", [])
    return s

def save_stats(data: dict) -> None:
    _write(STATS_FILE, data)

def _prune_daily_dict(d: dict) -> dict:
    if len(d) <= STATS_DAILY_LIMIT:
        return d
    cutoff = (datetime.now() - timedelta(days=STATS_DAILY_LIMIT)).strftime("%Y-%m-%d")
    return {k: v for k, v in d.items() if k >= cutoff}

def stats_add_order(price_rub: float, svc_type: str) -> None:
    s = load_stats()
    s["total_orders"] += 1
    s["total_rub"] = round(s.get("total_rub", 0.0) + price_rub, 2)
    s.setdefault("by_type", {})
    s["by_type"][svc_type] = s["by_type"].get(svc_type, 0) + 1
    today = datetime.now().strftime("%Y-%m-%d")
    s.setdefault("daily", {})
    s["daily"][today] = s["daily"].get(today, 0) + 1
    save_stats(s)

def stats_record_order_created(smm_id: str, funpay_id: str, buyer: str, svc_type: str,
                                svc_label: str, earned: float, spent: float, profit: float) -> None:
    s = load_stats()
    today = datetime.now().strftime("%Y-%m-%d")

    daily_earned = s.setdefault("daily_earned", {})
    daily_earned[today] = round(daily_earned.get(today, 0.0) + earned, 4)
    s["daily_earned"] = _prune_daily_dict(daily_earned)

    history = s.setdefault("history", [])
    history.append({
        "smm_id":     str(smm_id),
        "funpay_id":  str(funpay_id),
        "buyer":      buyer,
        "type":       svc_type,
        "label":      svc_label,
        "earned":     round(earned, 2),
        "spent":      round(spent, 2),
        "profit":     round(profit, 2),
        "profit_applied": False,
        "status":     "pending",
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })
    if len(history) > STATS_HISTORY_LIMIT:
        history = history[-STATS_HISTORY_LIMIT:]
    s["history"] = history

    save_stats(s)

def _apply_profit(s: dict, entry: dict, new_profit: float) -> None:
    applied_before = entry.get("profit", 0.0) if entry.get("profit_applied") else 0.0
    delta = round(new_profit - applied_before, 4)
    entry["profit"] = round(new_profit, 4)
    entry["profit_applied"] = True
    if delta:
        today = datetime.now().strftime("%Y-%m-%d")
        s["total_profit"] = round(s.get("total_profit", 0.0) + delta, 4)
        daily_profit = s.setdefault("daily_profit", {})
        daily_profit[today] = round(daily_profit.get(today, 0.0) + delta, 4)
        s["daily_profit"] = _prune_daily_dict(daily_profit)

def stats_confirm_order(smm_id: str) -> bool:
    s = load_stats()
    history = s.setdefault("history", [])
    for entry in reversed(history):
        if entry.get("smm_id") == str(smm_id):
            if entry.get("profit_applied"):
                return False
            entry["status"] = "completed"
            s["completed"] = s.get("completed", 0) + 1
            _apply_profit(s, entry, entry.get("profit", 0.0))
            save_stats(s)
            return True
    return False

def stats_finalize_order(smm_id: str, status: str, ordered: Optional[float] = None,
                          remains: Optional[Any] = None) -> None:
    status = (status or "").lower()
    if "complet" in status:
        norm = "completed"
    elif "cancel" in status or "fail" in status or "refund" in status:
        norm = "cancelled"
    elif "partial" in status:
        norm = "partial"
    else:
        norm = status

    s = load_stats()
    if norm == "cancelled":
        s["cancelled"] = s.get("cancelled", 0) + 1
    elif norm == "partial":
        s["partial"] = s.get("partial", 0) + 1

    history = s.setdefault("history", [])
    for entry in reversed(history):
        if entry.get("smm_id") == str(smm_id):
            entry["status"] = norm
            new_profit = None

            if norm == "cancelled":
                new_profit = round(-entry.get("spent", 0.0), 4)

            elif norm == "partial":
                spent  = entry.get("spent", 0.0)
                earned = entry.get("earned", 0.0)
                try:
                    ordered_f = float(ordered) if ordered is not None else None
                    remains_f = float(remains) if remains is not None else None
                except (TypeError, ValueError):
                    ordered_f = remains_f = None

                if ordered_f and ordered_f > 0 and remains_f is not None:
                    delivered_ratio = max(0.0, min(1.0, (ordered_f - remains_f) / ordered_f))
                    prorated_spent = round(spent * delivered_ratio, 4)
                    new_profit = round(earned - prorated_spent, 4)
                    entry["spent"] = prorated_spent
                    entry["delivered_ratio"] = round(delivered_ratio, 4)
                else:
                    logger.warning(
                        f"[SMMFlow] stats_finalize_order: не удалось пересчитать "
                        f"прибыль по частичному заказу {smm_id} (нет ordered/remains)"
                    )

            if new_profit is not None:
                _apply_profit(s, entry, new_profit)
            break

    save_stats(s)


def stats_update_status(status: str) -> None:
    s = load_stats()
    if "complet" in status.lower():
        s["completed"] = s.get("completed", 0) + 1
    elif "cancel" in status.lower() or "fail" in status.lower():
        s["cancelled"] = s.get("cancelled", 0) + 1
    elif "partial" in status.lower():
        s["partial"] = s.get("partial", 0) + 1
    save_stats(s)

def stats_add_error() -> None:
    s = load_stats()
    s["errors"] = s.get("errors", 0) + 1
    save_stats(s)

def stats_profit_for_range(days: Optional[int]) -> float:
    s = load_stats()
    if days is None:
        return round(s.get("total_profit", 0.0), 2)
    cutoff = (datetime.now() - timedelta(days=days - 1)).strftime("%Y-%m-%d")
    daily_profit = s.get("daily_profit", {})
    return round(sum(v for d, v in daily_profit.items() if d >= cutoff), 2)

def stats_earned_for_range(days: Optional[int]) -> float:
    s = load_stats()
    if days is None:
        return round(s.get("total_rub", 0.0), 2)
    cutoff = (datetime.now() - timedelta(days=days - 1)).strftime("%Y-%m-%d")
    daily_earned = s.get("daily_earned", {})
    return round(sum(v for d, v in daily_earned.items() if d >= cutoff), 2)

def gen_tag(platform: str = "") -> str:
    services = load_services()
    existing = {v["tag"] for v in services.values()}
    base = re.sub(r"[^a-z0-9]", "", platform.lower())[:4]
    if base and base not in existing:
        return base
    chars = string.ascii_lowercase + string.digits
    while True:
        tag = (base[:2] if base else "") + "".join(random.choices(chars, k=3 - min(2, len(base))))
        if tag not in existing:
            return tag

def extract_links(text: str) -> List[str]:
    return re.findall(r"https?://[^\s]+", text)

def find_pending_by_buyer(buyer: str) -> Optional[dict]:
    for o in load_pending():
        if o.get("buyer") == buyer:
            return o
    return None

def remove_pending(order_id: str) -> None:
    data = [o for o in load_pending() if o.get("funpay_id") != order_id]
    save_pending(data)

def get_service_by_tag(tag: str) -> Optional[dict]:
    return load_services().get(tag)

def extract_lot_id(text: str) -> Optional[str]:
    m = re.search(r"[?&]id=(\d+)", text)
    if m:
        return m.group(1)
    m = re.search(r"funpay\.com/lots/(\d+)", text)
    if m:
        return m.group(1)
    m = re.search(r"(\d{5,})", text)
    return m.group(1) if m else None

def fetch_lot_info(c: Cardinal, lot_id: str) -> Optional[dict]:
    try:
        fields = c.account.get_lot_fields(lot_id)
    except Exception as e:
        logger.error(f"[SMMFlow] get_lot_fields({lot_id}): {e}")
        return None
    if not fields:
        return None

    subcat_id = getattr(fields, "subcategory_id", None)
    raw = getattr(fields, "fields", None) or {}

    desc  = ""
    short = ""
    for k, v in raw.items():
        lk = str(k).lower()
        if not v:
            continue
        if "desc" in lk and not desc:
            desc = str(v)
        elif ("summary" in lk or "title" in lk or "name" in lk) and not short:
            short = str(v)

    subcat_name = ""
    try:
        subcats = c.account.get_sorted_subcategories()
        for group in subcats.values():
            for sc in group.keys():
                if getattr(sc, "id", None) == subcat_id:
                    subcat_name = getattr(sc, "fullname", None) or getattr(sc, "name", "") or ""
                    raise StopIteration
    except StopIteration:
        pass
    except Exception as e:
        logger.debug(f"[SMMFlow] не удалось получить название категории: {e}")

    return {
        "lot_id":            str(lot_id),
        "subcategory_id":    subcat_id,
        "subcategory_name":  subcat_name,
        "description":       desc.strip(),
        "short_description": short.strip(),
    }

_lot_toggle_lock = threading.Lock()

def toggle_funpay_lot(c: Cardinal, lot_id: str, enable: bool) -> bool:
    with _lot_toggle_lock:
        try:
            lf = c.account.get_lot_fields(int(lot_id))
            if lf.active != enable:
                lf.active = enable
                c.account.save_lot(lf)
                logger.debug(f"[SMMFlow] Лот #{lot_id} {'включён' if enable else 'выключен'} на FunPay")
            return True
        except Exception as e:
            logger.warning(f"[SMMFlow] Ошибка переключения лота #{lot_id} на FunPay: {e}")
            return False

def get_funpay_lot_active(c: Cardinal, lot_id: str) -> Optional[bool]:
    try:
        lf = c.account.get_lot_fields(int(lot_id))
        return bool(lf.active)
    except Exception as e:
        logger.debug(f"[SMMFlow] не удалось получить статус лота #{lot_id}: {e}")
        return None

def _get_lot_detailed_description(c: Cardinal, lot_id: str):
    try:
        lf = c.account.get_lot_fields(int(lot_id))
    except Exception as e:
        logger.debug(f"[SMMFlow] get_lot_fields({lot_id}): {e}")
        return None, None, ""
    if not lf:
        return None, None, ""
    desc_ru = getattr(lf, "description_ru", None) or ""
    desc_en = getattr(lf, "description_en", None) or ""
    if desc_ru:
        return lf, "ru", desc_ru
    if desc_en:
        return lf, "en", desc_en
    return lf, "ru", ""

def _auto_write_match_tag(c: Cardinal, lot_id: str, match_tag: str) -> Tuple[bool, str]:
    if not match_tag:
        return False, "Не удалось определить тег для лота"
    try:
        lf, lang, desc_text = _get_lot_detailed_description(c, lot_id)
    except Exception as e:
        return False, f"Не удалось получить описание лота: {e}"
    if lf is None:
        return False, "Не удалось получить подробное описание лота"
    existing_tags = {m.group(1).lower() for m in _TAG_RE.finditer(desc_text or "")}
    if match_tag.lower() in existing_tags:
        return True, "Тег уже есть в описании"
    new_desc = f"{desc_text.rstrip()}\n#{match_tag}" if desc_text and desc_text.strip() else f"#{match_tag}"
    try:
        if lang == "en":
            lf.description_en = new_desc
        else:
            lf.description_ru = new_desc
        c.account.save_lot(lf)
        return True, f"Тег #{match_tag} добавлен в описание лота"
    except Exception as e:
        return False, f"Ошибка записи в описание: {e}"

def _similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()

def _norm_desc(s: Optional[str]) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())

MATCH_MIN_SIMILARITY = 0.5

_TAG_RE = re.compile(r"#([a-z0-9]{5,12})", re.IGNORECASE)

_YES_WORDS = {"!да", "!yes", "да", "yes", "ага", "угу", "ok", "окей", "ок"}
_NO_WORDS  = {"!нет", "!no", "нет", "no", "не", "неа"}
TAG_PREFIX = "sf"
TAG_RANDOM_LEN = 6

def _gen_match_tag(existing: set) -> str:
    chars = string.ascii_lowercase + string.digits
    while True:
        tag = TAG_PREFIX + "".join(random.choices(chars, k=TAG_RANDOM_LEN))
        if tag not in existing:
            return tag

def _ensure_match_tags() -> dict:
    lots = load_lots()
    existing = {e["match_tag"] for e in lots.values() if e.get("match_tag")}
    changed = False
    for entry in lots.values():
        if not entry.get("match_tag"):
            tag = _gen_match_tag(existing)
            entry["match_tag"] = tag
            existing.add(tag)
            changed = True
    if changed:
        save_lots(lots)
    return lots

def match_saved_lot(full_order) -> Optional[dict]:
    lots = _ensure_match_tags()
    lots = {lid: e for lid, e in lots.items() if e.get("enabled", True)}
    if not lots:
        return None

    order_short = getattr(full_order, "short_description", None) or getattr(full_order, "title", None) or ""
    order_full  = getattr(full_order, "full_description", None) or ""
    order_id    = str(getattr(full_order, "id", "") or "")
    haystack = f"{order_short}\n{order_full}"

    tag_map = {e["match_tag"].lower(): e for e in lots.values() if e.get("match_tag")}
    found = {
        m.group(1).lower() for m in _TAG_RE.finditer(haystack)
        if m.group(1).lower() != order_id.lower()
    }
    matched = []
    seen_ids = set()
    for t in found:
        entry = tag_map.get(t)
        if entry is not None and id(entry) not in seen_ids:
            matched.append(entry)
            seen_ids.add(id(entry))

    if len(matched) == 1:
        return matched[0]
    if len(matched) > 1:
        logger.warning(
            "[SMMFlow] В описании заказа найдено сразу несколько #тегов лотов — "
            "не удалось однозначно определить услугу, пропускаю."
        )
        return None

    order_subcat = getattr(getattr(full_order, "subcategory", None), "id", None)
    order_short_n = _norm_desc(order_short)
    order_full_n  = _norm_desc(order_full)

    if order_subcat is None or (not order_short_n and not order_full_n):
        return None

    candidates = [e for e in lots.values() if e.get("subcategory_id") == order_subcat]
    if not candidates:
        return None

    exact = []
    for entry in candidates:
        e_short = _norm_desc(entry.get("short_description"))
        e_full  = _norm_desc(entry.get("description"))
        if (order_short_n and e_short and order_short_n == e_short) or\
           (order_full_n and e_full and order_full_n == e_full):
            exact.append(entry)

    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        logger.warning(
            "[SMMFlow] Несколько привязанных лотов без тега имеют одинаковое описание — "
            "не удалось однозначно определить услугу для заказа, пропускаю."
        )
        return None

    best, best_score, ties = None, 0.0, 0
    for entry in candidates:
        e_short = _norm_desc(entry.get("short_description"))
        e_full  = _norm_desc(entry.get("description"))
        sim = max(
            _similarity(order_short_n, e_short) if order_short_n and e_short else 0.0,
            _similarity(order_full_n, e_full) if order_full_n and e_full else 0.0,
        )
        if sim > best_score:
            best_score, best, ties = sim, entry, 1
        elif sim == best_score and sim > 0:
            ties += 1

    if best and best_score >= MATCH_MIN_SIMILARITY and ties == 1:
        return best

    return None

def status_icon(st: str) -> str:
    st = st.lower()
    if "complet" in st:  return "✅"
    if "progress" in st: return "⏳"
    if "await" in st:    return "🕐"
    if "partial" in st:  return "⚠️"
    if "cancel" in st:   return "❌"
    if "fail" in st:     return "🔴"
    return "❓"

def format_rate(rate: str) -> str:
    try:
        per_one = float(rate) / 1000
        return f"{per_one:.5f}"
    except Exception:
        return rate

def format_price_rub(value) -> str:
    try:
        v = float(value)
    except Exception:
        return str(value)
    if v == 0:
        return "0"
    a = abs(v)
    if a >= 1:
        return f"{v:.2f}"
    if a >= 0.01:
        return f"{v:.3f}"
    if a >= 0.001:
        return f"{v:.4f}"
    s = f"{v:.6f}".rstrip("0").rstrip(".")
    return s if s else "0"

def usd_to_rub(usd) -> float:
    try:
        rate = float(load_settings().get("usd_rub_rate", 95.0))
        return round(float(usd) * rate, 4)
    except Exception:
        return 0.0

def format_balance_rub(bal) -> str:
    if not bal:
        return "недоступен"
    value, currency = bal
    if str(currency).upper() in ("RUB", "RUR", "₽"):
        return f"{format_price_rub(value)} ₽"
    return f"{format_price_rub(usd_to_rub(value))} ₽"

def rate_rub_per_one(rate: str, currency: str = "USD") -> str:
    try:
        per_one = float(rate) / 1000
        if str(currency or "USD").upper() in ("RUB", "RUR", "₽"):
            return format_price_rub(per_one)
        return format_price_rub(usd_to_rub(per_one))
    except Exception:
        return "—"

def compute_cost_rub(lot: dict, qty: int) -> float:
    try:
        rate = float(lot.get("rate", 0))
        currency = lot.get("currency", "USD")
        per_one = rate / 1000
        if str(currency or "USD").upper() in ("RUB", "RUR", "₽"):
            per_one_rub = per_one
        else:
            per_one_rub = usd_to_rub(per_one)
        return round(per_one_rub * int(qty), 4)
    except Exception:
        return 0.0

_TEMPLATE_VAR_DEFAULTS = {
    "service":     "—",
    "quantity":    "—",
    "link":        "—",
    "order_id":    "—",
    "funpay_id":   "—",
    "tag":         "—",
    "status":      "—",
    "remains":     "—",
    "buyer":       "—",
    "refill_line": "",
    "price":       "0",
    "spent":       "0",
    "earned":      "0",
    "profit":      "0",
}

def render_template(key: str, **kwargs) -> str:
    tpl = load_templates().get(key, DEFAULT_TEMPLATES.get(key, ""))
    values = dict(_TEMPLATE_VAR_DEFAULTS)
    for k, v in kwargs.items():
        if v not in (None, ""):
            values[k] = v
    for k, v in sorted(values.items(), key=lambda kv: len(kv[0]), reverse=True):
        tpl = tpl.replace(f"${k}", str(v))
    return tpl

PROVIDERS = {
    "twiboost": {"name": "TwiBoost", "url": TWIBOOST_API_URL, "site": "twiboost.com"},
    "optsmm":   {"name": "OptSMM",   "url": "https://optsmm.ru/api/v2", "site": "optsmm.ru"},
    "custom":   {"name": "Другая панель (свой URL)", "url": None, "site": None},
}

def provider_label(pid: str) -> str:
    return PROVIDERS.get(pid, {}).get("name", pid or "TwiBoost")

def site_from_url(url: str) -> str:
    try:
        netloc = urlparse(url).netloc
        return netloc or (url or "")
    except Exception:
        return url or ""

class SmmPanelApi:

    @staticmethod
    def _get(api_key: str, params: dict, base_url: str = TWIBOOST_API_URL) -> dict:
        params["key"] = api_key
        try:
            r = requests.get(base_url, params=params, timeout=15)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            logger.error(f"[SmmPanel:{base_url}] GET error: {e}")
            return {}

    @staticmethod
    def _post(api_key: str, params: dict, base_url: str = TWIBOOST_API_URL) -> dict:
        params["key"] = api_key
        try:
            r = requests.post(base_url, data=params, timeout=15)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            logger.error(f"[SmmPanel:{base_url}] POST error: {e}")
            return {}

    @staticmethod
    def get_balance(api_key: str, base_url: str = TWIBOOST_API_URL) -> Optional[tuple]:
        data = SmmPanelApi._get(api_key, {"action": "balance"}, base_url)
        try:
            bal = float(str(data["balance"]))
            cur = data.get("currency", "USD")
            return bal, cur
        except Exception:
            return None

    @staticmethod
    def get_services(api_key: str, base_url: str = TWIBOOST_API_URL) -> List[dict]:
        data = SmmPanelApi._get(api_key, {"action": "services"}, base_url)
        if isinstance(data, list):
            return data
        return []

    @staticmethod
    def create_order(api_key: str, service_id: int, link: str, quantity: int,
                      base_url: str = TWIBOOST_API_URL, answer_number: Optional[str] = None,
                      comments: Optional[List[str]] = None) -> Optional[str]:
        params = {
            "action":   "add",
            "service":  service_id,
            "link":     link,
            "quantity": quantity,
        }
        if answer_number not in (None, ""):
            params["answer_number"] = answer_number
        if comments:

            params["comments"] = "\n".join(comments)
        data = SmmPanelApi._post(api_key, params, base_url)
        if "order" in data:
            return str(data["order"])
        return data.get("error") or "Неизвестная ошибка"

    @staticmethod
    def get_status(api_key: str, order_id: str, base_url: str = TWIBOOST_API_URL) -> Optional[dict]:
        data = SmmPanelApi._get(api_key, {"action": "status", "order": order_id}, base_url)
        return data if data else None

    @staticmethod
    def get_statuses(api_key: str, order_ids: List[str], base_url: str = TWIBOOST_API_URL) -> dict:
        data = SmmPanelApi._get(api_key, {
            "action": "status",
            "orders": ",".join(order_ids),
        }, base_url)
        return data if isinstance(data, dict) else {}

    @staticmethod
    def refill(api_key: str, order_id: str, base_url: str = TWIBOOST_API_URL) -> bool:
        data = SmmPanelApi._post(api_key, {"action": "refill", "order": order_id}, base_url)
        return "refill" in data

    @staticmethod
    def cancel(api_key: str, order_id: str, base_url: str = TWIBOOST_API_URL) -> bool:
        data = SmmPanelApi._post(api_key, {"action": "cancel", "order": order_id}, base_url)
        return str(data.get("ok", "")).lower() in ("true", "1")

    @staticmethod
    def validate_key(api_key: str, base_url: str = TWIBOOST_API_URL) -> bool:
        return SmmPanelApi.get_balance(api_key, base_url) is not None

TwiBoostApi = SmmPanelApi

def bind_to_new_order(c: Cardinal, e: NewOrderEvent) -> None:
    try:
        order = e.order
        full  = c.account.get_order(order.id)
        title = getattr(full, "short_description", None) or getattr(full, "full_description", None) or ""
        buyer = full.buyer_username

        saved_lot = match_saved_lot(full)
        if not saved_lot:
            logger.warning(f"[SMMFlow] Не удалось определить привязанный лот для заказа {order.id}: '{title}'")
            return

        tag = saved_lot.get("svc_tag")
        idx = saved_lot.get("svc_idx")
        service = get_service_by_tag(tag)
        if not service:
            logger.warning(f"[SMMFlow] Услуга для лота {saved_lot.get('lot_id')} не найдена")
            return

        lots_list = service.get("lots", [])
        if idx is None or idx >= len(lots_list):
            logger.warning(f"[SMMFlow] Привязанная позиция услуги для лота {saved_lot.get('lot_id')} не найдена")
            return
        matched_lot = lots_list[idx]

        if not service.get("enabled", True):
            logger.warning(f"[SMMFlow] Аккаунт {service.get('name')} отключён (низкий баланс), заказ {order.id} возвращён")
            try:
                c.account.refund(order.id)
            except Exception as ex:
                logger.error(f"[SMMFlow] refund при отключённом аккаунте: {ex}")
            settings0 = load_settings()
            if settings0.get("notify_error"):
                _notify_tg(c,
                    f"⚠️ Заказ #{order.id} возвращён покупателю\n"
                    f"Аккаунт «{service.get('name')}» отключён (баланс ниже установленного лимита)."
                )
            return

        qty = max(int(order.amount or 1), int(matched_lot.get("min", 1)))
        custom_max = matched_lot.get("max_order") or matched_lot.get("max")
        if custom_max:
            qty = min(qty, int(custom_max))
        price_rub = float(getattr(full, "price", None) if getattr(full, "price", None) is not None else order.price)

        pending_entry = {
            "funpay_id":  str(order.id),
            "buyer":      buyer,
            "tag":        tag,
            "svc_idx":    idx,
            "lot":        matched_lot,
            "api_key":    service["key"],
            "api_url":    service.get("url", TWIBOOST_API_URL),
            "amount":     qty,
            "price":      price_rub,
            "currency":   str(order.currency),
            "lot_title":  title,
            "chat_id":    None,
            "link":       None,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

        data = load_pending()
        data.append(pending_entry)
        save_pending(data)

        stats_add_order(price_rub, matched_lot.get("type", "other"))

        logger.info(f"[SMMFlow] Новый заказ {order.id} от {buyer} (@{tag})")

        def _send_greeting():
            try:
                chat = c.account.get_chat_by_name(buyer, make_request=True)
                if not chat:
                    return
                greet_text = render_template(
                    "ask_link",
                    service=type_label(matched_lot.get('type', '')),
                    quantity=qty,
                    link="",
                    order_id="",
                    funpay_id=str(order.id),
                    tag=tag,
                    status="",
                    remains="",
                    buyer=buyer,
                    price=format_price_rub(price_rub),
                )
                c.send_message(chat.id, greet_text)
                all_pending = load_pending()
                for o in all_pending:
                    if o.get("funpay_id") == str(order.id):
                        o["chat_id"] = chat.id
                save_pending(all_pending)
            except Exception as ex:
                logger.warning(f"[SMMFlow] Не удалось отправить приветствие покупателю {buyer}: {ex}")

        threading.Thread(target=_send_greeting, daemon=True).start()

        settings = load_settings()
        if settings.get("notify_new_order"):
            _notify_tg(c,
                f"🛒 Заказ на FunPay · {format_price_rub(price_rub)} {order.currency}\n"
                f"📦 {type_label(matched_lot['type'])} {matched_lot['name']} × {qty}\n"
                f"👤 {buyer}\n"
                f"⏳ Ждём ссылку от покупателя…"
            )

    except Exception as ex:
        logger.error(f"[SMMFlow] bind_to_new_order: {ex}")

def bind_to_order_status_changed(c: Cardinal, e: OrderStatusChangedEvent) -> None:
    if OrderStatuses is None:
        return
    order = e.order
    funpay_id = str(order.id)

    if order.status == OrderStatuses.CLOSED:
        data = load_unconfirmed()
        if funpay_id in data:
            record = data.pop(funpay_id)
            save_unconfirmed(data)
            smm_id = _resolve_smm_id_by_funpay(funpay_id, record)
            if smm_id:
                stats_confirm_order(smm_id)
        return

    if order.status != OrderStatuses.REFUNDED:
        return

    with _self_refunded_lock:
        if funpay_id in _self_refunded_ids:
            _self_refunded_ids.discard(funpay_id)
            return

    smm_id = None
    active = load_active()
    for sid, entry in list(active.items()):
        if entry.get("funpay_id") == funpay_id:
            smm_id = entry.get("root_smm_id", sid)
            active.pop(sid, None)
            save_active(active)
            break

    data = load_unconfirmed()
    record = data.pop(funpay_id, None)
    if record is not None:
        save_unconfirmed(data)
        if smm_id is None:
            smm_id = _resolve_smm_id_by_funpay(funpay_id, record)

    if smm_id is None:
        smm_id = _resolve_smm_id_by_funpay(funpay_id, None)

    if smm_id is None:
        return

    stats_finalize_order(smm_id, "cancelled")

def bind_to_new_message(c: Cardinal, e: NewMessageEvent) -> None:
    msg  = e.message
    text = (msg.text or "").strip()

    if msg.type != MessageTypes.NON_SYSTEM:
        return
    if msg.author_id == c.account.id:
        return

    if "мошенник" in text.lower() and "правил" in text.lower():
        return

    chat_id  = msg.chat_id
    username = msg.chat_name

    if not text:
        return

    parts = text.split()

    if parts[0].lower() == "!статус":
        smm_id_arg = parts[1] if len(parts) >= 2 else None
        _cmd_status_buyer(c, chat_id, username, smm_id_arg)
        return

    if chat_id not in pending_confirmations and _handle_awaiting_decision(c, chat_id, text):
        return

    if len(parts) == 2 and parts[0].lower() == "!рефилл":
        _cmd_refill_buyer(c, chat_id, parts[1])
        return

    if chat_id in pending_confirmations:
        order = pending_confirmations[chat_id]
        lot = order.get("lot", {})
        needs_comments   = bool(lot.get("needs_custom_comments"))
        comments         = order.get("comments")
        collecting       = needs_comments and comments is not None and len(comments) < int(order.get("amount") or 0)
        comments_ready   = needs_comments and comments is not None and len(comments) >= int(order.get("amount") or 0)
        awaiting_answer  = bool(lot.get("needs_answer")) and not order.get("answer")
        editing_idx      = order.get("editing_comment_idx")

        if editing_idx is not None:
            if text.strip().lower() in ("!отмена", "отмена", "cancel", "!cancel"):
                order["editing_comment_idx"] = None
                pending_confirmations[chat_id] = order
                c.send_message(chat_id, f"👌 Комментарий #{editing_idx} оставлен без изменений.")
                _ask_confirm(c, chat_id, order)
            else:
                comments[editing_idx - 1] = text
                order["comments"] = comments
                order["editing_comment_idx"] = None
                pending_confirmations[chat_id] = order
                c.send_message(chat_id, f"✅ Комментарий #{editing_idx} обновлён.")
                _ask_confirm(c, chat_id, order)
            return

        if collecting:
            comments.append(text)
            order["comments"] = comments
            pending_confirmations[chat_id] = order
            if len(comments) >= int(order.get("amount") or 0):
                _advance_order(c, chat_id, order)
            return

        if comments_ready:
            m = re.match(r"^!редактировать\s+(\d+)$", text.strip(), re.IGNORECASE)
            if m:
                idx = int(m.group(1))
                if 1 <= idx <= len(comments):
                    order["editing_comment_idx"] = idx
                    pending_confirmations[chat_id] = order
                    c.send_message(
                        chat_id,
                        f"✏️ Текущий комментарий #{idx}:\n«{comments[idx - 1]}»\n\n"
                        f"Пришлите новый текст, или !отмена, чтобы оставить как есть."
                    )
                else:
                    c.send_message(chat_id, f"⚠️ Такого номера нет — всего комментариев: {len(comments)}.")
                return

        lower = text.strip().lower()
        if lower in _YES_WORDS and not awaiting_answer:
            _place_order(c, chat_id, order)
        elif lower in _NO_WORDS:
            _cancel_order(c, chat_id, order)
        elif awaiting_answer and text.strip().isdigit():
            order["answer"] = text.strip()
            pending_confirmations[chat_id] = order
            _ask_confirm(c, chat_id, order)
        elif extract_links(text):
            order["link"] = extract_links(text)[0]
            pending_confirmations[chat_id] = order
            _advance_order(c, chat_id, order)
        elif awaiting_answer:
            c.send_message(chat_id, render_template("ask_answer"))
        else:
            c.send_message(chat_id, render_template("wait_confirm"))
        return

    buyer_pending = [o for o in load_pending() if o.get("buyer") == username]
    if not buyer_pending:
        return

    still_valid = []
    for o in buyer_pending:
        state = _funpay_order_state(c, o.get("funpay_id"))
        if state is False:
            logger.info(f"[SMMFlow] Заказ #{o.get('funpay_id')} возвращён вручную — убираю из очереди")
            remove_pending(o.get("funpay_id"))
            continue
        still_valid.append(o)

    if not still_valid:
        return
    buyer_pending = still_valid
    entry = buyer_pending[0]
    other_pending = len(buyer_pending) - 1

    entry["chat_id"] = chat_id
    links = extract_links(text)
    if links:
        entry["link"] = links[0]
        pending_confirmations[chat_id] = entry
        _advance_order(c, chat_id, entry)
    else:
        lot = entry.get("lot", {})
        msg_text = render_template(
            "ask_link",
            service=type_label(lot.get('type', '')),
            quantity=entry["amount"],
            link="",
            order_id="",
            funpay_id=entry.get("funpay_id", ""),
            tag=entry.get("tag", ""),
            status="",
            remains="",
            buyer=username,
            price=format_price_rub(entry.get("price", 0.0)),
        )
        if other_pending > 0:
            msg_text += (
                f"\n\n⚠️ У вас есть ещё {other_pending} оплаченный заказ(ов), "
                f"ожидающий(их) ссылку — с ними разберёмся по очереди сразу "
                f"после этого, чтобы заказы не перепутались."
            )
        c.send_message(chat_id, msg_text)

def _advance_order(c: Cardinal, chat_id: int, order: dict) -> None:
    lot = order.get("lot", {})

    if lot.get("needs_custom_comments"):
        needed = int(order.get("amount") or 0)
        if order.get("comments") is None:
            order["comments"] = []
            pending_confirmations[chat_id] = order
            c.send_message(chat_id, render_template("ask_comments", quantity=needed))
            return
        if len(order["comments"]) < needed:

            return

    if lot.get("needs_answer") and not order.get("answer"):
        c.send_message(chat_id, render_template("ask_answer"))
        return
    _ask_confirm(c, chat_id, order)

def _ask_confirm(c: Cardinal, chat_id: int, order: dict) -> None:
    lot  = order.get("lot", {})
    link = order["link"]
    text = render_template(
        "ask_confirm",
        service=type_label(lot.get('type', '')),
        quantity=order["amount"],
        link=link,
        order_id="",
        funpay_id=order.get("funpay_id", ""),
        tag=order.get("tag", ""),
        status="",
        remains="",
        buyer=order.get("buyer", ""),
        price=format_price_rub(order.get("price", 0.0)),
    )
    if lot.get("needs_answer") and order.get("answer"):
        text += f"\n🔢 Номер ответа: {order['answer']}"
    if lot.get("needs_custom_comments") and order.get("comments"):
        comments = order["comments"]
        preview = "\n".join(f"{i+1}. {t}" for i, t in enumerate(comments[:5]))
        more = f"\n…и другие ({len(comments) - 5} ещё)" if len(comments) > 5 else ""
        text += (
            f"\n\n💬 Комментарии ({len(comments)} шт.):\n{preview}{more}\n\n"
            f"Нужно исправить один из них? Пришлите:\n"
            f"✏️ !редактировать <номер> — например: !редактировать 3"
        )
    c.send_message(chat_id, text)

def _funpay_order_state(cardinal: Cardinal, funpay_id: str) -> Optional[bool]:
    try:
        full = cardinal.account.get_order(str(funpay_id))
    except Exception as ex:
        logger.warning(f"[SMMFlow] Не удалось получить заказ #{funpay_id} с FunPay: {ex}")
        return None

    if full is None:
        logger.warning(f"[SMMFlow] Заказ #{funpay_id} не найден на FunPay — пропускаю выполнение")
        return False

    status = getattr(full, "status", None)
    status_name = getattr(status, "name", str(status)).upper()

    if "REFUND" in status_name:

        return False
    if status_name == "PAID":

        return True
    if status_name == "CLOSED":

        return True

    logger.warning(f"[SMMFlow] Заказ #{funpay_id}: неизвестный статус '{status_name}', выполняю на свой страх и риск")
    return None

STOCK_MIN_THRESHOLD = 150000
STOCK_REFILL_TO = 666666
_STOCK_FIELD_CANDIDATES = ("amount", "available", "auto_delivery_amount", "count", "quantity")

def _find_stock_field(lf) -> Optional[str]:
    for candidate in _STOCK_FIELD_CANDIDATES:
        if hasattr(lf, candidate):
            return candidate
    return None

def _replenish_lot_stock(c: Cardinal, lot_id: str) -> None:
    try:
        lf = c.account.get_lot_fields(int(lot_id))
    except Exception as e:
        logger.warning(f"[SMMFlow] _replenish_lot_stock: не удалось получить поля лота {lot_id}: {e}")
        return
    if lf is None:
        return

    field = _find_stock_field(lf)
    if field is None:
        _notify_tg(c,
            f"⚠️ Не удалось найти поле «Наличие» у лота {lot_id}\n"
            f"Автопополнение количества для этого лота не работает — "
            f"обновите его вручную на сайте."
        )
        return

    try:
        current = int(getattr(lf, field) or 0)
    except (TypeError, ValueError):
        return
    if current >= STOCK_MIN_THRESHOLD:
        return

    setattr(lf, field, STOCK_REFILL_TO)
    try:
        c.account.save_lot(lf)
    except Exception as e:
        logger.warning(f"[SMMFlow] _replenish_lot_stock: не удалось сохранить лот {lot_id}: {e}")

def _place_order(c: Cardinal, chat_id: int, order: dict) -> None:
    pending_confirmations.pop(chat_id, None)
    remove_pending(order["funpay_id"])

    state = _funpay_order_state(c, order["funpay_id"])
    if state is False:
        logger.warning(
            f"[SMMFlow] Заказ #{order['funpay_id']} больше не оплачен/возвращён — "
            f"выполнение отменено, заказ в SMM-панели НЕ создаётся."
        )
        settings0 = load_settings()
        if settings0.get("notify_error"):
            _notify_tg(c,
                f"🚫 Заказ #{order['funpay_id']} не выполнен\n"
                f"👤 Покупатель: <code>{order.get('buyer','')}</code>\n"
                f"Причина: заказ на FunPay уже отменён/возвращён — "
                f"списание с баланса накрутки не производилось."
            )
        return

    lot    = order["lot"]
    smm_id = SmmPanelApi.create_order(
        order["api_key"],
        int(lot["service_id"]),
        order["link"],
        int(order["amount"]),
        base_url=order.get("api_url", TWIBOOST_API_URL),
        answer_number=order.get("answer") if lot.get("needs_answer") else None,
        comments=order.get("comments") if lot.get("needs_custom_comments") else None,
    )

    settings = load_settings()

    if smm_id and smm_id.isdigit():
        supports_refill = bool(lot.get("refill", False))
        active = load_active()
        active[smm_id] = {
            "funpay_id":  order["funpay_id"],
            "buyer":      order.get("buyer", ""),
            "chat_id":    chat_id,
            "api_key":    order["api_key"],
            "api_url":    order.get("api_url", TWIBOOST_API_URL),
            "service_id": int(lot["service_id"]),
            "link":       order["link"],
            "answer":     order.get("answer"),
            "comments":   order.get("comments") if lot.get("needs_custom_comments") else None,
            "amount":     order["amount"],
            "price_rub":  order.get("price", 0.0),
            "svc_type":   lot.get("type", ""),
            "svc_name":   lot.get("name", ""),
            "tag":        order.get("tag", ""),
            "refill":     supports_refill,
            "created_at": order["created_at"],
            "status":     "pending",
            "awaiting_action":  None,
            "awaiting_remains": None,
            "parent_smm_id": order.get("parent_smm_id"),
            "root_smm_id":   order.get("root_smm_id", smm_id),
            "delivered_before": order.get("delivered_before", 0),
        }
        save_active(active)

        for lid in _lots_for_svc(order.get("tag", ""), order.get("svc_idx")):
            _replenish_lot_stock(c, lid)

        refill_line = (
            f"\n♻️ Рефилл: !рефилл {smm_id}" if supports_refill
            else "\n♻️ Рефилл: недоступен"
        )
        earned = float(order.get("price", 0.0))

        spent = None
        try:
            panel_status = SmmPanelApi.get_status(
                order["api_key"], smm_id, base_url=order.get("api_url", TWIBOOST_API_URL)
            )
            if panel_status and panel_status.get("charge") is not None:
                charge_val = float(panel_status["charge"])
                charge_cur = str(panel_status.get("currency", "USD")).upper()
                spent = charge_val if charge_cur in ("RUB", "RUR", "₽") else usd_to_rub(charge_val)
        except Exception as ex:
            logger.warning(f"[SMMFlow] Не удалось получить реальное списание для заказа {smm_id}: {ex}")

        if spent is None:

            spent = compute_cost_rub(lot, int(order["amount"]))

        profit = round(earned - spent, 4)

        stats_record_order_created(
            smm_id=smm_id,
            funpay_id=order["funpay_id"],
            buyer=order.get("buyer", ""),
            svc_type=lot.get("type", "other"),
            svc_label=f"{type_label(lot.get('type', ''))} {lot.get('name','')}".strip(),
            earned=earned, spent=spent, profit=profit,
        )

        c.send_message(chat_id, render_template(
            "order_created",
            service=type_label(lot.get('type', '')),
            quantity=order["amount"],
            link=order["link"],
            order_id=smm_id,
            funpay_id=order["funpay_id"],
            tag=order.get("tag", ""),
            refill_line=refill_line,
            status="pending",
            remains="",
            buyer=order.get("buyer", ""),
        ))

        if settings.get("notify_new_order"):
            margin = f" ({profit / earned * 100:.0f}%)" if earned else ""
            _notify_tg(c,
                f"🆕 Новый заказ #{order['funpay_id']}\n"
                f"{_DIV}\n"
                f"📦 Услуга: {type_label(lot.get('type',''))} {lot.get('name','')}\n"
                f"🔢 Количество: {order['amount']} шт.\n"
                f"👤 Покупатель: {order.get('buyer','')}\n"
                f"💰 Сумма заказа: {format_price_rub(earned)} ₽\n"
                f"💵 Себестоимость: {format_price_rub(spent)} ₽\n"
                f"📈 Прибыль: {format_price_rub(profit)} ₽{margin}\n"
                f"{_DIV}\n"
                f"🕐 Время: {datetime.now().strftime('%H:%M')}"
            )
    else:
        err = smm_id or "Неизвестная ошибка"
        c.send_message(chat_id, render_template(
            "order_error",
            service=type_label(lot.get('type', '')),
            quantity=order["amount"],
            link=order.get("link", ""),
            order_id="",
            funpay_id=order["funpay_id"],
            tag=order.get("tag", ""),
            status="error",
            remains="",
            buyer=order.get("buyer", ""),
        ))

        if settings.get("notify_error"):
            _notify_tg(c,
                f"❌ <b>Ошибка создания заказа TwiBoost</b>\n\n"
                f"👤 Покупатель: <code>{order.get('buyer','')}</code>\n"
                f"🆔 FunPay: <code>{order['funpay_id']}</code>\n"
                f"⚠️ Ошибка: <code>{err}</code>"
            )

        stats_add_error()

        if settings.get("auto_refund"):
            try:
                c.account.refund(order["funpay_id"])
            except Exception as ex:
                logger.error(f"[SMMFlow] refund error: {ex}")

def _cancel_order(c: Cardinal, chat_id: int, order: dict) -> None:
    pending_confirmations.pop(chat_id, None)
    remove_pending(order["funpay_id"])
    c.send_message(chat_id, render_template(
        "order_cancelled_buyer",
        service="", quantity="", link="", order_id="",
        funpay_id=order.get("funpay_id", ""), tag=order.get("tag", ""),
        status="", remains="", buyer=order.get("buyer", ""),
    ))
    try:
        c.account.refund(order["funpay_id"])
    except Exception:
        pass

def _cmd_status_buyer(c: Cardinal, chat_id: int, username: str, smm_id_arg: Optional[str]) -> None:
    active = load_active()

    if smm_id_arg:
        entry = active.get(smm_id_arg)
        live_id = smm_id_arg
        if not entry:
            for sid, e in active.items():
                if str(e.get("root_smm_id")) == str(smm_id_arg):
                    entry = e
                    live_id = sid
                    break
        if not entry:
            c.send_message(chat_id, f"❓ Заказ {smm_id_arg} не найден.")
            return
        _send_status(c, chat_id, live_id, entry)
        return

    seen_roots = set()
    buyer_orders = []
    for sid, e in active.items():
        if e.get("buyer") != username:
            continue
        root = e.get("root_smm_id", sid)
        if root in seen_roots:
            continue
        seen_roots.add(root)
        buyer_orders.append((sid, e))

    if not buyer_orders:
        c.send_message(chat_id, "❓ У вас нет активных заказов.")
        return

    if len(buyer_orders) == 1:
        smm_id, entry = buyer_orders[0]
        _send_status(c, chat_id, smm_id, entry)
        return

    lines = []
    for sid, e in buyer_orders:
        total_qty = e.get("delivered_before", 0) + int(e.get("amount", 0))
        lines.append(
            f"Тип: {type_label(e.get('svc_type',''))} · Кол-во: {total_qty}\n"
            f"Id: {e.get('root_smm_id', sid)} · Заказ: #{e.get('funpay_id','—')}"
        )
    c.send_message(chat_id,
        "📋 У вас сейчас несколько активных заказов:\n"
        f"{_DIV}\n" + f"\n{_DIV}\n".join(lines) + f"\n{_DIV}\n\n"
        "Чтобы узнать статус конкретного — отправьте:\n"
        "!статус <Id>\n\n"
        "SMMFlow"
    )

def _send_status(c: Cardinal, chat_id: int, smm_id: str, entry: dict) -> None:
    status = SmmPanelApi.get_status(entry["api_key"], smm_id, entry.get("api_url", TWIBOOST_API_URL))
    if not status:
        c.send_message(chat_id, "🔴 Не удалось получить статус. Попробуйте позже.")
        return

    st      = status.get("status", "?")
    remains = status.get("remains", "—")
    icon    = status_icon(st)
    total_qty = entry.get("delivered_before", 0) + int(entry.get("amount", 0))
    c.send_message(chat_id, render_template(
        "status_reply",
        service=type_label(entry.get('svc_type', '')),
        quantity=total_qty,
        link=entry.get("link", ""),
        order_id=entry.get("root_smm_id", smm_id),
        funpay_id=entry.get("funpay_id", ""),
        tag=entry.get("tag", ""),
        status=f"{icon} {st}",
        remains=remains,
        buyer=entry.get("buyer", ""),
    ))

def _cmd_refill_buyer(c: Cardinal, chat_id: int, smm_id: str) -> None:
    active = load_active()
    entry  = active.get(smm_id)
    if not entry:
        c.send_message(chat_id, f"❓ Заказ {smm_id} не найден.")
        return

    if not entry.get("refill", False):
        c.send_message(chat_id, render_template(
            "refill_unsupported",
            service=type_label(entry.get('svc_type', '')),
            quantity="", link="", order_id=smm_id,
            funpay_id=entry.get("funpay_id", ""), tag=entry.get("tag", ""),
            status="", remains="", buyer=entry.get("buyer", ""),
        ))
        return

    ok = SmmPanelApi.refill(entry["api_key"], smm_id, entry.get("api_url", TWIBOOST_API_URL))
    tpl_key = "refill_ok" if ok else "refill_fail"
    c.send_message(chat_id, render_template(
        tpl_key,
        service=type_label(entry.get('svc_type', '')),
        quantity="", link="", order_id=smm_id,
        funpay_id=entry.get("funpay_id", ""), tag=entry.get("tag", ""),
        status="", remains="", buyer=entry.get("buyer", ""),
    ))

def _resolve_smm_id_by_funpay(funpay_id: str, record: Any) -> Optional[str]:
    smm_id = record.get("smm_id", "") if isinstance(record, dict) else ""
    if smm_id:
        return smm_id
    s = load_stats()
    for h in reversed(s.get("history", [])):
        if h.get("funpay_id") == str(funpay_id):
            return h.get("smm_id")
    return None

def _verify_unconfirmed(c: Cardinal) -> Tuple[list, float]:
    data = load_unconfirmed()
    if not data:
        return [], 0.0

    stats_cache = load_stats()
    history_by_smm = {h.get("smm_id"): h for h in stats_cache.get("history", [])}

    still_open = {}
    report_ids = []
    for funpay_id, record in data.items():
        smm_id = _resolve_smm_id_by_funpay(funpay_id, record)

        hist = history_by_smm.get(smm_id) if smm_id else None
        if hist and hist.get("profit_applied"):
            continue

        try:
            full = c.account.get_order(str(funpay_id))
            status_name = getattr(getattr(full, "status", None), "name", "").upper()
        except Exception:
            still_open[funpay_id] = record
            report_ids.append(funpay_id)
            time.sleep(0.6)
            continue

        if status_name == "CLOSED":
            if smm_id:
                stats_confirm_order(smm_id)
            time.sleep(0.6)
            continue

        if status_name == "REFUNDED":
            if smm_id:
                stats_finalize_order(smm_id, "cancelled")
            time.sleep(0.6)
            continue

        still_open[funpay_id] = record
        report_ids.append(funpay_id)
        time.sleep(0.6)

    save_unconfirmed(still_open)

    expected_profit = 0.0
    if report_ids:
        stats_cache = load_stats()
        history_by_smm = {h.get("smm_id"): h for h in stats_cache.get("history", [])}
        for funpay_id, record in still_open.items():
            smm_id = _resolve_smm_id_by_funpay(funpay_id, record)
            hist = history_by_smm.get(smm_id) if smm_id else None
            if hist and not hist.get("profit_applied"):
                expected_profit += hist.get("profit", 0.0)

    return report_ids, round(expected_profit, 2)

def _mark_unconfirmed(funpay_id: str, smm_id: str) -> None:
    data = load_unconfirmed()
    data[str(funpay_id)] = {
        "added_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "smm_id": str(smm_id),
    }
    save_unconfirmed(data)

_RETRY_WORDS = {"!повторить", "повторить", "!retry", "retry", "!repeat", "repeat"}

_self_refunded_ids: set = set()
_self_refunded_lock = threading.Lock()

def _handle_awaiting_decision(c: Cardinal, chat_id: int, text: str) -> bool:
    lower = text.strip().lower()
    if lower not in _RETRY_WORDS and lower not in _NO_WORDS:
        return False

    active = load_active()
    target_id = None
    for sid, e in active.items():
        if e.get("chat_id") == chat_id and e.get("awaiting_action"):
            target_id = sid
            break
    if target_id is None:
        return False

    entry  = active[target_id]
    action = entry.get("awaiting_action")

    if lower in _RETRY_WORDS:
        qty = entry.get("awaiting_remains") or int(entry["amount"])
        new_id = _retry_create_order(c, entry, qty)
        if not new_id:
            c.send_message(chat_id, "🔴 Не удалось повторить заказ. Обратитесь к продавцу.")
            return True
        new_entry = dict(entry)
        new_entry["amount"] = qty
        new_entry["status"] = "pending"
        new_entry["awaiting_action"] = None
        new_entry["awaiting_remains"] = None
        if action == "partial":
            delivered_now = int(entry["amount"]) - qty
            new_entry["parent_smm_id"] = target_id
            new_entry["delivered_before"] = entry.get("delivered_before", 0) + delivered_now
        active.pop(target_id, None)
        active[new_id] = new_entry
        save_active(active)
        c.send_message(chat_id, f"🔁 Заказ передан на повтор (#{new_id})")
        return True

    if action == "cancelled":
        c.send_message(chat_id, render_template(
            "order_cancelled_buyer",
            funpay_id=entry.get("funpay_id", ""),
        ))
        with _self_refunded_lock:
            _self_refunded_ids.add(entry.get("funpay_id", ""))
        try:
            c.account.refund(entry["funpay_id"])
        except Exception:
            pass
        stats_finalize_order(entry.get("root_smm_id", target_id), "cancelled")
        active.pop(target_id, None)
        save_active(active)
        return True

    if action == "partial":
        c.send_message(chat_id, "📨 Ваш запрос передан продавцу, ожидайте.")
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("Перейти в чат", url=f"https://funpay.com/chat/?node={chat_id}"))
        _notify_tg(c,
            f"⚠️ Покупатель отказался от повтора по частичному заказу\n"
            f"Заказ #{entry.get('funpay_id','')} · требуется решение вручную",
            keyboard=kb
        )
        stats_finalize_order(
            entry.get("root_smm_id", target_id), "partial",
            ordered=entry.get("delivered_before", 0) + int(entry["amount"]),
            remains=entry.get("awaiting_remains", 0),
        )
        active.pop(target_id, None)
        save_active(active)
        return True

    return False

def _retry_create_order(c: Cardinal, entry: dict, qty: int) -> Optional[str]:
    if not entry.get("service_id"):
        return None
    new_id = SmmPanelApi.create_order(
        entry["api_key"],
        int(entry["service_id"]),
        entry["link"],
        qty,
        base_url=entry.get("api_url", TWIBOOST_API_URL),
        answer_number=entry.get("answer"),
        comments=entry.get("comments"),
    )
    if not new_id or not new_id.isdigit():
        return None
    return new_id

def _order_checker(c: Cardinal) -> None:
    while True:
        try:
            active = load_active()
            if not active:
                time.sleep(60)
                continue

            by_key: Dict[Tuple[str, str], List[str]] = {}
            for smm_id, entry in active.items():
                if entry.get("awaiting_action"):
                    continue
                key = (entry["api_key"], entry.get("api_url", TWIBOOST_API_URL))
                by_key.setdefault(key, []).append(smm_id)

            to_delete = []

            for (api_key, api_url), ids in by_key.items():
                statuses = SmmPanelApi.get_statuses(api_key, ids, api_url)

                for smm_id, result in statuses.items():
                    if smm_id not in active:
                        continue
                    entry   = active[smm_id]
                    if entry.get("awaiting_action"):
                        continue
                    chat_id = entry["chat_id"]

                    if isinstance(result, str):
                        logger.warning(f"[SMMFlow] checker {smm_id}: {result}")
                        continue

                    st = result.get("status", "").lower()

                    if "complet" in st:
                        c.send_message(chat_id, render_template(
                            "order_done",
                            service=type_label(entry.get('svc_type', '')),
                            quantity=entry.get("delivered_before", 0) + int(entry["amount"]),
                            link=entry.get("link", ""),
                            order_id=entry.get("root_smm_id", smm_id),
                            funpay_id=entry.get("funpay_id", ""),
                            tag=entry.get("tag", ""),
                            status="completed",
                            remains="0",
                            buyer=entry.get("buyer", ""),
                        ))
                        _mark_unconfirmed(entry.get("funpay_id", ""), entry.get("root_smm_id", smm_id))
                        settings = load_settings()
                        if settings.get("notify_order_done"):
                            root_id = entry.get("root_smm_id", smm_id)
                            total_qty = entry.get("delivered_before", 0) + int(entry["amount"])
                            _notify_tg(c,
                                f"✅ Заказ #{root_id} выполнен\n"
                                f"{_DIV}\n"
                                f"📦 {type_label(entry.get('svc_type',''))} × {total_qty}\n"
                                f"👤 {entry.get('buyer','')}\n"
                                f"{_DIV}\n"
                                f"Ожидаем подтверждения от покупателя"
                            )
                        to_delete.append(smm_id)

                    elif "cancel" in st or "fail" in st:
                        entry["awaiting_action"] = "cancelled"
                        entry["awaiting_remains"] = None
                        active[smm_id] = entry
                        c.send_message(chat_id,
                            f"❌ Заказ отменён провайдером\n{_DIV}\n"
                            f"🆔 Заказ: #{entry.get('funpay_id','')}\n"
                            f"{_DIV}\n\n"
                            f"🔁 !повторить — попробовать выполнить заказ ещё раз\n"
                            f"↩️ !нет — вернуть деньги за заказ"
                        )

                    elif "partial" in st:
                        remains = result.get("remains", "0")
                        try:
                            remains_i = int(float(remains))
                        except (TypeError, ValueError):
                            remains_i = 0

                        if remains_i <= 0:
                            c.send_message(chat_id, render_template(
                                "order_done",
                                service=type_label(entry.get('svc_type', '')),
                                quantity=entry.get("delivered_before", 0) + int(entry["amount"]),
                                link=entry.get("link", ""),
                                order_id=entry.get("root_smm_id", smm_id),
                                funpay_id=entry.get("funpay_id", ""),
                                tag=entry.get("tag", ""),
                                status="completed",
                                remains="0",
                                buyer=entry.get("buyer", ""),
                            ))
                            _mark_unconfirmed(entry.get("funpay_id", ""), entry.get("root_smm_id", smm_id))
                            to_delete.append(smm_id)
                            continue

                        entry["awaiting_action"] = "partial"
                        entry["awaiting_remains"] = remains_i
                        active[smm_id] = entry
                        total_qty = entry.get("delivered_before", 0) + int(entry["amount"])
                        c.send_message(chat_id,
                            f"⚠️ Заказ выполнен частично\n{_DIV}\n"
                            f"📦 Услуга: {type_label(entry.get('svc_type', ''))}\n"
                            f"🆔 Id: {entry.get('root_smm_id', smm_id)}\n"
                            f"🆔 Заказ: #{entry.get('funpay_id', '')}\n"
                            f"📉 Остаток: {remains_i}\n"
                            f"{_DIV}\n"
                            f"🔁 !повторить — довыполнить остаток\n"
                            f"↩️ !нет — сообщить продавцу\n"
                            f"{_DIV}\n"
                            f"SMMFlow"
                        )

            for smm_id in to_delete:
                active.pop(smm_id, None)
            save_active(active)

        except Exception as ex:
            logger.error(f"[SMMFlow] checker: {ex}")

        time.sleep(60)

def _notify_tg(c: Cardinal, text: str, keyboard=None) -> None:
    try:
        users = load_authorized_users()
        for uid in users:
            c.telegram.bot.send_message(
                uid, text,
                parse_mode="HTML",
                reply_markup=keyboard,
                disable_web_page_preview=True
            )
    except Exception as ex:
        logger.error(f"[SMMFlow] notify: {ex}")

STATE_ADD_KEY       = "sf_add_key"
STATE_ADD_URL       = "sf_add_url"
STATE_ADD_PLATFORM  = "sf_add_platform"
STATE_WAIT_ANSWER_NUM = "sf_wait_answer_num"
STATE_WAIT_LOT_LINK = "sf_wait_lot_link"
STATE_WAIT_SVC_URL  = "sf_wait_svc_url"
STATE_WAIT_CUSTOM_TYPE = "sf_wait_custom_type"
STATE_EDIT_TPL      = "sf_edit_tpl"
STATE_SET_MIN_BAL   = "sf_set_min_bal"
STATE_SET_MAX_ORDER = "sf_set_max_order"
STATE_SET_RATE      = "sf_set_rate"

_tmp: Dict[int, dict] = {}

def _main_menu_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=2)
    kb.add(
        InlineKeyboardButton("📦 Услуги",        callback_data="sf_lots"),
        InlineKeyboardButton("🗂 Лоты",          callback_data="sf_mylots"),
        InlineKeyboardButton("📊 Статистика",    callback_data="sf_stats"),
        InlineKeyboardButton("🔧 Функции",       callback_data="sf_features"),
        InlineKeyboardButton("📋 Заказы",        callback_data="sf_orders"),
        InlineKeyboardButton("✅ Выполненные",   callback_data="sf_unconfirmed"),
        InlineKeyboardButton("ℹ️ О плагине",     callback_data="sf_about"),
    )
    kb.row(InlineKeyboardButton("⬅️ Назад", callback_data=f"{CBT.EDIT_PLUGIN}:{UUID}:0"))
    return kb

def _main_menu_text() -> str:
    return (
        f"🌊 <b>SMM-Flow v{VERSION}</b>\n"
        f"<i>Поддерживаемые сервисы: TwiBoost, OptSMM и любые SMM-панели со стандартным API</i>\n\n"
        f"Используй кнопки ниже для управления плагином."
    )

def init_commands(cardinal: Cardinal, *args):
    settings = load_settings()

    if settings.get("start_message"):
        services = load_services()
        if not services:
            _notify_tg(cardinal,
                f"🌊 <b>SMM-Flow v{VERSION} запущен!</b>\n\n"
                f"⚠️ Ни один аккаунт накрутки не подключён.\n\n"
                f"Зайдите в /smmflow → 📦 Услуги → ➕ Подключить аккаунт "
                f"и выберите TwiBoost, OptSMM или свою панель."
            )
        else:
            _notify_tg(cardinal,
                f"🌊 <b>SMM-Flow v{VERSION} запущен!</b>\n"
                f"Управление: /smmflow"
            )

    if not cardinal.telegram:
        return

    tg  = cardinal.telegram
    bot = tg.bot

    def cmd_smmflow(m: tbtypes.Message):
        bot.send_message(m.chat.id, _main_menu_text(),
                         parse_mode="HTML", reply_markup=_main_menu_kb())

    def on_callback(call: tbtypes.CallbackQuery):
        cid  = call.message.chat.id
        mid  = call.message.message_id
        data = call.data
        uid  = call.from_user.id
        settings = load_settings()

        try:

            if data == "sf_main":
                bot.edit_message_text(_main_menu_text(), cid, mid,
                                      parse_mode="HTML", reply_markup=_main_menu_kb())

            elif data == "sf_features":
                kb = InlineKeyboardMarkup(row_width=1)
                kb.add(
                    InlineKeyboardButton("📦 Услуги",   callback_data="sf_lots"),
                    InlineKeyboardButton("🔔 Уведомления",          callback_data="sf_notifs"),
                    InlineKeyboardButton("✏️ Тексты сообщений",    callback_data="sf_templates"),
                    InlineKeyboardButton("💰 Баланс",               callback_data="sf_balance"),
                    InlineKeyboardButton("⬅️ Назад",               callback_data="sf_main"),
                )
                bot.edit_message_text(
                    "🔧 <b>Функции</b>\n\nВыберите раздел:",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data == "sf_lots":
                services = load_services()
                kb = InlineKeyboardMarkup(row_width=1)
                if services:
                    for tag, svc in services.items():
                        kb.add(InlineKeyboardButton(
                            f"🔌 {svc['name']}",
                            callback_data=f"sf_svc_{tag}"
                        ))
                if len(services) < MAX_ACCOUNTS:
                    kb.add(InlineKeyboardButton("➕ Подключить аккаунт", callback_data="sf_add_svc"))
                kb.add(InlineKeyboardButton("⬅️ Назад", callback_data="sf_main"))
                txt = "📦 <b>Услуги</b>\n\n" + (
                    f"Нажми на аккаунт для управления.\n<i>Подключено {len(services)}/{MAX_ACCOUNTS}</i>" if services
                    else "Ни один аккаунт не подключён.\nНажми <b>➕ Подключить аккаунт</b>."
                )
                bot.edit_message_text(txt, cid, mid, parse_mode="HTML", reply_markup=kb)

            elif data.startswith("sf_togmanual_"):
                tag = data[len("sf_togmanual_"):]
                services = load_services()
                svc = services.get(tag)
                if not svc:
                    bot.answer_callback_query(call.id, "Не найдено")
                    return
                svc["enabled"] = True
                services[tag] = svc
                save_services(services)
                bot.answer_callback_query(call.id, "🟢 Аккаунт включён вручную", show_alert=True)
                call.data = f"sf_svc_{tag}"
                on_callback(call)
                return

            elif data.startswith("sf_svc_") and not data.startswith("sf_svcplat_"):
                tag = data[7:]
                services = load_services()
                svc = services.get(tag)
                if not svc:
                    bot.answer_callback_query(call.id, "Не найдено")
                    return

                bal = SmmPanelApi.get_balance(svc["key"], svc.get("url", TWIBOOST_API_URL))
                bal_txt = format_balance_rub(bal)
                if bal and not svc.get("currency"):
                    svc["currency"] = bal[1]
                    services[tag] = svc
                    save_services(services)

                min_bal = svc.get("min_balance") or 0
                status_txt = "🟢 Активен" if svc.get("enabled", True) else "🔴 Отключён (низкий баланс)"

                lots = svc.get("lots", [])
                kb = InlineKeyboardMarkup(row_width=1)
                platforms: Dict[str, int] = {}
                for lot in lots:
                    p = extract_platform(lot.get("category", "")) or lot.get("platform", "Другое")
                    platforms[p] = platforms.get(p, 0) + 1
                for p, cnt in sorted(platforms.items()):
                    kb.add(InlineKeyboardButton(
                        f"📂 {p} ({cnt})",
                        callback_data=f"sf_svcplat_{tag}_{slugify_platform(p)}"
                    ))
                kb.add(InlineKeyboardButton("➕ Добавить услугу",   callback_data=f"sf_add_lot_{tag}"))
                kb.add(InlineKeyboardButton("⚙️ Мин. баланс",       callback_data=f"sf_setminbal_{tag}"))
                if not svc.get("enabled", True):
                    kb.add(InlineKeyboardButton("🔄 Включить вручную", callback_data=f"sf_togmanual_{tag}"))
                kb.add(InlineKeyboardButton("🗑 Удалить аккаунт",   callback_data=f"sf_del_svc_{tag}"))
                kb.add(InlineKeyboardButton("⬅️ Назад",             callback_data="sf_lots"))

                min_bal_line = f"🚨 Мин. баланс: {min_bal:.2f} ₽\n" if min_bal else ""
                bot.edit_message_text(
                    f"🔌 <b>{svc['name']}</b>\n\n"
                    f"💰 Баланс: <b>{bal_txt}</b>\n"
                    f"{min_bal_line}"
                    f"{status_txt}\n\n"
                    f"Привяжите лоты к услугам в меню 🗂 Лоты",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data.startswith("sf_svctype_"):
                rest = data[len("sf_svctype_"):]
                tag, slug, t = rest.split("_", 2)
                services = load_services()
                svc = services.get(tag)
                if not svc:
                    bot.answer_callback_query(call.id, "Не найдено")
                    return
                kb = InlineKeyboardMarkup(row_width=1)
                plat_name = slug
                for i, lot in enumerate(svc.get("lots", [])):
                    p = extract_platform(lot.get("category", "")) or lot.get("platform", "Другое")
                    if slugify_platform(p) != slug or lot.get("type") != t:
                        continue
                    plat_name = p
                    kb.add(InlineKeyboardButton(
                        lot['name'][:35],
                        callback_data=f"sf_lot_{tag}_{i}"
                    ))
                kb.add(InlineKeyboardButton("⬅️ Назад", callback_data=f"sf_svcplat_{tag}_{slug}"))
                bot.edit_message_text(
                    f"📂 {plat_name} → <b>{type_label(t)}</b> — услуги аккаунта «{svc['name']}»:",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data.startswith("sf_svcplat_"):
                rest = data[len("sf_svcplat_"):]
                tag, slug = rest.rsplit("_", 1)
                services = load_services()
                svc = services.get(tag)
                if not svc:
                    bot.answer_callback_query(call.id, "Не найдено")
                    return
                types: Dict[str, int] = {}
                plat_name = slug
                for lot in svc.get("lots", []):
                    p = extract_platform(lot.get("category", "")) or lot.get("platform", "Другое")
                    if slugify_platform(p) != slug:
                        continue
                    plat_name = p
                    t = lot.get("type", "")
                    types[t] = types.get(t, 0) + 1
                kb = InlineKeyboardMarkup(row_width=1)
                for t, cnt in sorted(types.items(), key=lambda x: type_label(x[0])):
                    kb.add(InlineKeyboardButton(
                        f"{type_label(t)} ({cnt})",
                        callback_data=f"sf_svctype_{tag}_{slug}_{t}"
                    ))
                kb.add(InlineKeyboardButton("⬅️ Назад", callback_data=f"sf_svc_{tag}"))
                bot.edit_message_text(
                    f"📂 <b>{plat_name}</b> — выберите категорию услуг аккаунта «{svc['name']}»:",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data.startswith("sf_setminbal_"):
                tag = data[len("sf_setminbal_"):]
                services = load_services()
                svc = services.get(tag)
                if not svc:
                    bot.answer_callback_query(call.id, "Не найдено")
                    return
                _tmp[uid] = {"tag": tag}
                tg.set_state(cid, mid, uid, STATE_SET_MIN_BAL)
                kb = InlineKeyboardMarkup()
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data=f"sf_svc_{tag}"))
                cur = svc.get("min_balance") or 0
                bot.edit_message_text(
                    f"🚨 <b>Минимальный баланс</b>\n\n"
                    f"Сейчас: <b>{cur:.2f} ₽</b>\n\n"
                    f"Если баланс аккаунта «{svc['name']}» опустится ниже этой суммы — "
                    f"все его услуги автоматически отключатся (новые заказы приниматься не будут).\n\n"
                    f"Отправьте сумму в рублях (0 — отключить проверку):",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data.startswith("sf_lot_") and not data.startswith("sf_lot_type_"):
                parts = data.split("_")
                tag   = parts[2]
                idx   = int(parts[3])
                services = load_services()
                svc  = services.get(tag)
                if not svc or idx >= len(svc.get("lots", [])):
                    bot.answer_callback_query(call.id, "Не найдено")
                    return
                lot = svc["lots"][idx]
                kb  = InlineKeyboardMarkup(row_width=2)
                kb.add(
                    InlineKeyboardButton("✏️ Макс. заказ", callback_data=f"sf_setmaxorder_{tag}_{idx}"),
                    InlineKeyboardButton("🗑 Удалить",      callback_data=f"sf_del_lot_{tag}_{idx}"),
                )
                kb.add(InlineKeyboardButton("⬅️ Назад", callback_data=f"sf_svc_{tag}"))
                refill_txt = "✅" if lot.get("refill") else "❌"
                cancel_txt = "✅" if lot.get("cancel") else "❌"
                custom_max = lot.get("max_order")
                max_line = f"{custom_max}" if custom_max else f"{lot.get('max', '∞')} (по умолчанию)"
                bot.edit_message_text(
                    f"{type_label(lot['type'])} <b>{lot['name']}</b>\n\n"
                    f"📉 Мин. заказ: <b>{lot.get('min', 1)}</b>\n"
                    f"📈 Макс. заказ: <b>{max_line}</b>\n"
                    f"💰 Цена за шт.: <b>{rate_rub_per_one(str(lot.get('rate','0')), lot.get('currency', svc.get('currency','USD')))} ₽</b>\n"
                    f"♻️ Рефилл: {refill_txt}   🚫 Отмена: {cancel_txt}",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data.startswith("sf_setmaxorder_"):
                rest = data[len("sf_setmaxorder_"):]
                tag, idx_s = rest.rsplit("_", 1)
                idx = int(idx_s)
                services = load_services()
                svc = services.get(tag)
                if not svc or idx >= len(svc.get("lots", [])):
                    bot.answer_callback_query(call.id, "Не найдено")
                    return
                _tmp[uid] = {"tag": tag, "idx": idx}
                tg.set_state(cid, mid, uid, STATE_SET_MAX_ORDER)
                kb = InlineKeyboardMarkup()
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data=f"sf_lot_{tag}_{idx}"))
                lot = svc["lots"][idx]
                bot.edit_message_text(
                    f"📈 <b>Максимальный заказ</b>\n\n"
                    f"Услуга: {lot['name']}\n"
                    f"Лимит от TwiBoost: {lot.get('max', '∞')}\n\n"
                    f"Отправьте число — свой максимум для этой услуги\n"
                    f"(0 — использовать лимит TwiBoost по умолчанию):",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data.startswith("sf_del_lot_"):
                parts = data.split("_")
                tag   = parts[3]
                idx   = int(parts[4])
                services = load_services()
                svc = services.get(tag)
                if svc and idx < len(svc.get("lots", [])):
                    svc["lots"].pop(idx)
                    save_services(services)
                    bot.answer_callback_query(call.id, "Услуга удалена")
                call.data = f"sf_svc_{tag}"
                on_callback(call)
                return

            elif data.startswith("sf_del_svc_"):
                tag = data[11:]
                services = load_services()
                name = services.pop(tag, {}).get("name", tag)
                save_services(services)
                bot.answer_callback_query(call.id, f"Аккаунт @{tag} удалён")
                call.data = "sf_lots"
                on_callback(call)
                return

            elif data == "sf_add_svc":
                if len(load_services()) >= MAX_ACCOUNTS:
                    bot.answer_callback_query(call.id, f"⚠️ Максимум {MAX_ACCOUNTS} аккаунта(ов)", show_alert=True)
                    return
                _tmp[uid] = {}
                kb = InlineKeyboardMarkup(row_width=1)
                kb.add(
                    InlineKeyboardButton("🔌 TwiBoost", callback_data="sf_provider_twiboost"),
                    InlineKeyboardButton("🔌 OptSMM",   callback_data="sf_provider_optsmm"),
                    InlineKeyboardButton("🌐 Другая панель (свой URL)", callback_data="sf_provider_custom"),
                )
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data="sf_lots"))
                bot.edit_message_text(
                    "🔐 <b>Подключение сервиса накрутки</b>\n\n"
                    "Выберите панель, с которой хотите работать:",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data.startswith("sf_provider_"):
                pid = data[len("sf_provider_"):]
                info = PROVIDERS.get(pid)
                if not info:
                    bot.answer_callback_query(call.id, "Неизвестная панель")
                    return
                _tmp[uid] = {"provider": pid}
                kb = InlineKeyboardMarkup()
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data="sf_lots"))

                if pid == "custom":
                    tg.set_state(cid, mid, uid, STATE_ADD_URL)
                    bot.edit_message_text(
                        "🌐 <b>Своя панель</b>\n\n"
                        "Отправьте адрес API этой панели (обычно заканчивается на <code>/api/v2</code>).\n"
                        "Панель должна поддерживать стандартный протокол SMM Panel API v2 "
                        "(action=balance/services/add/status/refill/cancel).",
                        cid, mid, parse_mode="HTML", reply_markup=kb
                    )
                else:
                    _tmp[uid]["url"] = info["url"]
                    tg.set_state(cid, mid, uid, STATE_ADD_KEY)
                    bot.edit_message_text(
                        f"🔐 <b>Подключение {info['name']}</b>\n\n"
                        f"Введите ваш <b>API KEY</b> от {info['name']}.\n\n"
                        f"<i>Найти его можно в профиле на {info['site']} → API</i>",
                        cid, mid, parse_mode="HTML", reply_markup=kb
                    )

            elif data.startswith("sf_add_lot_"):
                tag = data[11:]
                svc = load_services().get(tag)
                if not svc:
                    bot.answer_callback_query(call.id, "Аккаунт не найден")
                    return

                _tmp[uid] = {"tag": tag}
                tg.set_state(cid, mid, uid, STATE_WAIT_SVC_URL)

                site = svc.get("site") or site_from_url(svc.get("url", "")) or "сайте панели"
                kb = InlineKeyboardMarkup()
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data=f"sf_svc_{tag}"))
                bot.edit_message_text(
                    f"➕ <b>Добавление услуги</b>\n\n"
                    f"Откройте <b>{site}</b>, выберите нужную услугу\n"
                    f"и отправьте её ссылку сюда — либо просто пришлите\n"
                    f"числовой ID услуги в этой панели, если он вам известен.\n\n"
                    f"<i>Пример ссылки:\n"
                    f"https://{site}/order/telegram/4767\n\n"
                    f"Пример ID:\n"
                    f"4767</i>",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data.startswith("sf_confirm_lot_"):
                rest  = data[len("sf_confirm_lot_"):]
                parts = rest.split("_", 1)
                tag    = parts[0]
                svc_id = int(parts[1])
                cache  = _tmp.get(uid, {})
                s      = cache.get("picked_svc")
                if not s:
                    bot.answer_callback_query(call.id, "Сессия истекла, начните заново")
                    return

                kb = InlineKeyboardMarkup(row_width=1)
                kb.add(
                    InlineKeyboardButton("📋 Выбрать категорию", callback_data=f"sf_stdcat_{tag}_{svc_id}"),
                    InlineKeyboardButton("✏️ Добавить свою", callback_data=f"sf_customcat_{tag}_{svc_id}"),
                )
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data=f"sf_svc_{tag}"))
                bot.edit_message_text(
                    f"🗂 <b>К чему относится эта услуга?</b>\n\n"
                    f"<i>{s['name']}</i>\n\n"
                    f"Выберите категорию — плагин будет использовать её\n"
                    f"для автоматического определения заказов:",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data.startswith("sf_stdcat_"):
                rest  = data[len("sf_stdcat_"):]
                tag, svc_id_s = rest.rsplit("_", 1)
                svc_id = int(svc_id_s)
                cache = _tmp.get(uid, {})
                s     = cache.get("picked_svc")
                if not s:
                    bot.answer_callback_query(call.id, "Сессия истекла, начните заново")
                    return

                kb = InlineKeyboardMarkup(row_width=2)
                for t, meta in TYPE_META.items():
                    kb.add(InlineKeyboardButton(
                        f"{meta['emoji']} {meta['ru']}",
                        callback_data=f"sf_savesvc_{tag}_{svc_id}_{t}"
                    ))
                kb.add(InlineKeyboardButton("⬅️ Назад", callback_data=f"sf_confirm_lot_{tag}_{svc_id}"))
                bot.edit_message_text(
                    f"📋 <b>Стандартные категории</b>\n\n"
                    f"<i>{s['name']}</i>\n\nВыберите подходящую:",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data.startswith("sf_customcat_"):
                rest  = data[len("sf_customcat_"):]
                tag, svc_id_s = rest.rsplit("_", 1)
                svc_id = int(svc_id_s)
                cache = _tmp.get(uid, {})
                s     = cache.get("picked_svc")
                if not s:
                    bot.answer_callback_query(call.id, "Сессия истекла, начните заново")
                    return
                _tmp[uid] = {"picked_svc": s, "tag": tag, "svc_id": svc_id}
                tg.set_state(cid, mid, uid, STATE_WAIT_CUSTOM_TYPE)
                kb = InlineKeyboardMarkup()
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data=f"sf_svc_{tag}"))
                bot.edit_message_text(
                    f"✏️ <b>Своя категория</b>\n\n"
                    f"<i>{s['name']}</i>\n\n"
                    f"Пришлите название категории одним сообщением\n"
                    f"(например: <code>TikTok Просмотры</code>):",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data.startswith("sf_savesvc_"):
                rest  = data[len("sf_savesvc_"):]
                parts = rest.split("_", 2)
                tag         = parts[0]
                svc_id      = int(parts[1])
                chosen_type = parts[2] if len(parts) > 2 else "other"
                cache = _tmp.get(uid, {})
                s     = cache.get("picked_svc")
                if not s:
                    bot.answer_callback_query(call.id, "Сессия истекла, начните заново")
                    return

                if chosen_type in ("poll", "vote"):

                    kb = InlineKeyboardMarkup(row_width=2)
                    kb.add(
                        InlineKeyboardButton("✅ Да, нужен номер", callback_data=f"sf_saveans_{tag}_{svc_id}_{chosen_type}_yes"),
                        InlineKeyboardButton("➖ Нет, не нужен",   callback_data=f"sf_saveans_{tag}_{svc_id}_{chosen_type}_no"),
                    )
                    kb.add(InlineKeyboardButton("❌ Отмена", callback_data=f"sf_svc_{tag}"))
                    bot.edit_message_text(
                        f"🔢 <b>Нужен ли номер варианта ответа?</b>\n\n"
                        f"<i>{s['name']}</i>\n\n"
                        f"Сервис накрутки может требовать передать номер варианта,\n"
                        f"за который голосовать.\n\n"
                        f"Если для этой услуги это не нужно — выбирайте «Нет».",
                        cid, mid, parse_mode="HTML", reply_markup=kb
                    )
                elif chosen_type == "comment":

                    kb = InlineKeyboardMarkup(row_width=2)
                    kb.add(
                        InlineKeyboardButton("✅ Да, кастомные", callback_data=f"sf_savecc_{tag}_{svc_id}_{chosen_type}_yes"),
                        InlineKeyboardButton("➖ Нет, обычные",  callback_data=f"sf_savecc_{tag}_{svc_id}_{chosen_type}_no"),
                    )
                    kb.add(InlineKeyboardButton("❌ Отмена", callback_data=f"sf_svc_{tag}"))
                    bot.edit_message_text(
                        f"💬 <b>Кастомные комментарии?</b>\n\n"
                        f"<i>{s['name']}</i>\n\n"
                        f"Если сервис накрутки требует текст каждого комментария от\n"
                        f"покупателя — выбирайте «Да». Тогда бот сам соберёт с покупателя\n"
                        f"нужное количество комментариев по одному в сообщении.\n\n"
                        f"Если комментарии генерируются сервисом сам — выбирайте «Нет».",
                        cid, mid, parse_mode="HTML", reply_markup=kb
                    )
                else:
                    _save_new_lot(tag, s, chosen_type, needs_answer=False, needs_custom_comments=False)
                    _tmp.pop(uid, None)
                    tg.clear_state(cid, uid)
                    kb = InlineKeyboardMarkup(row_width=2)
                    kb.add(
                        InlineKeyboardButton("➕ Добавить ещё", callback_data=f"sf_add_lot_{tag}"),
                        InlineKeyboardButton("🗂 Привязать лот", callback_data="sf_addlot"),
                    )
                    kb.add(InlineKeyboardButton("⬅️ К аккаунту",  callback_data=f"sf_svc_{tag}"))
                    bot.edit_message_text(
                        f"✅ <b>Услуга добавлена!</b>\n\n"
                        f"📦 {type_label(chosen_type)} {s['name']}\n\n"
                        f"<i>Теперь привяжите к ней лот FunPay через меню 🗂 Лоты.</i>",
                        cid, mid, parse_mode="HTML", reply_markup=kb
                    )

            elif data.startswith("sf_saveans_"):
                rest = data[len("sf_saveans_"):]
                rest2, yn = rest.rsplit("_", 1)
                parts = rest2.split("_", 2)
                tag         = parts[0]
                svc_id      = int(parts[1])
                chosen_type = parts[2] if len(parts) > 2 else "other"
                needs_answer = (yn == "yes")
                cache = _tmp.get(uid, {})
                s     = cache.get("picked_svc")
                if not s:
                    bot.answer_callback_query(call.id, "Сессия истекла, начните заново")
                    return

                if chosen_type.startswith("c_"):

                    _tmp[uid] = {**cache, "pending_needs_answer": needs_answer}
                    kb = InlineKeyboardMarkup(row_width=2)
                    kb.add(
                        InlineKeyboardButton("✅ Да, кастомные", callback_data=f"sf_savecc_{tag}_{svc_id}_{chosen_type}_yes"),
                        InlineKeyboardButton("➖ Нет, обычные",  callback_data=f"sf_savecc_{tag}_{svc_id}_{chosen_type}_no"),
                    )
                    kb.add(InlineKeyboardButton("❌ Отмена", callback_data=f"sf_svc_{tag}"))
                    bot.edit_message_text(
                        f"💬 <b>Кастомные комментарии?</b>\n\n"
                        f"<i>{s['name']}</i>\n\n"
                        f"Если сервис накрутки требует текст каждого комментария от\n"
                        f"покупателя — выбирайте «Да», бот сам соберёт их с покупателя.\n"
                        f"Если это не про комментарии вообще — выбирайте «Нет».",
                        cid, mid, parse_mode="HTML", reply_markup=kb
                    )
                    return

                _save_new_lot(tag, s, chosen_type, needs_answer=needs_answer, needs_custom_comments=False)

                _tmp.pop(uid, None)
                tg.clear_state(cid, uid)

                kb = InlineKeyboardMarkup(row_width=2)
                kb.add(
                    InlineKeyboardButton("➕ Добавить ещё", callback_data=f"sf_add_lot_{tag}"),
                    InlineKeyboardButton("🗂 Привязать лот", callback_data="sf_addlot"),
                )
                kb.add(InlineKeyboardButton("⬅️ К аккаунту",  callback_data=f"sf_svc_{tag}"))
                answer_line = "\n🔢 Требует номер ответа" if needs_answer else ""
                bot.edit_message_text(
                    f"✅ <b>Услуга добавлена!</b>\n\n"
                    f"📦 {type_label(chosen_type)} {s['name']}{answer_line}\n\n"
                    f"<i>Теперь привяжите к ней лот FunPay через меню 🗂 Лоты.</i>",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data.startswith("sf_savecc_"):
                rest = data[len("sf_savecc_"):]
                rest2, yn = rest.rsplit("_", 1)
                parts = rest2.split("_", 2)
                tag         = parts[0]
                svc_id      = int(parts[1])
                chosen_type = parts[2] if len(parts) > 2 else "other"
                needs_custom_comments = (yn == "yes")
                cache = _tmp.get(uid, {})
                s     = cache.get("picked_svc")
                if not s:
                    bot.answer_callback_query(call.id, "Сессия истекла, начните заново")
                    return
                needs_answer = bool(cache.get("pending_needs_answer", False))

                _save_new_lot(tag, s, chosen_type, needs_answer=needs_answer, needs_custom_comments=needs_custom_comments)

                _tmp.pop(uid, None)
                tg.clear_state(cid, uid)

                kb = InlineKeyboardMarkup(row_width=2)
                kb.add(
                    InlineKeyboardButton("➕ Добавить ещё", callback_data=f"sf_add_lot_{tag}"),
                    InlineKeyboardButton("🗂 Привязать лот", callback_data="sf_addlot"),
                )
                kb.add(InlineKeyboardButton("⬅️ К аккаунту",  callback_data=f"sf_svc_{tag}"))
                cc_line = "\n💬 Кастомные комментарии от покупателя" if needs_custom_comments else ""
                answer_line = "\n🔢 Требует номер ответа" if needs_answer else ""
                bot.edit_message_text(
                    f"✅ <b>Услуга добавлена!</b>\n\n"
                    f"📦 {type_label(chosen_type)} {s['name']}{cc_line}{answer_line}\n\n"
                    f"<i>Теперь привяжите к ней лот FunPay через меню 🗂 Лоты.</i>",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data == "sf_mylots":
                lots = _ensure_match_tags()
                services = load_services()

                def _lot_platform(entry):
                    svc = services.get(entry.get("svc_tag"), {})
                    svc_lots = svc.get("lots", [])
                    idx = entry.get("svc_idx")
                    if svc and idx is not None and idx < len(svc_lots):
                        l = svc_lots[idx]
                        return extract_platform(l.get("category", "")) or l.get("platform", "Другое")
                    return "Другое"

                kb = InlineKeyboardMarkup(row_width=1)
                platforms: Dict[str, int] = {}
                for entry in lots.values():
                    p = _lot_platform(entry)
                    platforms[p] = platforms.get(p, 0) + 1
                for p, cnt in sorted(platforms.items()):
                    kb.add(InlineKeyboardButton(
                        f"📂 {p} ({cnt})",
                        callback_data=f"sf_myplat_{slugify_platform(p)}"
                    ))
                if lots:
                    kb.row(
                        InlineKeyboardButton("🟢 Вкл все лоты", callback_data="sf_lots_enable_all"),
                        InlineKeyboardButton("🔴 Выкл все лоты", callback_data="sf_lots_disable_all"),
                    )
                kb.add(InlineKeyboardButton("➕ Добавить лот", callback_data="sf_addlot"))
                kb.add(InlineKeyboardButton("⬅️ Назад", callback_data="sf_main"))
                txt = "🗂 <b>Лоты</b>\n\n" + (
                    "Здесь привязаны ваши лоты FunPay к услугам.\n"
                    "Каждому лоту присвоен уникальный #тег — зайдите в лот, чтобы посмотреть его "
                    "и убедиться, что он добавлен в описание лота на FunPay. Так плагин точно "
                    "не перепутает заказы между разными лотами/услугами."
                    if lots else
                    "Пока нет привязанных лотов.\nНажмите <b>➕ Добавить лот</b> и пришлите ссылку на ваш лот с FunPay."
                )
                bot.edit_message_text(txt, cid, mid, parse_mode="HTML", reply_markup=kb)

            elif data.startswith("sf_mytype_"):
                rest = data[len("sf_mytype_"):]
                slug, t = rest.split("_", 1)
                lots = _ensure_match_tags()
                services = load_services()
                kb = InlineKeyboardMarkup(row_width=1)
                plat_name = slug
                for lot_id, entry in lots.items():
                    svc = services.get(entry.get("svc_tag"), {})
                    svc_lots = svc.get("lots", [])
                    idx = entry.get("svc_idx")
                    if not (svc and idx is not None and idx < len(svc_lots)):
                        continue
                    l = svc_lots[idx]
                    p = extract_platform(l.get("category", "")) or l.get("platform", "Другое")
                    if slugify_platform(p) != slug or l.get("type") != t:
                        continue
                    plat_name = p
                    lot_name = l["name"][:20]
                    label = entry.get("short_description") or f"Лот #{lot_id}"
                    status = "🟢" if entry.get("enabled", True) else "🔴"
                    kb.add(InlineKeyboardButton(
                        f"{status} {label[:25]} → {lot_name}",
                        callback_data=f"sf_viewlot_{lot_id}"
                    ))
                kb.add(InlineKeyboardButton("⬅️ Назад", callback_data=f"sf_myplat_{slug}"))
                bot.edit_message_text(
                    f"📂 {plat_name} → <b>{type_label(t)}</b> — привязанные лоты:",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data.startswith("sf_myplat_"):
                slug = data[len("sf_myplat_"):]
                lots = _ensure_match_tags()
                services = load_services()
                types: Dict[str, int] = {}
                plat_name = slug
                for entry in lots.values():
                    svc = services.get(entry.get("svc_tag"), {})
                    svc_lots = svc.get("lots", [])
                    idx = entry.get("svc_idx")
                    if not (svc and idx is not None and idx < len(svc_lots)):
                        continue
                    l = svc_lots[idx]
                    p = extract_platform(l.get("category", "")) or l.get("platform", "Другое")
                    if slugify_platform(p) != slug:
                        continue
                    plat_name = p
                    t = l.get("type", "")
                    types[t] = types.get(t, 0) + 1
                kb = InlineKeyboardMarkup(row_width=1)
                for t, cnt in sorted(types.items(), key=lambda x: type_label(x[0])):
                    kb.add(InlineKeyboardButton(
                        f"{type_label(t)} ({cnt})",
                        callback_data=f"sf_mytype_{slug}_{t}"
                    ))
                kb.add(InlineKeyboardButton("⬅️ Назад", callback_data="sf_mylots"))
                bot.edit_message_text(
                    f"📂 <b>{plat_name}</b> — выберите категорию:",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data in ("sf_lots_enable_all", "sf_lots_disable_all"):
                lots = load_lots()
                new_state = data == "sf_lots_enable_all"
                failed = []
                for lot_id, entry in lots.items():
                    entry["enabled"] = new_state
                    if not toggle_funpay_lot(cardinal, lot_id, new_state):
                        failed.append(lot_id)
                save_lots(lots)
                if failed:
                    bot.answer_callback_query(
                        call.id,
                        f"⚠️ Не удалось переключить на FunPay: {', '.join(failed)}",
                        show_alert=True
                    )
                else:
                    bot.answer_callback_query(call.id, "🟢 Все лоты включены" if new_state else "🔴 Все лоты выключены", show_alert=True)
                call.data = "sf_mylots"
                on_callback(call)
                return

            elif data == "sf_addlot":
                _tmp[uid] = {}
                kb = InlineKeyboardMarkup()
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data="sf_mylots"))
                bot.edit_message_text(
                    "➕ <b>Добавление лота</b>\n\n"
                    "Пришлите ссылку на ваш лот на FunPay.\n\n"
                    "Плагин сам определит категорию, ID, описание и краткое "
                    "описание (название) лота и предложит выбрать услугу для привязки.",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )
                tg.set_state(cid, mid, uid, STATE_WAIT_LOT_LINK)

            elif data.startswith("sf_viewlot_"):
                lot_id = data[len("sf_viewlot_"):]
                lots = _ensure_match_tags()
                entry = lots.get(lot_id)
                if not entry:
                    bot.answer_callback_query(call.id, "Не найдено")
                    return
                services = load_services()
                svc = services.get(entry.get("svc_tag"), {})
                svc_lots = svc.get("lots", [])
                idx = entry.get("svc_idx")
                bound_txt = "—"
                if svc and idx is not None and idx < len(svc_lots):
                    l = svc_lots[idx]
                    bound_txt = f"{type_label(l['type'])} {svc.get('name','')} — {l['name']}"
                enabled = entry.get("enabled", True)
                fp_active = get_funpay_lot_active(cardinal, lot_id)
                match_tag = entry.get("match_tag", "")
                fresh_info = fetch_lot_info(cardinal, lot_id)
                check_desc = (fresh_info or entry).get("description") or ""
                check_short = (fresh_info or entry).get("short_description") or ""
                tag_in_desc = bool(match_tag) and (
                    f"#{match_tag}".lower() in check_desc.lower()
                    or f"#{match_tag}".lower() in check_short.lower()
                )
                kb = InlineKeyboardMarkup(row_width=1)
                kb.add(InlineKeyboardButton(
                    "🔴 Выключить лот" if enabled else "🟢 Включить лот",
                    callback_data=f"sf_togglelot_{lot_id}"
                ))
                kb.add(InlineKeyboardButton("🔄 Перегенерировать тег", callback_data=f"sf_regentag_{lot_id}"))
                if not tag_in_desc:
                    kb.add(InlineKeyboardButton("🏷 Авто ID (дописать тег)", callback_data=f"sf_autotag_{lot_id}"))
                kb.add(InlineKeyboardButton("🗑 Отвязать лот", callback_data=f"sf_dellot_{lot_id}"))
                kb.add(InlineKeyboardButton("⬅️ Назад", callback_data="sf_mylots"))
                cat_txt = entry.get("subcategory_name") or f"ID {entry.get('subcategory_id')}"
                status_txt = "🟢 Активен" if enabled else "🔴 Выключен"
                if fp_active is not None and fp_active != enabled:
                    fp_txt = "🟢 включён" if fp_active else "🔴 выключен"
                    status_txt += f"\n⚠️ На FunPay лот сейчас {fp_txt} — статусы разошлись, нажмите кнопку ниже чтобы синхронизировать."
                tag_line = f"\n🏷 Тег: <code>#{match_tag}</code>"
                if not tag_in_desc:
                    tag_line += (
                        "\n⚠️ Тег не найден в сохранённом описании лота — вставьте его в "
                        "подробное описание лота на FunPay, иначе плагин может не распознать заказ "
                        "(сработает резервное сопоставление по описанию, оно менее надёжно)."
                    )
                bot.edit_message_text(
                    f"📦 <b>Лот #{lot_id}</b>\n\n"
                    f"🗂 Категория: <i>{cat_txt}</i>\n"
                    f"📝 Название: <code>{entry.get('short_description') or '—'}</code>\n"
                    f"📄 Описание: <code>{(entry.get('description') or '—')[:150]}</code>"
                    f"{tag_line}\n\n"
                    f"🔌 Привязана услуга: {bound_txt}\n"
                    f"{status_txt}",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data.startswith("sf_togglelot_"):
                lot_id = data[len("sf_togglelot_"):]
                lots = load_lots()
                entry = lots.get(lot_id)
                if not entry:
                    bot.answer_callback_query(call.id, "Не найдено")
                    return
                new_state = not entry.get("enabled", True)
                ok = toggle_funpay_lot(cardinal, lot_id, new_state)
                entry["enabled"] = new_state
                save_lots(lots)
                if ok:
                    bot.answer_callback_query(call.id, "🟢 Лот включён" if new_state else "🔴 Лот выключен")
                else:
                    bot.answer_callback_query(
                        call.id,
                        "⚠️ Внутренний флаг обновлён, но не удалось изменить статус лота на FunPay",
                        show_alert=True
                    )
                call.data = f"sf_viewlot_{lot_id}"
                on_callback(call)
                return

            elif data.startswith("sf_autotag_"):
                lot_id = data[len("sf_autotag_"):]
                lots = _ensure_match_tags()
                entry = lots.get(lot_id)
                if not entry:
                    bot.answer_callback_query(call.id, "Не найдено")
                    return
                match_tag = entry.get("match_tag", "")
                ok, msg = _auto_write_match_tag(cardinal, lot_id, match_tag)
                bot.answer_callback_query(call.id, ("✅ " if ok else "❌ ") + msg, show_alert=True)
                call.data = f"sf_viewlot_{lot_id}"
                on_callback(call)
                return

            elif data.startswith("sf_regentag_"):
                lot_id = data[len("sf_regentag_"):]
                lots = load_lots()
                entry = lots.get(lot_id)
                if not entry:
                    bot.answer_callback_query(call.id, "Не найдено")
                    return
                existing_tags = {e["match_tag"] for lid2, e in lots.items() if lid2 != lot_id and e.get("match_tag")}
                new_tag = _gen_match_tag(existing_tags)
                entry["match_tag"] = new_tag
                save_lots(lots)
                ok, msg = _auto_write_match_tag(cardinal, lot_id, new_tag)
                if ok:
                    bot.answer_callback_query(call.id, f"🏷 Новый тег: #{new_tag}. Автоматически дописан в описание лота.", show_alert=True)
                else:
                    bot.answer_callback_query(
                        call.id,
                        f"🏷 Новый тег: #{new_tag}. ⚠️ Не удалось дописать его в описание автоматически ({msg}) — "
                        f"вставьте вручную или нажмите «🏷 Авто ID».",
                        show_alert=True
                    )
                call.data = f"sf_viewlot_{lot_id}"
                on_callback(call)
                return

            elif data.startswith("sf_dellot_"):
                lot_id = data[len("sf_dellot_"):]
                lots = load_lots()
                lots.pop(lot_id, None)
                save_lots(lots)
                bot.answer_callback_query(call.id, "Лот отвязан")
                call.data = "sf_mylots"
                on_callback(call)
                return

            elif data.startswith("sf_picktype_"):
                rest = data[len("sf_picktype_"):]
                slug, t = rest.split("_", 1)
                cache = _tmp.get(uid, {})
                info = cache.get("new_lot")
                if not info:
                    bot.answer_callback_query(call.id, "Сессия истекла, начните заново")
                    return
                services = load_services()
                kb = InlineKeyboardMarkup(row_width=1)
                plat_name = slug
                for tag, svc in services.items():
                    for i, lot in enumerate(svc.get("lots", [])):
                        p = extract_platform(lot.get("category", "")) or lot.get("platform", "Другое")
                        if slugify_platform(p) != slug or lot.get("type") != t:
                            continue
                        plat_name = p
                        kb.add(InlineKeyboardButton(
                            f"{svc['name']} — {lot['name'][:25]}",
                            callback_data=f"sf_picklotsvc_{tag}_{i}"
                        ))
                kb.add(InlineKeyboardButton("⬅️ Назад", callback_data=f"sf_pickplat_{slug}"))
                bot.edit_message_text(
                    f"📂 {plat_name} → <b>{type_label(t)}</b> — выберите услугу:",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data.startswith("sf_pickplat_"):
                slug = data[len("sf_pickplat_"):]
                cache = _tmp.get(uid, {})
                info = cache.get("new_lot")
                if not info:
                    bot.answer_callback_query(call.id, "Сессия истекла, начните заново")
                    return
                services = load_services()
                types: Dict[str, int] = {}
                plat_name = slug
                for svc in services.values():
                    for lot in svc.get("lots", []):
                        p = extract_platform(lot.get("category", "")) or lot.get("platform", "Другое")
                        if slugify_platform(p) != slug:
                            continue
                        plat_name = p
                        t = lot.get("type", "")
                        types[t] = types.get(t, 0) + 1
                kb = InlineKeyboardMarkup(row_width=1)
                for t, cnt in sorted(types.items(), key=lambda x: type_label(x[0])):
                    kb.add(InlineKeyboardButton(
                        f"{type_label(t)} ({cnt})",
                        callback_data=f"sf_picktype_{slug}_{t}"
                    ))
                kb.add(InlineKeyboardButton("⬅️ Назад", callback_data="sf_addlot_pick"))
                bot.edit_message_text(
                    f"📂 <b>{plat_name}</b> — выберите категорию:",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data == "sf_addlot_pick":
                cache = _tmp.get(uid, {})
                info = cache.get("new_lot")
                if not info:
                    bot.answer_callback_query(call.id, "Сессия истекла, начните заново")
                    return
                services = load_services()
                platforms: Dict[str, int] = {}
                for svc in services.values():
                    for lot in svc.get("lots", []):
                        p = extract_platform(lot.get("category", "")) or lot.get("platform", "Другое")
                        platforms[p] = platforms.get(p, 0) + 1
                kb = InlineKeyboardMarkup(row_width=1)
                for p, cnt in sorted(platforms.items()):
                    kb.add(InlineKeyboardButton(
                        f"📂 {p} ({cnt})",
                        callback_data=f"sf_pickplat_{slugify_platform(p)}"
                    ))
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data="sf_mylots"))
                cat_txt = info["subcategory_name"] or f"ID {info['subcategory_id']}"
                bot.edit_message_text(
                    f"📦 <b>Лот #{info['lot_id']}</b>\n\n"
                    f"🗂 Категория: <i>{cat_txt}</i>\n"
                    f"📝 Название: <code>{info['short_description'] or '—'}</code>\n\n"
                    f"Выберите услугу, к которой привязать этот лот:",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data.startswith("sf_watchoffyes_"):
                rest = data[len("sf_watchoffyes_"):]
                tag, idx_s = rest.rsplit("_", 1)
                idx = int(idx_s)
                services = load_services()
                svc = services.get(tag)
                if not svc or idx >= len(svc.get("lots", [])):
                    bot.answer_callback_query(call.id, "Услуга не найдена")
                    return
                lot_name = svc["lots"][idx].get("name", "")
                bound = _lots_for_svc(tag, idx)
                lots = load_lots()
                failed = []
                for lot_id in bound:
                    if lot_id in lots:
                        lots[lot_id]["enabled"] = False
                    if not toggle_funpay_lot(cardinal, lot_id, False):
                        failed.append(lot_id)
                save_lots(lots)
                fail_txt = f"\n⚠️ Не удалось выключить на FunPay: {', '.join(failed)}" if failed else ""
                bot.edit_message_text(
                    f"🔴 <b>Лоты выключены</b>\n\n"
                    f"📦 Услуга: {lot_name}\n"
                    f"Отключено лотов: {len(bound)}{fail_txt}",
                    cid, mid, parse_mode="HTML"
                )

            elif data.startswith("sf_watchoffno_"):
                bot.answer_callback_query(call.id, "Отменено")
                bot.edit_message_text(
                    "❌ Отменено, лоты не тронуты.",
                    cid, mid, parse_mode="HTML"
                )

            elif data.startswith("sf_watchack_"):
                bot.answer_callback_query(call.id, "Принято")
                bot.edit_message_text(
                    "✅ Принято, лоты не трогаем.",
                    cid, mid, parse_mode="HTML"
                )

            elif data.startswith("sf_watchoff_"):
                rest = data[len("sf_watchoff_"):]
                tag, idx_s = rest.rsplit("_", 1)
                idx = int(idx_s)
                services = load_services()
                svc = services.get(tag)
                if not svc or idx >= len(svc.get("lots", [])):
                    bot.answer_callback_query(call.id, "Услуга не найдена")
                    return
                bound = _lots_for_svc(tag, idx)
                kb = InlineKeyboardMarkup(row_width=2)
                kb.add(
                    InlineKeyboardButton("✅ Да, выключить", callback_data=f"sf_watchoffyes_{tag}_{idx}"),
                    InlineKeyboardButton("❌ Отмена", callback_data=f"sf_watchoffno_{tag}_{idx}"),
                )
                bot.edit_message_text(
                    f"❗️ Выключить лоты?\n\n"
                    f"Это отключит {len(bound)} лот(ов) FunPay, привязанных к услуге "
                    f"«{svc['lots'][idx].get('name','')}» — они пропадут с продажи, "
                    f"пока вы не включите их обратно вручную.",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data.startswith("sf_picklotsvc_"):
                rest = data[len("sf_picklotsvc_"):]
                tag, idx_s = rest.rsplit("_", 1)
                idx = int(idx_s)
                cache = _tmp.get(uid, {})
                info = cache.get("new_lot")
                if not info:
                    bot.answer_callback_query(call.id, "Сессия истекла, начните заново")
                    return
                services = load_services()
                svc = services.get(tag)
                if not svc or idx >= len(svc.get("lots", [])):
                    bot.answer_callback_query(call.id, "Услуга не найдена")
                    return

                lots = load_lots()
                existing_tags = {e["match_tag"] for e in lots.values() if e.get("match_tag")}
                match_tag = _gen_match_tag(existing_tags)
                lots[info["lot_id"]] = {
                    **info,
                    "svc_tag": tag,
                    "svc_idx": idx,
                    "enabled": True,
                    "match_tag": match_tag,
                }
                save_lots(lots)
                _tmp.pop(uid, None)

                lot = svc["lots"][idx]
                tag_ok, tag_msg = _auto_write_match_tag(cardinal, info["lot_id"], match_tag)
                if tag_ok:
                    tag_block = (
                        f"🆔 Тег <code>#{match_tag}</code> автоматически добавлен в описание лота.\n"
                        f"По этому тегу плагин будет 100% точно узнавать заказы именно по этому "
                        f"лоту и не перепутает его с другими вашими услугами."
                    )
                else:
                    tag_block = (
                        f"⚠️ <b>Важно — сделайте ещё один шаг:</b>\n"
                        f"Не удалось автоматически дописать тег в описание лота ({tag_msg}). "
                        f"Скопируйте тег <code>#{match_tag}</code> и вставьте его в конец "
                        f"<b>подробного описания лота</b> на FunPay вручную (просто допишите его "
                        f"текстом, на покупателей это не повлияет), либо откройте лот и нажмите "
                        f"«🏷 Авто ID»."
                    )
                kb = InlineKeyboardMarkup(row_width=1)
                kb.add(InlineKeyboardButton("🗂 К списку лотов", callback_data="sf_mylots"))
                bot.edit_message_text(
                    f"✅ <b>Лот привязан!</b>\n\n"
                    f"📦 Лот #{info['lot_id']} → {type_label(lot['type'])} {svc['name']} — {lot['name']}\n\n"
                    f"{tag_block}",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data == "sf_notifs":
                def _notif_kb():
                    s = load_settings()
                    kb = InlineKeyboardMarkup(row_width=1)
                    flags = {
                        "notify_new_order": "🔔 Уведомление о новом заказе",
                        "notify_order_done": "✅ Уведомление о выполнении",
                        "notify_error":     "🔔 Уведомление об ошибке",
                        "notify_balance":   "💰 Баланс при новом заказе",
                        "auto_refund":      "♻️ Автовозврат при ошибке",
                        "start_message":    "🚀 Сообщение при запуске",
                    }
                    for key, label in flags.items():
                        icon = "🟢" if s.get(key) else "🔴"
                        kb.add(InlineKeyboardButton(f"{icon} {label}", callback_data=f"sf_tog_{key}"))
                    kb.add(InlineKeyboardButton("⬅️ Назад", callback_data="sf_features"))
                    return kb
                bot.edit_message_text("🔔 <b>Уведомления</b>", cid, mid,
                                      parse_mode="HTML", reply_markup=_notif_kb())

            elif data.startswith("sf_tog_"):
                key = data[7:]
                settings[key] = not settings.get(key, False)
                save_settings(settings)
                flags = {
                    "notify_new_order": "🔔 Уведомление о новом заказе",
                    "notify_order_done": "✅ Уведомление о выполнении",
                    "notify_error":     "🔔 Уведомление об ошибке",
                    "notify_balance":   "💰 Баланс при новом заказе",
                    "auto_refund":      "♻️ Автовозврат при ошибке",
                    "start_message":    "🚀 Сообщение при запуске",
                }
                kb2 = InlineKeyboardMarkup(row_width=1)
                for k, label in flags.items():
                    icon = "🟢" if settings.get(k) else "🔴"
                    kb2.add(InlineKeyboardButton(f"{icon} {label}", callback_data=f"sf_tog_{k}"))
                kb2.add(InlineKeyboardButton("⬅️ Назад", callback_data="sf_features"))
                bot.edit_message_reply_markup(cid, mid, reply_markup=kb2)

            elif data == "sf_templates":
                kb = InlineKeyboardMarkup(row_width=1)
                for key, label in TEMPLATE_LABELS.items():
                    kb.add(InlineKeyboardButton(label, callback_data=f"sf_tpl_{key}"))
                kb.add(InlineKeyboardButton("🔄 Сбросить все", callback_data="sf_tpl_reset_all"))
                kb.add(InlineKeyboardButton("⬅️ Назад", callback_data="sf_features"))
                bot.edit_message_text(
                    "✏️ <b>Тексты сообщений</b>\n\n"
                    "Выберите сообщение для редактирования.\n"
                    f"<i>Водяной знак <b>— SMMFlow</b> добавляется автоматически.</i>",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data.startswith("sf_tpl_") and not data.startswith("sf_tpl_reset"):
                tpl_key = data[7:]
                templates = load_templates()
                current = templates.get(tpl_key, DEFAULT_TEMPLATES.get(tpl_key, ""))
                label   = TEMPLATE_LABELS.get(tpl_key, tpl_key)

                _tmp[uid] = {"editing_tpl": tpl_key}
                tg.set_state(cid, mid, uid, STATE_EDIT_TPL)

                kb = InlineKeyboardMarkup(row_width=1)
                kb.add(InlineKeyboardButton("🔄 Сбросить к умолчанию", callback_data=f"sf_tpl_reset_{tpl_key}"))
                kb.add(InlineKeyboardButton("⬅️ Отмена", callback_data="sf_templates"))

                bot.edit_message_text(
                    f"✏️ <b>{label}</b>\n\n"
                    f"<b>Текущий текст:</b>\n"
                    f"<code>{current}</code>\n\n"
                    f"{TEMPLATE_VARS_HINT}\n\n"
                    f"Отправьте новый текст сообщения:",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data.startswith("sf_tpl_reset_"):
                key = data[len("sf_tpl_reset_"):]
                templates = load_templates()
                if key == "all":
                    save_templates({})
                    bot.answer_callback_query(call.id, "✅ Все тексты сброшены", show_alert=True)
                    call.data = "sf_templates"
                    on_callback(call)
                else:
                    templates[key] = DEFAULT_TEMPLATES.get(key, "")
                    save_templates(templates)
                    bot.answer_callback_query(call.id, "✅ Текст сброшен")
                    tg.clear_state(cid, uid)
                    _tmp.pop(uid, None)
                    call.data = "sf_templates"
                    on_callback(call)
                return

            elif data == "sf_balance":
                services = load_services()
                lines = ["💰 <b>Баланс</b>\n"]
                if not services:
                    lines.append("Аккаунты не подключены.")
                else:
                    for tag, svc in services.items():
                        bal = SmmPanelApi.get_balance(svc["key"], svc.get("url", TWIBOOST_API_URL))
                        status = "🟢" if svc.get("enabled", True) else "🔴"
                        if bal:
                            lines.append(f"{status} <b>{svc['name']}</b>: {format_balance_rub(bal)}")
                        else:
                            lines.append(f"{status} <b>{svc['name']}</b>: недоступен")
                rate = settings.get("usd_rub_rate", 95.0)
                lines.append(f"\n<i>Курс: 1 USD ≈ {rate:.2f} ₽</i>")
                kb = InlineKeyboardMarkup(row_width=1)
                kb.add(InlineKeyboardButton("💱 Изменить курс USD/RUB", callback_data="sf_setrate"))
                kb.add(InlineKeyboardButton("⬅️ Назад", callback_data="sf_features"))
                bot.edit_message_text("\n".join(lines), cid, mid,
                                      parse_mode="HTML", reply_markup=kb)

            elif data == "sf_setrate":
                tg.set_state(cid, mid, uid, STATE_SET_RATE)
                kb = InlineKeyboardMarkup()
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data="sf_balance"))
                cur = settings.get("usd_rub_rate", 95.0)
                bot.edit_message_text(
                    f"💱 <b>Курс USD/RUB</b>\n\n"
                    f"Сейчас: <b>{cur:.2f}</b>\n\n"
                    f"Отправьте новое значение курса:",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data == "sf_stats":
                s = load_stats()
                total   = s.get("total_orders", 0)
                done    = s.get("completed", 0)
                cancel  = s.get("cancelled", 0)
                partial = s.get("partial", 0)
                errors  = s.get("errors", 0)

                earned_today = stats_earned_for_range(1)
                profit_today = stats_profit_for_range(1)
                profit_week  = stats_profit_for_range(7)
                profit_month = stats_profit_for_range(30)
                earned_all   = stats_earned_for_range(None)
                profit_all   = stats_profit_for_range(None)

                by_type = s.get("by_type", {})
                top = sorted(by_type.items(), key=lambda x: x[1], reverse=True)[:3]
                top_lines = "\n".join(
                    f"  {type_label(t)} — <b>{cnt}</b> шт." for t, cnt in top
                ) or "  —"

                kb = InlineKeyboardMarkup(row_width=2)
                kb.add(
                    InlineKeyboardButton("📜 История заказов", callback_data="sf_history"),
                    InlineKeyboardButton("📤 Экспорт в CSV",    callback_data="sf_export_csv"),
                )
                kb.add(
                    InlineKeyboardButton("🔄 Обновить", callback_data="sf_stats"),
                    InlineKeyboardButton("🗑 Сбросить",  callback_data="sf_stats_reset"),
                )
                kb.add(InlineKeyboardButton("⬅️ Назад", callback_data="sf_main"))

                bot.edit_message_text(
                    f"📊 <b>Статистика SMMFlow</b>\n"
                    f"{_DIV}\n\n"
                    f"📅 <b>Сегодня</b>\n"
                    f"💰 Прибыль (валовая): <b>{format_price_rub(earned_today)} ₽</b>\n"
                    f"📈 Чистая прибыль: <b>{format_price_rub(profit_today)} ₽</b>\n\n"
                    f"🗓 <b>За неделю</b>\n"
                    f"📈 Чистая прибыль: <b>{format_price_rub(profit_week)} ₽</b>\n\n"
                    f"🗓 <b>За месяц</b>\n"
                    f"📈 Чистая прибыль: <b>{format_price_rub(profit_month)} ₽</b>\n\n"
                    f"♾ <b>За всё время</b>\n"
                    f"💰 Прибыль (валовая): <b>{format_price_rub(earned_all)} ₽</b>\n"
                    f"📈 Чистая прибыль: <b>{format_price_rub(profit_all)} ₽</b>\n\n"
                    f"{_DIV}\n"
                    f"🧾 Всего заказов: <b>{total}</b>\n"
                    f"✅ Выполнено: <b>{done}</b>\n"
                    f"⚠️ Частично: <b>{partial}</b>\n"
                    f"❌ Отменено: <b>{cancel}</b>\n"
                    f"🔴 Ошибок: <b>{errors}</b>\n\n"
                    f"🏆 <b>Топ услуг:</b>\n{top_lines}",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data == "sf_export_csv":
                s = load_stats()
                history = s.get("history", [])
                if not history:
                    bot.answer_callback_query(call.id, "История пуста — нечего экспортировать", show_alert=True)
                    return
                import csv, io
                buf = io.StringIO()
                writer = csv.writer(buf, delimiter=";")
                writer.writerow([
                    "Дата", "FunPay ID", "SMM ID", "Покупатель", "Тип",
                    "Название", "Статус", "Получено ₽", "Потрачено ₽", "Прибыль ₽"
                ])
                for h in history:
                    writer.writerow([
                        h.get("created_at", ""), h.get("funpay_id", ""), h.get("smm_id", ""),
                        h.get("buyer", ""), type_label(h.get("type", "")), h.get("label", ""),
                        h.get("status", ""), h.get("earned", 0), h.get("spent", 0), h.get("profit", 0),
                    ])
                csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
                fname = f"smmflow_history_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
                doc = io.BytesIO(csv_bytes)
                doc.name = fname
                bot.send_document(cid, doc, caption=f"📤 Экспорт истории заказов ({len(history)} шт.)")
                bot.answer_callback_query(call.id)

            elif data == "sf_stats_reset":
                save_stats({
                    "total_orders": 0, "completed": 0, "cancelled": 0,
                    "partial": 0, "errors": 0, "total_rub": 0.0,
                    "total_profit": 0.0, "by_type": {}, "daily": {},
                    "daily_earned": {}, "daily_profit": {}, "history": [],
                })
                bot.answer_callback_query(call.id, "✅ Статистика сброшена", show_alert=True)
                call.data = "sf_stats"
                on_callback(call)
                return

            elif data.startswith("sf_history"):
                s = load_stats()
                history = list(reversed(s.get("history", [])))
                PAGE_SIZE = 5

                page = 0
                if data.startswith("sf_history_p_"):
                    try:
                        page = int(data.rsplit("_", 1)[-1])
                    except Exception:
                        page = 0

                if not history:
                    kb = InlineKeyboardMarkup()
                    kb.add(InlineKeyboardButton("⬅️ Назад", callback_data="sf_stats"))
                    bot.edit_message_text("📜 <b>История заказов пуста.</b>",
                                         cid, mid, parse_mode="HTML", reply_markup=kb)
                    return

                total_pages = (len(history) - 1) // PAGE_SIZE + 1
                page = max(0, min(page, total_pages - 1))
                chunk = history[page * PAGE_SIZE: page * PAGE_SIZE + PAGE_SIZE]

                lines = [f"📜 <b>История заказов</b>", _DIV, ""]
                status_icons = {"completed": "✅", "cancelled": "❌", "partial": "⚠️", "pending": "🟡"}
                for h in chunk:
                    icon = status_icons.get(h.get("status", ""), "🟡")
                    label = h.get("label") or type_label(h.get("type", ""))
                    profit = h.get("profit", 0.0)
                    sign = "+" if profit >= 0 else ""
                    lines.append(
                        f"🆔 #{h.get('smm_id','—')} · {h.get('created_at','—')}\n"
                        f"📦 {label}\n"
                        f"💰 {format_price_rub(h.get('earned',0))} ₽ · "
                        f"📈 {sign}{format_price_rub(profit)} ₽ · {icon}\n"
                    )
                lines.append(_DIV)
                lines.append(f"Страница {page + 1}/{total_pages}")

                kb = InlineKeyboardMarkup(row_width=2)
                nav = []
                if page > 0:
                    nav.append(InlineKeyboardButton("⬅️ Пред.", callback_data=f"sf_history_p_{page - 1}"))
                if page < total_pages - 1:
                    nav.append(InlineKeyboardButton("След. ➡️", callback_data=f"sf_history_p_{page + 1}"))
                if nav:
                    kb.row(*nav)
                kb.add(InlineKeyboardButton("⬅️ Назад в статистику", callback_data="sf_stats"))

                bot.edit_message_text("\n".join(lines), cid, mid, parse_mode="HTML", reply_markup=kb)

            elif data == "sf_unconfirmed":
                bot.answer_callback_query(call.id, "⏳ Проверяю заказы, пришлю результат отдельным сообщением")

                def _run_unconfirmed_check():
                    report_ids, expected_profit = _verify_unconfirmed(cardinal)
                    kb2 = InlineKeyboardMarkup()
                    kb2.add(InlineKeyboardButton("🔄 Обновить", callback_data="sf_unconfirmed"))
                    kb2.add(InlineKeyboardButton("⬅️ Назад", callback_data="sf_main"))
                    if not report_ids:
                        bot.send_message(cid,
                            "✅ <b>Проверка завершена</b>\n\n"
                            "Выполненных, но не подтверждённых заказов нет.",
                            parse_mode="HTML", reply_markup=kb2
                        )
                        return
                    ids_text = " ".join(f"#{i}" for i in report_ids)
                    bot.send_message(cid,
                        f"✅ <b>Проверка завершена</b> ({len(report_ids)} шт.)\n\n"
                        f"<code>{ids_text}</code>\n\n"
                        f"💰 Ожидаемая прибыль: {format_price_rub(expected_profit)} ₽",
                        parse_mode="HTML", reply_markup=kb2
                    )

                threading.Thread(target=_run_unconfirmed_check, daemon=True).start()

            elif data == "sf_orders":
                active = load_active()
                if not active:
                    kb = InlineKeyboardMarkup()
                    kb.add(InlineKeyboardButton("⬅️ Назад", callback_data="sf_main"))
                    bot.edit_message_text("📋 <b>Активных заказов нет.</b>",
                                         cid, mid, parse_mode="HTML", reply_markup=kb)
                    return

                kb = InlineKeyboardMarkup(row_width=1)
                for smm_id in list(active.keys())[:15]:
                    entry = active[smm_id]
                    kb.add(InlineKeyboardButton(
                        f"#{smm_id} · {type_label(entry.get('svc_type',''))} · {entry.get('buyer','')}",
                        callback_data=f"sf_order_{smm_id}"
                    ))
                kb.add(InlineKeyboardButton("🔄 Обновить статусы", callback_data="sf_orders_refresh"))
                kb.add(InlineKeyboardButton("⬅️ Назад", callback_data="sf_main"))
                bot.edit_message_text(
                    f"📋 <b>Активные заказы</b> ({len(active)} шт.)\n"
                    f"<i>Нажми на заказ для управления</i>",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data == "sf_orders_refresh":
                active = load_active()
                if not active:
                    bot.answer_callback_query(call.id, "Заказов нет")
                    return
                bot.answer_callback_query(call.id, "⏳ Запрашиваю статусы...")
                by_key: Dict[Tuple[str, str], List[str]] = {}
                for smm_id, e in active.items():
                    by_key.setdefault((e["api_key"], e.get("api_url", TWIBOOST_API_URL)), []).append(smm_id)

                lines = ["📊 <b>Статусы заказов</b>\n"]
                for (api_key, api_url), ids in by_key.items():
                    statuses = SmmPanelApi.get_statuses(api_key, ids, api_url)
                    for smm_id in ids:
                        e   = active[smm_id]
                        res = statuses.get(smm_id, {})
                        if isinstance(res, str):
                            st_txt = res; icon = "❓"
                        else:
                            st_txt = res.get("status", "?"); icon = status_icon(st_txt)
                        buyer = e.get("buyer", "—")
                        lines.append(f"{icon} <code>#{smm_id}</code> {buyer} — {st_txt}")

                kb = InlineKeyboardMarkup()
                kb.add(InlineKeyboardButton("⬅️ Назад", callback_data="sf_orders"))
                bot.edit_message_text("\n".join(lines), cid, mid,
                                      parse_mode="HTML", reply_markup=kb)

            elif data.startswith("sf_order_"):
                smm_id = data[9:]
                active = load_active()
                entry  = active.get(smm_id)
                if not entry:
                    bot.answer_callback_query(call.id, "Заказ не найден")
                    return

                status = SmmPanelApi.get_status(entry["api_key"], smm_id, entry.get("api_url", TWIBOOST_API_URL))
                if status:
                    st      = status.get("status", "?")
                    remains = status.get("remains", "—")
                    charge  = status.get("charge", "—")
                    cur     = status.get("currency", "USD")
                else:
                    st = "—"; remains = "—"; charge = "—"; cur = "USD"

                icon = status_icon(st)
                kb = InlineKeyboardMarkup(row_width=2)
                kb.add(InlineKeyboardButton("♻️ Рефилл",  callback_data=f"sf_do_refill_{smm_id}"))
                kb.add(InlineKeyboardButton("🚫 Отменить", callback_data=f"sf_do_cancel_{smm_id}"))
                kb.add(InlineKeyboardButton("⬅️ Назад",   callback_data="sf_orders"))

                price_rub = entry.get("price_rub", "—")
                bot.edit_message_text(
                    f"📦 <b>Заказ #{smm_id}</b>\n\n"
                    f"👤 Покупатель: <code>{entry.get('buyer','—')}</code>\n"
                    f"🔌 Услуга: {type_label(entry.get('svc_type',''))} {entry.get('svc_name','')}\n"
                    f"🔢 Количество: <code>{entry.get('amount','—')}</code>\n"
                    f"🔗 Ссылка: {entry.get('link','—')}\n"
                    f"💵 Сумма FunPay: <code>{price_rub} ₽</code>\n"
                    f"{icon} Статус: <b>{st}</b>\n"
                    f"📉 Остаток: <code>{remains}</code>\n"
                    f"💸 Списано TwiBoost: <code>{charge} {cur}</code>\n"
                    f"📅 Создан: {entry.get('created_at','—')}",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data.startswith("sf_do_refill_"):
                smm_id = data[13:]
                active = load_active()
                entry  = active.get(smm_id)
                if not entry:
                    bot.answer_callback_query(call.id, "Заказ не найден", show_alert=True)
                    return
                ok = SmmPanelApi.refill(entry["api_key"], smm_id, entry.get("api_url", TWIBOOST_API_URL))
                bot.answer_callback_query(
                    call.id,
                    "♻️ Рефилл запрошен!" if ok else "⚠️ Рефилл недоступен",
                    show_alert=True
                )

            elif data.startswith("sf_do_cancel_"):
                smm_id = data[13:]
                active = load_active()
                entry  = active.get(smm_id)
                if not entry:
                    bot.answer_callback_query(call.id, "Заказ не найден", show_alert=True)
                    return
                ok = SmmPanelApi.cancel(entry["api_key"], smm_id, entry.get("api_url", TWIBOOST_API_URL))
                if ok:
                    active.pop(smm_id, None)
                    save_active(active)
                    bot.answer_callback_query(call.id, "✅ Заказ отменён", show_alert=True)
                    call.data = "sf_orders"
                    on_callback(call)
                    return
                else:
                    bot.answer_callback_query(call.id, "❌ Отмена недоступна", show_alert=True)

            elif data == "sf_about":
                kb = InlineKeyboardMarkup(row_width=1)
                kb.add(InlineKeyboardButton("⬅️ Назад", callback_data="sf_main"))
                bot.edit_message_text(
                    f"ℹ️ <b>SMM-Flow v{VERSION}</b>\n\n"
                    f"👤 <b>Разработчик:</b> {CREDITS}\n"
                    f"🔑 <b>UUID:</b> <code>{UUID}</code>\n\n"
                    f"📋 <b>Команды для покупателей (FunPay):</b>\n"
                    f"  <code>!статус</code> — статус последнего заказа\n"
                    f"  <code>!статус [ID]</code> — статус конкретного заказа\n"
                    f"  <code>!рефилл [ID]</code> — запрос рефилла\n\n"
                    f"⚙️ <b>Как работает плагин:</b>\n"
                    f"1. Продавец подключает аккаунт (TwiBoost/OptSMM/своя панель) и добавляет услуги\n"
                    f"2. В меню 🗂 Лоты добавляется ссылка на лот FunPay\n"
                    f"3. Плагин сам определяет категорию, ID и описание лота и привязывает его к выбранной услуге\n"
                    f"4. При новом заказе плагин сравнивает категорию/описание и находит нужную услугу\n"
                    f"5. Покупателю отправляется запрос ссылки для накрутки\n"
                    f"6. После подтверждения заказ создаётся у выбранного провайдера\n"
                    f"7. Плагин следит за статусом и уведомляет о выполнении\n\n"
                    f"🌐 <b>API:</b> TwiBoost (<code>{TWIBOOST_API_URL}</code>)",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

        except Exception as ex:
            logger.error(f"[SMMFlow] callback {data}: {ex}")
            try:
                bot.answer_callback_query(call.id, "⚠️ Ошибка, попробуйте снова")
            except Exception:
                pass
            return

        try:
            bot.answer_callback_query(call.id)
        except Exception:
            pass

    def on_text(message: tbtypes.Message):
        cid = message.chat.id
        uid = message.from_user.id
        txt = message.text.strip()

        state_data = tg.get_state(cid, uid)
        if not state_data or "state" not in state_data:
            return
        state = state_data["state"]

        try:
            _on_text_dispatch(cid, uid, txt, state, message)
        except Exception as ex:
            logger.error(f"[SMMFlow] on_text (state={state}): {ex}")
            logger.debug("TRACEBACK", exc_info=True)
            tg.clear_state(cid, uid)
            _tmp.pop(uid, None)
            try:
                bot.send_message(cid, f"⚠️ Произошла ошибка: <code>{ex}</code>\n\nПопробуйте ещё раз.",
                                  parse_mode="HTML")
            except Exception:
                pass

    def _on_text_dispatch(cid: int, uid: int, txt: str, state: str, message: tbtypes.Message):
        if state == STATE_ADD_URL:
            bot.delete_message(cid, message.message_id)
            url = txt.strip()
            if not url.startswith("http"):
                kb = InlineKeyboardMarkup()
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data="sf_lots"))
                bot.send_message(cid,
                    "⚠️ Похоже, это не ссылка. Отправьте полный адрес API (начиная с https://):",
                    parse_mode="HTML", reply_markup=kb
                )
                tg.set_state(cid, 0, uid, STATE_ADD_URL)
                return
            _tmp[uid]["url"] = url
            tg.set_state(cid, 0, uid, STATE_ADD_KEY)
            kb = InlineKeyboardMarkup()
            kb.add(InlineKeyboardButton("❌ Отмена", callback_data="sf_lots"))
            bot.send_message(cid,
                f"🔐 <b>Подключение панели</b>\n\n"
                f"URL: <code>{url}</code>\n\n"
                f"Теперь введите ваш <b>API KEY</b> для этой панели:",
                parse_mode="HTML", reply_markup=kb
            )

        elif state == STATE_ADD_KEY:
            bot.delete_message(cid, message.message_id)
            pid  = _tmp.get(uid, {}).get("provider", "twiboost")
            url  = _tmp.get(uid, {}).get("url", TWIBOOST_API_URL)
            pname = provider_label(pid)

            msg_w = bot.send_message(cid, f"⏳ Проверяю подключение к {pname}...")
            valid = SmmPanelApi.validate_key(txt, url)
            bot.delete_message(cid, msg_w.message_id)

            if not valid:
                kb = InlineKeyboardMarkup()
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data="sf_lots"))
                bot.send_message(cid,
                    f"❌ <b>Неверный API KEY.</b>\n\n"
                    f"Проверьте ключ в профиле {pname} и введите снова:",
                    parse_mode="HTML", reply_markup=kb
                )
                tg.set_state(cid, 0, uid, STATE_ADD_KEY)
                return

            bal = SmmPanelApi.get_balance(txt, url)
            bal_str = f"{bal[0]:.2f} {bal[1]}" if bal else "0.00 USD"

            _tmp[uid]["key"] = txt
            _tmp[uid]["currency"] = bal[1] if bal else "USD"
            tg.set_state(cid, 0, uid, STATE_ADD_PLATFORM)

            kb = InlineKeyboardMarkup()
            kb.add(InlineKeyboardButton("❌ Отмена", callback_data="sf_lots"))
            bot.send_message(cid,
                f"✅ <b>{pname} подключён!</b>\n"
                f"💰 Баланс: <code>{bal_str}</code>\n\n"
                f"📝 Введите <b>название</b> для этого аккаунта\n"
                f"<i>Пример: {pname} Main, TG-аккаунт и т.д.</i>",
                parse_mode="HTML", reply_markup=kb
            )

        elif state == STATE_ADD_PLATFORM:
            bot.delete_message(cid, message.message_id)
            name = txt
            key  = _tmp[uid].get("key", "")
            pid  = _tmp[uid].get("provider", "twiboost")
            url  = _tmp[uid].get("url", TWIBOOST_API_URL)
            tag  = gen_tag(name)

            services = load_services()
            services[tag] = {
                "name": name,
                "key":  key,
                "provider": pid,
                "url":  url,
                "site": PROVIDERS.get(pid, {}).get("site") or site_from_url(url),
                "tag":  tag,
                "lots": [],
                "enabled": True,
                "min_balance": 0,
                "currency": _tmp[uid].get("currency", "USD"),
            }
            save_services(services)
            _tmp.pop(uid, None)
            tg.clear_state(cid, uid)

            bot.send_message(cid,
                f"🎉 <b>Аккаунт «{name}» сохранён!</b>\n\n"
                f"Теперь добавьте услуги через меню <b>📦 Услуги → {name}</b>, "
                f"а затем привяжите к ним ваши лоты FunPay через меню <b>🗂 Лоты</b>.",
                parse_mode="HTML"
            )

        elif state == STATE_SET_RATE:
            bot.delete_message(cid, message.message_id)
            val_txt = txt.replace(",", ".").strip()
            try:
                val = float(val_txt)
                if val <= 0:
                    raise ValueError
            except Exception:
                kb = InlineKeyboardMarkup()
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data="sf_balance"))
                bot.send_message(cid, "⚠️ Введите число, например 95", parse_mode="HTML", reply_markup=kb)
                return

            settings = load_settings()
            settings["usd_rub_rate"] = val
            save_settings(settings)
            tg.clear_state(cid, uid)

            kb = InlineKeyboardMarkup()
            kb.add(InlineKeyboardButton("⬅️ К балансу", callback_data="sf_balance"))
            bot.send_message(cid, f"✅ Курс обновлён: <b>1 USD ≈ {val:.2f} ₽</b>", parse_mode="HTML", reply_markup=kb)

        elif state == STATE_SET_MIN_BAL:
            bot.delete_message(cid, message.message_id)
            tag = _tmp.get(uid, {}).get("tag", "")
            services = load_services()
            svc = services.get(tag)
            if not svc:
                tg.clear_state(cid, uid)
                bot.send_message(cid, "❌ Аккаунт не найден.")
                return

            val_txt = txt.replace(",", ".").strip()
            try:
                val = max(0.0, float(val_txt))
            except Exception:
                kb = InlineKeyboardMarkup()
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data=f"sf_svc_{tag}"))
                bot.send_message(cid, "⚠️ Введите число, например 500", parse_mode="HTML", reply_markup=kb)
                return

            svc["min_balance"] = val
            save_services(services)
            _tmp.pop(uid, None)
            tg.clear_state(cid, uid)

            kb = InlineKeyboardMarkup()
            kb.add(InlineKeyboardButton("⬅️ К аккаунту", callback_data=f"sf_svc_{tag}"))
            txt_out = (
                f"✅ Минимальный баланс установлен: <b>{val:.2f} ₽</b>"
                if val > 0 else
                "✅ Проверка минимального баланса отключена."
            )
            bot.send_message(cid, txt_out, parse_mode="HTML", reply_markup=kb)

        elif state == STATE_SET_MAX_ORDER:
            bot.delete_message(cid, message.message_id)
            cache = _tmp.get(uid, {})
            tag, idx = cache.get("tag"), cache.get("idx")
            services = load_services()
            svc = services.get(tag) if tag else None
            if not svc or idx is None or idx >= len(svc.get("lots", [])):
                tg.clear_state(cid, uid)
                bot.send_message(cid, "❌ Услуга не найдена.")
                return

            try:
                val = int(txt.strip())
                if val < 0:
                    raise ValueError
            except Exception:
                kb = InlineKeyboardMarkup()
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data=f"sf_lot_{tag}_{idx}"))
                bot.send_message(cid, "⚠️ Введите целое число, например 1000", parse_mode="HTML", reply_markup=kb)
                return

            svc["lots"][idx]["max_order"] = val if val > 0 else None
            save_services(services)
            _tmp.pop(uid, None)
            tg.clear_state(cid, uid)

            kb = InlineKeyboardMarkup()
            kb.add(InlineKeyboardButton("⬅️ К услуге", callback_data=f"sf_lot_{tag}_{idx}"))
            txt_out = f"✅ Максимальный заказ: <b>{val}</b>" if val > 0 else "✅ Лимит TwiBoost восстановлен по умолчанию."
            bot.send_message(cid, txt_out, parse_mode="HTML", reply_markup=kb)

        elif state == STATE_WAIT_SVC_URL:
            bot.delete_message(cid, message.message_id)
            tag = _tmp.get(uid, {}).get("tag", "")
            svc_data = load_services().get(tag)
            if not svc_data:
                tg.clear_state(cid, uid)
                bot.send_message(cid, "❌ Аккаунт не найден.")
                return
            site = svc_data.get("site") or site_from_url(svc_data.get("url", "")) or "панели"

            svc_id = None
            cleaned = txt.strip()
            m = re.search(r"/(\d+)(?:[/?#].*)?$", cleaned)
            if m:
                svc_id = int(m.group(1))
            elif cleaned.isdigit():
                svc_id = int(cleaned)
            else:
                nums = re.findall(r"\d+", cleaned)
                if nums:
                    svc_id = int(nums[-1])

            if svc_id is None:
                kb = InlineKeyboardMarkup()
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data=f"sf_svc_{tag}"))
                bot.send_message(cid,
                    f"⚠️ Не удалось распознать ссылку или номер услуги.\n\n"
                    f"Пришлите ссылку на услугу в панели <b>{site}</b>\n"
                    f"(в конце ссылки должен быть номер услуги)\n"
                    f"либо просто пришлите сам числовой ID услуги.",
                    parse_mode="HTML", reply_markup=kb
                )
                return

            msg_w = bot.send_message(cid, "⏳ Получаю данные об услуге...")
            tb_services = SmmPanelApi.get_services(svc_data["key"], svc_data.get("url", TWIBOOST_API_URL))
            bot.delete_message(cid, msg_w.message_id)

            s = next((x for x in tb_services if int(x.get("service", -1)) == svc_id), None)
            if not s:
                kb = InlineKeyboardMarkup()
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data=f"sf_svc_{tag}"))
                bot.send_message(cid,
                    f"❌ Услуга <code>#{svc_id}</code> не найдена в панели «{svc_data.get('name','')}».\n"
                    f"Проверьте ссылку/ID и попробуйте снова.",
                    parse_mode="HTML", reply_markup=kb
                )
                return

            tg.clear_state(cid, uid)
            _tmp[uid] = {"tag": tag, "picked_svc": s}

            refill_txt = "✅" if s.get("refill") else "❌"
            cancel_txt = "✅" if s.get("cancel") else "❌"

            kb = InlineKeyboardMarkup(row_width=2)
            kb.add(
                InlineKeyboardButton("✅ Далее — выбрать категорию", callback_data=f"sf_confirm_lot_{tag}_{svc_id}"),
                InlineKeyboardButton("❌ Отмена", callback_data=f"sf_svc_{tag}"),
            )
            bot.send_message(cid,
                f"📦 <b>{s['name']}</b>\n\n"
                f"📉 Мин. заказ: <b>{s['min']}</b>\n"
                f"📈 Макс. заказ: <b>{s['max']}</b>\n"
                f"💰 Цена за шт.: <b>{rate_rub_per_one(str(s['rate']), svc_data.get('currency', 'USD'))} ₽</b>\n"
                f"♻️ Рефилл: {refill_txt}   🚫 Отмена: {cancel_txt}\n\n"
                f"<i>{s.get('category', '')}</i>",
                parse_mode="HTML", reply_markup=kb
            )

        elif state == STATE_WAIT_CUSTOM_TYPE:
            bot.delete_message(cid, message.message_id)
            cache = _tmp.get(uid, {})
            s   = cache.get("picked_svc")
            tag = cache.get("tag")
            svc_id = cache.get("svc_id")
            if not s or not tag:
                bot.send_message(cid, "❌ Сессия истекла, начните заново через меню 📦 Услуги.")
                return

            label = txt.strip()
            if not label:
                kb = InlineKeyboardMarkup()
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data=f"sf_svc_{tag}"))
                bot.send_message(cid, "⚠️ Название не может быть пустым. Пришлите ещё раз:", reply_markup=kb)
                return

            chosen_type = register_custom_type(label)
            tg.clear_state(cid, uid)

            kb = InlineKeyboardMarkup(row_width=2)
            kb.add(
                InlineKeyboardButton("✅ Да, нужен номер", callback_data=f"sf_saveans_{tag}_{svc_id}_{chosen_type}_yes"),
                InlineKeyboardButton("➖ Нет, не нужен",   callback_data=f"sf_saveans_{tag}_{svc_id}_{chosen_type}_no"),
            )
            kb.add(InlineKeyboardButton("❌ Отмена", callback_data=f"sf_svc_{tag}"))
            bot.send_message(cid,
                f"🔢 <b>Нужен ли номер варианта ответа?</b>\n\n"
                f"<i>{s['name']}</i>\n\n"
                f"Некоторым услугам (например, «Опросы» / голосования) сервис накрутки\n"
                f"требует передать номер варианта, за который голосовать.\n\n"
                f"Если для этой услуги это не нужно — выбирайте «Нет».",
                parse_mode="HTML", reply_markup=kb
            )

        elif state == STATE_EDIT_TPL:
            bot.delete_message(cid, message.message_id)
            tpl_key = _tmp.get(uid, {}).get("editing_tpl", "")
            if not tpl_key:
                tg.clear_state(cid, uid)
                return

            templates = load_templates()
            templates[tpl_key] = txt
            save_templates(templates)
            _tmp.pop(uid, None)
            tg.clear_state(cid, uid)

            label = TEMPLATE_LABELS.get(tpl_key, tpl_key)
            kb = InlineKeyboardMarkup()
            kb.add(InlineKeyboardButton("⬅️ К списку", callback_data="sf_templates"))
            bot.send_message(cid,
                f"✅ <b>Текст «{label}» обновлён!</b>\n\n"
                f"<b>Новый текст:</b>\n<code>{txt}</code>",
                parse_mode="HTML", reply_markup=kb
            )

        elif state == STATE_WAIT_LOT_LINK:
            bot.delete_message(cid, message.message_id)
            tg.clear_state(cid, uid)

            lot_id = extract_lot_id(txt)
            if not lot_id:
                kb = InlineKeyboardMarkup()
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data="sf_mylots"))
                bot.send_message(cid,
                    "⚠️ Не удалось распознать ссылку на лот.\n\n"
                    "Пришлите ссылку на ваш лот с FunPay.",
                    parse_mode="HTML", reply_markup=kb
                )
                return

            msg_w = bot.send_message(cid, "⏳ Анализирую лот...")
            info = fetch_lot_info(cardinal, lot_id)
            bot.delete_message(cid, msg_w.message_id)

            if not info:
                kb = InlineKeyboardMarkup()
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data="sf_mylots"))
                bot.send_message(cid,
                    f"❌ Не удалось получить данные лота <code>{lot_id}</code>.\n"
                    f"Проверьте ссылку и убедитесь, что это ваш лот.",
                    parse_mode="HTML", reply_markup=kb
                )
                return

            services = load_services()
            if not services:
                bot.send_message(cid,
                    "⚠️ Сначала подключите аккаунт и добавьте хотя бы одну услугу "
                    "через меню <b>📦 Услуги</b>.",
                    parse_mode="HTML"
                )
                return

            _tmp[uid] = {"new_lot": info}

            total_svc_lots = sum(len(svc.get("lots", [])) for svc in services.values())
            kb = InlineKeyboardMarkup(row_width=1)
            if total_svc_lots <= 6:
                for tag, svc in services.items():
                    for i, lot in enumerate(svc.get("lots", [])):
                        kb.add(InlineKeyboardButton(
                            f"{type_label(lot['type'])} {svc['name']} — {lot['name'][:25]}",
                            callback_data=f"sf_picklotsvc_{tag}_{i}"
                        ))
            else:
                platforms: Dict[str, int] = {}
                for svc in services.values():
                    for lot in svc.get("lots", []):
                        p = extract_platform(lot.get("category", "")) or lot.get("platform", "Другое")
                        platforms[p] = platforms.get(p, 0) + 1
                for p, cnt in sorted(platforms.items()):
                    kb.add(InlineKeyboardButton(
                        f"📂 {p} ({cnt})",
                        callback_data=f"sf_pickplat_{slugify_platform(p)}"
                    ))
            kb.add(InlineKeyboardButton("❌ Отмена", callback_data="sf_mylots"))

            cat_txt = info["subcategory_name"] or f"ID {info['subcategory_id']}"
            bot.send_message(cid,
                f"📦 <b>Лот #{info['lot_id']}</b>\n\n"
                f"🗂 Категория: <i>{cat_txt}</i>\n"
                f"📝 Название: <code>{info['short_description'] or '—'}</code>\n"
                f"📄 Описание: <code>{(info['description'] or '—')[:150]}</code>\n\n"
                f"Выберите услугу, к которой привязать этот лот:",
                parse_mode="HTML", reply_markup=kb
            )

    all_callbacks = [
        "sf_main", "sf_lots", "sf_notifs", "sf_balance", "sf_about",
        "sf_add_svc", "sf_orders", "sf_orders_refresh", "sf_unconfirmed", "sf_features",
        "sf_templates", "sf_stats", "sf_stats_reset", "sf_tpl_reset_all", "sf_export_csv",
        "sf_mylots", "sf_addlot", "sf_setrate", "sf_lots_enable_all", "sf_lots_disable_all",
    ]

    tg.cbq_handler(on_callback, lambda c: (
        c.data in all_callbacks or
        c.data.startswith("sf_svc_") or
        c.data.startswith("sf_provider_") or
        c.data.startswith("sf_togmanual_") or
        c.data.startswith("sf_del_svc_") or
        c.data.startswith("sf_add_lot_") or
        c.data.startswith("sf_lot_") or
        c.data.startswith("sf_del_lot_") or
        c.data.startswith("sf_confirm_lot_") or
        c.data.startswith("sf_savesvc_") or
        c.data.startswith("sf_saveans_") or
        c.data.startswith("sf_savecc_") or
        c.data.startswith("sf_tpl_") or
        c.data.startswith("sf_tog_") or
        c.data.startswith("sf_order_") or
        c.data.startswith("sf_history") or
        c.data.startswith("sf_do_refill_") or
        c.data.startswith("sf_do_cancel_") or
        c.data.startswith("sf_viewlot_") or
        c.data.startswith("sf_dellot_") or
        c.data.startswith("sf_togglelot_") or
        c.data.startswith("sf_regentag_") or
        c.data.startswith("sf_picklotsvc_") or
        c.data.startswith("sf_setminbal_") or
        c.data.startswith("sf_setmaxorder_") or
        c.data.startswith("sf_stdcat_") or
        c.data.startswith("sf_customcat_") or
        c.data.startswith("sf_svcplat_") or
        c.data.startswith("sf_svctype_") or
        c.data.startswith("sf_myplat_") or
        c.data.startswith("sf_mytype_") or
        c.data.startswith("sf_pickplat_") or
        c.data.startswith("sf_picktype_") or
        c.data == "sf_addlot_pick" or
        c.data.startswith("sf_watchoff_") or
        c.data.startswith("sf_watchoffyes_") or
        c.data.startswith("sf_watchoffno_") or
        c.data.startswith("sf_watchack_")
    ))

    tg.msg_handler(on_text, func=lambda m: (
        tg.check_state(m.chat.id, m.from_user.id, STATE_ADD_KEY) or
        tg.check_state(m.chat.id, m.from_user.id, STATE_ADD_URL) or
        tg.check_state(m.chat.id, m.from_user.id, STATE_ADD_PLATFORM) or
        tg.check_state(m.chat.id, m.from_user.id, STATE_WAIT_LOT_LINK) or
        tg.check_state(m.chat.id, m.from_user.id, STATE_WAIT_SVC_URL) or
        tg.check_state(m.chat.id, m.from_user.id, STATE_WAIT_CUSTOM_TYPE) or
        tg.check_state(m.chat.id, m.from_user.id, STATE_EDIT_TPL) or
        tg.check_state(m.chat.id, m.from_user.id, STATE_SET_MIN_BAL) or
        tg.check_state(m.chat.id, m.from_user.id, STATE_SET_MAX_ORDER) or
        tg.check_state(m.chat.id, m.from_user.id, STATE_SET_RATE)
    ))

    tg.msg_handler(cmd_smmflow, commands=["smmflow"])

    cardinal.add_telegram_commands(UUID, [
        ("smmflow", f"Открыть меню {NAME}", True),
    ])

def _lots_for_svc(tag: str, idx: int) -> List[str]:
    lots = load_lots()
    return [lid for lid, e in lots.items() if e.get("svc_tag") == tag and e.get("svc_idx") == idx]

def _service_watch_checker(cardinal: Cardinal) -> None:
    while True:
        try:
            services = load_services()
            changed = False
            for tag, svc in services.items():
                lots = svc.get("lots", [])
                if not lots:
                    continue
                try:
                    remote = SmmPanelApi.get_services(svc["key"], svc.get("url", TWIBOOST_API_URL))
                except Exception:
                    remote = None
                if not remote:
                    continue
                remote_map = {}
                for r in remote:
                    try:
                        remote_map[int(r.get("service", -1))] = r
                    except Exception:
                        continue
                for idx, lot in enumerate(lots):
                    if lot.get("chk_muted"):
                        continue
                    try:
                        sid = int(lot.get("service_id"))
                    except Exception:
                        continue
                    r = remote_map.get(sid)
                    issues = []
                    detail_lines = []
                    if r is None:
                        issues.append("Пропала услуга")
                    else:
                        cur_rate = str(r.get("rate", "")).strip()
                        base_rate = str(lot.get("chk_rate", lot.get("rate", ""))).strip()
                        rate_changed = False
                        if cur_rate and base_rate:
                            try:

                                rate_changed = abs(float(cur_rate) - float(base_rate)) > 1e-9
                            except (ValueError, TypeError):

                                rate_changed = cur_rate != base_rate
                        if rate_changed:
                            issues.append("Цена")
                            try:
                                cur_price_rub = rate_rub_per_one(cur_rate, svc.get("currency", "USD"))
                                base_price_rub = rate_rub_per_one(base_rate, svc.get("currency", "USD"))
                                detail_lines.append(
                                    f"  💰 Цена: было <b>{base_price_rub} ₽</b> → стало <b>{cur_price_rub} ₽</b>"
                                )
                            except Exception:
                                detail_lines.append(f"  💰 Цена: было <b>{base_rate}</b> → стало <b>{cur_rate}</b>")
                        cur_name = str(r.get("name", "")).strip()
                        base_name = str(lot.get("chk_name", lot.get("name", ""))).strip()
                        if cur_name and base_name and cur_name != base_name:
                            issues.append("Название")
                            detail_lines.append(f"  📝 Название: было «{base_name}» → стало «{cur_name}»")
                        cur_min = r.get("min")
                        cur_max = r.get("max")
                        base_min = lot.get("chk_min", lot.get("min"))
                        base_max = lot.get("chk_max", lot.get("max"))
                        if cur_min is not None and base_min is not None and str(cur_min) != str(base_min):
                            issues.append("Лимиты")
                            detail_lines.append(f"  📉 Мин. заказ: было <b>{base_min}</b> → стало <b>{cur_min}</b>")
                        elif cur_max is not None and base_max is not None and str(cur_max) != str(base_max):
                            issues.append("Лимиты")
                            detail_lines.append(f"  📈 Макс. заказ: было <b>{base_max}</b> → стало <b>{cur_max}</b>")
                    if not issues:
                        continue

                    if r is None:
                        bound = _lots_for_svc(tag, idx)
                        disabled_now = []
                        for lid in bound:
                            cur_active = get_funpay_lot_active(cardinal, lid)
                            if cur_active is True:
                                if toggle_funpay_lot(cardinal, lid, False):
                                    disabled_now.append(lid)
                        _notify_tg(cardinal,
                            f"🔴 Услуга пропала у провайдера\n\n"
                            f"🔌 Аккаунт: «{svc.get('name','')}»\n"
                            f"📦 Услуга: {lot.get('name','')}\n"
                            f"Автоматически выключено лотов на FunPay: {len(disabled_now)} из {len(bound)}."
                        )
                        lot["chk_missing"] = True
                        changed = True
                        continue

                    bound = _lots_for_svc(tag, idx)
                    kb = InlineKeyboardMarkup(row_width=1)
                    kb.add(InlineKeyboardButton(
                        "🔴 Выключить лоты по этой услуге",
                        callback_data=f"sf_watchoff_{tag}_{idx}"
                    ))
                    kb.add(InlineKeyboardButton(
                        "✅ Ок, ничего не делать",
                        callback_data=f"sf_watchack_{tag}_{idx}"
                    ))
                    details_txt = "\n" + "\n".join(detail_lines) + "\n" if detail_lines else ""
                    _notify_tg(cardinal,
                        f"⚠️ SMM-панель изменила услугу\n\n"
                        f"🔌 Аккаунт: «{svc.get('name','')}»\n"
                        f"📦 Услуга: {lot.get('name','')}\n"
                        f"🔧 Что изменилось: {', '.join(issues)}\n"
                        f"{details_txt}\n"
                        f"Кнопка ниже отключит все привязанные к этой услуге лоты FunPay "
                        f"({len(bound)} шт.), чтобы не принимать заказы по устаревшим условиям, "
                        f"пока вы не проверите вручную.",
                        keyboard=kb
                    )

                    lot["chk_rate"] = r.get("rate", lot.get("chk_rate"))
                    lot["chk_name"] = r.get("name", lot.get("chk_name"))
                    lot["chk_min"] = r.get("min", lot.get("chk_min"))
                    lot["chk_max"] = r.get("max", lot.get("chk_max"))
                    lot["chk_missing"] = False
                    changed = True
            if changed:
                save_services(services)
        except Exception as ex:
            logger.error(f"[SMMFlow] service_watch_checker: {ex}")
        time.sleep(1800)

def _balance_checker(cardinal: Cardinal) -> None:
    while True:
        try:
            services = load_services()
            changed = False
            for tag, svc in services.items():
                threshold = float(svc.get("min_balance") or 0)
                if threshold <= 0:
                    continue
                bal = SmmPanelApi.get_balance(svc["key"], svc.get("url", TWIBOOST_API_URL))
                if not bal:
                    continue
                balance_val = bal[0] if str(bal[1]).upper() in ("RUB", "RUR", "₽") else usd_to_rub(bal[0])
                bal_disp = f"{balance_val:.2f} ₽"
                was_enabled = svc.get("enabled", True)

                if balance_val < threshold and was_enabled:
                    svc["enabled"] = False
                    changed = True

                    lots = load_lots()
                    my_lot_ids = [lid for lid, e in lots.items() if e.get("svc_tag") == tag]
                    disabled_now = []
                    for lid in my_lot_ids:
                        cur_active = get_funpay_lot_active(cardinal, lid)
                        if cur_active is True:
                            if toggle_funpay_lot(cardinal, lid, False):
                                disabled_now.append(lid)
                    svc["_auto_disabled_lots"] = disabled_now

                    _notify_tg(cardinal,
                        f"🔴 Аккаунт «{svc['name']}» отключён\n"
                        f"Баланс {bal_disp} ниже установленного лимита {threshold:.2f} ₽.\n"
                        f"Выключено лотов на FunPay: {len(disabled_now)} из {len(my_lot_ids)}."
                    )

                elif balance_val >= threshold and not was_enabled:
                    svc["enabled"] = True
                    changed = True

                    restored = []
                    for lid in svc.get("_auto_disabled_lots", []):
                        if toggle_funpay_lot(cardinal, lid, True):
                            restored.append(lid)
                    svc["_auto_disabled_lots"] = []

                    _notify_tg(cardinal,
                        f"🟢 Аккаунт «{svc['name']}» снова включён\n"
                        f"Баланс {bal_disp} восстановлен выше лимита {threshold:.2f} ₽.\n"
                        f"Включено обратно лотов на FunPay: {len(restored)}."
                    )

            if changed:
                save_services(services)
        except Exception as ex:
            logger.error(f"[SMMFlow] balance_checker: {ex}")
        time.sleep(300)

def _pending_checker(cardinal: Cardinal) -> None:
    while True:
        try:
            pending = load_pending()
            if not pending:
                time.sleep(180)
                continue

            still_valid = []
            removed_any = False

            for entry in pending:
                funpay_id = entry.get("funpay_id")
                state = _funpay_order_state(cardinal, funpay_id)
                if state is False:
                    removed_any = True
                    chat_id = entry.get("chat_id")
                    if chat_id in pending_confirmations:
                        pending_confirmations.pop(chat_id, None)
                    settings = load_settings()
                    if settings.get("notify_error"):
                        _notify_tg(cardinal,
                            f"ℹ️ Заказ #{funpay_id} убран из очереди на выполнение\n"
                            f"👤 Покупатель: <code>{entry.get('buyer','')}</code>\n"
                            f"Причина: заказ уже отменён/возвращён на FunPay."
                        )
                    logger.info(f"[SMMFlow] pending_checker: заказ #{funpay_id} удалён из ожидания (уже не оплачен)")
                else:
                    still_valid.append(entry)

            if removed_any:
                save_pending(still_valid)

        except Exception as ex:
            logger.error(f"[SMMFlow] pending_checker: {ex}")

        time.sleep(180)

def checkbox(cardinal: Cardinal):
    threading.Thread(target=_order_checker, args=[cardinal], daemon=True).start()
    threading.Thread(target=_balance_checker, args=[cardinal], daemon=True).start()
    threading.Thread(target=_pending_checker, args=[cardinal], daemon=True).start()
    threading.Thread(target=_service_watch_checker, args=[cardinal], daemon=True).start()

BIND_TO_PRE_INIT    = [init_commands]
BIND_TO_POST_INIT   = [checkbox]
BIND_TO_NEW_ORDER   = [bind_to_new_order]
BIND_TO_ORDER_STATUS_CHANGED = [bind_to_order_status_changed]
BIND_TO_NEW_MESSAGE = [bind_to_new_message]
BIND_TO_DELETE      = None
