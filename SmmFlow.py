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
from typing import TYPE_CHECKING, Optional, List, Dict, Tuple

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
VERSION     = "1.0.0"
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

DEFAULT_SETTINGS = {
    "notify_new_order": True,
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
        "👤 $service × $quantity\n"
        "👤 $buyer\n\n"
        "📎 Пришлите ссылку на объект накрутки\n"
        "(страница, пост, канал и т.д.)"
    ),
    "ask_answer": (
        "🔢 Укажите номер варианта ответа\n\n"
        "Эта услуга — опрос/голосование, и сервису накрутки нужно знать,\n"
        "за какой именно вариант голосовать.\n\n"
        "Пришлите цифрой номер варианта (например: 1)"
    ),
    "ask_confirm": (
        "📋 Детали заказа\n"
        f"{_DIV}\n"
        "Тип: $service\n"
        "Количество: $quantity шт.\n"
        "Ссылка: $link\n"
        "Заказ: #$funpay_id\n"
        f"{_DIV}\n\n"
        "Всё верно? Отправьте !да для запуска\n"
        "или !нет для отмены и возврата средств."
    ),
    "order_created": (
        "▶️ Заказ #$order_id запущен\n"
        "👤 $service × $quantity\n"
        "👤 $buyer · 🔗 $link\n\n"
        "📊 Статус: !статус $order_id$refill_line\n"
        "⏳ Выполнение — от пары минут до 48 часов."
    ),
    "order_done": (
        "✅ Заказ #$order_id выполнен\n"
        "👤 $service × $quantity\n"
        "👤 $buyer\n\n"
        "Пожалуйста, подтвердите получение на FunPay 🙏"
    ),
    "order_partial": (
        "⚠️ Заказ выполнен частично\n"
        f"{_DIV}\n"
        "Тип: $service\n"
        "Id: $order_id\n"
        "Заказ: #$funpay_id\n"
        "Остаток: $remains\n"
        f"{_DIV}\n\n"
        "Для повтора: !рефилл $order_id\n"
        f"{_DIV}\n"
        "SMMFlow"
    ),
    "order_cancelled": (
        "❌ Заказ отменён сервисом\n"
        f"{_DIV}\n"
        "Id: $order_id\n"
        "Заказ: #$funpay_id\n"
        f"{_DIV}\n\n"
        "Средства будут возвращены.\n"
        f"{_DIV}\n"
        "SMMFlow"
    ),
    "order_error": (
        "❌ Не удалось создать заказ\n"
        f"{_DIV}\n"
        "Заказ: #$funpay_id\n"
        f"{_DIV}\n\n"
        "Обратитесь к продавцу — средства будут возвращены.\n"
        f"{_DIV}\n"
        "SMMFlow"
    ),
    "wait_confirm": (
        "⚪️ Для подтверждения отправьте !да\n"
        "Для отмены и возврата средств — !нет\n"
        "Или пришлите другую ссылку.\n"
        f"{_DIV}\n"
        "SMMFlow"
    ),
    "refill_ok": (
        "♻️ Рефилл запрошен\n"
        f"{_DIV}\n"
        "Id: $order_id\n"
        f"{_DIV}\n\n"
        "Запрос отправлен, ожидайте выполнения.\n"
        f"{_DIV}\n"
        "SMMFlow"
    ),
    "refill_fail": (
        "⚠️ Рефилл недоступен\n"
        f"{_DIV}\n"
        "Id: $order_id\n"
        f"{_DIV}\n\n"
        "Для этого заказа рефилл сейчас невозможен.\n"
        f"{_DIV}\n"
        "SMMFlow"
    ),
    "refill_unsupported": (
        "ℹ️ Рефилл не предусмотрен\n"
        f"{_DIV}\n"
        "Тип: $service\n"
        "Id: $order_id\n"
        f"{_DIV}\n\n"
        "Для этого вида услуги сервис накрутки не даёт гарантию\n"
        "и не поддерживает рефилл — это особенность самой услуги,\n"
        "а не ошибка. Попробовать позже смысла нет.\n"
        f"{_DIV}\n"
        "SMMFlow"
    ),
    "status_reply": (
        "📊 Статус заказа\n"
        f"{_DIV}\n"
        "Тип: $service\n"
        "Количество: $quantity шт.\n"
        "Id: $order_id\n"
        "Заказ: #$funpay_id\n"
        "Статус: $status\n"
        "Остаток: $remains\n"
        f"{_DIV}\n"
        "SMMFlow"
    ),
    "order_cancelled_buyer": (
        "❌ Заказ отменён\n"
        f"{_DIV}\n"
        "Заказ: #$funpay_id\n"
        f"{_DIV}\n\n"
        "Средства будут возвращены в течение нескольких минут.\n"
        f"{_DIV}\n"
        "SMMFlow"
    ),
}

TEMPLATE_LABELS = {
    "ask_link":            "📎 Запрос ссылки",
    "ask_answer":          "🔢 Запрос номера ответа (опросы)",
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

def type_label(t: str) -> str:
    m = TYPE_META.get(t)
    if not m:
        m = load_settings().get("custom_types", {}).get(t, {})
    return f"{m.get('emoji','🏷')} {m.get('ru', t)}"

def register_custom_type(label: str) -> str:
    """Сохраняет пользовательскую категорию и возвращает её ключ (slug)."""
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
    """Лоты FunPay, привязанные к услугам. Ключ — lot_id (ID лота на FunPay)."""
    return _read(LOTS_FILE, {})

def save_lots(data: dict) -> None:
    _write(LOTS_FILE, data)

def load_pending() -> list:
    return _read(PENDING_FILE, [])

def save_pending(data: list) -> None:
    _write(PENDING_FILE, data)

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

def load_stats() -> dict:
    return _read(STATS_FILE, {
        "total_orders": 0,
        "completed":    0,
        "cancelled":    0,
        "partial":      0,
        "errors":       0,
        "total_rub":    0.0,
        "by_type":      {},
        "daily":        {},
    })

def save_stats(data: dict) -> None:
    _write(STATS_FILE, data)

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
    """Достаёт ID лота из ссылки на FunPay."""
    m = re.search(r"[?&]id=(\d+)", text)
    if m:
        return m.group(1)
    m = re.search(r"funpay\.com/lots/(\d+)", text)
    if m:
        return m.group(1)
    m = re.search(r"(\d{5,})", text)
    return m.group(1) if m else None

def fetch_lot_info(c: Cardinal, lot_id: str) -> Optional[dict]:
    """Получает категорию, описание и краткое описание (название) лота через FunPayAPI."""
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
    """Реально включает/выключает лот на FunPay (меняет active в карточке лота).
    Старая версия плагина только флипала внутренний флаг 'enabled' в lots.json,
    из-за чего лот оставался виден и доступен для покупки на FunPay даже
    после 'выключения' в SMM-Flow."""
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
    """Возвращает текущий статус лота (активен/неактивен) на FunPay, либо None если не удалось получить."""
    try:
        lf = c.account.get_lot_fields(int(lot_id))
        return bool(lf.active)
    except Exception as e:
        logger.debug(f"[SMMFlow] не удалось получить статус лота #{lot_id}: {e}")
        return None

def _get_lot_detailed_description(c: Cardinal, lot_id: str):
    """
    Получает объект полей лота и текст подробного описания через FunPayAPI.

    ВАЖНО: писать подробное описание нужно строго через атрибуты
    lf.description_ru / lf.description_en, а не через lf.fields напрямую —
    иначе save_lot() откатит правку обратно (renew_fields() пересобирает
    lf.fields из этих атрибутов, а не наоборот).

    Возвращает (lot_fields, lang, desc_text), где lang — 'ru' или 'en'
    (какое из полей фактически используется), либо (None, None, "") при ошибке.
    """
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
    """
    Дописывает #тег лота в конец подробного описания лота на FunPay через API,
    если его там ещё нет. Используется автоматически при привязке нового
    лота, а также вручную кнопкой «🏷 Авто ID» — для лотов, привязанных
    ещё до появления этой системы.

    Возвращает (ok, message).
    """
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
    """Нормализует текст описания для сравнения (регистр, пробелы)."""
    return re.sub(r"\s+", " ", (s or "").strip().lower())

MATCH_MIN_SIMILARITY = 0.5

_TAG_RE = re.compile(r"#([a-z0-9]{5,12})", re.IGNORECASE)
TAG_PREFIX = "sf"
TAG_RANDOM_LEN = 6

def _gen_match_tag(existing: set) -> str:
    chars = string.ascii_lowercase + string.digits
    while True:
        tag = TAG_PREFIX + "".join(random.choices(chars, k=TAG_RANDOM_LEN))
        if tag not in existing:
            return tag

def _ensure_match_tags() -> dict:
    """Гарантирует, что у каждого привязанного лота есть свой #тег.
    Лотам, привязанным ещё до появления этой системы, тег генерируется
    и сохраняется автоматически при первом же обращении."""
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
    """
    Определяет, какой привязанный лот SMM-Flow соответствует заказу.

    Основной способ — по #тегу лота, найденному в тексте заказа (см. блок
    "#ТЕГИ" выше). Это надёжно на 100%, т.к. тег уникален для каждого лота
    и не зависит ни от категории, ни от совпадения описаний, ни от ID
    заказа (ID заказа в определении вообще не участвует и игнорируется).

    Если тег в тексте не найден (лот привязан до обновления и продавец ещё
    не вставил тег в описание на FunPay) — используется резервное
    сопоставление по категории + похожести описания, как раньше, но это
    временный вариант: рекомендуется добавить тег в описание каждого лота.
    """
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
    """Подставляет переменные $var в шаблон.

    Если какое-то значение не передали (или передали пустую строку) —
    подставляется «—», чтобы в чате покупателю никогда не показывался
    "сырой" $плейсхолдер и не было пустых строк вида "Заказ: #".
    """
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

class SmmPanelApi:
    """Универсальный клиент для панелей накрутки со стандартным API v2.
    base_url задаёт конкретную панель (TwiBoost/OptSMM/другая) — по умолчанию
    TwiBoost, чтобы не ломать аккаунты, сохранённые до мультипровайдера."""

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
                      base_url: str = TWIBOOST_API_URL, answer_number: Optional[str] = None) -> Optional[str]:
        params = {
            "action":   "add",
            "service":  service_id,
            "link":     link,
            "quantity": quantity,
        }
        if answer_number not in (None, ""):
            params["answer_number"] = answer_number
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
                f"🆕 Новый заказ · {price_rub} {order.currency}\n"
                f"{type_label(matched_lot['type'])} {matched_lot['name']} × {qty}\n"
                f"👤 {buyer}"
            )

    except Exception as ex:
        logger.error(f"[SMMFlow] bind_to_new_order: {ex}")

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

    if len(parts) == 2 and parts[0].lower() == "!рефилл":
        _cmd_refill_buyer(c, chat_id, parts[1])
        return

    if chat_id in pending_confirmations:
        order = pending_confirmations[chat_id]
        lot = order.get("lot", {})
        awaiting_answer = bool(lot.get("needs_answer")) and not order.get("answer")

        if text.lower() in ("!да", "!yes") and not awaiting_answer:
            _place_order(c, chat_id, order)
        elif text.lower() in ("!нет", "!no"):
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
    """После получения ссылки — либо спрашиваем номер ответа (если услуга
    этого требует, например «Опросы»), либо сразу переходим к подтверждению."""
    lot = order.get("lot", {})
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
    c.send_message(chat_id, text)

def _funpay_order_state(cardinal: Cardinal, funpay_id: str) -> Optional[bool]:
    """Перепроверяет актуальный статус заказа на FunPay прямо перед тем,
    как потратить баланс SMM-панели.

    Возвращает:
      True  — заказ действительно оплачен и активен, можно выполнять
      False — заказ уже не существует / возвращён / закрыт другим путём
              (значит выполнять его НЕЛЬЗЯ — деньги уже не у нас)
      None  — не удалось однозначно проверить (сбой API, неизвестный
              статус) — в этом случае мы НЕ блокируем заказ, чтобы не
              отказывать в реальных заказах из-за временных сбоёв FunPay,
              но пишем предупреждение в лог.
    """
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
        return False

    logger.warning(f"[SMMFlow] Заказ #{funpay_id}: неизвестный статус '{status_name}', выполняю на свой страх и риск")
    return None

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
            "link":       order["link"],
            "answer":     order.get("answer"),
            "amount":     order["amount"],
            "price_rub":  order.get("price", 0.0),
            "svc_type":   lot.get("type", ""),
            "svc_name":   lot.get("name", ""),
            "tag":        order.get("tag", ""),
            "funpay_id":  order["funpay_id"],
            "refill":     supports_refill,
            "created_at": order["created_at"],
            "status":     "pending",
        }
        save_active(active)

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
            _notify_tg(c,
                f"🟢 Новый заказ\n"
                f"💰 Сумма: {format_price_rub(earned)} ₽\n"
                f"📌 Услуга: {type_label(lot.get('type',''))} {lot.get('name','')}\n"
                f"🔗 Ссылка: {order['link']}\n"
                f"📃 Кол-во: {order['amount']}\n"
                f"👤 {order.get('buyer','')}\n\n"
                f"📉 Потрачено: {format_price_rub(spent)} ₽\n"
                f"📈 Заработано: {format_price_rub(earned)} ₽\n"
                f"🪎 Чистая прибыль: {format_price_rub(profit)} ₽\n\n"
                f"📊 Статус: !статус {smm_id}{refill_line}"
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
    """Показывает статус заказа(-ов) покупателя.

    Если у покупателя одновременно несколько активных заказов (например,
    он оплатил ещё один, пока первый ещё выполняется) — не гадаем, какой
    из них имелся в виду, а показываем список всех, чтобы заказы не
    путались между собой. Каждый заказ там подписан своим Id и номером
    заказа FunPay, ровно теми же, что покупатель уже видел в сообщении
    "Заказ создан!".
    """
    active = load_active()

    if smm_id_arg:
        entry = active.get(smm_id_arg)
        if not entry:
            c.send_message(chat_id, f"❓ Заказ {smm_id_arg} не найден.")
            return
        _send_status(c, chat_id, smm_id_arg, entry)
        return

    buyer_orders = [(sid, e) for sid, e in active.items() if e.get("buyer") == username]
    if not buyer_orders:
        c.send_message(chat_id, "❓ У вас нет активных заказов.")
        return

    if len(buyer_orders) == 1:
        smm_id, entry = buyer_orders[0]
        _send_status(c, chat_id, smm_id, entry)
        return

    lines = []
    for sid, e in buyer_orders:
        lines.append(
            f"Тип: {type_label(e.get('svc_type',''))} · Кол-во: {e.get('amount','—')}\n"
            f"Id: {sid} · Заказ: #{e.get('funpay_id','—')}"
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
    c.send_message(chat_id, render_template(
        "status_reply",
        service=type_label(entry.get('svc_type', '')),
        quantity=entry.get("amount", "—"),
        link=entry.get("link", ""),
        order_id=smm_id,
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

def _order_checker(c: Cardinal) -> None:
    while True:
        try:
            active = load_active()
            if not active:
                time.sleep(60)
                continue

            by_key: Dict[Tuple[str, str], List[str]] = {}
            for smm_id, entry in active.items():
                key = (entry["api_key"], entry.get("api_url", TWIBOOST_API_URL))
                by_key.setdefault(key, []).append(smm_id)

            to_delete = []

            for (api_key, api_url), ids in by_key.items():
                statuses = SmmPanelApi.get_statuses(api_key, ids, api_url)

                for smm_id, result in statuses.items():
                    if smm_id not in active:
                        continue
                    entry   = active[smm_id]
                    chat_id = entry["chat_id"]

                    if isinstance(result, str):
                        logger.warning(f"[SMMFlow] checker {smm_id}: {result}")
                        continue

                    st = result.get("status", "").lower()

                    if "complet" in st:
                        c.send_message(chat_id, render_template(
                            "order_done",
                            service=type_label(entry.get('svc_type', '')),
                            quantity=entry["amount"],
                            link=entry.get("link", ""),
                            order_id=smm_id,
                            funpay_id=entry.get("funpay_id", ""),
                            tag=entry.get("tag", ""),
                            status="completed",
                            remains="0",
                            buyer=entry.get("buyer", ""),
                        ))
                        stats_update_status("completed")
                        to_delete.append(smm_id)

                    elif "cancel" in st or "fail" in st:
                        c.send_message(chat_id, render_template(
                            "order_cancelled",
                            service=type_label(entry.get('svc_type', '')),
                            quantity="", link="",
                            order_id=smm_id,
                            funpay_id=entry.get("funpay_id", ""),
                            tag=entry.get("tag", ""),
                            status=st, remains="", buyer=entry.get("buyer", ""),
                        ))
                        stats_update_status("cancelled")
                        try:
                            c.account.refund(entry["funpay_id"])
                        except Exception:
                            pass
                        to_delete.append(smm_id)

                    elif "partial" in st:
                        remains = result.get("remains", "?")
                        c.send_message(chat_id, render_template(
                            "order_partial",
                            service=type_label(entry.get('svc_type', '')),
                            quantity=entry["amount"], link="",
                            order_id=smm_id,
                            funpay_id=entry.get("funpay_id", ""),
                            tag=entry.get("tag", ""),
                            status=st, remains=remains, buyer=entry.get("buyer", ""),
                        ))
                        stats_update_status("partial")
                        to_delete.append(smm_id)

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

                kb = InlineKeyboardMarkup()
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data=f"sf_svc_{tag}"))
                bot.edit_message_text(
                    f"➕ <b>Добавление услуги</b>\n\n"
                    f"Откройте <b>twiboost.com</b>, выберите нужную услугу\n"
                    f"и отправьте её ссылку сюда.\n\n"
                    f"<i>Пример:\n"
                    f"https://twiboost.com/order/telegram/4767</i>",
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

                kb = InlineKeyboardMarkup(row_width=2)
                kb.add(
                    InlineKeyboardButton("✅ Да, нужен номер", callback_data=f"sf_saveans_{tag}_{svc_id}_{chosen_type}_yes"),
                    InlineKeyboardButton("➖ Нет, не нужен",   callback_data=f"sf_saveans_{tag}_{svc_id}_{chosen_type}_no"),
                )
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data=f"sf_svc_{tag}"))
                bot.edit_message_text(
                    f"🔢 <b>Нужен ли номер варианта ответа?</b>\n\n"
                    f"<i>{s['name']}</i>\n\n"
                    f"Некоторым услугам (например, «Опросы» / голосования) сервис накрутки\n"
                    f"требует передать номер варианта, за который голосовать.\n\n"
                    f"Если для этой услуги это не нужно — выбирайте «Нет».",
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

                services = load_services()
                svc = services.get(tag)
                if svc:
                    svc.setdefault("lots", []).append({
                        "service_id":   s["service"],
                        "type":         chosen_type,
                        "name":         s["name"],
                        "min":          s["min"],
                        "max":          s["max"],
                        "max_order":    None,
                        "rate":         str(s["rate"]),
                        "refill":       s.get("refill", False),
                        "cancel":       s.get("cancel", False),
                        "category":     s.get("category", ""),
                        "platform":     extract_platform(s.get("category", "")),
                        "currency":     svc.get("currency", "USD"),
                        "needs_answer": needs_answer,
                        "chk_rate":     str(s["rate"]),
                        "chk_name":     s["name"],
                        "chk_min":      s["min"],
                        "chk_max":      s["max"],
                        "chk_missing":  False,
                    })
                    save_services(services)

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
                rub     = s.get("total_rub", 0.0)

                by_type = s.get("by_type", {})
                top = sorted(by_type.items(), key=lambda x: x[1], reverse=True)[:3]
                top_lines = "\n".join(
                    f"  {type_label(t)} — <b>{cnt}</b> шт." for t, cnt in top
                ) or "  —"

                daily = s.get("daily", {})
                today = datetime.now().strftime("%Y-%m-%d")
                today_cnt = daily.get(today, 0)
                week_cnt = sum(
                    v for d, v in daily.items()
                    if d >= (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
                )

                kb = InlineKeyboardMarkup(row_width=2)
                kb.add(
                    InlineKeyboardButton("🔄 Обновить", callback_data="sf_stats"),
                    InlineKeyboardButton("🗑 Сбросить",  callback_data="sf_stats_reset"),
                )
                kb.add(InlineKeyboardButton("⬅️ Назад", callback_data="sf_main"))

                bot.edit_message_text(
                    f"📊 <b>Статистика SMMFlow</b>\n\n"
                    f"📦 Всего заказов: <b>{total}</b>\n"
                    f"✅ Выполнено: <b>{done}</b>\n"
                    f"⚠️ Частично: <b>{partial}</b>\n"
                    f"❌ Отменено: <b>{cancel}</b>\n"
                    f"🔴 Ошибок: <b>{errors}</b>\n\n"
                    f"💵 Выручка: <b>{rub:.2f} ₽</b>\n\n"
                    f"📅 Сегодня: <b>{today_cnt}</b> заказов\n"
                    f"📆 За 7 дней: <b>{week_cnt}</b> заказов\n\n"
                    f"🏆 <b>Топ услуг:</b>\n{top_lines}",
                    cid, mid, parse_mode="HTML", reply_markup=kb
                )

            elif data == "sf_stats_reset":
                save_stats({
                    "total_orders": 0, "completed": 0, "cancelled": 0,
                    "partial": 0, "errors": 0, "total_rub": 0.0,
                    "by_type": {}, "daily": {},
                })
                bot.answer_callback_query(call.id, "✅ Статистика сброшена", show_alert=True)
                call.data = "sf_stats"
                on_callback(call)
                return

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

            m = re.search(r"twiboost\.com/order/[^/]+/(\d+)", txt)
            if not m:
                kb = InlineKeyboardMarkup()
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data=f"sf_svc_{tag}"))
                bot.send_message(cid,
                    "⚠️ Не удалось распознать ссылку.\n\n"
                    "Пришлите ссылку в формате:\n"
                    "<code>https://twiboost.com/order/telegram/4767</code>",
                    parse_mode="HTML", reply_markup=kb
                )
                return

            svc_id   = int(m.group(1))
            svc_data = load_services().get(tag)
            if not svc_data:
                tg.clear_state(cid, uid)
                bot.send_message(cid, "❌ Аккаунт не найден.")
                return

            msg_w = bot.send_message(cid, "⏳ Получаю данные об услуге...")
            tb_services = SmmPanelApi.get_services(svc_data["key"], svc_data.get("url", TWIBOOST_API_URL))
            bot.delete_message(cid, msg_w.message_id)

            s = next((x for x in tb_services if int(x.get("service", -1)) == svc_id), None)
            if not s:
                kb = InlineKeyboardMarkup()
                kb.add(InlineKeyboardButton("❌ Отмена", callback_data=f"sf_svc_{tag}"))
                bot.send_message(cid,
                    f"❌ Услуга <code>#{svc_id}</code> не найдена в TwiBoost.\n"
                    f"Проверьте ссылку и попробуйте снова.",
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
        "sf_add_svc", "sf_orders", "sf_orders_refresh", "sf_features",
        "sf_templates", "sf_stats", "sf_stats_reset", "sf_tpl_reset_all",
        "sf_mylots", "sf_addlot", "sf_setrate", "sf_lots_enable_all", "sf_lots_disable_all",
    ]

    tg.cbq_handler(on_callback, lambda c: (
        c.data in all_callbacks or
        c.data.startswith("sf_svc_") or
        c.data.startswith("sf_provider_") or
        c.data.startswith("sf_del_svc_") or
        c.data.startswith("sf_add_lot_") or
        c.data.startswith("sf_lot_") or
        c.data.startswith("sf_del_lot_") or
        c.data.startswith("sf_confirm_lot_") or
        c.data.startswith("sf_savesvc_") or
        c.data.startswith("sf_saveans_") or
        c.data.startswith("sf_tpl_") or
        c.data.startswith("sf_tog_") or
        c.data.startswith("sf_order_") or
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
                    if r is None:
                        issues.append("Пропала услуга")
                    else:
                        cur_rate = str(r.get("rate", "")).strip()
                        base_rate = str(lot.get("chk_rate", lot.get("rate", ""))).strip()
                        if cur_rate and base_rate and cur_rate != base_rate:
                            issues.append("Цена")
                        cur_name = str(r.get("name", "")).strip()
                        base_name = str(lot.get("chk_name", lot.get("name", ""))).strip()
                        if cur_name and base_name and cur_name != base_name:
                            issues.append("Название")
                        cur_min = r.get("min")
                        cur_max = r.get("max")
                        base_min = lot.get("chk_min", lot.get("min"))
                        base_max = lot.get("chk_max", lot.get("max"))
                        if cur_min is not None and base_min is not None and str(cur_min) != str(base_min):
                            issues.append("Лимиты")
                        elif cur_max is not None and base_max is not None and str(cur_max) != str(base_max):
                            issues.append("Лимиты")
                    if not issues:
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
                    _notify_tg(cardinal,
                        f"⚠️ SMM-панель изменила услугу\n\n"
                        f"🔌 Аккаунт: «{svc.get('name','')}»\n"
                        f"📦 Услуга: {lot.get('name','')}\n"
                        f"🔧 Что изменилось: {', '.join(issues)}\n\n"
                        f"Кнопка ниже отключит все привязанные к этой услуге лоты FunPay "
                        f"({len(bound)} шт.), чтобы не принимать заказы по устаревшим условиям, "
                        f"пока вы не проверите вручную.",
                        keyboard=kb
                    )

                    if r is not None:
                        lot["chk_rate"] = r.get("rate", lot.get("chk_rate"))
                        lot["chk_name"] = r.get("name", lot.get("chk_name"))
                        lot["chk_min"] = r.get("min", lot.get("chk_min"))
                        lot["chk_max"] = r.get("max", lot.get("chk_max"))
                        lot["chk_missing"] = False
                    else:
                        lot["chk_missing"] = True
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
                    _notify_tg(cardinal,
                        f"🔴 Аккаунт «{svc['name']}» отключён\n"
                        f"Баланс {bal_disp} ниже установленного лимита {threshold:.2f} ₽.\n"
                        f"Новые заказы по нему приниматься не будут."
                    )
                elif balance_val >= threshold and not was_enabled:
                    svc["enabled"] = True
                    changed = True
                    _notify_tg(cardinal,
                        f"🟢 Аккаунт «{svc['name']}» снова включён\n"
                        f"Баланс {bal_disp} восстановлен выше лимита {threshold:.2f} ₽."
                    )
            if changed:
                save_services(services)
        except Exception as ex:
            logger.error(f"[SMMFlow] balance_checker: {ex}")
        time.sleep(300)

def _pending_checker(cardinal: Cardinal) -> None:
    """Периодически перепроверяет заказы, ожидающие ссылку/подтверждение
    от покупателя, и убирает те, что уже отменены/возвращены на FunPay
    напрямую (мимо этого диалога) — чтобы бот не продолжал спрашивать
    ссылку или "!да/!нет" по заказу, которого по факту уже нет."""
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
BIND_TO_NEW_MESSAGE = [bind_to_new_message]
BIND_TO_DELETE      = None
