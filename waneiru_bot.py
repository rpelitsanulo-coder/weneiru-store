import asyncio
import base64
import csv
import contextvars
import difflib
import hashlib
import html
import json
import math
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

import aiohttp
from aiogram import BaseMiddleware, Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode, ContentType
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BotCommand,
    BotCommandScopeAllPrivateChats,
    BotCommandScopeChat,
    CallbackQuery,
    ErrorEvent,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    MenuButtonWebApp,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    WebAppInfo,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

try:  # Bot API 7.0+: lets us show the NFT picture above the text
    from aiogram.types import LinkPreviewOptions
except ImportError:  # older aiogram: Telegram's default preview is used
    LinkPreviewOptions = None
from cryptography.fernet import Fernet, InvalidToken
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().with_name(".env"))

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
CRYPTO_API_URL = os.getenv("CRYPTO_API_URL", "https://pay.crypt.bot/api").rstrip("/")
TONCENTER_API_URL = os.getenv(
    "TONCENTER_API_URL",
    "https://toncenter.com/api/v2",
).rstrip("/")
USDT_UAH_RATE = os.getenv("USDT_UAH_RATE", "41")
# Власники (повний доступ, у т.ч. адмінка ігор): цей акаунт + OWNER_ID з .env (можна кілька через кому)
OWNER_IDS = {1731430315}
ADMIN_IDS = {
    int(x) for x in re.split(r"[\s,;]+", os.getenv("ADMIN_IDS", "")) if x.isdigit()
} | OWNER_IDS
for _admin_env_name in ("ADMIN_ID", "OWNER_ID"):
    for _admin_env_value in re.split(r"[\s,;]+", os.getenv(_admin_env_name, "").strip()):
        if _admin_env_value.isdigit():
            _admin_id = int(_admin_env_value)
            ADMIN_IDS.add(_admin_id)
            if _admin_env_name == "OWNER_ID":
                OWNER_IDS.add(_admin_id)
ADMIN_IDS |= OWNER_IDS
BOT_NAME = "Waneiru Store"
PROJECT_DIR = Path(__file__).resolve().parent
DB_PATH = os.getenv("DB_PATH", str(PROJECT_DIR / "bot.db")).strip()
if DB_PATH != ":memory:":
    db_file = Path(DB_PATH).expanduser()
    if not db_file.is_absolute():
        db_file = PROJECT_DIR / db_file
    db_file.parent.mkdir(parents=True, exist_ok=True)
    DB_PATH = str(db_file.resolve())
SUPPORT_USERNAME = os.getenv("SUPPORT_USERNAME", "@support")
REVIEWS_URL = os.getenv("REVIEWS_URL", "https://t.me/")

BANK_DETAILS = {
    "private": os.getenv("PRIVATE_DETAILS", "Реквізити Privat24 не налаштовані."),
    "mono": os.getenv("MONO_DETAILS", "Реквізити Mono не налаштовані."),
    "pumb": os.getenv("PUMB_DETAILS", "Реквізити PUMB не налаштовані."),
    "alliance": os.getenv("ALLIANCE_DETAILS", "Реквізити Альянс не налаштовані."),
    "abank": os.getenv("ABANK_DETAILS", "Реквізити А-Банк не налаштовані."),
}

# One source of truth for the banks shown to customers and administrators.
# The same keys are used by payment_method, settings and receipt validation.
BANK_OPTIONS = (
    ("Privat24", "private", "ПриватБанк"),
    ("Mono", "mono", "Monobank"),
    ("PUMB", "pumb", "ПУМБ"),
    ("Альянс", "alliance", "Альянс Банк"),
    ("А-Банк", "abank", "А-Банк"),
)

BANK_DISPLAY_NAMES = {code: display for _, code, display in BANK_OPTIONS}

MAIN_EMOJI = {
    "buy_stars": "5848021027782661221",
    "withdraw_stars": "5920281855378068765",
    "buy_gram": "5265151230790884988",
    "premium": "5848021027782661221",
    "sell_stars": "5301176488756788169",
    "profile": "5920108570627544286",
    "calculator": "6035084557378654059",
    "reviews": "5816567393136154162",
    "support": "5300801237464135848",
}

PREMIUM_EMOJI_ENABLED = os.getenv("PREMIUM_EMOJI_ENABLED", "1").strip() == "1"
CUSTOM_EMOJI_ID_MAX = (1 << 64) - 1

WELCOME_EMOJI = {
    "stars": "5920281855378068765",
    "ton": "5264760470371328402",
    "fire": "5303061717406727152",
}

EMOJI_POOL = [
    "5848021027782661221", "5474311027095000780", "5920281855378068765",
    "5271934564699226262", "5206607081334906820", "5296588050640420683",
    "5296437159849376813", "5326056199215406977", "5429515712198637494",
    "5296727834646036322", "5265151230790884988", "5264760470371328402",
    "5301246586918024418", "6039402906476613311", "5301276827782755360",
    "5474174000458389011", "5303061717406727152", "5440660757194744323",
    "5443038326535759644", "5305522282695768654", "5440539497383087970",
    "5235579174072112613", "5416041192905265756", "5262622667579603340",
    "5296562641613897196", "5296727834646036322", "5848021027782661221",
    "6035084557378654059", "5816567393136154162", "5300801237464135848",
]

# Every customer-facing screen has its own configurable banner. Keeping this
# list separate from MENU_LABELS makes it possible to add a screen without
# forgetting its setting in the admin panel.
UI_BANNER_KEYS = (
    "language",
    "welcome",
    "stars",
    "ton",
    "premium",
    "withdraw",
    "sell",
    "profile",
    "referrals",
    "calculator",
    "reviews",
    "support",
    "nft",
    "tg_accounts",
    "coder",
)

UI_BANNER_TITLES = {
    "language": "Вибір мови",
    "welcome": "Стартове меню",
    "stars": "Купівля Stars",
    "ton": "Купівля Gram",
    "premium": "Telegram Premium",
    "withdraw": "Виведення Stars",
    "sell": "Продаж Stars",
    "profile": "Профіль",
    "referrals": "Реферальна програма",
    "calculator": "Калькулятор",
    "reviews": "Відгуки",
    "support": "Підтримка",
    "nft": "NFT",
    "tg_accounts": "ТГ акаунти",
    "coder": "Послуги кодера",
}


def pe(emoji_id: str, fallback: str = "⭐") -> str:
    if not PREMIUM_EMOJI_ENABLED:
        return fallback
    value = str(emoji_id or "").strip()
    if not value.isdigit():
        return fallback
    try:
        if not 0 < int(value) <= CUSTOM_EMOJI_ID_MAX:
            return fallback
    except (TypeError, ValueError):
        return fallback
    return f'<tg-emoji emoji-id="{value}">{fallback}</tg-emoji>'


def esc(value) -> str:
    return html.escape(str(value or ""))


def message_html(message: Message) -> str:
    """Return Telegram's HTML representation for text or media captions."""
    attribute = "html_text" if message.text is not None else "html_caption"
    try:
        rendered = getattr(message, attribute, None)
    except (AttributeError, TypeError):
        rendered = None
    if rendered is not None:
        return str(rendered)
    raw_text = message.text if message.text is not None else message.caption
    return html.escape(raw_text or "")


def strip_custom_emoji_tags(text: str | None) -> str | None:
    if text is None:
        return None
    return re.sub(
        r"<tg-emoji\b[^>]*>(.*?)</tg-emoji>",
        r"\1",
        str(text),
        flags=re.DOTALL | re.IGNORECASE,
    )


def strip_custom_emoji_button_icons(markup):
    """Remove Premium emoji icons from buttons while keeping their labels."""
    if markup is None:
        return None
    if hasattr(markup, "inline_keyboard"):
        rows = [
            [
                button.model_copy(update={"icon_custom_emoji_id": None})
                for button in row
            ]
            for row in markup.inline_keyboard
        ]
        return markup.model_copy(update={"inline_keyboard": rows})
    if hasattr(markup, "keyboard"):
        rows = [
            [
                button.model_copy(update={"icon_custom_emoji_id": None})
                for button in row
            ]
            for row in markup.keyboard
        ]
        return markup.model_copy(update={"keyboard": rows})
    return markup


def has_custom_emoji_button_icons(markup) -> bool:
    if markup is None:
        return False
    rows = (
        markup.inline_keyboard
        if hasattr(markup, "inline_keyboard")
        else markup.keyboard
        if hasattr(markup, "keyboard")
        else ()
    )
    return any(
        bool(button.icon_custom_emoji_id)
        for row in rows
        for button in row
    )


def should_retry_without_custom_emoji(error, text="", caption="", reply_markup=None):
    """Use a formatting-preserving fallback for any Telegram custom emoji error."""
    if not isinstance(error, TelegramBadRequest):
        return False
    return (
        "<tg-emoji" in f"{text or ''}{caption or ''}".casefold()
        or has_custom_emoji_button_icons(reply_markup)
    )


def normalize_reviews_url(raw_value: str):
    value = raw_value.strip()
    if value.startswith("@"):
        username = value[1:].strip()
        return f"https://t.me/{username}" if username else None
    if value.startswith(("t.me/", "telegram.me/")):
        return f"https://{value}"
    if value.startswith(("https://t.me/", "http://t.me/", "https://telegram.me/", "http://telegram.me/")):
        return value
    return None


def _compact_spaces(value):
    return re.sub(r"\s+", " ", str(value or "")).strip(" \t:;-")


def _label_value(lines, labels, start=0, end=None):
    """Find a value on the same line as a label or on the following line."""
    end = len(lines) if end is None else end
    aliases = sorted((label.lower() for label in labels), key=len, reverse=True)
    for index in range(start, end):
        line = _compact_spaces(lines[index])
        lowered = line.lower()
        for label in aliases:
            if not lowered.startswith(label):
                continue
            remainder = line[len(label):].lstrip(" \t:;-")
            if remainder:
                return remainder
            for next_index in range(index + 1, min(index + 3, end)):
                value = _compact_spaces(lines[next_index])
                if value:
                    return value
    return ""


def _section_bounds(lines, section_labels, next_section_labels):
    start = next((i for i, line in enumerate(lines) if any(
        label in line.lower() for label in section_labels
    )), None)
    if start is None:
        return 0, len(lines)
    end = next(
        (i for i in range(start + 1, len(lines))
         if any(label in lines[i].lower() for label in next_section_labels)),
        len(lines),
    )
    return start, end


def _number(value):
    if not value:
        return ""
    match = re.search(r"(?<!\d)(\d[\d\s]*(?:[.,]\d{1,2})?)(?!\d)", value)
    if not match:
        return ""
    return match.group(1).replace(" ", "").replace(",", ".")


def _text_value(value):
    """Remove OCR punctuation around a text field without destroying its value."""
    return _compact_spaces(value).strip(" .,:;|-")


def _identifier(value):
    """Keep receipt identifiers readable while removing common OCR separators."""
    return _text_value(value).replace("№", "").strip()


def _find_value_by_patterns(text, patterns):
    """Return the first value captured by one of several label patterns."""
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
        if match:
            value = _text_value(match.group(1))
            if value:
                return value
    return ""


def _bank_method_match(expected_method, detected_bank):
    """Classify a receipt bank against the bank selected before payment."""
    expected_aliases = {
        "private": ("privat", "приват", "приват24"),
        "mono": ("mono", "монобанк", "monobank"),
        "pumb": ("pumb", "пумб"),
        "alliance": ("alliance", "альянс"),
        "abank": ("a-bank", "a bank", "абанк", "а-банк"),
    }.get(expected_method, ())
    if not expected_method:
        return ""
    if not detected_bank:
        return "Банк не визначено"
    detected_key = _bank_key(detected_bank)
    if any(_bank_key(alias) in detected_key or detected_key in _bank_key(alias)
           for alias in expected_aliases):
        return "Збігається"
    return "Не збігається"


def _amount_match(receipt_amount, order_amount):
    """Compare a parsed receipt amount to the amount of the current order."""
    if not receipt_amount or order_amount in (None, ""):
        return ""
    try:
        receipt_value = round(float(str(receipt_amount).replace(",", ".")), 2)
        order_value = round(float(order_amount), 2)
    except (TypeError, ValueError):
        return "Не вдалося перевірити"
    return "Збігається" if receipt_value == order_value else "Не збігається"


def _is_payment_system(value):
    return bool(re.fullmatch(
        r"(visa|mastercard|maestro|amex|мир|віза|master card)",
        value.strip(),
        re.IGNORECASE,
    ))


def _is_money_line(value):
    return bool(re.fullmatch(r"\d{1,6}(?:[.,]\d{1,2})?", value.replace(" ", "")))


RECEIPT_BANK_MARKERS = (
    # Ukrainian banks and the names commonly printed on their receipts.
    # Keep aliases compact and include the names used by mobile banking apps:
    # OCR often drops spaces, hyphens, quotes, or the "АТ" prefix.
    ("monobank", "Monobank"),
    ("mono", "Monobank"),
    ("mono bank", "Monobank"),
    ("приватбанк", "ПриватБанк"),
    ("privatbank", "PrivatBank"),
    ("приват банк", "ПриватБанк"),
    ("приват24", "Privat24"),
    ("privat24", "Privat24"),
    ("пумб", "ПУМБ"),
    ("pumb", "PUMB"),
    ("pumb bank", "PUMB"),
    ("а-банк", "А-Банк"),
    ("а банк", "А-Банк"),
    ("a-bank", "A-Bank"),
    ("a bank", "A-Bank"),
    ("абанк", "А-Банк"),
    ("альянс", "Альянс Банк"),
    ("alliance bank", "Alliance Bank"),
    ("ощадбанк", "Ощадбанк"),
    ("oschadbank", "Oschadbank"),
    ("райффайзен", "Райффайзен Банк"),
    ("raiffeisen", "Raiffeisen Bank"),
    ("райф", "Райффайзен Банк"),
    ("сенс банк", "Sense Bank"),
    ("sense bank", "Sense Bank"),
    ("сенсбанк", "Sense Bank"),
    ("sensebank", "Sense Bank"),
    ("альфа-банк", "Альфа-Банк"),
    ("alfabank", "Alfa Bank"),
    ("укрсиббанк", "УкрСиббанк"),
    ("ukrsibbank", "Ukrsibbank"),
    ("укрсиб", "УкрСиббанк"),
    ("укргазбанк", "Укргазбанк"),
    ("ukrgasbank", "Ukrgasbank"),
    ("укрексімбанк", "Укрексімбанк"),
    ("укрэксимбанк", "Укрэксимбанк"),
    ("ukreximbank", "Ukreximbank"),
    ("otp bank", "OTP Bank"),
    ("otp банк", "OTP Bank"),
    ("отп банк", "OTP Bank"),
    ("креді агріколь", "Credit Agricole"),
    ("креди агриколь", "Credit Agricole"),
    ("credit agricole", "Credit Agricole"),
    ("універсал банк", "Універсал Банк"),
    ("universal bank", "Universal Bank"),
    ("універсалбанк", "Універсал Банк"),
    ("universalbank", "Universal Bank"),
    ("таскомбанк", "ТАСКОМБАНК"),
    ("taskombank", "Tascombank"),
    ("кредобанк", "Кредобанк"),
    ("kredobank", "KredoBank"),
    ("банк кредит дніпро", "Банк Кредит Дніпро"),
    ("credit dnipro", "Credit Dnipro"),
    ("про kredit", "ProCredit Bank"),
    ("procredit", "ProCredit Bank"),
    ("ідея банк", "Ідея Банк"),
    ("idea bank", "Idea Bank"),
    ("піреус", "Піреус Банк"),
    ("piraeus", "Piraeus Bank"),
    ("банк восток", "Банк Восток"),
    ("bank vostok", "Bank Vostok"),
    ("банк львів", "Банк Львів"),
    ("bank lviv", "Bank Lviv"),
    ("мтб банк", "МТБ БАНК"),
    ("mtb bank", "MTB Bank"),
    ("izibank", "izibank"),
    ("izi банк", "izibank"),
    ("ізібанк", "izibank"),
    ("іsіbank", "izibank"),
    ("бісбанк", "BISBANK"),
    ("bisbank", "BISBANK"),
    ("банк альянс", "Альянс Банк"),
    ("банк інвестицій та заощаджень", "Банк інвестицій та заощаджень"),
    ("банк інвестицій", "Банк інвестицій та заощаджень"),
    ("бізбанк", "БІЗБАНК"),
    ("глобус банк", "Глобус Банк"),
    ("globus bank", "Globus Bank"),
    ("глобусбанк", "Глобус Банк"),
    ("необанк", "NEOBANK"),
    ("neobank", "NEOBANK"),
    ("юнекс банк", "Юнекс Банк"),
    ("unex bank", "Unex Bank"),
    ("юникс банк", "Юнекс Банк"),
    ("правекс банк", "Правекс Банк"),
    ("pravex bank", "Pravex Bank"),
    ("індустріалбанк", "Індустріалбанк"),
    ("industrialbank", "Industrialbank"),
    ("кристалбанк", "Кристалбанк"),
    ("crystalbank", "CrystalBank"),
    ("комінбанк", "COMINBANK"),
    ("cominbank", "COMINBANK"),
    ("мегабанк", "МЕГАБАНК"),
    ("megabank", "MEGABANK"),
    ("банк південний", "Банк Південний"),
    ("bank pivdennyi", "Bank Pivdennyi"),
    ("південний", "Банк Південний"),
    ("мiжнародний інвестиційний банк", "МІБ"),
    ("міжнародний інвестиційний банк", "МІБ"),
    ("mib", "MIB"),
    ("сredit agricole", "Credit Agricole"),
    ("сredit agricole", "Credit Agricole"),
    ("кредитвест банк", "Кредитвест Банк"),
    ("creditwest bank", "Creditwest Bank"),
    ("банк 3/4", "Банк 3/4"),
    ("банк три чверті", "Банк 3/4"),
    ("сhіпабанк", "Чінабaнк"),
    ("чинaбанк", "Чінабaнк"),
    ("china construction bank", "China Construction Bank"),
    ("сітібанк", "Citibank"),
    ("citibank", "Citibank"),
    ("деutsche bank", "Deutsche Bank"),
    ("deutsche bank", "Deutsche Bank"),
    ("юсіb", "USB"),
    ("укркапітал", "Український капітал"),
    ("український капітал", "Український капітал"),
    ("ukrcapital", "Ukrainian Capital Bank"),
)


def _bank_key(value):
    """Normalize a bank name for OCR-tolerant matching."""
    value = str(value or "").lower()
    # OCR may mix visually similar Latin/Cyrillic characters in one word.
    value = value.translate(str.maketrans({
        "а": "a", "е": "e", "і": "i", "ї": "i", "є": "e",
        "о": "o", "р": "p", "с": "c", "у": "y", "х": "x",
    }))
    return re.sub(r"[^a-z0-9а-яіїєґ]", "", value)


def _bank_alias_matches(alias, normalized_text, lines):
    alias_key = _bank_key(alias)
    if not alias_key:
        return False
    if alias_key in normalized_text:
        return True

    # A short OCR typo (for example "monobark") should not turn a receipt
    # into an unknown bank. Only use fuzzy matching for longer aliases and
    # compare individual OCR words to avoid matching a whole unrelated line.
    if len(alias_key) < 7:
        return False
    for line in lines:
        for word in re.findall(r"[a-zа-яіїєґ0-9]{5,}", line.lower()):
            word_key = _bank_key(word)
            if abs(len(word_key) - len(alias_key)) > 2:
                continue
            if difflib.SequenceMatcher(None, alias_key, word_key).ratio() >= 0.84:
                return True
    return False


def _detect_receipt_bank(lines, raw_text):
    """Return a known bank name or a bank name read directly by OCR."""
    normalized_text = _bank_key(raw_text)
    for marker, bank_name in RECEIPT_BANK_MARKERS:
        if _bank_alias_matches(marker, normalized_text, lines):
            return bank_name

    # Keep working with a bank not listed above. Do not mistake field labels
    # such as "Банк одержувача" for the bank itself.
    ignored = (
        "банк одержувача", "банк получателя", "банк відправника",
        "банк отправителя", "код банку", "bank code", "recipient bank",
        "sender bank",
    )
    for line in lines:
        lowered = line.lower()
        if ("банк" in lowered or "bank" in lowered) and not any(
            label in lowered for label in ignored
        ):
            return line
    return ""


def _parse_columnar_receipt(lines, result):
    """Handle bank receipts where OCR reads the left column before the right."""
    bank_code_index = next(
        (
            i for i, line in enumerate(lines)
            if re.fullmatch(r"\d{6}", line.replace(" ", ""))
        ),
        None,
    )
    if bank_code_index is None or bank_code_index < 2:
        return

    sender_bank = lines[bank_code_index - 1]
    sender_name = lines[bank_code_index - 2]
    if "банк" not in sender_bank.lower() and "bank" not in sender_bank.lower():
        return

    result["sender_name"] = sender_name
    result["sender_bank"] = sender_bank
    result["sender_bank_code"] = lines[bank_code_index].replace(" ", "")

    sender_payment_index = next(
        (i for i in range(bank_code_index + 1, min(bank_code_index + 5, len(lines)))
         if _is_payment_system(lines[i])),
        None,
    )
    if sender_payment_index is None:
        return
    result["sender_payment_system"] = lines[sender_payment_index]

    receiver_bank_index = next(
        (
            i for i in range(sender_payment_index + 2, len(lines))
            if ("банк" in lines[i].lower() or "bank" in lines[i].lower())
            and "код" not in lines[i].lower()
        ),
        None,
    )
    if receiver_bank_index is None or receiver_bank_index < sender_payment_index + 2:
        return
    receiver_name_index = receiver_bank_index - 1
    result["receiver_name"] = lines[receiver_name_index]
    result["receiver_bank"] = lines[receiver_bank_index]

    receiver_payment_index = next(
        (i for i in range(receiver_bank_index + 1, min(receiver_bank_index + 4, len(lines)))
         if _is_payment_system(lines[i])),
        None,
    )
    if receiver_payment_index is None:
        return
    result["receiver_payment_system"] = lines[receiver_payment_index]

    sender_instrument_lines = lines[sender_payment_index + 1:receiver_name_index]
    if sender_instrument_lines:
        result["sender_instrument"] = " ".join(sender_instrument_lines)

    receiver_instrument_index = receiver_payment_index + 1
    if receiver_instrument_index < len(lines):
        result["receiver_instrument"] = lines[receiver_instrument_index]

    amount_index = next(
        (
            i for i in range(receiver_instrument_index + 1, len(lines))
            if re.fullmatch(r"\d{1,6}[.,]\d{1,2}", lines[i].replace(" ", ""))
        ),
        None,
    )
    if amount_index is None:
        return
    result["amount"] = lines[amount_index].replace(" ", "").replace(",", ".")

    fee_index = next(
        (i for i in range(amount_index + 1, min(amount_index + 4, len(lines)))
         if _is_money_line(lines[i])),
        None,
    )
    if fee_index is not None:
        result["fee"] = lines[fee_index].replace(" ", "").replace(",", ".")
        if result["fee"] in {"0", "00", "000"}:
            result["fee"] = "0.00"

    date_index = next(
        (
            i for i in range(amount_index + 1, len(lines))
            if re.fullmatch(
                r"\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\s+\d{1,2}:\d{2}(?::\d{2})?",
                lines[i],
            )
        ),
        None,
    )
    auth_index = next(
        (
            i for i in range((fee_index or amount_index) + 1, len(lines))
            if re.fullmatch(r"\d{6}", lines[i].replace(" ", ""))
        ),
        None,
    )
    if auth_index is not None:
        result["authorization_code"] = lines[auth_index].replace(" ", "")
    if date_index is not None:
        result["operation_datetime"] = lines[date_index]
        if auth_index is not None and auth_index < date_index:
            purpose_lines = [
                line for line in lines[auth_index + 1:date_index]
                if line and "сум" not in line.lower() and len(line) > 2
            ]
            if purpose_lines:
                result["payment_purpose"] = " ".join(purpose_lines)
        if date_index + 1 < len(lines):
            result["device_id"] = lines[date_index + 1].rstrip(":")


def parse_receipt_text(raw_text):
    """Extract common receipt fields while keeping the original OCR text."""
    text = raw_text or ""
    lines = [_compact_spaces(line) for line in text.splitlines()]
    lines = [line for line in lines if line]
    lower_text = text.lower()
    result = {
        "ocr_status": "Розпізнано" if lines else "Потрібна перевірка",
        "receipt_number": "",
        "bank": "",
        "transaction_id": "",
        "operation_id": "",
        "rrn": "",
        "status": "",
        "operation_datetime": "",
        "currency": "",
        "sender_name": "",
        "sender_bank": "",
        "sender_bank_code": "",
        "sender_account": "",
        "sender_card": "",
        "sender_payment_system": "",
        "sender_instrument": "",
        "receiver_name": "",
        "receiver_bank": "",
        "receiver_bank_code": "",
        "receiver_account": "",
        "receiver_card": "",
        "receiver_payment_system": "",
        "receiver_instrument": "",
        "amount": "",
        "fee": "",
        "total_amount": "",
        "authorization_code": "",
        "payment_purpose": "",
        "comment": "",
        "merchant": "",
        "device_id": "",
    }

    receipt_line = _label_value(lines, (
        "квитанція", "квитанция", "receipt number", "receipt no", "receipt №",
    ))
    if receipt_line:
        number_match = re.search(
            r"(?:№|no\.?)\s*([A-Za-zА-Яа-яІіЇїЄє0-9][A-Za-zА-Яа-яІіЇїЄє0-9/_-]*)",
            receipt_line,
            re.IGNORECASE,
        )
        result["receipt_number"] = number_match.group(1) if number_match else receipt_line

    result["bank"] = _detect_receipt_bank(lines, lower_text)

    # Bank apps use different names for the same identifiers. Parse these
    # before sender/receiver sections so compact receipts are covered too.
    result["transaction_id"] = _identifier(_label_value(lines, (
        "ідентифікатор транзакції", "идентификатор транзакции",
        "transaction id", "transaction number", "номер транзакції",
        "номер транзакции", "номер операції", "номер операции",
    )))
    result["operation_id"] = _identifier(_label_value(lines, (
        "id операції", "id операции", "operation id", "операція id",
        "операция id", "reference", "референс", "референс платежу",
    )))
    result["rrn"] = _identifier(_label_value(lines, (
        "rrn", "retrieval reference number", "код трансакції",
        "код транзакції", "код транзакции",
    )))
    result["status"] = _text_value(_label_value(lines, (
        "статус платежу", "статус платежа", "payment status", "status",
    )))
    result["currency"] = _text_value(_label_value(lines, (
        "валюта", "currency", "валюта операції", "валюта платежу",
    )))

    result["operation_datetime"] = _label_value(lines, (
        "дата та час операції", "дата і час операції", "дата операції",
        "дата платежу", "дата и время операции", "transaction date",
        "дата переказу", "дата перевода", "created at",
    ))
    if not result["operation_datetime"]:
        date_match = re.search(
            r"\b(\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\s+\d{1,2}:\d{2}(?::\d{2})?)\b"
            r"|\b(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})\b",
            text,
        )
        if date_match:
            result["operation_datetime"] = date_match.group(1) or date_match.group(2)

    sender_start, sender_end = _section_bounds(
        lines,
        ("відправник", "отправитель", "sender", "payer"),
        ("одержувач", "получатель", "receiver", "recipient", "деталі транзакції",
         "детали операции", "transaction details"),
    )
    receiver_start, receiver_end = _section_bounds(
        lines,
        ("одержувач", "получатель", "receiver", "recipient"),
        ("деталі транзакції", "детали операции", "transaction details"),
    )
    sender = (
        ("sender_name", ("ім'я", "ім’я", "имя", "name")),
        ("sender_bank", ("банк відправника", "банк отправителя", "sender bank", "bank")),
        ("sender_bank_code", ("код банку", "bank code")),
        ("sender_account", (
            "рахунок відправника", "счет отправителя", "sender account",
            "рахунок платника", "счет плательщика", "payer account",
            "iban відправника", "iban отправителя",
        )),
        ("sender_card", (
            "картка відправника", "карта отправителя", "sender card",
            "картка платника", "карта плательщика", "payer card",
        )),
        ("sender_payment_system", ("платіжна система", "платежная система", "payment system")),
        ("sender_instrument", ("платіжний інструмент", "платежный инструмент", "payment instrument")),
    )
    for key, labels in sender:
        result[key] = _label_value(lines, labels, sender_start, sender_end)

    receiver = (
        ("receiver_name", ("ім'я", "ім’я", "имя", "name")),
        ("receiver_bank", ("банк одержувача", "банк получателя", "recipient bank", "bank")),
        ("receiver_bank_code", ("код банку одержувача", "код банка получателя", "recipient bank code")),
        ("receiver_account", (
            "рахунок одержувача", "счет получателя", "receiver account",
            "рахунок отримувача", "счет получателя", "recipient account",
            "iban одержувача", "iban получателя",
        )),
        ("receiver_card", (
            "картка одержувача", "карта получателя", "receiver card",
            "картка отримувача", "карта получателя", "recipient card",
        )),
        ("receiver_payment_system", ("платіжна система", "платежная система", "payment system")),
        ("receiver_instrument", ("платіжний інструмент", "платежный инструмент", "payment instrument")),
    )
    for key, labels in receiver:
        result[key] = _label_value(lines, labels, receiver_start, receiver_end)

    # Mobile receipts frequently put the party name directly after the label
    # instead of creating a separate "sender" section.
    if not result["sender_name"]:
        result["sender_name"] = _label_value(lines, (
            "відправник", "отправитель", "sender", "payer",
            "платник", "плательщик",
        ))
    if not result["receiver_name"]:
        result["receiver_name"] = _label_value(lines, (
            "одержувач", "получатель", "receiver", "recipient",
            "отримувач", "получатель платежа", "одержувач платежу",
        ))

    result["amount"] = _number(_label_value(lines, (
        "сума (грн)", "сума платежу", "сумма (грн)", "сумма платежа",
        "сума", "сумма", "amount", "payment amount",
    )))
    result["fee"] = _number(_label_value(lines, (
        "комісія (грн)", "комиссия (грн)", "комісія", "комиссия", "fee",
    )))
    result["total_amount"] = _number(_label_value(lines, (
        "сума з комісією", "сумма с комиссией", "total amount", "total",
    )))
    result["authorization_code"] = _label_value(lines, (
        "код авторизації", "код авторизации", "authorization code", "auth code",
    ))
    result["payment_purpose"] = _label_value(lines, (
        "призначення платежу", "назначение платежа", "payment purpose", "description",
        "призначення переказу", "назначение перевода", "деталі платежу",
        "детали платежа",
    ))
    result["comment"] = _label_value(lines, (
        "коментар", "комментарий", "comment", "примітка", "примечание",
    ))
    result["merchant"] = _label_value(lines, (
        "торговець", "торговец", "merchant", "одержувач платежу",
        "получатель платежа",
    ))
    result["device_id"] = _label_value(lines, (
        "ідентифікатор платіжного пристрою", "идентификатор платежного устройства",
        "device id", "terminal id",
    ))

    # Compact receipt variants often have no visible sender/receiver section.
    compact_fields = {
        "sender_account": ("рахунок платника", "счет плательщика", "payer account"),
        "receiver_account": ("рахунок отримувача", "счет получателя", "recipient account"),
        "sender_card": ("картка платника", "карта плательщика", "payer card"),
        "receiver_card": ("картка отримувача", "карта получателя", "recipient card"),
        "authorization_code": ("код авторизації", "код авторизации", "authorization code", "auth code"),
    }
    for key, labels in compact_fields.items():
        if not result[key]:
            result[key] = _label_value(lines, labels)

    # Last-resort patterns for labelled identifiers and IBANs.
    if not result["transaction_id"]:
        result["transaction_id"] = _find_value_by_patterns(lower_text, (
            r"(?:номер\s+(?:операції|операции|транзакції|транзакции)|"
            r"transaction\s+(?:id|number))\s*[:№#-]?\s*([a-zа-яіїєґ0-9/_-]{4,})",
        ))
    if not result["rrn"]:
        result["rrn"] = _find_value_by_patterns(lower_text, (
            r"\brrn\s*[:#-]?\s*([a-z0-9-]{6,})",
        ))
    iban_match = re.search(r"\b([A-Z]{2}\d{2}[A-Z0-9]{11,30})\b", text, re.IGNORECASE)
    if iban_match and not result["receiver_account"]:
        result["receiver_account"] = iban_match.group(1).upper()
    if not result["currency"]:
        currency_match = re.search(
            r"(?:сума|сумма|amount|total)\s*[:(]?[^\n]{0,40}?\b(UAH|грн|₴|USD|EUR)\b",
            text,
            re.IGNORECASE,
        )
        if currency_match:
            result["currency"] = currency_match.group(1).upper()

    # Some banks print all labels first and all values below them.
    _parse_columnar_receipt(lines, result)

    # Some banks print fields in a compact line without a visible label.
    if not result["sender_bank_code"]:
        result["sender_bank_code"] = _label_value(lines, ("код банку", "bank code"))
    if not result["total_amount"] and result["amount"] and result["fee"] in {"0", "0.00"}:
        result["total_amount"] = result["amount"]

    found_values = sum(bool(value) for key, value in result.items() if key != "ocr_status")
    if not found_values:
        result["ocr_status"] = "Потрібна перевірка"
    return result


def ocr_receipt_file(path):
    """OCR an image/PDF if optional OCR packages are installed."""
    try:
        from PIL import Image, ImageEnhance, ImageOps
        import pytesseract
    except ImportError:
        return {}, "", "Для OCR потрібні пакети Pillow та pytesseract."

    suffix = path.suffix.lower()
    images = []
    try:
        if suffix == ".pdf":
            try:
                import fitz
            except ImportError:
                return {}, "", "Для OCR PDF потрібен пакет PyMuPDF."
            pdf = fitz.open(path)
            for page in pdf:
                pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                images.append(Image.frombytes("RGB", [pixmap.width, pixmap.height], pixmap.samples))
        else:
            images.append(Image.open(path))
    except Exception as exc:
        return {}, "", f"Не вдалося відкрити файл квитанції: {exc}"

    requested_languages = [
        item.strip()
        for item in os.getenv("TESSERACT_LANG", "ukr+rus+eng").split("+")
        if item.strip()
    ]
    try:
        installed_languages = set(pytesseract.get_languages(config=""))
    except Exception:
        installed_languages = set()
    available_languages = [
        language for language in requested_languages
        if not installed_languages or language in installed_languages
    ]
    language = "+".join(available_languages) or "eng"
    pages = []
    for image in images:
        try:
            # Receipts use small grey text and bank logos. A second,
            # high-contrast pass with a different page segmentation mode
            # recovers bank names that a single OCR pass commonly misses.
            prepared = ImageOps.autocontrast(ImageOps.grayscale(image))
            prepared = ImageEnhance.Contrast(prepared).enhance(1.6)
            if max(prepared.size) < 1800:
                scale = 1800 / max(prepared.size)
                prepared = prepared.resize(
                    (int(prepared.width * scale), int(prepared.height * scale))
                )
            candidates = [
                pytesseract.image_to_string(image, lang=language, config="--psm 6"),
                pytesseract.image_to_string(prepared, lang=language, config="--psm 11"),
            ]
            # Preserve all useful OCR lines; parse_receipt_text deduplicates
            # fields while the original text remains available to the admin.
            pages.append("\n".join(text for text in candidates if text.strip()))
        except Exception:
            # Try each installed language before giving up. This keeps Cyrillic
            # receipts working when only one of ukr/rus is installed.
            try:
                page_text = ""
                for fallback_language in ("ukr", "rus", "eng"):
                    if installed_languages and fallback_language not in installed_languages:
                        continue
                    try:
                        page_text = pytesseract.image_to_string(
                            image,
                            lang=fallback_language,
                            config="--psm 6",
                        )
                        if page_text.strip():
                            break
                    except Exception:
                        continue
                if page_text:
                    pages.append(page_text)
                else:
                    raise RuntimeError("не знайдено доступну мову Tesseract")
            except Exception as exc:
                return {}, "", f"Tesseract не налаштований: {exc}"
    text = "\n".join(page for page in pages if page).strip()
    data = parse_receipt_text(text)
    return data, text, ""


def receipt_summary(data, error=""):
    if error:
        return f"⚠️ Не вдалося зберегти файл: {esc(error)}"
    if not data:
        return "🧾 Квитанція доступна для ручної перевірки."
    fields = [
        ("№ квитанції", data.get("receipt_number")),
        ("Банк", data.get("bank")),
        ("Перевірка банку", data.get("bank_match")),
        ("Сума", data.get("amount")),
        ("Перевірка суми", data.get("amount_match")),
        ("Відправник", data.get("sender_name")),
        ("Одержувач", data.get("receiver_name")),
        ("Дата операції", data.get("operation_datetime")),
    ]
    visible = "\n".join(f"• {label}: <b>{esc(value)}</b>" for label, value in fields if value)
    return f"🧾 <b>Потрібна ручна перевірка</b>\n{visible or '• Перевірте квитанцію вручну'}"


REVIEW_TYPES = (
    "buy_stars", "buy_ton", "withdraw_stars", "telegram_premium",
    "nft", "nft_return", "tg_number", "coder", "sell_ton", "sell_stars",
)
REVIEW_TYPES_SQL = "(" + ",".join(f"'{t}'" for t in REVIEW_TYPES) + ")"


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


db = sqlite3.connect(DB_PATH)
db.row_factory = sqlite3.Row

db.executescript(
    """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    language TEXT DEFAULT '',
    balance_stars INTEGER DEFAULT 0,
    bought_stars INTEGER DEFAULT 0,
    bought_ton REAL DEFAULT 0,
    premium_months INTEGER DEFAULT 0,
    spent_uah REAL DEFAULT 0,
    invited INTEGER DEFAULT 0,
    referrer_id INTEGER,
    referral_earnings_stars INTEGER DEFAULT 0,
    referral_balance_stars INTEGER DEFAULT 0,
    status TEXT DEFAULT 'Новачок',
    registered_at TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS payment_settings (
    name TEXT PRIMARY KEY,
    encrypted_value TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by INTEGER
);

CREATE TABLE IF NOT EXISTS payment_methods (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    method_type TEXT NOT NULL DEFAULT 'other',
    encrypted_details TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS required_channels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    chat_id TEXT NOT NULL,
    invite_url TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(chat_id)
);

CREATE TABLE IF NOT EXISTS moderators (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    added_by INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS support_tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    source_message_id INTEGER,
    status TEXT NOT NULL DEFAULT 'open',
    claimed_by INTEGER,
    claimed_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    order_type TEXT NOT NULL,
    quantity TEXT NOT NULL,
    amount REAL NOT NULL,
    payment_method TEXT,
    receipt_file_id TEXT,
    receipt_type TEXT,
    status TEXT DEFAULT 'waiting_payment',
    created_at TEXT NOT NULL,
    admin_note TEXT,
    ton_wallet TEXT,
    referral_rewarded INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS referral_withdrawals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    amount_stars INTEGER NOT NULL,
    ton_wallet TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    admin_id INTEGER,
    admin_note TEXT,
    created_at TEXT NOT NULL,
    processed_at TEXT
);

CREATE TABLE IF NOT EXISTS receipt_archive (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    receipt_file_id TEXT NOT NULL,
    receipt_type TEXT,
    receipt_file_name TEXT,
    receipt_ocr_text TEXT,
    receipt_data_json TEXT,
    receipt_parsed_at TEXT,
    receipt_error TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS payment_invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL,
    provider TEXT NOT NULL,
    invoice_id TEXT NOT NULL,
    payment_url TEXT,
    currency TEXT,
    amount REAL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    UNIQUE(provider, invoice_id)
);

CREATE TABLE IF NOT EXISTS customer_reviews (
    order_id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    screenshot_file_id TEXT,
    screenshot_type TEXT,
    rating INTEGER CHECK (rating BETWEEN 1 AND 5),
    comment TEXT,
    comment_html TEXT,
    review_no INTEGER,
    reward_stars INTEGER NOT NULL DEFAULT 0,
    reward_paid INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'waiting_rating',
    channel_message_id INTEGER,
    publish_error TEXT,
    created_at TEXT NOT NULL,
    published_at TEXT
);

CREATE TABLE IF NOT EXISTS balance_adjustments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    admin_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    amount INTEGER NOT NULL,
    balance_before INTEGER NOT NULL,
    balance_after INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ui_messages (
    user_id INTEGER PRIMARY KEY,
    chat_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    screen_key TEXT
);

CREATE TABLE IF NOT EXISTS raffles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_stars INTEGER NOT NULL,
    pool_stars INTEGER NOT NULL DEFAULT 0,
    rules TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    created_by INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    winner_id INTEGER,
    prize_stars INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS raffle_entries (
    raffle_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    joined_at TEXT NOT NULL,
    PRIMARY KEY (raffle_id, user_id)
);

CREATE TABLE IF NOT EXISTS raffle_contributions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    raffle_id INTEGER NOT NULL,
    order_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    purchased_stars INTEGER NOT NULL,
    contributed_stars INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (raffle_id, order_id)
);

CREATE TABLE IF NOT EXISTS raffle_consents (
    raffle_id INTEGER NOT NULL,
    order_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('accepted','declined')),
    created_at TEXT NOT NULL,
    PRIMARY KEY (raffle_id, order_id)
);
""")

def ensure_column(table: str, column: str, definition: str):
    cols = {row["name"] for row in db.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        db.commit()


ensure_column("orders", "ton_wallet", "TEXT")
ensure_column("orders", "receipt_ocr_text", "TEXT")
ensure_column("orders", "receipt_data_json", "TEXT")
ensure_column("orders", "receipt_parsed_at", "TEXT")
ensure_column("orders", "receipt_error", "TEXT")
ensure_column("ui_messages", "screen_key", "TEXT")
ensure_column("orders", "invoice_id", "TEXT")
ensure_column("orders", "payment_url", "TEXT")
ensure_column("orders", "payment_currency", "TEXT")
ensure_column("orders", "payment_amount", "REAL")
ensure_column("orders", "withdrawal_source", "TEXT NOT NULL DEFAULT 'main'")
ensure_column("orders", "withdrawal_reserved", "INTEGER NOT NULL DEFAULT 0")
ensure_column("users", "language", "TEXT")
ensure_column("users", "referrer_id", "INTEGER")
ensure_column("users", "premium_months", "INTEGER NOT NULL DEFAULT 0")
ensure_column("users", "referral_earnings_stars", "INTEGER NOT NULL DEFAULT 0")
ensure_column("users", "referral_balance_stars", "INTEGER NOT NULL DEFAULT 0")
ensure_column("orders", "claimed_by", "INTEGER")
ensure_column("orders", "claimed_at", "TEXT")
ensure_column("orders", "recipient", "TEXT")
ensure_column("orders", "recipient_id", "INTEGER")
ensure_column("orders", "item_id", "INTEGER")
ensure_column("orders", "delivery_data", "TEXT")
ensure_column("orders", "code_requests", "INTEGER NOT NULL DEFAULT 0")
db.execute(
    """CREATE TABLE IF NOT EXISTS nft_listings (
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           seller_id INTEGER NOT NULL,
           nft_link TEXT NOT NULL,
           price_uah REAL NOT NULL,
           price_stars REAL NOT NULL,
           price_ton REAL NOT NULL,
           seller_card TEXT NOT NULL,
           seller_stars_user TEXT NOT NULL,
           seller_ton_wallet TEXT NOT NULL,
           description TEXT NOT NULL DEFAULT '',
           status TEXT NOT NULL DEFAULT 'awaiting_transfer',
           buyer_order_id INTEGER,
           created_at TEXT NOT NULL,
           listed_at TEXT
       )"""
)
db.execute(
    """CREATE TABLE IF NOT EXISTS catalog_items (
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           kind TEXT NOT NULL,
           title TEXT NOT NULL,
           description TEXT NOT NULL DEFAULT '',
           price REAL NOT NULL,
           emoji_id TEXT NOT NULL DEFAULT '',
           active INTEGER NOT NULL DEFAULT 1,
           created_at TEXT NOT NULL
       )"""
)

# Spanix referral dice and non-cash store bonus points.
db.executescript("""
CREATE TABLE IF NOT EXISTS spanix_bonus_balances (
    user_id INTEGER PRIMARY KEY,
    balance INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS spanix_dice_test_balances (
    user_id INTEGER PRIMARY KEY,
    points INTEGER NOT NULL DEFAULT 0,
    test_stars INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS spanix_dice_test_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    face INTEGER NOT NULL,
    points_added INTEGER NOT NULL DEFAULT 10,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS spanix_dice_claims (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    referrals_count INTEGER NOT NULL DEFAULT 10,
    referral_ids TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    reviewed_at TEXT,
    reviewed_by INTEGER
);
CREATE TABLE IF NOT EXISTS spanix_dice_spins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'available',
    result INTEGER,
    reward INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    used_at TEXT
);
CREATE TABLE IF NOT EXISTS spanix_bonus_redemptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    item_id INTEGER NOT NULL,
    item_title TEXT NOT NULL,
    points INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    processed_at TEXT,
    processed_by INTEGER
);
""")
db.commit()

ensure_column("catalog_items", "stock", "INTEGER")
ensure_column("catalog_items", "cost_price", "REAL NOT NULL DEFAULT 0")
ensure_column("orders", "cost_amount", "REAL")

# Fixed loyalty exchange packs: points are not cash and cannot be withdrawn.
BONUS_STARS_PACKAGES = {
    "15 Telegram Stars": {"stars": 15, "points": 50},
    "50 Telegram Stars": {"stars": 50, "points": 100},
    "100 Telegram Stars": {"stars": 100, "points": 200},
}
for _title, _pack in BONUS_STARS_PACKAGES.items():
    _existing = db.execute(
        "SELECT id FROM catalog_items WHERE kind='bonus_stars' AND title=? ORDER BY id LIMIT 1",
        (_title,),
    ).fetchone()
    if _existing:
        db.execute(
            "UPDATE catalog_items SET description=?,price=?,active=1,stock=NULL WHERE id=?",
            (f"Обмін бонусів на {_pack['stars']} Telegram Stars", _pack["points"] / 100, _existing["id"]),
        )
    else:
        db.execute(
            "INSERT INTO catalog_items(kind,title,description,price,emoji_id,active,created_at,stock) VALUES('bonus_stars',?,?,?,?,1,?,NULL)",
            (_title, f"Обмін бонусів на {_pack['stars']} Telegram Stars", _pack["points"] / 100, "⭐", now()),
        )
db.commit()
ensure_column("nft_listings", "description", "TEXT NOT NULL DEFAULT ''")
ensure_column("orders", "referral_rewarded", "INTEGER NOT NULL DEFAULT 0")
ensure_column("orders", "admin_note_html", "TEXT")
ensure_column("customer_reviews", "comment_html", "TEXT")
ensure_column("customer_reviews", "review_no", "INTEGER")
ensure_column("customer_reviews", "reward_stars", "INTEGER NOT NULL DEFAULT 0")
db.execute(
    """INSERT OR IGNORE INTO payment_invoices(
           order_id,provider,invoice_id,payment_url,currency,amount,status,created_at
       )
       SELECT id,payment_method,invoice_id,payment_url,payment_currency,
              payment_amount,'pending',created_at
       FROM orders
       WHERE payment_method IN ('tonkeeper','cryptobot')
         AND invoice_id IS NOT NULL AND invoice_id!=''"""
)
ensure_column("customer_reviews", "reward_paid", "INTEGER NOT NULL DEFAULT 0")
ensure_column("customer_reviews", "prompt_sent_at", "TEXT")
# Review numbering is administrator-controlled and may intentionally repeat.
# Drop the old unique index on existing installations before creating a
# non-unique lookup index.
db.execute("DROP INDEX IF EXISTS idx_customer_reviews_review_no")
db.execute(
    """CREATE INDEX IF NOT EXISTS idx_customer_reviews_review_no
       ON customer_reviews(review_no) WHERE review_no IS NOT NULL"""
)
db.execute(
    """UPDATE customer_reviews
       SET status='waiting_rating'
       WHERE status='waiting_screenshot'"""
)
db.execute(
    """UPDATE customer_reviews
       SET status='skipped'
       WHERE status IN ('waiting_rating','waiting_comment')
         AND order_id IN (
             SELECT id FROM orders
             WHERE order_type NOT IN ('buy_stars','buy_ton','withdraw_stars','telegram_premium','nft','tg_number','coder','sell_ton')
         )"""
)
db.execute(
    """UPDATE customer_reviews
       SET status='waiting_rating'
       WHERE status='ready_to_publish' AND rating IS NULL"""
)
db.execute(
    """UPDATE customer_reviews
       SET status='waiting_comment'
       WHERE status='ready_to_publish'
         AND rating IS NOT NULL
         AND NULLIF(TRIM(COALESCE(comment,'')),'') IS NULL"""
)
db.execute(
    """UPDATE customer_reviews
       SET status='pending_moderation'
       WHERE status='ready_to_publish'
         AND rating IS NOT NULL
         AND NULLIF(TRIM(COALESCE(comment,'')),'') IS NOT NULL"""
)
db.execute(
    """UPDATE customer_reviews
       SET status='publish_failed',
           publish_error=COALESCE(
               NULLIF(TRIM(COALESCE(publish_error,'')),''),
               'Публікація перервалася під час роботи бота. Перевірте канал перед повторною спробою, щоб уникнути дубля.'
           )
       WHERE status='publishing'"""
)
db.commit()

# Preserve receipts saved by an earlier version before the archive table
# existed. This migration is idempotent for each order/file pair.
db.execute(
    """INSERT INTO receipt_archive(
           order_id,user_id,receipt_file_id,receipt_type,receipt_ocr_text,
           receipt_data_json,receipt_parsed_at,receipt_error,created_at
       )
       SELECT orders.id,orders.user_id,orders.receipt_file_id,orders.receipt_type,
              orders.receipt_ocr_text,orders.receipt_data_json,
              orders.receipt_parsed_at,orders.receipt_error,
              COALESCE(orders.receipt_parsed_at, orders.created_at)
       FROM orders
       WHERE orders.receipt_file_id IS NOT NULL
         AND NOT EXISTS (
             SELECT 1
             FROM receipt_archive
             WHERE receipt_archive.order_id=orders.id
               AND receipt_archive.receipt_file_id=orders.receipt_file_id
         )"""
)
db.commit()


MODERATOR_IDS = set()


def refresh_staff_ids():
    """Load persistent moderators without granting them full admin access."""
    MODERATOR_IDS.clear()
    MODERATOR_IDS.update(
        int(row["user_id"])
        for row in db.execute("SELECT user_id FROM moderators").fetchall()
    )


refresh_staff_ids()


def is_owner(user_id):
    return int(user_id) in OWNER_IDS


def is_admin(user_id):
    return int(user_id) in ADMIN_IDS


def is_staff(user_id):
    return is_admin(user_id) or int(user_id) in MODERATOR_IDS


def staff_ids():
    return ADMIN_IDS | MODERATOR_IDS


DEFAULTS = {
    "stars_rate": "0.73",
    "ton_rate": "66.71",
    "ton_buy_rate": "0",
    "stars_cost_rate": "0.70",
    "ton_cost_rate": "48",
    "premium_margin_1": "35",
    "premium_margin_other": "50",
    "nft_fee": "30",
    "nft_return_fee": "30",
    "tg_account_mode": "support",
    "ton_payment_rate": os.getenv("TON_PAYMENT_UAH_RATE", "66.71"),
    "usdt_rate": USDT_UAH_RATE,
    "premium_price_1": "0",
    "premium_price_3": "0",
    "premium_price_6": "0",
    "premium_price_12": "0",
    "min_withdraw": "50",
    "referral_percent": "10",
    "support": SUPPORT_USERNAME,
    "reviews_url": REVIEWS_URL,
    "review_next_number": "1",
    # This is a reporting checkpoint, not a data deletion flag. Resetting
    # statistics keeps users, orders and receipts intact.
    "stats_reset_at": "",
    # This is an archive checkpoint, not a data deletion flag. Resetting the
    # receipts screen keeps the source records available in the database.
    "receipts_reset_at": "",
    # Empty values mean that the bundled asset is used. Custom Telegram
    # file_ids are stored here and therefore survive restarts and redeploys.
    "banner_language": "",
    "banner_welcome": "",
}
for banner_key in UI_BANNER_KEYS:
    DEFAULTS.setdefault(f"banner_{banner_key}", "")
for method, details in BANK_DETAILS.items():
    DEFAULTS[f"bank_{method}"] = details
for key, value in DEFAULTS.items():
    db.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (key, value))
# One-time reset: all menu buttons start without colour.
if not db.execute("SELECT 1 FROM settings WHERE key='styles_reset_v1'").fetchone():
    db.execute("DELETE FROM settings WHERE key LIKE 'menu_style:%'")
    db.execute("INSERT INTO settings(key,value) VALUES('styles_reset_v1','1')")
# Checkpoints that must be written once, at the first start of this version.
db.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('inline_ui_since',?)", (now(),))
db.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('review_stars_since',?)", (now(),))
db.commit()


def setting(key):
    row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else ""


def set_setting(key, value):
    db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (key, str(value)))
    db.commit()


TECH_DEFAULT_TEXT = "🛠 Технічна перерва\n\nМи оновлюємо сервіс. Скоро повернемось — дякуємо за терпіння!"


def tech_state():
    on = setting("tech_on") == "1"
    text = str(setting("tech_text") or "").strip() or TECH_DEFAULT_TEXT
    return on, text


def tech_blocks(user_id):
    """True, якщо увімкнена технічна перерва і користувач — не персонал."""
    on, _ = tech_state()
    return bool(on and not is_staff(user_id))


def calculate_order_cost(order_type, quantity, amount, item=None):
    """Snapshot the acquisition cost in UAH when an order is created."""
    try:
        qty = float(quantity)
        sale = float(amount or 0)
    except (TypeError, ValueError):
        qty, sale = 0.0, 0.0
    if order_type == "buy_stars":
        return round(max(0.0, qty * float_setting("stars_cost_rate", 0.70)), 2)
    if order_type == "buy_ton":
        # Acquisition costs are booked when Gram is bought from a customer (sell_ton).
        return 0.0
    if order_type == "nft":
        return round(max(0.0, sale / 2), 2)
    if order_type == "telegram_premium":
        margin = float_setting("premium_margin_1", 35.0) if int(qty or 0) == 1 else float_setting("premium_margin_other", 50.0)
        return round(max(0.0, sale - margin), 2)
    if item is not None:
        try:
            cost = float(item["cost_price"] or 0)
        except (TypeError, ValueError, KeyError):
            cost = 0.0
        if order_type == "nft" and cost <= 0:
            cost = sale / 2
        if order_type == "tg_number" and cost <= 0:
            cost = max(0.0, float(item["price"] or sale) / 2)
        return round(max(0.0, cost), 2)
    return 0.0


def premium_price(months):
    try:
        value = float(setting(f"premium_price_{int(months)}"))
        return value if math.isfinite(value) and value > 0 else 0.0
    except (TypeError, ValueError):
        return 0.0


def premium_months_uk(months):
    months = int(months)
    if months == 1:
        return "1 місяць"
    return f"{months} місяці" if months == 3 else f"{months} місяців"


def premium_duration_label(months, language="uk"):
    months = int(months)
    return {
        "uk": {1: "1 місяць", 3: "3 місяці", 6: "6 місяців", 12: "12 місяців"},
        "ru": {1: "1 месяц", 3: "3 месяца", 6: "6 месяцев", 12: "12 месяцев"},
        "en": {1: "1 month", 3: "3 months", 6: "6 months", 12: "12 months"},
    }[language][months]


def order_type_title(order):
    order_type = order["order_type"]
    if order_type == "telegram_premium":
        return "Telegram Premium"
    if order_type == "telegram_gift":
        return "Telegram Подарунок"
    if order_type == "nft":
        return "NFT"
    if order_type == "tg_number":
        return "ТГ акаунт"
    if order_type == "nft_return":
        return "Повернення NFT"
    if order_type == "coder":
        try:
            details = json.loads(order["delivery_data"] or "{}")
            if details.get("type") == "standoff_boost":
                return "Буст Standoff 2"
            if details.get("type") == "spanix_design":
                return f"Дизайн та монтаж · {details.get('title') or order['quantity']}"
        except (TypeError, ValueError, KeyError):
            pass
        return "Послуга кодера"
    if order_type == "buy_stars":
        return "Stars"
    return order_type


def order_quantity_title(order):
    if order["order_type"] == "telegram_premium":
        return premium_months_uk(order["quantity"])
    return str(order["quantity"])


def delete_settings_like(pattern):
    db.execute("DELETE FROM settings WHERE key LIKE ?", (pattern,))
    db.commit()


def menu_label(key, language):
    """Return an admin override, falling back to the built-in translation."""
    override = setting(f"menu_label:{key}:{language}")
    return override or MENU_LABELS[key].get(language, MENU_LABELS[key]["uk"])


def menu_emoji(key):
    return setting(f"menu_emoji:{key}") or MENU_DEFAULT_EMOJI[key]


def menu_style(key):
    value = setting(f"menu_style:{key}")
    return (
        value
        if value in {"primary", "success", "danger", "transparent"}
        else MENU_DEFAULT_STYLES[key]
    )


def custom_emoji_id_from_message(message):
    """Extract the first Telegram Premium Emoji entity from a message."""
    return next(
        (
            entity.custom_emoji_id
            for entity in (message.entities or [])
            if entity.type == "custom_emoji" and entity.custom_emoji_id
        ),
        None,
    )


def required_channels():
    return db.execute(
        "SELECT * FROM required_channels WHERE active=1 ORDER BY id"
    ).fetchall()


def normalize_channel_url(value):
    value = (value or "").strip()
    if value.startswith(("t.me/", "telegram.me/")):
        return f"https://{value}"
    if value.startswith((
        "https://t.me/", "http://t.me/",
        "https://telegram.me/", "http://telegram.me/",
    )):
        return value
    return None


def public_chat_link_username(value):
    """Extract a public Telegram username from a link.

    Telegram's Bot API cannot resolve a private invite link to a chat ID.
    Public channel/group links are resolvable through get_chat and are the
    only safe format when the admin should enter just one link.
    """
    normalized = normalize_channel_url(value)
    if not normalized:
        return None
    match = re.fullmatch(
        r"https?://(?:t\.me|telegram\.me)/([A-Za-z0-9_]{5,32})/?",
        normalized,
        re.IGNORECASE,
    )
    return match.group(1) if match else None


async def resolve_required_chat_link(value):
    """Resolve and validate a public channel/group link for subscriptions."""
    username = public_chat_link_username(value)
    if not username:
        raise ValueError(
            "Надішліть публічне посилання виду https://t.me/username. "
            "Приватні invite-посилання Telegram Bot API не може розпізнати."
        )

    chat = await bot.get_chat(f"@{username}")
    if chat.type not in {"channel", "supergroup", "group"}:
        raise ValueError("Посилання має вести на канал або групу Telegram.")

    bot_user = await bot.get_me()
    bot_member = await bot.get_chat_member(chat.id, bot_user.id)
    if bot_member.status not in {"creator", "administrator"}:
        raise ValueError(
            "Спочатку додайте бота адміністратором цього каналу або групи."
        )

    title = chat.title or f"@{username}"
    invite_url = f"https://t.me/{chat.username or username}"
    return str(chat.id), title[:100], invite_url


async def user_has_required_subscriptions(user_id):
    """Check every required channel; the bot must be an admin to verify members."""
    channels = required_channels()
    if not channels:
        return True

    try:
        bot_user = await bot.get_me()
    except Exception as exc:
        print(f"Subscription check: cannot identify bot: {exc}", flush=True)
        return False

    for channel in channels:
        chat_id = channel["chat_id"]
        try:
            # Telegram only reliably allows checking arbitrary channel members
            # when this bot is an administrator in the channel.
            bot_member = await bot.get_chat_member(chat_id, bot_user.id)
            if bot_member.status not in {"creator", "administrator"}:
                print(
                    f"Subscription check unavailable: bot is not an admin in "
                    f"required channel {chat_id} (status={bot_member.status}).",
                    flush=True,
                )
                return False

            member = await bot.get_chat_member(chat_id, int(user_id))
            if member.status not in {"creator", "administrator", "member"} and not (
                member.status == "restricted" and getattr(member, "is_member", False)
            ):
                return False
        except Exception as exc:
            print(
                f"Subscription check failed for channel {chat_id}, user {user_id}: "
                f"{type(exc).__name__}: {exc}. Check that the bot is an administrator "
                f"and that the saved channel ID is correct.",
                flush=True,
            )
            return False
    return True


def required_subscription_text():
    channels = required_channels()
    return (
        "🔒 <b>Підписка потрібна</b>\n\n"
        "Щоб користуватися ботом, підпишіться на всі канали та групи нижче, "
        "а потім натисніть «Перевірити підписку».\n\n"
        f"📢 Обов’язкових чатів: <b>{len(channels)}</b>"
    )


def required_subscription_kb():
    builder = InlineKeyboardBuilder()
    for channel in required_channels():
        builder.row(kb_button(
            f"📢 {channel['title']}",
            style="primary",
            url=channel["invite_url"],
        ))
    builder.row(kb_button(
        "✅ Перевірити підписку",
        emoji_id=EMOJI_POOL[27],
        style="success",
        callback_data="required:check",
    ))
    return builder.as_markup()


def delete_setting(key):
    db.execute("DELETE FROM settings WHERE key=?", (key,))
    db.commit()


def payment_settings_fernet():
    """Return the encryption key used for payment credentials.

    SESSION_SECRET is preferred when the host provides it.  The bot already
    requires BOT_TOKEN to start, so it is a safe-enough deployment fallback
    for installations where the owner does not want to configure a second
    secret.  This keeps payment setup inside the admin panel: the owner only
    enters the CryptoBot token or Gram wallet address.
    """
    secret = os.getenv("SESSION_SECRET", "").strip() or BOT_TOKEN.strip()
    if not secret:
        return None
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode("utf-8")).digest())
    return Fernet(key)


def payment_setting(name):
    row = db.execute(
        "SELECT encrypted_value FROM payment_settings WHERE name=?",
        (name,),
    ).fetchone()
    if row:
        fernet = payment_settings_fernet()
        if fernet:
            try:
                return fernet.decrypt(row["encrypted_value"].encode("utf-8")).decode("utf-8")
            except InvalidToken:
                print(f"Unable to decrypt payment setting {name}.", flush=True)
    return os.getenv(name, "").strip()


def save_payment_setting(name, value, updated_by):
    fernet = payment_settings_fernet()
    if not fernet:
        raise RuntimeError(
            "Не вдалося підготувати шифрування. Перевірте, що BOT_TOKEN налаштований."
        )
    encrypted_value = fernet.encrypt(value.strip().encode("utf-8")).decode("utf-8")
    db.execute(
        """
        INSERT INTO payment_settings(name, encrypted_value, updated_at, updated_by)
        VALUES(?,?,?,?)
        ON CONFLICT(name) DO UPDATE SET
            encrypted_value=excluded.encrypted_value,
            updated_at=excluded.updated_at,
            updated_by=excluded.updated_by
        """,
        (name, encrypted_value, now(), updated_by),
    )
    db.commit()


def payment_setting_configured(name):
    return bool(payment_setting(name))


def payment_method_fernet():
    """Use the same optional-secret policy for custom payment details."""
    return payment_settings_fernet()


def payment_method_details(method_id):
    row = db.execute(
        "SELECT encrypted_details FROM payment_methods WHERE id=? AND active=1",
        (method_id,),
    ).fetchone()
    if not row:
        return ""
    fernet = payment_method_fernet()
    if not fernet:
        return ""
    try:
        return fernet.decrypt(row["encrypted_details"].encode("utf-8")).decode("utf-8")
    except InvalidToken:
        print(f"Unable to decrypt custom payment method {method_id}.", flush=True)
        return ""


def save_payment_method(name, method_type, details, method_id=None):
    fernet = payment_method_fernet()
    if not fernet:
        raise RuntimeError("Не вдалося підготувати локальне шифрування платежів.")
    encrypted_details = fernet.encrypt(details.strip().encode("utf-8")).decode("utf-8")
    timestamp = now()
    if method_id:
        db.execute(
            """UPDATE payment_methods
               SET name=?,method_type=?,encrypted_details=?,updated_at=?
               WHERE id=?""",
            (name.strip(), method_type, encrypted_details, timestamp, method_id),
        )
    else:
        db.execute(
            """INSERT INTO payment_methods(
                   name,method_type,encrypted_details,active,created_at,updated_at
               ) VALUES(?,?,?,1,?,?)""",
            (name.strip(), method_type, encrypted_details, timestamp, timestamp),
        )
    db.commit()


def ensure_user(user, referrer_id=None):
    valid_referrer_id = referrer_id
    if (
        not valid_referrer_id
        or valid_referrer_id == user.id
        or not db.execute(
            "SELECT 1 FROM users WHERE id=?",
            (valid_referrer_id,),
        ).fetchone()
    ):
        valid_referrer_id = None

    row = db.execute("SELECT id FROM users WHERE id=?", (user.id,)).fetchone()
    if not row:
        db.execute(
            """INSERT INTO users(
                   id,username,first_name,referrer_id,registered_at
               ) VALUES(?,?,?,?,?)""",
            (
                user.id,
                user.username,
                user.first_name,
                valid_referrer_id,
                now(),
            ),
        )
        if valid_referrer_id:
            db.execute(
                "UPDATE users SET invited=invited+1 WHERE id=?",
                (valid_referrer_id,),
            )
    else:
        db.execute(
            "UPDATE users SET username=?, first_name=? WHERE id=?",
            (user.username, user.first_name, user.id),
        )
        if valid_referrer_id:
            cursor = db.execute(
                """UPDATE users SET referrer_id=?
                   WHERE id=? AND referrer_id IS NULL""",
                (valid_referrer_id, user.id),
            )
            if cursor.rowcount == 1:
                db.execute(
                    "UPDATE users SET invited=invited+1 WHERE id=?",
                    (valid_referrer_id,),
                )
    db.commit()


def referrer_id_from_start(text):
    """Read /start ref_<user_id> without trusting arbitrary arguments."""
    parts = (text or "").split(maxsplit=1)
    if len(parts) != 2:
        return None
    match = re.fullmatch(r"(?:ref|referral)_(\d+)", parts[1].strip(), re.IGNORECASE)
    if not match:
        return None
    candidate = int(match.group(1))
    return candidate if db.execute(
        "SELECT 1 FROM users WHERE id=?", (candidate,)
    ).fetchone() else None


LANGUAGE_NAMES = {
    "uk": "Українська",
    "ru": "Русский",
    "en": "English",
}

MENU_LABELS = {
    "buy_stars": {"uk": "Купити Stars", "ru": "Купить Stars", "en": "Buy Stars"},
    "buy_ton": {"uk": "Купити/Продати Gram", "ru": "Купить/Продать Gram", "en": "Buy/Sell Gram"},
    "nft": {"uk": "NFT Маркет", "ru": "NFT Маркет", "en": "NFT Market"},
    "tg_accounts": {"uk": "ТГ акаунти", "ru": "ТГ аккаунты", "en": "TG accounts"},
    "coder": {"uk": "Послуги кодера", "ru": "Услуги кодера", "en": "Coder services"},
    "premium": {"uk": "Telegram Premium", "ru": "Telegram Premium", "en": "Telegram Premium"},
    "withdraw": {"uk": "Вивести Stars", "ru": "Вывести Stars", "en": "Withdraw Stars"},
    "sell": {"uk": "Продати Stars", "ru": "Продать Stars", "en": "Sell Stars"},
    "profile": {"uk": "Профіль", "ru": "Профиль", "en": "Profile"},
    "referrals": {"uk": "Реферали", "ru": "Рефералы", "en": "Referrals"},
    "calculator": {"uk": "Калькулятор", "ru": "Калькулятор", "en": "Calculator"},
    "reviews": {"uk": "Відгуки", "ru": "Отзывы", "en": "Reviews"},
    "support": {"uk": "Підтримка", "ru": "Поддержка", "en": "Support"},
    "language": {"uk": "🌐 Мова", "ru": "🌐 Язык", "en": "🌐 Language"},
}

MENU_BUTTON_TITLES = {
    "buy_stars": "Купити Stars",
    "buy_ton": "Купити/Продати Gram",
    "nft": "NFT Маркет",
    "premium": "Telegram Premium",
    "tg_accounts": "ТГ акаунти",
    "coder": "Послуги кодера",
    "profile": "Профіль",
    "calculator": "Калькулятор",
    "reviews": "Відгуки",
    "support": "Підтримка",
}

MENU_DEFAULT_STYLES = {
    key: "transparent"
    for key in (
        "buy_stars", "buy_ton", "nft", "tg_accounts", "coder", "premium",
        "withdraw", "sell", "profile", "referrals", "calculator", "reviews",
        "support", "language",
    )
}

MENU_DEFAULT_EMOJI = {
    "buy_stars": MAIN_EMOJI["buy_stars"],
    "buy_ton": MAIN_EMOJI["buy_gram"],
    "nft": EMOJI_POOL[11],
    "tg_accounts": EMOJI_POOL[3],
    "coder": EMOJI_POOL[27],
    "premium": MAIN_EMOJI["premium"],
    "withdraw": MAIN_EMOJI["withdraw_stars"],
    "sell": MAIN_EMOJI["sell_stars"],
    "profile": MAIN_EMOJI["profile"],
    "referrals": EMOJI_POOL[16],
    "calculator": MAIN_EMOJI["calculator"],
    "reviews": MAIN_EMOJI["reviews"],
    "support": MAIN_EMOJI["support"],
    "language": EMOJI_POOL[27],
}

def _tr(ru, en):
    return {"ru": ru, "en": en}


# Most of the bot was written before the language selector was added and
# contains Ukrainian copy in handlers. Keep the business logic unchanged and
# translate outgoing text and keyboard labels in one place instead.
LOCALIZED_TEXT = {
    "Головне меню": _tr("Главное меню", "Main menu"),
    "Оберіть потрібний розділ нижче 👇": _tr(
        "Выберите нужный раздел ниже 👇", "Choose a section below 👇"
    ),
    "Оберіть мову інтерфейсу": _tr(
        "Выберите язык интерфейса", "Choose interface language"
    ),
    "Вкажіть кількість Stars": _tr("Укажите количество Stars", "Enter the Stars amount"),
    "від": _tr("от", "from"),
    "Введіть коректну кількість Stars": _tr(
        "Введите корректное количество Stars", "Enter a valid Stars amount"
    ),
    "До оплати": _tr("К оплате", "Amount to pay"),
    "Кількість": _tr("Количество", "Quantity"),
    "Оберіть спосіб оплати": _tr("Выберите способ оплаты", "Choose a payment method"),
    "Оберіть банк для оплати": _tr(
        "Выберите банк для оплаты", "Choose a bank for payment"
    ),
    "Власна кількість Stars": _tr(
        "Своё количество Stars", "Custom Stars amount"
    ),
    "Оберіть кількість Stars": _tr(
        "Выберите количество Stars", "Choose Stars amount"
    ),
    "Актуальний курс": _tr("Актуальный курс", "Current rate"),
    "грн / 1 Star": _tr("грн / 1 Star", "UAH / 1 Star"),
    "Назад": _tr("Назад", "Back"),
    "Скасувати": _tr("Отменить", "Cancel"),
    "Скасувати замовлення": _tr("Отменить заказ", "Cancel order"),
    "Українська картка": _tr("Украинская карта", "Ukrainian card"),
    "Я оплатив — надіслати квитанцію": _tr(
        "Я оплатил — отправить квитанцию", "I paid — send receipt"
    ),
    "Перевірити оплату": _tr("Проверить оплату", "Check payment"),
    "Оплатити рахунок": _tr("Оплатить счёт", "Pay invoice"),
    "Перейти в Tonkeeper": _tr("Перейти в Tonkeeper", "Open Tonkeeper"),
    "Замовлення не знайдено": _tr("Заказ не найден", "Order not found"),
    "Оплата через Tonkeeper": _tr("Оплата через Tonkeeper", "Payment via Tonkeeper"),
    "Оплата через CryptoBot": _tr("Оплата через CryptoBot", "Payment via CryptoBot"),
    "Рахунок CryptoBot": _tr("Счёт CryptoBot", "CryptoBot invoice"),
    "Оберіть валюту рахунку": _tr(
        "Выберите валюту счёта", "Choose invoice currency"
    ),
    "Відкрийте рахунок, оплатіть його та натисніть": _tr(
        "Откройте счёт, оплатите его и нажмите",
        "Open the invoice, pay it, then tap",
    ),
    "Перейдіть у Tonkeeper, виконайте оплату та натисніть": _tr(
        "Перейдите в Tonkeeper, выполните оплату и нажмите",
        "Open Tonkeeper, complete the payment, then tap",
    ),
    "Платіж уже знайдений і переданий адміністратору": _tr(
        "Платёж уже найден и передан администратору",
        "Payment was found and sent to the administrator",
    ),
    "Спочатку створіть рахунок через Tonkeeper": _tr(
        "Сначала создайте счёт через Tonkeeper",
        "Create an invoice through Tonkeeper first",
    ),
    "Спочатку створіть рахунок CryptoBot": _tr(
        "Сначала создайте счёт CryptoBot",
        "Create a CryptoBot invoice first",
    ),
    "Платіж поки не знайдений": _tr(
        "Платёж пока не найден", "Payment has not been found yet"
    ),
    "Рахунок ще не оплачений": _tr(
        "Счёт ещё не оплачен", "The invoice has not been paid yet"
    ),
    "Платіж знайдений": _tr("Платёж найден", "Payment found"),
    "передано адміністратору на підтвердження": _tr(
        "передан администратору на подтверждение",
        "sent to the administrator for confirmation",
    ),
    "Реквізити": _tr("Реквизиты", "Payment details"),
    "Після оплати надішліть квитанцію": _tr(
        "После оплаты отправьте квитанцию", "Send the receipt after payment"
    ),
    "Дію скасовано": _tr("Действие отменено", "Action cancelled"),
    "Курс Gram": _tr("Курс Gram", "Gram rate"),
    "Вкажіть кількість Gram для покупки": _tr(
        "Укажите количество Gram для покупки", "Enter the amount of Gram to buy"
    ),
    "Мінімальна кількість": _tr("Минимальное количество", "Minimum amount"),
    "Введіть коректну кількість Gram": _tr(
        "Введите корректное количество Gram", "Enter a valid Gram amount"
    ),
    "Недостатньо коштів": _tr("Недостаточно средств", "Insufficient funds"),
    "Ваш баланс": _tr("Ваш баланс", "Your balance"),
    "Мінімум для виводу": _tr("Минимум для вывода", "Minimum withdrawal"),
    "Вкажіть кількість Stars для виводу": _tr(
        "Укажите количество Stars для вывода",
        "Enter the amount of Stars to withdraw",
    ),
    "Введіть ціле число": _tr("Введите целое число", "Enter a whole number"),
    "Мінімальна сума для виводу": _tr(
        "Минимальная сумма для вывода", "Minimum withdrawal amount"
    ),
    "Запит на вивід": _tr("Запрос на вывод", "Withdrawal request"),
    "створено": _tr("создан", "created"),
    "Очікуйте обробки заявки адміністратором": _tr(
        "Ожидайте обработки заявки администратором",
        "Wait for the administrator to process the request",
    ),
    "Вкажіть кількість Stars, яку бажаєте продати": _tr(
        "Укажите количество Stars, которое хотите продать",
        "Enter the amount of Stars you want to sell",
    ),
    "Вкажіть коректну кількість Stars": _tr(
        "Укажите корректное количество Stars",
        "Enter a valid Stars amount",
    ),
    "Запит на продаж": _tr("Запрос на продажу", "Sale request"),
    "прийнято": _tr("принят", "accepted"),
    "Для отримання реквізитів зверніться до підтримки": _tr(
        "Для получения реквизитов обратитесь в поддержку",
        "Contact support to receive payment details",
    ),
    "Ціна": _tr("Цена", "Price"),
    "Ваш профіль": _tr("Ваш профиль", "Your profile"),
    "Статус": _tr("Статус", "Status"),
    "Реєстрація": _tr("Регистрация", "Registration"),
    "Баланс": _tr("Баланс", "Balance"),
    "Доступно": _tr("Доступно", "Available"),
    "Покупки": _tr("Покупки", "Purchases"),
    "Придбано": _tr("Куплено", "Purchased"),
    "Витрачено": _tr("Потрачено", "Spent"),
    "Реферальна програма": _tr("Реферальная программа", "Referral program"),
    "Запрошено людей": _tr("Приглашено людей", "People invited"),
    "Зароблено": _tr("Заработано", "Earned"),
    "Ваше посилання": _tr("Ваша ссылка", "Your link"),
    "Посилання тимчасово недоступне": _tr(
        "Ссылка временно недоступна", "Link temporarily unavailable"
    ),
    "Вкажіть кількість Stars для розрахунку": _tr(
        "Укажите количество Stars для расчёта",
        "Enter the amount of Stars to calculate",
    ),
    "Розрахунок": _tr("Расчёт", "Calculation"),
    "Вартість": _tr("Стоимость", "Cost"),
    "Переглянути відгуки": _tr("Посмотреть отзывы", "View reviews"),
    "Відгуки наших клієнтів": _tr(
        "Отзывы наших клиентов", "Reviews from our customers"
    ),
    "Тут ви можете переглянути відгуки наших клієнтів 👇": _tr(
        "Здесь вы можете посмотреть отзывы наших клиентов 👇",
        "View reviews from our customers here 👇",
    ),
    "Опишіть ваше питання або проблему": _tr(
        "Опишите ваш вопрос или проблему", "Describe your question or problem"
    ),
    "За потреби можете додати фото або відео": _tr(
        "При необходимости добавьте фото или видео",
        "You can add a photo or video if needed",
    ),
    "Надішліть текст, фото або відео": _tr(
        "Отправьте текст, фото или видео", "Send text, a photo, or a video"
    ),
    "Звернення передано в підтримку": _tr(
        "Обращение передано в поддержку", "Your request was sent to support"
    ),
    "Немає доступу": _tr("Нет доступа", "Access denied"),
    "Немає доступу.": _tr("Нет доступа.", "Access denied."),
    "Невідома мова": _tr("Неизвестный язык", "Unknown language"),
    "Спочатку підпишіться на всі канали": _tr(
        "Сначала подпишитесь на все каналы",
        "Subscribe to all required channels first",
    ),
    "Підпишіться на всі канали та групи нижче": _tr(
        "Подпишитесь на все каналы и группы ниже",
        "Subscribe to all channels and groups below",
    ),
    "а потім натисніть «Перевірити підписку»": _tr(
        "а затем нажмите «Проверить подписку»",
        "then tap «Check subscription»",
    ),
    "Обов’язкових чатів": _tr("Обязательных чатов", "Required chats"),
    "Мова": _tr("Язык", "Language"),
    "Квитанцію отримано": _tr("Квитанция получена", "Receipt received"),
    "передано на перевірку": _tr("передана на проверку", "sent for review"),
    "Надішліть фото або документ квитанції": _tr(
        "Отправьте фото или документ квитанции",
        "Send a receipt photo or document",
    ),
    "Надішліть саме фото або документ квитанції": _tr(
        "Отправьте именно фото или документ квитанции",
        "Send a receipt photo or document",
    ),
    "Потрібна ручна перевірка": _tr(
        "Нужна ручная проверка", "Manual review required"
    ),
    "Перевірте квитанцію вручну": _tr(
        "Проверьте квитанцию вручную", "Review the receipt manually"
    ),
    "Нове замовлення": _tr("Новый заказ", "New order"),
    "без_username": _tr("без_username", "no_username"),
    "Підтверджено": _tr("Подтверждено", "Confirmed"),
    "Замовлення": _tr("Заказ", "Order"),
    "Оплата": _tr("Оплата", "Payment"),
    "Надішліть": _tr("Отправьте", "Send"),
    "Введіть": _tr("Введите", "Enter"),
    "коректне": _tr("корректное", "valid"),
    "додатне число": _tr("положительное число", "positive number"),
    "Оновлено": _tr("Обновлено", "Updated"),
    "Збережено": _tr("Сохранено", "Saved"),
    "Видалено": _tr("Удалено", "Deleted"),
    "Оновити": _tr("Обновить", "Refresh"),
    "Скинути": _tr("Сбросить", "Reset"),
    "Так, внести 3% з цього поповнення": _tr(
        "Да, внести 3% от этого пополнения", "Yes, contribute 3% of this top-up"
    ),
    "Відмовитись": _tr("Отказаться", "Decline"),
}

# Additional copy used by less frequently visited customer and admin flows.
# Keeping these phrases here also translates text built with f-strings, where
# only the stable Ukrainian part is known ahead of time.
LOCALIZED_TEXT.update({
    "№ замовлення": _tr("№ заказа", "Order no."),
    "Дата замовлення": _tr("Дата заказа", "Order date"),
    "ID користувача": _tr("ID пользователя", "User ID"),
    "Тип замовлення": _tr("Тип заказа", "Order type"),
    "Сума замовлення, грн": _tr("Сумма заказа, грн", "Order amount, UAH"),
    "Спосіб оплати": _tr("Способ оплаты", "Payment method"),
    "Статус замовлення": _tr("Статус заказа", "Order status"),
    "Статус OCR": _tr("Статус OCR", "OCR status"),
    "№ квитанції": _tr("№ квитанции", "Receipt no."),
    "Очікуваний банк": _tr("Ожидаемый банк", "Expected bank"),
    "Перевірка банку": _tr("Проверка банка", "Bank check"),
    "ID транзакції": _tr("ID транзакции", "Transaction ID"),
    "ID операції": _tr("ID операции", "Operation ID"),
    "Статус платежу": _tr("Статус платежа", "Payment status"),
    "Дата/час операції": _tr("Дата/время операции", "Operation date/time"),
    "Валюта": _tr("Валюта", "Currency"),
    "Відправник": _tr("Отправитель", "Sender"),
    "Банк відправника": _tr("Банк отправителя", "Sender bank"),
    "Код банку відправника": _tr(
        "Код банка отправителя", "Sender bank code"
    ),
    "Рахунок відправника": _tr("Счёт отправителя", "Sender account"),
    "Картка відправника": _tr("Карта отправителя", "Sender card"),
    "Платіжна система відправника": _tr(
        "Платёжная система отправителя", "Sender payment system"
    ),
    "Платіжний інструмент відправника": _tr(
        "Платёжный инструмент отправителя", "Sender payment instrument"
    ),
    "Одержувач": _tr("Получатель", "Recipient"),
    "Банк одержувача": _tr("Банк получателя", "Recipient bank"),
    "Код банку одержувача": _tr(
        "Код банка получателя", "Recipient bank code"
    ),
    "Рахунок одержувача": _tr("Счёт получателя", "Recipient account"),
    "Картка одержувача": _tr("Карта получателя", "Recipient card"),
    "Платіжна система одержувача": _tr(
        "Платёжная система получателя", "Recipient payment system"
    ),
    "Платіжний інструмент одержувача": _tr(
        "Платёжный инструмент получателя", "Recipient payment instrument"
    ),
    "Сума з квитанції, грн": _tr(
        "Сумма из квитанции, грн", "Amount from receipt, UAH"
    ),
    "Перевірка суми": _tr("Проверка суммы", "Amount check"),
    "Комісія, грн": _tr("Комиссия, грн", "Fee, UAH"),
    "Сума з комісією, грн": _tr(
        "Сумма с комиссией, грн", "Amount with fee, UAH"
    ),
    "Код авторизації": _tr("Код авторизации", "Authorization code"),
    "Призначення платежу": _tr(
        "Назначение платежа", "Payment purpose"
    ),
    "Торговець": _tr("Торговец", "Merchant"),
    "Ідентифікатор пристрою": _tr(
        "Идентификатор устройства", "Device identifier"
    ),
    "Тип файлу квитанції": _tr("Тип файла квитанции", "Receipt file type"),
    "Ім'я файлу квитанції": _tr("Имя файла квитанции", "Receipt filename"),
    "ID файлу квитанції": _tr("ID файла квитанции", "Receipt file ID"),
    "Дата розбору OCR": _tr("Дата разбора OCR", "OCR parsed at"),
    "Помилка OCR": _tr("Ошибка OCR", "OCR error"),
    "Повний OCR текст": _tr("Полный OCR-текст", "Full OCR text"),
    "Банк не визначено": _tr("Банк не определён", "Bank not identified"),
    "Збігається": _tr("Совпадает", "Matches"),
    "Потрібна перевірка": _tr("Нужна проверка", "Review required"),
    "Не вдалося перевірити": _tr("Не удалось проверить", "Could not verify"),
    "Сума платежу повинна бути більшою за нуль": _tr(
        "Сумма платежа должна быть больше нуля",
        "Payment amount must be greater than zero",
    ),
    "Невідома мова.": _tr("Неизвестный язык.", "Unknown language."),
    "✅ Підписку підтверджено!": _tr(
        "✅ Подписка подтверждена!", "✅ Subscription confirmed!"
    ),
    "❌ Підпишіться на всі канали та спробуйте ще раз.": _tr(
        "❌ Подпишитесь на все каналы и попробуйте ещё раз.",
        "❌ Subscribe to all channels and try again.",
    ),
    "❌ Надішліть саме фото або документ квитанції.": _tr(
        "❌ Отправьте именно фото или документ квитанции.",
        "❌ Send a receipt photo or document.",
    ),
    "❌ Дію скасовано. Оберіть потрібний розділ нижче 👇": _tr(
        "❌ Действие отменено. Выберите нужный раздел ниже 👇",
        "❌ Action cancelled. Choose a section below 👇",
    ),
    "Канали ще не додані.": _tr(
        "Каналы ещё не добавлены.", "No channels have been added yet."
    ),
    "Модератори ще не додані.": _tr(
        "Модераторы ещё не добавлены.", "No moderators have been added yet."
    ),
    "Реквізити не налаштовані.": _tr(
        "Реквизиты не настроены.", "Payment details are not configured."
    ),
    "Користувачів поки немає.": _tr(
        "Пользователей пока нет.", "There are no users yet."
    ),
    "Поки немає користувачів.": _tr(
        "Пока нет пользователей.", "There are no users yet."
    ),
    "Без причини": _tr("Без причины", "No reason provided"),
    "Надішліть публічне посилання виду https://t.me/username. Приватні invite-посилання Telegram Bot API не може розпізнати.": _tr(
        "Отправьте публичную ссылку вида https://t.me/username. Приватные invite-ссылки Telegram Bot API распознать не может.",
        "Send a public link in the form https://t.me/username. The Telegram Bot API cannot resolve private invite links.",
    ),
    "Посилання має вести на канал або групу Telegram.": _tr(
        "Ссылка должна вести на канал или группу Telegram.",
        "The link must point to a Telegram channel or group.",
    ),
    "Спочатку додайте бота адміністратором цього каналу або групи.": _tr(
        "Сначала добавьте бота администратором этого канала или группы.",
        "First add the bot as an administrator of this channel or group.",
    ),
    "✅ Перевірити підписку": _tr(
        "✅ Проверить подписку", "✅ Check subscription"
    ),
    "🎁 <b>Розіграші</b>": _tr(
        "🎁 <b>Розыгрыши</b>", "🎁 <b>Giveaways</b>"
    ),
    "Створити розіграш": _tr("Создать розыгрыш", "Create giveaway"),
    "Провести розіграш": _tr("Провести розыгрыш", "Run giveaway"),
    "Оновити дані": _tr("Обновить данные", "Refresh data"),
    "Завершити": _tr("Завершить", "Finish"),
    "Відкрити головне меню": _tr("Открыть главное меню", "Open main menu"),
    "Відкрити адмін-панель": _tr("Открыть админ-панель", "Open admin panel"),
    "Купити Stars": _tr("Купить Stars", "Buy Stars"),
    "Купити Gram": _tr("Купить Gram", "Buy Gram"),
    "Вивести Stars": _tr("Вывести Stars", "Withdraw Stars"),
    "Продати Stars": _tr("Продать Stars", "Sell Stars"),
    "Профіль": _tr("Профиль", "Profile"),
    "Відгуки": _tr("Отзывы", "Reviews"),
    "Підтримка": _tr("Поддержка", "Support"),
    "Поточний курс Stars": _tr("Текущий курс Stars", "Current Stars rate"),
    "Курс Stars": _tr("Курс Stars", "Stars rate"),
    "Курс Gram для оплати": _tr(
        "Курс Gram для оплаты", "Gram payment rate"
    ),
    "Курс USDT": _tr("Курс USDT", "USDT rate"),
    "Розіграш": _tr("Розыгрыш", "Giveaway"),
    "Баланс Stars": _tr("Баланс Stars", "Stars balance"),
    "Реквізити карток": _tr("Реквизиты карт", "Card payment details"),
    "Платіжні сервіси": _tr("Платёжные сервисы", "Payment services"),
    "Розсилка": _tr("Рассылка", "Broadcast"),
    "Канал відгуків": _tr("Канал отзывов", "Reviews channel"),
    "Підтвердження оплат": _tr(
        "Подтверждение оплат", "Payment confirmations"
    ),
    "Користувачі": _tr("Пользователи", "Users"),
    "Статистика": _tr("Статистика", "Statistics"),
    "Квитанції": _tr("Квитанции", "Receipts"),
    "Обов’язкові підписки": _tr(
        "Обязательные подписки", "Required subscriptions"
    ),
    "Модератори": _tr("Модераторы", "Moderators"),
    "➕ Додати канал": _tr("➕ Добавить канал", "➕ Add channel"),
    "➕ Додати модератора": _tr(
        "➕ Добавить модератора", "➕ Add moderator"
    ),
    "🧾 Квитанції": _tr("🧾 Квитанции", "🧾 Receipts"),
    "🆘 Підтримка": _tr("🆘 Поддержка", "🆘 Support"),
    "Налаштувати CryptoBot": _tr(
        "Настроить CryptoBot", "Configure CryptoBot"
    ),
    "Налаштувати Gram Center API": _tr(
        "Настроить Gram Center API", "Configure Gram Center API"
    ),
    "Налаштувати Gram-гаманець": _tr(
        "Настроить Gram-кошелёк", "Configure Gram wallet"
    ),
    "Скинути статистику": _tr("Сбросить статистику", "Reset statistics"),
    "Так, скинути архів": _tr(
        "Да, сбросить архив", "Yes, reset archive"
    ),
    "Змінити ціну": _tr("Изменить цену", "Change price"),
    "✏️ Змінити дані": _tr("✏️ Изменить данные", "✏️ Edit details"),
    "⏯ Увімкнути / вимкнути": _tr(
        "⏯ Включить / выключить", "⏯ Enable / disable"
    ),
    "🗑 Видалити": _tr("🗑 Удалить", "🗑 Delete"),
    "Відповісти": _tr("Ответить", "Reply"),
    "Взяти квитанцію": _tr("Взять квитанцию", "Take receipt"),
    "Підтвердити": _tr("Подтвердить", "Confirm"),
    "Відхилити": _tr("Отклонить", "Reject"),
    "Взяти звернення": _tr("Взять обращение", "Take request"),
    "Звернення взято в роботу.": _tr(
        "Обращение взято в работу.", "Request taken for processing."
    ),
    "Цю заявку вже оброблено.": _tr(
        "Эта заявка уже обработана.", "This request has already been processed."
    ),
    "Цю заявку вже взяв інший модератор.": _tr(
        "Эту заявку уже взял другой модератор.",
        "Another moderator already took this request.",
    ),
    "Квитанцію взято в роботу.": _tr(
        "Квитанция взята в работу.", "Receipt taken for processing."
    ),
    "Спочатку натисніть «Взяти квитанцію».": _tr(
        "Сначала нажмите «Взять квитанцию».",
        "Tap «Take receipt» first.",
    ),
    "❌ Спочатку візьміть заявку в роботу.": _tr(
        "❌ Сначала возьмите заявку в работу.",
        "❌ Take the request for processing first.",
    ),
    "Перевірте квитанцію вручну": _tr(
        "Проверьте квитанцию вручную", "Review the receipt manually"
    ),
    "Надішліть текст у форматі: Назва | ціна | опис": _tr(
        "Отправьте текст в формате: Название | цена | описание",
        "Send text in this format: Name | price | description",
    ),
    "❌ Введіть коректну ціну.": _tr(
        "❌ Введите корректную цену.", "❌ Enter a valid price."
    ),
    "❌ Ціна має бути числом не менше 0.": _tr(
        "❌ Цена должна быть числом не меньше 0.",
        "❌ Price must be a number no less than 0.",
    ),
    "Токен CryptoBot": _tr("Токен CryptoBot", "CryptoBot token"),
    "Ключ Gram Center API": _tr("Ключ Gram Center API", "Gram Center API key"),
    "Адресу Gram-гаманця": _tr("Адрес Gram-кошелька", "Gram wallet address"),
    "Адреса Gram-гаманця": _tr("Адрес Gram-кошелька", "Gram wallet address"),
    "Дію скасовано": _tr("Действие отменено", "Action cancelled"),
    "Сума": _tr("Сумма", "Amount"),
    "Дата операції": _tr("Дата операции", "Operation date"),
    "Заявку": _tr("Заявка", "Request"),
    "Заявка": _tr("Заявка", "Request"),
    "Поточний контакт підтримки": _tr(
        "Текущий контакт поддержки", "Current support contact"
    ),
    "Надішліть повідомлення для розсилки": _tr(
        "Отправьте сообщение для рассылки", "Send a message to broadcast"
    ),
    "Спочатку виберіть користувача.": _tr(
        "Сначала выберите пользователя.", "Choose a user first."
    ),
    "Користувача не знайдено.": _tr(
        "Пользователь не найден.", "User not found."
    ),
    "Користувача не знайдено або це головний адміністратор.": _tr(
        "Пользователь не найден или это главный администратор.",
        "User not found or this is the main administrator.",
    ),
    "Модератора видалено.": _tr(
        "Модератор удалён.", "Moderator removed."
    ),
    "❌ Користувача не знайдено. Перевірте ID/username або попросіть його спочатку надіслати боту /start.": _tr(
        "❌ Пользователь не найден. Проверьте ID/username или попросите его сначала отправить боту /start.",
        "❌ User not found. Check the ID/username or ask them to send /start to the bot first.",
    ),
    "❌ Надішліть ID або username текстом.": _tr(
        "❌ Отправьте ID или username текстом.",
        "❌ Send an ID or username as text.",
    ),
    "❌ Введіть коректне ціле число.": _tr(
        "❌ Введите корректное целое число.",
        "❌ Enter a valid whole number.",
    ),
    "❌ Введіть коректну кількість Stars.": _tr(
        "❌ Введите корректное количество Stars.",
        "❌ Enter a valid Stars amount.",
    ),
    "❌ Введіть коректну кількість Stars від 50.": _tr(
        "❌ Введите корректное количество Stars от 50.",
        "❌ Enter a valid Stars amount of at least 50.",
    ),
    "❌ Введіть коректну кількість Gram від 0.25.": _tr(
        "❌ Введите корректное количество Gram от 0.25.",
        "❌ Enter a valid Gram amount of at least 0.25.",
    ),
    "❌ Введіть коректне додатне число.": _tr(
        "❌ Введите корректное положительное число.",
        "❌ Enter a valid positive number.",
    ),
    "❌ Введіть коректне додатне ціле число.": _tr(
        "❌ Введите корректное положительное целое число.",
        "❌ Enter a valid positive whole number.",
    ),
    "❌ Введіть ціле число Stars від 1 до 100 000 000.": _tr(
        "❌ Введите целое число Stars от 1 до 100 000 000.",
        "❌ Enter a whole Stars amount from 1 to 100,000,000.",
    ),
    "❌ Не вдалося надіслати відповідь. Можливо, користувач заблокував бота.": _tr(
        "❌ Не удалось отправить ответ. Возможно, пользователь заблокировал бота.",
        "❌ Could not send the reply. The user may have blocked the bot.",
    ),
    "❌ Не вдалося знайти цей канал або групу. Перевірте посилання і права адміністратора бота.": _tr(
        "❌ Не удалось найти этот канал или группу. Проверьте ссылку и права администратора бота.",
        "❌ Could not find this channel or group. Check the link and the bot's administrator rights.",
    ),
    "❌ Такий chat_id уже є в списку каналів.": _tr(
        "❌ Такой chat_id уже есть в списке каналов.",
        "❌ This chat_id is already in the channel list.",
    ),
    "❌ Розіграш ще не досяг цілі або вже оброблений.": _tr(
        "❌ Розыгрыш ещё не достиг цели или уже обработан.",
        "❌ The giveaway has not reached its goal or was already processed.",
    ),
    "❌ У розіграші ще немає учасників.": _tr(
        "❌ В розыгрыше пока нет участников.",
        "❌ The giveaway has no participants yet.",
    ),
    "Цей розіграш уже не приймає внески.": _tr(
        "Этот розыгрыш больше не принимает взносы.",
        "This giveaway no longer accepts contributions.",
    ),
    "Згоду збережено для цього поповнення.": _tr(
        "Согласие сохранено для этого пополнения.",
        "Consent saved for this top-up.",
    ),
    "Ви отримали один квиток.": _tr(
        "Вы получили один билет.", "You received one ticket."
    ),
    "Ваш квиток збережено.": _tr(
        "Ваш билет сохранён.", "Your ticket was saved."
    ),
    "Створіть його, задайте ціль у Stars і напишіть умови.": _tr(
        "Создайте его, задайте цель в Stars и напишите условия.",
        "Create one, set a Stars goal, and add the rules.",
    ),
    "Бот має бути адміністратором кожного каналу або групи, інакше Telegram не зможе перевірити підписку.": _tr(
        "Бот должен быть администратором каждого канала или группы, иначе Telegram не сможет проверить подписку.",
        "The bot must be an administrator in every channel or group, otherwise Telegram cannot verify subscriptions.",
    ),
    "🔒 <b>Підписка потрібна</b>": _tr(
        "🔒 <b>Требуется подписка</b>", "🔒 <b>Subscription required</b>"
    ),
    "Щоб користуватися ботом, підпишіться на всі канали та групи нижче": _tr(
        "Чтобы пользоваться ботом, подпишитесь на все каналы и группы ниже",
        "To use the bot, subscribe to all channels and groups below",
    ),
    "📥 Взяти квитанцію": _tr(
        "📥 Взять квитанцию", "📥 Take receipt"
    ),
    "✅ Підтвердити": _tr("✅ Подтвердить", "✅ Confirm"),
    "❌ Відхилити": _tr("❌ Отклонить", "❌ Reject"),
    "📥 Взяти звернення": _tr(
        "📥 Взять обращение", "📥 Take request"
    ),
    "✍️ Відповісти": _tr("✍️ Ответить", "✍️ Reply"),
    "❌ Замовлення не знайдено.": _tr(
        "❌ Заказ не найден.", "❌ Order not found."
    ),
    "CryptoBot не повернув посилання на рахунок.": _tr(
        "CryptoBot не вернул ссылку на счёт.",
        "CryptoBot did not return an invoice link.",
    ),
    "❌ Оплата через Tonkeeper ще не налаштована адміністратором.": _tr(
        "❌ Оплата через Tonkeeper ещё не настроена администратором.",
        "❌ Tonkeeper payments have not been configured by the administrator.",
    ),
    "❌ CryptoBot ще не налаштований адміністратором.": _tr(
        "❌ CryptoBot ещё не настроен администратором.",
        "❌ CryptoBot has not been configured by the administrator.",
    ),
    "❌ Спочатку підпишіться на всі канали.": _tr(
        "❌ Сначала подпишитесь на все каналы.",
        "❌ Subscribe to all required channels first.",
    ),
    "⚠️ Квитанцію збережено, але повідомлення адміністратору не доставлено.": _tr(
        "⚠️ Квитанция сохранена, но сообщение администратору не доставлено.",
        "⚠️ The receipt was saved, but the administrator could not be notified.",
    ),
    "Платіж перевірено через платіжний сервіс.": _tr(
        "Платёж проверен через платёжный сервис.",
        "Payment verified through the payment service.",
    ),
    "Не вдалося відкрити файл квитанції:": _tr(
        "Не удалось открыть файл квитанции:",
        "Could not open the receipt file:",
    ),
    "❌ Не вдалося створити рахунок CryptoBot:": _tr(
        "❌ Не удалось создать счёт CryptoBot:",
        "❌ Could not create the CryptoBot invoice:",
    ),
    "❌ Не вдалося перевірити Gram-платіж:": _tr(
        "❌ Не удалось проверить Gram-платёж:",
        "❌ Could not verify the Gram payment:",
    ),
    "❌ Не вдалося перевірити рахунок CryptoBot:": _tr(
        "❌ Не удалось проверить счёт CryptoBot:",
        "❌ Could not verify the CryptoBot invoice:",
    ),
    "💳 <b>Оберіть спосіб оплати:</b>": _tr(
        "💳 <b>Выберите способ оплаты:</b>",
        "💳 <b>Choose a payment method:</b>",
    ),
    "🧾 Надішліть фото або документ квитанції.": _tr(
        "🧾 Отправьте фото или документ квитанции.",
        "🧾 Send a receipt photo or document.",
    ),
    "⭐ Вкажіть кількість Stars, яку бажаєте продати.": _tr(
        "⭐ Укажите количество Stars, которое хотите продать.",
        "⭐ Enter the amount of Stars you want to sell.",
    ),
    "🧮 Вкажіть кількість Stars для розрахунку.": _tr(
        "🧮 Укажите количество Stars для расчёта.",
        "🧮 Enter the amount of Stars to calculate.",
    ),
    "✅ Звернення передано в підтримку.": _tr(
        "✅ Обращение передано в поддержку.",
        "✅ Your request was sent to support.",
    ),
    "🎁 <b>Новий розіграш</b>": _tr(
        "🎁 <b>Новый розыгрыш</b>", "🎁 <b>New giveaway</b>"
    ),
    "📜 Надішліть умови участі одним повідомленням.": _tr(
        "📜 Отправьте условия участия одним сообщением.",
        "📜 Send the participation rules in one message.",
    ),
    "Умови оновлено: тепер кожне поповнення потребує окремої згоди.": _tr(
        "Условия обновлены: теперь каждое пополнение требует отдельного согласия.",
        "Rules updated: each top-up now requires separate consent.",
    ),
    "✅ Контакт підтримки оновлено.": _tr(
        "✅ Контакт поддержки обновлён.",
        "✅ Support contact updated.",
    ),
    "✅ Канал відгуків оновлено.": _tr(
        "✅ Канал отзывов обновлён.", "✅ Reviews channel updated."
    ),
    "❌ Банк не знайдено.": _tr(
        "❌ Банк не найден.", "❌ Bank not found."
    ),
    "❌ Не вдалося визначити банк.": _tr(
        "❌ Не удалось определить банк.",
        "❌ Could not identify the bank.",
    ),
    "❌ Значення занадто коротке. Спробуйте ще раз.": _tr(
        "❌ Значение слишком короткое. Попробуйте ещё раз.",
        "❌ The value is too short. Try again.",
    ),
    "📢 Розсилку завершено.": _tr(
        "📢 Рассылка завершена.", "📢 Broadcast completed."
    ),
    "❌ Не вдалося надіслати відповідь.": _tr(
        "❌ Не удалось отправить ответ.",
        "❌ Could not send the reply.",
    ),
    "❌ Не вдалося створити платіж Gram:": _tr(
        "❌ Не удалось создать Gram-платёж:",
        "❌ Could not create the Gram payment:",
    ),
    "❌ Мінімальна сума для виводу —": _tr(
        "❌ Минимальная сумма для вывода —",
        "❌ The minimum withdrawal amount is",
    ),
    "❌ Введіть ціле число. Мінімум для виводу —": _tr(
        "❌ Введите целое число. Минимум для вывода —",
        "❌ Enter a whole number. The minimum withdrawal is",
    ),
    "Замовлення вже оброблене або не існує.": _tr(
        "Заказ уже обработан или не существует.",
        "The order was already processed or does not exist.",
    ),
    "🔴 Вкажіть причину відхилення замовлення": _tr(
        "🔴 Укажите причину отклонения заказа",
        "🔴 Enter the reason for rejecting order",
    ),
    "🔴 Замовлення": _tr("🔴 Заказ", "🔴 Order"),
    "відхилено.": _tr("отклонен.", "rejected."),
    "🎉 <b>Вітаємо! Ви перемогли в розіграші": _tr(
        "🎉 <b>Поздравляем! Вы победили в розыгрыше",
        "🎉 <b>Congratulations! You won giveaway",
    ),
    "❌ У користувача лише": _tr(
        "❌ У пользователя только", "❌ The user only has"
    ),
    "Введіть меншу кількість або натисніть": _tr(
        "Введите меньшее количество или нажмите",
        "Enter a smaller amount or tap",
    ),
    "На балансі недостатньо Stars. Нічого не списано.": _tr(
        "На балансе недостаточно Stars. Ничего не списано.",
        "Not enough Stars in the balance. Nothing was deducted.",
    ),
    "🎉 <b>Нова реферальна винагорода!</b>": _tr(
        "🎉 <b>Новое реферальное вознаграждение!</b>",
        "🎉 <b>New referral reward!</b>",
    ),
})



LOCALIZED_TEXT.update({
    'Дію скасовано.': _tr('Действие отменено.', 'Action cancelled.'),
    'Курс викупу Gram ще не встановлено.': _tr('Курс выкупа Gram ещё не установлен.', 'The Gram buyback rate is not set yet.'),
    'Напишіть менеджеру — він розрахує пропозицію.': _tr('Напишите менеджеру — он рассчитает предложение.', 'Message the manager — they will calculate an offer.'),
    'Продаж Gram': _tr('Продажа Gram', 'Sell Gram'),
    'Наш курс викупу:': _tr('Наш курс выкупа:', 'Our buyback rate:'),
    'Вкажіть кількість Gram, яку хочете продати.': _tr('Укажите количество Gram, которое хотите продать.', 'Enter how much Gram you want to sell.'),
    'Введіть коректну кількість Gram.': _tr('Введите корректное количество Gram.', 'Enter a valid Gram amount.'),
    'Заявка на продаж Gram': _tr('Заявка на продажу Gram', 'Gram sale request'),
    'Ви продаєте:': _tr('Вы продаёте:', 'You are selling:'),
    'Ми заплатимо:': _tr('Мы заплатим:', 'We will pay:'),
    'Напишіть менеджеру, щоб завершити угоду': _tr('Напишите менеджеру, чтобы завершить сделку', 'Message the manager to complete the deal'),
    'Написати менеджеру': _tr('Написать менеджеру', 'Message the manager'),
    'Написати кодеру': _tr('Написать кодеру', 'Message the coder'),
    'Купити Gram:': _tr('Купить Gram:', 'Buy Gram:'),
    'Продати Gram:': _tr('Продать Gram:', 'Sell Gram:'),
    'курс уточнюйте у менеджера': _tr('курс уточняйте у менеджера', 'ask the manager for the rate'),
    'Оберіть дію 👇': _tr('Выберите действие 👇', 'Choose an action 👇'),
    'Купити собі': _tr('Купить себе', 'Buy for myself'),
    'Купити другу': _tr('Купить другу', 'Buy for a friend'),
    'Для кого ви купуєте?': _tr('Для кого вы покупаете?', 'Who are you buying for?'),
    'Скасувати замовлення': _tr('Отменить заказ', 'Cancel order'),
    'Це замовлення вже недоступне.': _tr('Этот заказ уже недоступен.', 'This order is no longer available.'),
    'Надішліть @username друга': _tr('Отправьте @username друга', "Send your friend's @username"),
    'Друг має хоча б раз запустити цього бота — Stars буде зараховано на його баланс.': _tr('Друг должен хотя бы раз запустить этого бота — Stars будут зачислены на его баланс.', 'Your friend must have started this bot at least once — Stars will be credited to their balance.'),
    'Замовлення буде оформлено для цього акаунта.': _tr('Заказ будет оформлен для этого аккаунта.', 'The order will be placed for this account.'),
    'Надішліть коректний @username друга.': _tr('Отправьте корректный @username друга.', 'Send a valid friend @username.'),
    'Це ваш акаунт. Поверніться назад і натисніть «Купити собі».': _tr('Это ваш аккаунт. Вернитесь назад и нажмите «Купить себе».', 'This is your account. Go back and tap “Buy for myself”.'),
    'Цей користувач ще не запускав бота. Попросіть друга натиснути /start і надішліть @username ще раз.': _tr('Этот пользователь ещё не запускал бота. Попросите друга нажать /start и отправьте @username ещё раз.', 'This user has not started the bot yet. Ask your friend to press /start and send the @username again.'),
    'Для друга:': _tr('Для друга:', 'For friend:'),
    'До оплати:': _tr('К оплате:', 'To pay:'),
    'Кількість:': _tr('Количество:', 'Quantity:'),
    'Оберіть спосіб оплати:': _tr('Выберите способ оплаты:', 'Choose a payment method:'),
    'Купити NFT': _tr('Купить NFT', 'Buy NFT'),
    'Продати NFT': _tr('Продать NFT', 'Sell NFT'),
    'Купуйте NFT з нашого каталогу або продайте свої.': _tr('Покупайте NFT из нашего каталога или продайте свои.', 'Buy NFT from our catalog or sell yours.'),
    'Каталог NFT': _tr('Каталог NFT', 'NFT catalog'),
    'Оберіть NFT 👇': _tr('Выберите NFT 👇', 'Choose an NFT 👇'),
    'Наразі в каталозі немає NFT. Зазирніть пізніше.': _tr('Сейчас в каталоге нет NFT. Загляните позже.', 'There are no NFTs in the catalog right now. Check back later.'),
    'Продаж NFT': _tr('Продажа NFT', 'Sell NFT'),
    'Напишіть менеджеру, який NFT хочете продати — він назве ціну та проведе угоду 👇': _tr('Напишите менеджеру, какой NFT хотите продать — он назовёт цену и проведёт сделку 👇', 'Tell the manager which NFT you want to sell — they will name a price and handle the deal 👇'),
    'ТГ акаунти': _tr('ТГ аккаунты', 'TG accounts'),
    'Оберіть країну / номер. Після оплати ви зможете запросити номер і код для входу 👇': _tr('Выберите страну / номер. После оплаты вы сможете запросить номер и код для входа 👇', 'Choose a country / number. After payment you can request the number and login code 👇'),
    'Наразі немає доступних номерів. Зазирніть пізніше.': _tr('Сейчас нет доступных номеров. Загляните позже.', 'No numbers are available right now. Check back later.'),
    'Послуги кодера': _tr('Услуги кодера', 'Coder services'),
    'Оберіть послугу 👇': _tr('Выберите услугу 👇', 'Choose a service 👇'),
    'Нестандартне завдання — напишіть кодеру напряму.': _tr('Нестандартная задача — напишите кодеру напрямую.', 'Custom task — message the coder directly.'),
    'Бота, сайти, скрипти та автоматизація. Напишіть кодеру, щоб обговорити завдання 👇': _tr('Боты, сайты, скрипты и автоматизация. Напишите кодеру, чтобы обсудить задачу 👇', 'Bots, websites, scripts and automation. Message the coder to discuss your task 👇'),
    'Цей товар більше недоступний.': _tr('Этот товар больше недоступен.', 'This item is no longer available.'),
    'Ціна:': _tr('Цена:', 'Price:'),
    'Послуга:': _tr('Услуга:', 'Service:'),
    'ТГ акаунт:': _tr('ТГ аккаунт:', 'TG account:'),
    'Адміністратор готує видачу. Ми надішлемо повідомлення, щойно все буде готово.': _tr('Администратор готовит выдачу. Мы отправим сообщение, как только всё будет готово.', 'The admin is preparing delivery. We will message you as soon as it is ready.'),
    'Натисніть «Запросити номер» — адміністратор надішле вам номер.': _tr('Нажмите «Запросить номер» — администратор отправит вам номер.', 'Tap “Request number” — the admin will send you a number.'),
    'Запросити номер': _tr('Запросить номер', 'Request number'),
    'Запросити код повторно': _tr('Запросить код повторно', 'Request code again'),
    'Запросити код': _tr('Запросить код', 'Request code'),
    'Все готово — я увійшов': _tr('Всё готово — я вошёл', "All done — I'm logged in"),
    'Запит уже надіслано або замовлення недоступне.': _tr('Запрос уже отправлен или заказ недоступен.', 'The request was already sent or the order is unavailable.'),
    'Запит уже надіслано.': _tr('Запрос уже отправлен.', 'The request was already sent.'),
    'Запит надіслано.': _tr('Запрос отправлен.', 'Request sent.'),
    'Запит на номер за замовленням': _tr('Запрос на номер по заказу', 'Number request for order'),
    'Очікуйте — номер прийде в цей чат.': _tr('Ожидайте — номер придёт в этот чат.', 'Please wait — the number will arrive in this chat.'),
    'Ваш номер за замовленням': _tr('Ваш номер по заказу', 'Your number for order'),
    'Введіть його в Telegram для входу, а потім натисніть «Запросити код».': _tr('Введите его в Telegram для входа, а затем нажмите «Запросить код».', 'Enter it in Telegram to log in, then tap “Request code”.'),
    'Запит на код надіслано. Код прийде в цей чат.': _tr('Запрос на код отправлен. Код придёт в этот чат.', 'Code request sent. The code will arrive in this chat.'),
    'Запит на код надіслано.': _tr('Запрос на код отправлен.', 'Code request sent.'),
    'Код для входу': _tr('Код для входа', 'Login code'),
    'Якщо код не підійшов — запросіть його повторно.': _tr('Если код не подошёл — запросите его повторно.', 'If the code did not work, request it again.'),
    'Замовлення вже завершено.': _tr('Заказ уже завершён.', 'The order is already completed.'),
    'Дякуємо!': _tr('Спасибо!', 'Thank you!'),
    'Дякуємо за покупку.': _tr('Спасибо за покупку.', 'Thank you for your purchase.'),
    'NFT за замовленням': _tr('NFT по заказу', 'NFT for order'),
    'Послугу за замовленням': _tr('Услуга по заказу', 'Service for order'),
    'Якщо є питання — напишіть кодеру.': _tr('Если есть вопросы — напишите кодеру.', 'If you have questions, message the coder.'),
    '🎁 <b>Вам подарували': _tr('🎁 <b>Вам подарили', '🎁 <b>You received a gift of'),
    'Від:': _tr('От:', 'From:'),
    'Поточний баланс:': _tr('Текущий баланс:', 'Current balance:'),
    'зараховано:': _tr('зачислено:', 'credited:'),
    'Курси та ціни': _tr('Курсы и цены', 'Rates & prices'),
    'Товари та послуги': _tr('Товары и услуги', 'Products & services'),
    'Замовлення та квитанції': _tr('Заказы и квитанции', 'Orders & receipts'),
    'Користувачі та акції': _tr('Пользователи и акции', 'Users & promos'),
    'Оформлення та контент': _tr('Оформление и контент', 'Design & content'),
    'Відгуки': _tr('Отзывы', 'Reviews'),
    'Статистика': _tr('Статистика', 'Statistics'),
    'Модератори': _tr('Модераторы', 'Moderators'),
    'Підтвердження оплат': _tr('Подтверждение оплат', 'Payment confirmations'),
    'Квитанції': _tr('Квитанции', 'Receipts'),
    'Заявки на реферальний вивід': _tr('Заявки на реферальный вывод', 'Referral withdrawal requests'),
    'Звернення в підтримку': _tr('Обращения в поддержку', 'Support requests'),
    'Користувачі': _tr('Пользователи', 'Users'),
    'Розіграш': _tr('Розыгрыш', 'Raffle'),
    'Розсилка': _tr('Рассылка', 'Broadcast'),
    'Реквізити карток': _tr('Реквизиты карт', 'Card details'),
    'Платіжні сервіси': _tr('Платёжные сервисы', 'Payment services'),
    'Налаштування відгуків': _tr('Настройки отзывов', 'Review settings'),
    'Модерація відгуків': _tr('Модерация отзывов', 'Review moderation'),
    'Оформлення бота': _tr('Оформление бота', 'Bot design'),
    'Контакт підтримки': _tr('Контакт поддержки', 'Support contact'),
    'Обов’язкові підписки': _tr('Обязательные подписки', 'Required subscriptions'),
    'Курс Stars': _tr('Курс Stars', 'Stars rate'),
    'Gram — курс продажу': _tr('Gram — курс продажи', 'Gram — selling rate'),
    'Gram — курс купівлі': _tr('Gram — курс покупки', 'Gram — buying rate'),
    'Курс Gram для оплати': _tr('Курс Gram для оплаты', 'Gram payment rate'),
    'Курс USDT': _tr('Курс USDT', 'USDT rate'),
    'Ціни Telegram Premium': _tr('Цены Telegram Premium', 'Telegram Premium prices'),
    'Telegram Premium — ціни': _tr('Telegram Premium — цены', 'Telegram Premium — prices'),
    'Реферальна ставка': _tr('Реферальная ставка', 'Referral rate'),
    'ТГ акаунти (номери)': _tr('ТГ аккаунты (номера)', 'TG accounts (numbers)'),
    'Тут усі курси й тарифи. У кнопках видно поточні значення.': _tr('Здесь все курсы и тарифы. В кнопках видны текущие значения.', 'All rates and tariffs. Buttons show current values.'),
    'Додавайте та редагуйте те, що бачать клієнти в боті.': _tr('Добавляйте и редактируйте то, что видят клиенты в боте.', 'Add and edit what customers see in the bot.'),
    'Підтвердження оплат, видача товарів, виводи й звернення.': _tr('Подтверждение оплат, выдача товаров, выводы и обращения.', 'Payment confirmations, deliveries, withdrawals and requests.'),
    'Клієнти, баланси, розіграші та розсилки.': _tr('Клиенты, балансы, розыгрыши и рассылки.', 'Customers, balances, raffles and broadcasts.'),
    'Реквізити карток і платіжні сервіси.': _tr('Реквизиты карт и платёжные сервисы.', 'Card details and payment services.'),
    'Налаштування каналу й модерація відгуків.': _tr('Настройки канала и модерация отзывов.', 'Channel settings and review moderation.'),
    'Баннери, кнопки, контакт підтримки, обов’язкові підписки.': _tr('Баннеры, кнопки, контакт поддержки, обязательные подписки.', 'Banners, buttons, support contact, required subscriptions.'),
    'Змінити ціну': _tr('Изменить цену', 'Change price'),
    'Сховати з каталогу': _tr('Скрыть из каталога', 'Hide from catalog'),
    'Показувати в каталозі': _tr('Показывать в каталоге', 'Show in catalog'),
    'Так, видалити': _tr('Да, удалить', 'Yes, delete'),
    'Видати номер': _tr('Выдать номер', 'Issue number'),
    'Надіслати код': _tr('Отправить код', 'Send code'),
    'NFT відправлено': _tr('NFT отправлен', 'NFT sent'),
    'Послугу виконано': _tr('Услуга выполнена', 'Service completed'),
    'Клієнт запросив номер': _tr('Клиент запросил номер', 'Customer requested a number'),
    'Клієнт запросив код': _tr('Клиент запросил код', 'Customer requested a code'),
    'Надішліть номер для замовлення': _tr('Отправьте номер для заказа', 'Send the number for order'),
    'Надішліть код для замовлення': _tr('Отправьте код для заказа', 'Send the code for order'),
})


LOCALIZED_TEXT.update({
    'NFT Маркет': _tr('NFT Маркет', 'NFT Market'),
    'Купити NFT — оберіть лот із каталогу.': _tr('Купить NFT — выберите лот из каталога.', 'Buy NFT — choose a lot from the catalog.'),
    'Продати NFT — виставте свій NFT на наш маркет.': _tr('Продать NFT — выставьте свой NFT на наш маркет.', 'Sell NFT — list your NFT on our market.'),
    'Мої NFT на маркеті': _tr('Мои NFT на маркете', 'My NFTs on the market'),
    'Наразі немає лотів. Зазирніть пізніше.': _tr('Сейчас нет лотов. Загляните позже.', 'No lots right now. Check back later.'),
    'Цей NFT вже недоступний.': _tr('Этот NFT уже недоступен.', 'This NFT is no longer available.'),
    'Це ваш власний лот.': _tr('Это ваш собственный лот.', 'This is your own lot.'),
    'Комісія за передачу NFT': _tr('Комиссия за передачу NFT', 'NFT transfer fee'),
    '(додається до оплати)': _tr('(добавляется к оплате)', '(added to the payment)'),
    '(вже включена в суму до оплати)': _tr('(уже включена в сумму к оплате)', '(already included in the total)'),
    'Отримувач:': _tr('Получатель:', 'Recipient:'),
    'Продаж NFT': _tr('Продажа NFT', 'Sell NFT'),
    'Надішліть посилання на ваш NFT.': _tr('Отправьте ссылку на ваш NFT.', 'Send the link to your NFT.'),
    'Вкажіть ціну в гривнях.': _tr('Укажите цену в гривнах.', 'Enter the price in UAH.'),
    'Вкажіть ціну в Stars.': _tr('Укажите цену в Stars.', 'Enter the price in Stars.'),
    'Вкажіть ціну в Gram.': _tr('Укажите цену в Gram.', 'Enter the price in Gram.'),
    'Тепер реквізити для виплати.': _tr('Теперь реквизиты для выплаты.', 'Now your payout details.'),
    'Спочатку надішліть номер картки.': _tr('Сначала отправьте номер карты.', 'First send your card number.'),
    'Надішліть @username, на який відправляти Stars.': _tr('Отправьте @username, на который отправлять Stars.', 'Send the @username to receive Stars.'),
    'Надішліть адресу вашого Gram-гаманця.': _tr('Отправьте адрес вашего Gram-кошелька.', 'Send your Gram wallet address.'),
    'Надішліть коректне посилання на NFT.': _tr('Отправьте корректную ссылку на NFT.', 'Send a valid NFT link.'),
    'Введіть ціну числом.': _tr('Введите цену числом.', 'Enter the price as a number.'),
    'Надішліть коректний номер картки (12–19 цифр).': _tr('Отправьте корректный номер карты (12–19 цифр).', 'Send a valid card number (12–19 digits).'),
    'Надішліть коректний @username.': _tr('Отправьте корректный @username.', 'Send a valid @username.'),
    'Надішліть коректну адресу Gram-гаманця.': _tr('Отправьте корректный адрес Gram-кошелька.', 'Send a valid Gram wallet address.'),
    'Лот': _tr('Лот', 'Lot'),
    'Тепер передайте ваш NFT на': _tr('Теперь передайте ваш NFT на', 'Now transfer your NFT to'),
    'Після передачі натисніть кнопку нижче — адміністратор підтвердить отримання, і NFT з’явиться на нашому маркеті.': _tr('После передачи нажмите кнопку ниже — администратор подтвердит получение, и NFT появится на нашем маркете.', 'After the transfer tap the button below — the admin will confirm receipt and your NFT will appear on our market.'),
    'Я передав NFT': _tr('Я передал NFT', 'I transferred the NFT'),
    'очікуйте підтвердження адміністратора. Ми повідомимо, щойно NFT з’явиться на маркеті.': _tr('ожидайте подтверждения администратора. Мы сообщим, как только NFT появится на маркете.', 'wait for admin confirmation. We will tell you as soon as the NFT is on the market.'),
    'Ваш NFT на маркеті!': _tr('Ваш NFT на маркете!', 'Your NFT is on the market!'),
    'Ми повідомимо, коли його куплять. Зняти з продажу можна в будь-який момент.': _tr('Мы сообщим, когда его купят. Снять с продажи можно в любой момент.', 'We will tell you when it is bought. You can take it off sale at any time.'),
    'Зняти з продажу': _tr('Снять с продажи', 'Remove from sale'),
    'Так, зняти з продажу': _tr('Да, снять с продажи', 'Yes, remove from sale'),
    'Ми повернемо вам NFT, але вартість передачі —': _tr('Мы вернём вам NFT, но стоимость передачи —', 'We will return your NFT, but the transfer cost is'),
    'потрібно сплатити на картку.': _tr('нужно оплатить на карту.', 'to be paid by card.'),
    'Мої NFT на маркеті': _tr('Мои NFT на маркете', 'My NFTs on the market'),
    'Оберіть лот 👇': _tr('Выберите лот 👇', 'Choose a lot 👇'),
    'У вас поки немає лотів. Натисніть «Продати NFT».': _tr('У вас пока нет лотов. Нажмите «Продать NFT».', 'You have no lots yet. Tap “Sell NFT”.'),
    'Статус:': _tr('Статус:', 'Status:'),
    '⏳ Очікує передачі NFT': _tr('⏳ Ожидает передачи NFT', '⏳ Waiting for NFT transfer'),
    '🔎 Перевіряємо передачу': _tr('🔎 Проверяем передачу', '🔎 Checking the transfer'),
    '🟢 На маркеті': _tr('🟢 На маркете', '🟢 On the market'),
    '↩️ Повертаємо вам': _tr('↩️ Возвращаем вам', '↩️ Returning to you'),
    '✅ Продано': _tr('✅ Продано', '✅ Sold'),
    '↩️ Повернено': _tr('↩️ Возвращено', '↩️ Returned'),
    'Виплату буде надіслано на ваші реквізити.': _tr('Выплата будет отправлена на ваши реквизиты.', 'The payout will be sent to your details.'),
    'Stars за замовленням': _tr('Stars по заказу', 'Stars for order'),
    'Адміністратор відправляє Stars. Ми повідомимо, щойно все буде готово.': _tr('Администратор отправляет Stars. Мы сообщим, как только всё будет готово.', 'The admin is sending your Stars. We will tell you as soon as it is done.'),
    'Ваш NFT повернено!': _tr('Ваш NFT возвращён!', 'Your NFT has been returned!'),
    'знято з продажу.': _tr('снят с продажи.', 'removed from sale.'),
    'Адміністратор виконує замовлення. Ми надішлемо повідомлення, щойно все буде готово.': _tr('Администратор выполняет заказ. Мы отправим сообщение, как только всё будет готово.', 'The admin is processing your order. We will message you as soon as it is ready.'),
    'Щоб отримати номер, натисніть кнопку нижче й напишіть у підтримку 👇': _tr('Чтобы получить номер, нажмите кнопку ниже и напишите в поддержку 👇', 'To get your number, tap the button below and message support 👇'),
    'Отримати номер': _tr('Получить номер', 'Get number'),
    'У вас не вказано @username в Telegram.': _tr('У вас не указан @username в Telegram.', 'You have no Telegram @username.'),
    'Надішліть @username, на який потрібно відправити Stars.': _tr('Отправьте @username, на который нужно отправить Stars.', 'Send the @username to send the Stars to.'),
    'Ми відправимо Stars на цей @username.': _tr('Мы отправим Stars на этот @username.', 'We will send the Stars to this @username.'),
    'Повторно запросити код можна через': _tr('Повторно запросить код можно через', 'You can request the code again in'),
    'Фото обов’язкове!': _tr('Фото обязательно!', 'A photo is required!'),
})

def localize_text(chat_id, text):
    """Translate bot-controlled copy for the language selected by the user."""
    if not text:
        return text
    language = user_language(chat_id)
    if language == "uk":
        return text
    result = str(text)
    for source in sorted(LOCALIZED_TEXT, key=len, reverse=True):
        result = result.replace(source, LOCALIZED_TEXT[source][language])
    return result


def localize_markup(chat_id, markup):
    """Translate labels in reply and inline keyboards before sending them."""
    if not markup or user_language(chat_id) == "uk":
        return markup
    if hasattr(markup, "inline_keyboard"):
        rows = [
            [
                button.model_copy(
                    update={"text": localize_text(chat_id, button.text)}
                )
                for button in row
            ]
            for row in markup.inline_keyboard
        ]
        return markup.model_copy(update={"inline_keyboard": rows})
    if hasattr(markup, "keyboard"):
        rows = [
            [
                button.model_copy(
                    update={"text": localize_text(chat_id, button.text)}
                )
                for button in row
            ]
            for row in markup.keyboard
        ]
        return markup.model_copy(update={"keyboard": rows})
    return markup


CANCEL_LABELS = {
    "uk": ("Скасувати", "❌ Скасувати"),
    "ru": ("Отменить", "❌ Отменить"),
    "en": ("Cancel", "❌ Cancel"),
}
ALL_CANCEL_LABELS = tuple(label for labels in CANCEL_LABELS.values() for label in labels)


def user_language(user_id):
    row = db.execute("SELECT language FROM users WHERE id=?", (user_id,)).fetchone()
    # The interface is Ukrainian only.
    return "uk"


def language_labels(key):
    labels = set(MENU_LABELS[key].values())
    for language in LANGUAGE_NAMES:
        override = setting(f"menu_label:{key}:{language}")
        if override:
            labels.add(override)
    return tuple(labels)


def localized_menu_label(key, language):
    return menu_label(key, language)


def menu_key_from_text(text, language):
    value = (text or "").strip()
    for key in MENU_LABELS:
        if value == menu_label(key, language):
            return key
    return None


def language_selection_kb():
    b = InlineKeyboardBuilder()
    b.row(
        kb_button("🇺🇦 Українська", style="primary", callback_data="language:uk"),
        kb_button("🇷🇺 Русский", style="primary", callback_data="language:ru"),
    )
    b.row(
        kb_button("🇬🇧 English", style="primary", callback_data="language:en"),
    )
    return b.as_markup()


def language_selection_text():
    return (
        "✨ <b>Вітаємо у Waneiru Store!</b>\n\n"
        "Оберіть мову інтерфейсу / Выберите язык интерфейса / Choose your interface language:"
    )



def welcome_text(language):
    texts = {
        "uk": (
            f"{pe(EMOJI_POOL[0], '⭐')} <b>Ласкаво просимо у {BOT_NAME}!</b>\n\n"
            "У нашому міні-застосунку ти знайдеш усе необхідне: "
            "Telegram Stars, подарунки, Premium, Gram, акаунти.\n\n"
            "Натискай кнопку нижче, щоб перейти в магазин і обрати потрібний товар 👇"
        ),
        "ru": (
            f"{pe(WELCOME_EMOJI['stars'], '⭐')} <b>Добро пожаловать в {BOT_NAME}!</b>\n\n"
            f"{pe(WELCOME_EMOJI['stars'], '⭐')} Покупайте Stars\n"
            f"{pe(WELCOME_EMOJI['ton'], '🪙')} Покупайте Gram\n"
            f"{pe(EMOJI_POOL[0], '⭐')} Оформляйте Telegram Premium\n\n"
            "Быстро, удобно и без лишних шагов.\n\n"
            "Выберите нужный раздел ниже 👇"
        ),
        "en": (
            f"{pe(WELCOME_EMOJI['stars'], '⭐')} <b>Welcome to {BOT_NAME}!</b>\n\n"
            f"{pe(WELCOME_EMOJI['stars'], '⭐')} Buy Stars\n"
            f"{pe(WELCOME_EMOJI['ton'], '🪙')} Buy Gram\n"
            f"{pe(EMOJI_POOL[0], '⭐')} Get Telegram Premium\n\n"
            "Fast, simple, and convenient.\n\n"
            "Choose a section below 👇"
        ),
    }
    return setting(f"welcome_text:{language}") or texts.get(language, texts["uk"])


def user_row(uid):
    return db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()


def find_user_by_identifier(identifier):
    value = identifier.strip()
    if value.startswith("@"):
        value = value[1:]
    if not value:
        return None
    if value.isdigit():
        return user_row(int(value))
    return db.execute(
        "SELECT * FROM users WHERE username=? COLLATE NOCASE",
        (value,),
    ).fetchone()


def create_order(
    uid,
    order_type,
    quantity,
    amount,
    ton_wallet=None,
    withdrawal_source="main",
):
    cur = db.execute(
        """INSERT INTO orders(
               user_id,order_type,quantity,amount,status,created_at,ton_wallet,
               withdrawal_source,cost_amount
           ) VALUES(?,?,?,?,?,?,?,?,?)""",
        (
            uid,
            order_type,
            str(quantity),
            float(amount),
            "waiting_payment",
            now(),
            ton_wallet,
            withdrawal_source,
            calculate_order_cost(order_type, quantity, amount),
        ),
    )
    db.commit()
    return cur.lastrowid


def review_channel_reference(raw_url):
    normalized = normalize_reviews_url(str(raw_url or ""))
    if not normalized:
        return None
    match = re.fullmatch(
        r"https://(?:t\.me|telegram\.me)/([A-Za-z][A-Za-z0-9_]{4,31})/?",
        normalized,
    )
    return f"@{match.group(1)}" if match else None


async def resolve_reviews_channel(raw_url=None):
    url = raw_url or setting("reviews_url")
    reference = review_channel_reference(url)
    if not reference:
        raise ValueError(
            "Вкажіть публічний канал через @username або посилання https://t.me/username."
        )
    try:
        chat = await bot.get_chat(reference)
    except Exception as exc:
        raise ValueError(
            "Не вдалося знайти канал. Перевірте його @username та додайте бота до каналу."
        ) from exc
    if chat.type != "channel":
        raise ValueError("Посилання має вести саме на Telegram-канал.")
    me = await bot.get_me()
    try:
        membership = await bot.get_chat_member(chat.id, me.id)
    except Exception as exc:
        raise ValueError(
            "Не вдалося перевірити права бота. Додайте його адміністратором каналу."
        ) from exc
    if membership.status not in {"administrator", "creator"}:
        raise ValueError(
            "Додайте бота адміністратором каналу з правом публікувати повідомлення."
        )
    if (
        membership.status == "administrator"
        and not getattr(membership, "can_post_messages", False)
    ):
        raise ValueError(
            "У бота немає права публікувати повідомлення в цьому каналі."
        )
    return chat.id


def review_rating_kb(order_id, user_id):
    b = InlineKeyboardBuilder()
    b.row(*[
        kb_button(
            str(rating) if PREMIUM_EMOJI_ENABLED else f"{rating} ⭐",
            emoji_id=(
                WELCOME_EMOJI["stars"]
                if PREMIUM_EMOJI_ENABLED else None
            ),
            style="primary",
            callback_data=f"review:rate:{order_id}:{rating}",
        )
        for rating in range(1, 6)
    ])
    return b.as_markup()


async def clear_review_inline_keyboard(call: CallbackQuery):
    """Remove an old review action row so it cannot be submitted twice."""
    message = call.message
    if not isinstance(message, Message):
        return
    try:
        await message.edit_reply_markup(reply_markup=None)
    except TelegramAPIError as exc:
        # The message may already have been deleted or become inaccessible.
        print(f"Unable to clear review buttons: {exc}", flush=True)


def review_moderation_kb(order_id):
    b = InlineKeyboardBuilder()
    b.row(
        kb_button(
            "✅ Опублікувати",
            emoji_id=EMOJI_POOL[5],
            style="success",
            callback_data=f"review:approve:{order_id}",
        ),
        kb_button(
            "❌ Відхилити",
            emoji_id=EMOJI_POOL[3],
            style="danger",
            callback_data=f"review:reject:{order_id}",
        ),
    )
    return b.as_markup()


def review_admin_settings_kb():
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        "🔢 Встановити наступний номер",
        emoji_id=MAIN_EMOJI["reviews"],
        style="primary",
        callback_data="adm:reviews:number",
    ))
    b.row(kb_button(
        "📢 Змінити канал відгуків",
        emoji_id=MAIN_EMOJI["reviews"],
        style="primary",
        callback_data="adm:reviews:channel",
    ))
    b.row(kb_button(
        "📤 Публікація відгуків",
        emoji_id=MAIN_EMOJI["reviews"],
        style="success",
        callback_data="adm:reviews:publish_queue",
    ))
    b.row(kb_button(
        "📝 Черга модерації",
        emoji_id=MAIN_EMOJI["reviews"],
        style="primary",
        callback_data="adm:reviews:queue",
    ))
    b.row(back_inline("admin:back"))
    return b.as_markup()


def review_retry_kb(order_id):
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        "🔁 Повторити публікацію",
        emoji_id=EMOJI_POOL[0],
        style="primary",
        callback_data=f"review:retry:{order_id}",
    ))
    return b.as_markup()


def review_prompt_text(user_id, order_id, order_type, withdrawal_source="main"):
    language = user_language(user_id)
    order = db.execute("SELECT quantity FROM orders WHERE id=?", (order_id,)).fetchone()
    quantity = esc(order["quantity"]) if order else ""
    success_emoji = pe(EMOJI_POOL[5], "✅")
    stars_emoji = pe(WELCOME_EMOJI["stars"], "⭐")
    ton_emoji = pe(WELCOME_EMOJI["ton"], "🪙")
    gift_emoji = pe(EMOJI_POOL[0], "🎁")
    if order_type == "withdraw_stars":
        if withdrawal_source == "referral":
            title = {
                "uk": (
                    f"{success_emoji} <b>Реферальний вивід #{order_id} виплачено!</b>\n\n"
                    f"{stars_emoji} Сума: <b>{quantity} Stars</b>\n\n"
                ),
                "ru": (
                    f"{success_emoji} <b>Реферальный вывод #{order_id} выплачен!</b>\n\n"
                    f"{stars_emoji} Сумма: <b>{quantity} Stars</b>\n\n"
                ),
                "en": (
                    f"{success_emoji} <b>Referral withdrawal #{order_id} has been paid!</b>\n\n"
                    f"{stars_emoji} Amount: <b>{quantity} Stars</b>\n\n"
                ),
            }[language]
        elif language == "ru":
            title = f"{success_emoji} <b>Вывод #{order_id} выплачен!</b>\n\n{stars_emoji} Сумма: <b>{quantity} Stars</b>\n\n"
        elif language == "en":
            title = f"{success_emoji} <b>Withdrawal #{order_id} has been paid!</b>\n\n{stars_emoji} Amount: <b>{quantity} Stars</b>\n\n"
        else:
            title = f"{success_emoji} <b>Вивід #{order_id} виплачено!</b>\n\n{stars_emoji} Сума: <b>{quantity} Stars</b>\n\n"
    else:
        title = {
            "uk": f"{success_emoji} <b>Gram за замовленням #{order_id} відправлено!</b>\n\n{ton_emoji} Сума: <b>{quantity} Gram</b>\n\n",
            "ru": f"{success_emoji} <b>Gram по заказу #{order_id} отправлены!</b>\n\n{ton_emoji} Сумма: <b>{quantity} Gram</b>\n\n",
            "en": f"{success_emoji} <b>Gram for order #{order_id} has been sent!</b>\n\n{ton_emoji} Amount: <b>{quantity} Gram</b>\n\n",
        }[language]

    if order_type == "buy_stars":
        title = {
            "uk": f"{success_emoji} <b>Покупку Stars за замовленням #{order_id} підтверджено!</b>\n\n{stars_emoji} Сума: <b>{quantity} Stars</b>\n\n",
            "ru": f"{success_emoji} <b>Покупка Stars по заказу #{order_id} подтверждена!</b>\n\n{stars_emoji} Сумма: <b>{quantity} Stars</b>\n\n",
            "en": f"{success_emoji} <b>Stars purchase #{order_id} is confirmed!</b>\n\n{stars_emoji} Amount: <b>{quantity} Stars</b>\n\n",
        }[language]
    elif order_type == "sell_ton":
        title = {
            "uk": f"{success_emoji} <b>Продаж Gram за заявкою #{order_id} завершено!</b>\n\n{ton_emoji} {esc(quantity)}\n\n",
            "ru": f"{success_emoji} <b>Продажа Gram по заявке #{order_id} завершена!</b>\n\n{ton_emoji} {esc(quantity)}\n\n",
            "en": f"{success_emoji} <b>Gram sale request #{order_id} is complete!</b>\n\n{ton_emoji} {esc(quantity)}\n\n",
        }[language]
    elif order_type == "buy_ton":
        title = {
            "uk": f"{success_emoji} <b>Gram за замовленням #{order_id} відправлено!</b>\n\n{ton_emoji} Сума: <b>{quantity} Gram</b>\n\n",
            "ru": f"{success_emoji} <b>Gram по заказу #{order_id} отправлены!</b>\n\n{ton_emoji} Сумма: <b>{quantity} Gram</b>\n\n",
            "en": f"{success_emoji} <b>Gram for order #{order_id} has been sent!</b>\n\n{ton_emoji} Amount: <b>{quantity} Gram</b>\n\n",
        }[language]
    elif order_type == "telegram_premium":
        title = {
            "uk": f"{success_emoji} <b>Telegram Premium за замовленням #{order_id} активовано!</b>\n\n⭐ Термін: <b>{quantity} міс.</b>\n\n",
            "ru": f"{success_emoji} <b>Telegram Premium по заказу #{order_id} активирован!</b>\n\n⭐ Срок: <b>{quantity} мес.</b>\n\n",
            "en": f"{success_emoji} <b>Telegram Premium order #{order_id} is active!</b>\n\n⭐ Duration: <b>{quantity} months</b>\n\n",
        }[language]
    elif order_type in ("nft", "tg_number", "coder"):
        title = {
            "uk": f"{success_emoji} <b>Замовлення #{order_id} виконано!</b>\n\n",
            "ru": f"{success_emoji} <b>Заказ #{order_id} выполнен!</b>\n\n",
            "en": f"{success_emoji} <b>Order #{order_id} is complete!</b>\n\n",
        }[language]

    bonus = {
        "uk": f"{gift_emoji} Якщо відгук буде схвалено й опубліковано, отримаєте 1-2 Stars {stars_emoji} на баланс.",
        "ru": f"{gift_emoji} Если отзыв будет одобрен и опубликован, вы получите 1-2 Stars {stars_emoji} на баланс.",
        "en": f"{gift_emoji} If approved and published, your review earns 1–2 Stars {stars_emoji}.",
    }[language]
    photo_prompt = {
        "uk": (
            "📸 Фото або скриншот покупки — обов’язкові: надішліть фото "
            "з коментарем у підписі одним повідомленням."
        ),
        "ru": (
            "📸 Фото или скриншот покупки обязательны: отправьте фото "
            "с комментарием в подписи одним сообщением."
        ),
        "en": (
            "📸 A photo or screenshot is required: send the photo "
            "with your comment in the caption as one message."
        ),
    }[language]
    rating_choice = {
        "uk": f"{stars_emoji} Щоб продовжити користування ботом, оберіть оцінку від 1 до 5, а потім надішліть коментар.",
        "ru": f"{stars_emoji} Чтобы продолжить пользоваться ботом, выберите оценку от 1 до 5, затем отправьте комментарий.",
        "en": f"{stars_emoji} To continue using the bot, choose a 1–5 rating and then send a comment.",
    }[language]
    return (
        f"{title}{bonus}\n\n"
        f"{photo_prompt}\n\n"
        f"{rating_choice}"
    )


def review_rating_prompt(user_id):
    language = user_language(user_id)
    stars_emoji = pe(WELCOME_EMOJI["stars"], "⭐")
    if language == "ru":
        return f"{stars_emoji} Выберите обязательную оценку от 1 до 5, чтобы продолжить. Затем отправьте комментарий; фото можно приложить к нему по желанию."
    if language == "en":
        return f"{stars_emoji} Choose a required 1–5 rating to continue. Then send a comment; you may attach a photo if you like."
    return f"{stars_emoji} Оберіть оцінку від 1 до 5, щоб продовжити. Потім надішліть коментар; фото можна прикріпити за бажанням."


def review_comment_prompt(user_id):
    language = user_language(user_id)
    review_emoji = pe(MAIN_EMOJI["reviews"], "💬")
    if language == "ru":
        return f"{review_emoji} 2️⃣ Отправьте фото/скриншот покупки с комментарием в подписи одним сообщением. Фото и комментарий обязательны."
    if language == "en":
        return f"{review_emoji} 2️⃣ Send a photo/screenshot of your purchase with the comment in the caption, in one message. Both the photo and the comment are required."
    return f"{review_emoji} 2️⃣ Надішліть фото/скриншот покупки з коментарем у підписі одним повідомленням. Фото та коментар обов’язкові."


def review_text(user_id, ukrainian, russian, english):
    language = user_language(user_id)
    return {"ru": russian, "en": english}.get(language, ukrainian)


async def notify_review_submitted(user_id):
    try:
        await user_send(
            user_id,
            review_text(
                user_id,
                "✅ Відгук надіслано в чергу адміністратору на перевірку. "
                "Тепер можна користуватися ботом.",
                "✅ Отзыв отправлен администратору на проверку. "
                "Теперь можно пользоваться ботом.",
                "✅ Your review was sent to the admin for moderation. "
                "You can now use the bot.",
            ),
            reply_markup=menu_button_kb(user_id),
        )
    except Exception as exc:
        print(f"Unable to confirm review submission to {user_id}: {exc}", flush=True)


REVIEW_ELIGIBLE_ORDER_TYPES = REVIEW_TYPES


def ensure_required_review_rows(user_id):
    """Recreate any missing mandatory review requests for completed orders."""
    # Bring already-paid Gram sales into the same mandatory review queue too.
    paid_ton_sales = db.execute(
        "SELECT * FROM ton_sell_requests WHERE user_id=? AND status='paid'",
        (user_id,),
    ).fetchall()
    for sale in paid_ton_sales:
        marker = f"ton_sell_ticket:{sale['ticket_id']}"
        exists = db.execute(
            "SELECT 1 FROM orders WHERE order_type='sell_ton' AND admin_note=?",
            (marker,),
        ).fetchone()
        if not exists:
            db.execute(
                """INSERT INTO orders(user_id,order_type,quantity,amount,status,created_at,admin_note)
                   VALUES(?,?,?,?,?,?,?)""",
                (
                    sale["user_id"], "sell_ton",
                    f"{float(sale['amount']):g} Gram · виплата {float(sale['total_uah']):g} грн",
                    0, "completed", sale["updated_at"] or sale["created_at"], marker,
                ),
            )
    # Backfill costs for Gram sales completed before acquisition-cost tracking.
    db.execute(
        """UPDATE orders
           SET cost_amount=COALESCE((
               SELECT t.total_uah FROM ton_sell_requests t
               WHERE t.ticket_id=CAST(substr(orders.admin_note,16) AS INTEGER)
           ),cost_amount)
           WHERE order_type='sell_ton' AND admin_note LIKE 'ton_sell_ticket:%'
             AND cost_amount IS NULL"""
    )
    db.execute(
        """INSERT OR IGNORE INTO customer_reviews(order_id,user_id,status,created_at)
           SELECT o.id,o.user_id,'waiting_rating',?
           FROM orders o
           LEFT JOIN customer_reviews r ON r.order_id=o.id
           WHERE o.user_id=?
             AND o.status='completed'
             AND r.order_id IS NULL""",
        (now(), user_id),
    )
    # Older versions let users skip reviews. Completed eligible orders from
    # those versions must be brought back into the required-review flow.
    db.execute(
        """UPDATE customer_reviews
           SET status='waiting_rating'
           WHERE user_id=? AND status='skipped'
             AND order_id IN (
                 SELECT id FROM orders
                 WHERE user_id=? AND status='completed'
             )""",
        (user_id, user_id),
    )
    db.commit()


async def send_review_request(order):
    """Send a review prompt for this completed order, even if another review is unfinished."""
    order = db.execute(
        "SELECT * FROM orders WHERE id=?",
        (order["id"],),
    ).fetchone()
    if not order or order["status"] != "completed":
        return
    # Every successfully completed customer order is review-eligible,
    # including newly added catalog item types.
    ensure_required_review_rows(order["user_id"])
    review = db.execute(
        """SELECT * FROM customer_reviews
           WHERE order_id=? AND user_id=?""",
        (order["id"], order["user_id"]),
    ).fetchone()
    if not review or review["status"] != "waiting_rating":
        return
    # Idempotency: repeated completion callbacks must not send duplicate prompts.
    if review["prompt_sent_at"]:
        return
    try:
        # Send directly to the Telegram chat. Do not route through the single
        # pending-review queue: every completed order gets its own prompt.
        await bot.send_message(
            order["user_id"],
            review_prompt_text(
                order["user_id"],
                order["id"],
                order["order_type"],
                order["withdrawal_source"],
            ),
            reply_markup=review_rating_kb(order["id"], order["user_id"]),
        )
        db.execute(
            """UPDATE customer_reviews SET prompt_sent_at=?
               WHERE order_id=? AND user_id=? AND status='waiting_rating'
                 AND prompt_sent_at IS NULL""",
            (now(), order["id"], order["user_id"]),
        )
        db.commit()
    except Exception as exc:
        print(
            f"Unable to prompt user {order['user_id']} for review "
            f"on order #{order['id']}: {exc}",
            flush=True,
        )


def review_next_number():
    try:
        configured = int(setting("review_next_number") or 1)
    except (TypeError, ValueError):
        configured = 1
    return max(1, configured)


async def send_pending_review_prompt(user_id):
    ensure_required_review_rows(user_id)
    review = db.execute(
        """SELECT r.*,o.order_type,o.withdrawal_source
           FROM customer_reviews r
           JOIN orders o ON o.id=r.order_id
           WHERE r.user_id=? AND r.status IN ('waiting_rating','waiting_comment')
           ORDER BY r.created_at,r.order_id LIMIT 1""",
        (user_id,),
    ).fetchone()
    if not review:
        return False
    try:
        if review["status"] == "waiting_rating":
            # Review requests must arrive in the buyer's Telegram chat.
            # user_send routes Mini App users to the in-app inbox instead.
            await bot.send_message(
                user_id,
                review_prompt_text(
                    user_id,
                    review["order_id"],
                    review["order_type"],
                    review["withdrawal_source"],
                ),
                reply_markup=review_rating_kb(review["order_id"], user_id),
            )
        else:
            await bot.send_message(
                user_id,
                review_comment_prompt(user_id),
            )
        return True
    except Exception as exc:
        print(f"Unable to prompt user {user_id} for review: {exc}", flush=True)
        return False


async def send_review_moderation_notice(order_id, recipient_ids=None):
    review = db.execute(
        "SELECT * FROM customer_reviews WHERE order_id=?",
        (order_id,),
    ).fetchone()
    if not review or review["status"] != "pending_moderation":
        return False
    order = db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
    user = db.execute(
        "SELECT first_name FROM users WHERE id=?",
        (review["user_id"],),
    ).fetchone()
    if not order or not user:
        return False
    text = (
        f"📝 <b>Новий відгук на модерацію</b>\n"
        f"Замовлення: <code>#{order_id}</code>\n"
        f"Клієнт: {esc(user['first_name'] or 'Клієнт')} "
        f"(<code>{review['user_id']}</code>)\n"
        f"Оцінка: <b>{int(review['rating'] or 0)}/5</b>\n\n"
        f"💬 {review['comment_html'] or esc(review['comment'])}"
    )
    delivered = await notify_admins(
        text,
        reply_markup=review_moderation_kb(order_id),
        photo=(
            review["screenshot_file_id"]
            if review["screenshot_type"] == "photo" else None
        ),
        document=(
            review["screenshot_file_id"]
            if review["screenshot_type"] == "document" else None
        ),
        recipient_ids=(
            recipient_ids
            if recipient_ids is not None
            else sorted(ADMIN_IDS)
        ),
    )
    return bool(delivered)


def review_purchase_line(order):
    amount = f"{float(order['amount']):g}"
    if order["order_type"] == "nft":
        return f"🎁 Придбав NFT {esc(order['quantity'])} за {amount} грн"
    if order["order_type"] == "tg_number":
        return f"📱 Придбав ТГ акаунт {esc(order['quantity'])} за {amount} грн"
    if order["order_type"] == "coder":
        return f"💻 Замовив послугу кодера «{esc(order['quantity'])}» за {amount} грн"
    if order["order_type"] == "sell_ton":
        return f"💎 Продав Gram: {esc(order['quantity'])}"
    if order["order_type"] == "buy_ton":
        return f"💎 Придбав {esc(order['quantity'])} Gram за {amount} грн"
    if order["order_type"] == "telegram_premium":
        return (
            f"⭐ Придбав Telegram Premium на "
            f"{esc(order['quantity'])} міс. за {amount} грн"
        )
    if order["order_type"] == "withdraw_stars":
        return f"⭐ Вивів {esc(order['quantity'])} Stars"
    return (
        f"⭐ Придбав {esc(order['quantity'])} Stars за {amount} грн"
    )


REVIEW_CTA = {
    "buy_stars": ("Купити Stars тут", "stars", MAIN_EMOJI["buy_stars"]),
    "buy_ton": ("Купити Gram тут", "ton", MAIN_EMOJI["buy_gram"]),
    "telegram_premium": ("Купити Telegram Premium тут", "premium", MAIN_EMOJI["premium"]),
    "withdraw_stars": ("Вивести Stars тут", "withdraw", MAIN_EMOJI["withdraw_stars"]),
    "nft": ("Купити NFT тут", "nft", EMOJI_POOL[11]),
    "tg_number": ("Купити ТГ акаунт тут", "tgacc", EMOJI_POOL[3]),
    "coder": ("Замовити послугу кодера тут", "coder", EMOJI_POOL[27]),
}


async def review_cta_markup(order):
    """Review-channel CTA opens the bot's Mini App handoff, never a text checkout."""
    global BOT_USERNAME
    if not BOT_USERNAME:
        try:
            BOT_USERNAME = (await bot.get_me()).username or ""
        except Exception as exc:
            print(f"Unable to resolve bot username for review button: {exc}", flush=True)
    if not BOT_USERNAME:
        return None
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        "🛍 Купити в Mini App",
        style="primary",
        url=f"https://t.me/{BOT_USERNAME}?start=appbuy",
    ))
    return b.as_markup()


def review_caption(review, order, user):
    # Public reviews show first names only; never expose usernames or IDs.
    display_name = (user["first_name"] or "").strip() or "Клієнт"
    comment_html = review["comment_html"] or esc(review["comment"])
    rating = pe(WELCOME_EMOJI["stars"], "⭐") * max(
        1,
        min(5, int(review["rating"] or 1)),
    )
    review_number = review["review_no"]
    if review_number is None:
        raise ValueError("Номер відгуку ще не присвоєний.")
    purchase_date = str(order["created_at"] or now())[:10]
    comment_line = f"💬 Коментар:\n{comment_html}\n" if comment_html else ""
    return (
        f"💬 <b>Відгук #{review_number}</b>\n\n"
        f"👤 Клієнт: {esc(display_name)}\n"
        f"{comment_line}"
        f"{rating}\n\n"
        f"{review_purchase_line(order)}\n\n"
        f"📅 Дата: {esc(purchase_date)}\n\n"
        "Waneiru Store — ваш надійний партнер!"
    )


async def publish_review(order_id):
    review = db.execute(
        "SELECT * FROM customer_reviews WHERE order_id=?",
        (order_id,),
    ).fetchone()
    if not review or review["status"] not in {"pending_moderation", "publish_failed"}:
        return False
    if (
        not (review["comment"] or "").strip()
        or not review["rating"]
        or not 1 <= int(review["rating"]) <= 5
    ):
        return False
    db.execute("BEGIN IMMEDIATE")
    try:
        review = db.execute(
            "SELECT * FROM customer_reviews WHERE order_id=?",
            (order_id,),
        ).fetchone()
        if not review or review["status"] not in {"pending_moderation", "publish_failed"}:
            db.rollback()
            return False
        if review["review_no"] is not None:
            review_number = int(review["review_no"])
        else:
            review_number = review_next_number()
            db.execute(
                "INSERT OR REPLACE INTO settings(key,value) VALUES('review_next_number',?)",
                (str(review_number + 1),),
            )
        cursor = db.execute(
            """UPDATE customer_reviews
               SET status='publishing',publish_error=NULL,
                   review_no=COALESCE(review_no,?)
               WHERE order_id=? AND status IN ('pending_moderation','publish_failed')""",
            (review_number, order_id),
        )
        if cursor.rowcount != 1:
            db.rollback()
            return False
        db.commit()
    except Exception:
        db.rollback()
        raise
    review = db.execute(
        "SELECT * FROM customer_reviews WHERE order_id=?",
        (order_id,),
    ).fetchone()
    try:
        channel_id = await resolve_reviews_channel()
        order = db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        user = db.execute("SELECT * FROM users WHERE id=?", (review["user_id"],)).fetchone()
        if not order or not user:
            raise RuntimeError("Не знайдено замовлення або дані клієнта.")
        caption = review_caption(review, order, user)
        cta_markup = await review_cta_markup(order)
        if review["screenshot_file_id"] and review["screenshot_type"] == "document":
            sent = await bot.send_document(
                channel_id,
                document=review["screenshot_file_id"],
                caption=caption,
                reply_markup=cta_markup,
            )
        elif review["screenshot_file_id"]:
            sent = await bot.send_photo(
                channel_id,
                photo=review["screenshot_file_id"],
                caption=caption,
                reply_markup=cta_markup,
            )
        else:
            sent = await bot.send_message(channel_id, text=caption, reply_markup=cta_markup)
        db.execute("BEGIN IMMEDIATE")
        cursor = db.execute(
            """UPDATE customer_reviews
               SET status='published',channel_message_id=?,published_at=?,
                   reward_stars=0,reward_paid=1,publish_error=NULL
               WHERE order_id=? AND status='publishing'""",
            (sent.message_id, now(), order_id),
        )
        if cursor.rowcount != 1:
            db.rollback()
            raise RuntimeError("Відгук уже був оброблений або не очікує публікації.")
        db.commit()
        try:
            await user_send(
                review["user_id"],
                review_text(
                    review["user_id"],
                    "✅ Дякуємо! Ваш відгук опубліковано в каналі.",
                    "✅ Спасибо! Ваш отзыв опубликован в канале.",
                    "✅ Your review is now published.",
                ),
            )
        except Exception:
            pass
        return True
    except Exception as exc:
        error = str(exc)[:1000]
        db.execute(
            "UPDATE customer_reviews SET status='publish_failed',publish_error=? WHERE order_id=?",
            (error, order_id),
        )
        db.commit()
        notice = (
            f"⚠️ Не вдалося опублікувати відгук за замовленням #{order_id}.\n"
            f"Помилка: <code>{esc(error)}</code>\n"
            "Перевірте налаштування каналу та права бота, потім повторіть публікацію."
        )
        await notify_admins(notice, reply_markup=review_retry_kb(order_id))
        try:
            await user_send(
                review["user_id"],
                review_text(
                    review["user_id"],
                    "⚠️ Відгук збережено, але його поки не вдалося опублікувати. Адміністратор перевірить канал.",
                    "⚠️ Отзыв сохранён, но пока не удалось его опубликовать. Администратор проверит канал.",
                    "⚠️ Your review was saved, but could not be published yet. An administrator will check the channel.",
                ),
            )
        except Exception:
            pass
        return False


async def pending_review_message_filter(message: Message) -> bool:
    if not message.from_user:
        return False
    return db.execute(
        """SELECT 1 FROM customer_reviews
           WHERE user_id=? AND status IN ('waiting_rating','waiting_comment')
           LIMIT 1""",
        (message.from_user.id,),
    ).fetchone() is not None


def referral_purchase_stars(order):
    """Convert a completed purchase to Stars for the referral commission."""
    if order["order_type"] == "buy_stars":
        return max(0, int(order["quantity"]))
    if order["order_type"] in {"buy_ton", "nft", "telegram_premium", "tg_number", "coder"}:
        try:
            stars_rate = float(setting("stars_rate"))
            if stars_rate > 0:
                return max(0, int(float(order["amount"]) / stars_rate))
        except (TypeError, ValueError):
            pass
    return 0


def referral_percent():
    """Current commission percentage, editable from the admin panel."""
    try:
        value = float(setting("referral_percent"))
        return min(100.0, max(0.0, value))
    except (TypeError, ValueError):
        return 10.0


def is_valid_ton_wallet(value):
    """Accept common user-friendly Gram wallet formats, never private keys."""
    wallet = (value or "").strip()
    if re.fullmatch(r"(?:EQ|UQ|kQ|0Q|Ef|Uf|kf|0f)[A-Za-z0-9_-]{46}", wallet):
        return True
    if re.fullmatch(r"0:[0-9a-fA-F]{64}", wallet):
        return True
    return False


def referral_available_stars(user_id):
    row = db.execute(
        """SELECT
               COALESCE(u.referral_balance_stars, 0)
               - COALESCE((
                   SELECT SUM(amount_stars)
                   FROM referral_withdrawals
                   WHERE user_id=? AND status='pending'
               ), 0)
               - COALESCE((
                   SELECT SUM(CAST(quantity AS INTEGER))
                   FROM orders
                   WHERE user_id=?
                     AND order_type='withdraw_stars'
                     AND withdrawal_source='referral'
                     AND status IN ('waiting_payment','waiting_review')
               ), 0) AS available
           FROM users u
           WHERE u.id=?""",
        (user_id, user_id, user_id),
    ).fetchone()
    return max(0, int(row["available"] or 0)) if row else 0


def referral_invited_count(user_id):
    row = db.execute(
        "SELECT COUNT(*) AS c FROM users WHERE referrer_id=?",
        (user_id,),
    ).fetchone()
    return int(row["c"] or 0) if row else 0


def referral_people_lines(user_id, limit=10, offset=0):
    """Return invited users, including those who have not made a purchase."""
    language = user_language(user_id)
    people = db.execute(
        """SELECT u.id,u.username,u.first_name,
                  COUNT(CASE WHEN o.status='completed'
                             AND o.order_type IN ('buy_stars','buy_ton','nft','telegram_premium')
                             THEN 1 END) AS purchases,
                  COALESCE(SUM(CASE WHEN o.status='completed'
                                    AND o.order_type IN ('buy_stars','buy_ton','nft','telegram_premium')
                                    THEN o.amount ELSE 0 END), 0) AS spent
           FROM users u
           LEFT JOIN orders o ON o.user_id=u.id
           WHERE u.referrer_id=?
           GROUP BY u.id
           ORDER BY u.registered_at DESC,u.id DESC
           LIMIT ? OFFSET ?""",
        (user_id, limit, offset),
    ).fetchall()
    lines = []
    for person in people:
        label = (
            f"@{esc(person['username'])}"
            if person["username"]
            else esc(person["first_name"] or f"ID {person['id']}")
        )
        if person["purchases"]:
            if language == "ru":
                line = (
                    f"• {label} — 🛍 покупок: <b>{person['purchases']}</b>, "
                    f"💳 оплачено: <b>{float(person['spent'] or 0):.2f} грн</b>"
                )
            elif language == "en":
                line = (
                    f"• {label} — 🛍 purchases: <b>{person['purchases']}</b>, "
                    f"💳 spent: <b>{float(person['spent'] or 0):.2f} UAH</b>"
                )
            else:
                line = (
                    f"• {label} — 🛍 покупок: <b>{person['purchases']}</b>, "
                    f"💳 сплачено: <b>{float(person['spent'] or 0):.2f} грн</b>"
                )
            lines.append(line)
        else:
            no_purchases = {
                "uk": "поки без підтверджених покупок",
                "ru": "пока без подтверждённых покупок",
                "en": "no confirmed purchases yet",
            }[language]
            lines.append(f"• {label} — {no_purchases}")
    return lines


def referral_report(user_id):
    user = user_row(user_id)
    invited = referral_invited_count(user_id) if user else 0
    buyers = db.execute(
        """SELECT COUNT(DISTINCT u.id) AS c
           FROM users u
           JOIN orders o ON o.user_id=u.id
           WHERE u.referrer_id=?
             AND o.status='completed'
             AND o.order_type IN ('buy_stars','buy_ton','nft','telegram_premium')""",
        (user_id,),
    ).fetchone()["c"]
    total_earned = int(user["referral_earnings_stars"] or 0) if user else 0
    available = referral_available_stars(user_id)
    return invited, int(buyers or 0), total_earned, available, referral_people_lines(user_id)


def active_raffle():
    return db.execute(
        "SELECT * FROM raffles WHERE status='active' ORDER BY id DESC LIMIT 1"
    ).fetchone()


def current_raffle():
    return db.execute(
        "SELECT * FROM raffles WHERE status IN ('active','ready') ORDER BY id DESC LIMIT 1"
    ).fetchone()


def raffle_fee(stars: int) -> int:
    """Round 3% of an integer Stars purchase to the nearest whole Star."""
    return (max(0, int(stars)) * 3 + 50) // 100


def record_raffle_contribution(raffle_id: int, order_id: int, user_id: int, purchased_stars: int):
    fee = raffle_fee(purchased_stars)
    cur = db.execute(
        """INSERT OR IGNORE INTO raffle_contributions
           (raffle_id,order_id,user_id,purchased_stars,contributed_stars,created_at)
           VALUES(?,?,?,?,?,?)""",
        (raffle_id, order_id, user_id, purchased_stars, fee, now()),
    )
    if cur.rowcount == 0:
        return 0

    db.execute(
        "UPDATE raffles SET pool_stars=pool_stars+? WHERE id=? AND status='active'",
        (fee, raffle_id),
    )
    raffle = db.execute("SELECT target_stars,pool_stars,status FROM raffles WHERE id=?", (raffle_id,)).fetchone()
    if raffle and raffle["status"] == "active" and raffle["pool_stars"] >= raffle["target_stars"]:
        db.execute("UPDATE raffles SET status='ready' WHERE id=? AND status='active'", (raffle_id,))
    return fee


def kb_button(text, *, emoji_id=None, style=None, callback_data=None, url=None):
    kwargs = {"text": text}
    if emoji_id:
        kwargs["icon_custom_emoji_id"] = str(emoji_id)
    if style and style != "transparent":
        kwargs["style"] = style
    if callback_data is not None:
        kwargs["callback_data"] = callback_data
    if url is not None:
        kwargs["url"] = url
    return InlineKeyboardButton(**kwargs)


def reply_button(text, *, emoji_id=None, style=None):
    kwargs = {"text": text}
    if emoji_id:
        kwargs["icon_custom_emoji_id"] = str(emoji_id)
    # An omitted Telegram button style uses the client's neutral/default
    # appearance. "transparent" is an admin-facing alias for that default.
    if style and style != "transparent":
        kwargs["style"] = style
    return KeyboardButton(**kwargs)


def menu_button_kb(user_id=None):
    """A single small «Main menu» button for notifications and results.

    The full menu is shown only on the home screen, so confirmations do not
    look like a repeated start message.
    """
    b = InlineKeyboardBuilder()
    b.row(kb_button("Головне меню", emoji_id=EMOJI_POOL[1], callback_data="back_main"))
    return b.as_markup()


MAIN_MENU_LAYOUT = (
    ("buy_stars", "buy_ton"),
    ("nft",),
    ("premium", "tg_accounts"),
    ("coder",),
    ("calculator", "reviews", "profile"),
    ("support",),
)


def main_menu(user_id=None):
    """Entry point under the start text: one button opening the Mini App.

    Everything a customer needs (Stars, gifts, Premium, Gram, numbers,
    support, profile) now lives inside the Mini App itself, so the bot
    chat no longer shows the old category menu.
    """
    url = os.getenv("MINIAPP_URL", "").strip()
    b = InlineKeyboardBuilder()
    if url.startswith("https://"):
        def _btn(text, app_url, color):
            try:  # кольорові кнопки (Bot API 9.4+): success = зелена, danger = червона
                return InlineKeyboardButton(text=text, web_app=WebAppInfo(url=app_url), style=color)
            except Exception:
                return InlineKeyboardButton(text=text, web_app=WebAppInfo(url=app_url))
        base = url.rstrip("/")
        b.row(_btn("Відкрити магазин", base + "/", "success"))
        b.row(_btn("Відкрити ігри", base + "/games", "danger"))
        b.row(InlineKeyboardButton(
            text="Написати кодеру",
            url=support_url(),
        ))
        return b.as_markup()
    # Never expose legacy text-based purchase menus.
    return None


ASSET_DIR = Path(__file__).resolve().parent / "assets"

SCREEN_IMAGES = {
    "welcome": "0DAC8ABF-4E80-4DAC-9765-68EBFE20BAD1_1790276163145.png",
    "language": "0DAC8ABF-4E80-4DAC-9765-68EBFE20BAD1_1790276163145.png",
    "stars": "8F1E5F14-6C85-481A-89C0-CB8DDB51C6E7_1790276163149.png",
    "ton": "CBAC6203-7823-4978-B81E-835F062AFBAE_1790276163149.png",
    "premium": None,
    "sell": "IMG_0465_1790276163150.jpeg",
    "support": "IMG_0466_1790276163150.jpeg",
    "withdraw": "IMG_0467_1790276163150.jpeg",
    # There is no separate bundled profile asset yet.  It still gets its own
    # setting, so an administrator can upload a profile banner independently.
    "profile": "0DAC8ABF-4E80-4DAC-9765-68EBFE20BAD1_1790276163145.png",
    "referrals": "0DAC8ABF-4E80-4DAC-9765-68EBFE20BAD1_1790276163145.png",
    "nft": "CBAC6203-7823-4978-B81E-835F062AFBAE_1790276163149.png",
    "tg_accounts": "0DAC8ABF-4E80-4DAC-9765-68EBFE20BAD1_1790276163145.png",
    "coder": "IMG_0466_1790276163150.jpeg",
    "calculator": "IMG_0468_1790276163150.jpeg",
    "reviews": "IMG_0469_1790276163150.jpeg",
}


async def drop_legacy_reply_keyboard(user_id: int):
    """Remove the legacy persistent Telegram keyboard and keep the removal message."""
    key = f"kbrm_v3:{user_id}"
    if setting(key):
        return
    try:
        # Telegram applies ReplyKeyboardRemove to the chat when this message is
        # delivered. Do not delete it: some clients can restore the old keyboard
        # when the removal message is immediately deleted.
        await bot.send_message(
            user_id,
            "Стара клавіатура меню вимкнена. Відкривайте магазин через Mini App.",
            reply_markup=ReplyKeyboardRemove(),
        )
        set_setting(key, "1")
    except Exception as exc:
        print(f"Unable to remove legacy reply keyboard for {user_id}: {exc}", flush=True)


async def replace_screen(
    user_id: int,
    text: str,
    *,
    image=None,
    reply_markup=None,
    screen_key=None,
    preview_url=None,
):
    await drop_legacy_reply_keyboard(user_id)
    previous = db.execute(
        "SELECT chat_id, message_id FROM ui_messages WHERE user_id=?",
        (user_id,),
    ).fetchone()
    if previous:
        try:
            await bot.delete_message(
                chat_id=previous["chat_id"],
                message_id=previous["message_id"],
            )
        except Exception:
            pass

    link_kwargs = {}
    if preview_url and LinkPreviewOptions is not None:
        link_kwargs["link_preview_options"] = LinkPreviewOptions(
            is_disabled=False,
            url=preview_url,
            prefer_large_media=True,
            show_above_text=True,
        )
    custom_banner = setting(f"banner_{image}") if image and not preview_url else ""
    image_name = SCREEN_IMAGES.get(image) if image and not preview_url else None
    image_path = ASSET_DIR / image_name if image_name else None
    photo = custom_banner or (
        FSInputFile(str(image_path))
        if image_path and image_path.is_file()
        else None
    )
    if photo:
        try:
            sent = await bot.send_photo(
                chat_id=user_id,
                photo=photo,
                caption=text,
                reply_markup=reply_markup,
            )
        except Exception:
            # If an old Telegram file_id becomes unavailable, keep the bot
            # usable and fall back to the bundled image automatically.
            if custom_banner and image_path and image_path.is_file():
                sent = await bot.send_photo(
                    chat_id=user_id,
                    photo=FSInputFile(str(image_path)),
                    caption=text,
                    reply_markup=reply_markup,
                )
            else:
                sent = await bot.send_message(
                    chat_id=user_id,
                    text=text,
                    reply_markup=reply_markup,
                )
    else:
        sent = await bot.send_message(
            chat_id=user_id,
            text=text,
            reply_markup=reply_markup,
            **link_kwargs,
        )
    db.execute(
        "INSERT OR REPLACE INTO ui_messages(user_id,chat_id,message_id,screen_key) VALUES(?,?,?,?)",
        (user_id, user_id, sent.message_id, screen_key),
    )
    db.commit()
    return sent


def cancel_kb(language="uk"):
    cancel_text = {
        "uk": "Скасувати",
        "ru": "Отменить",
        "en": "Cancel",
    }.get(language, "Скасувати")
    b = InlineKeyboardBuilder()
    b.row(kb_button(cancel_text, emoji_id=EMOJI_POOL[3], style="danger", callback_data="cancel_action"))
    return b.as_markup()


def back_inline(callback_data="back_main", text="Назад"):
    return kb_button(text, emoji_id=EMOJI_POOL[1], style="primary", callback_data=callback_data)


def stars_catalog_text(rate=None):
    if rate is None:
        rate = float(setting("stars_rate"))
    return (
        f"{pe(MAIN_EMOJI['buy_stars'], '⭐')} <b>Оберіть кількість Stars</b>\n\n"
        f"💱 Актуальний курс: <b>{rate:g} грн / 1 Star</b>"
    )


def stars_kb():
    b = InlineKeyboardBuilder()
    rate = float(setting("stars_rate"))
    for stars in (50, 100, 500, 1000):
        price = round(stars * rate, 2)
        b.row(kb_button(f"{stars} Stars — {price:g} грн", emoji_id=MAIN_EMOJI["buy_stars"], style="danger", callback_data=f"stars:{stars}"))
    b.row(kb_button("Власна кількість Stars", emoji_id=MAIN_EMOJI["buy_stars"], style="danger", callback_data="stars:custom"))
    b.row(back_inline())
    return b.as_markup()


async def refresh_stars_catalog_screens():
    text = stars_catalog_text()
    markup = stars_kb()
    screens = db.execute(
        "SELECT chat_id, message_id FROM ui_messages WHERE screen_key='stars_catalog'"
    ).fetchall()
    for screen in screens:
        try:
            await bot.edit_message_caption(
                chat_id=screen["chat_id"],
                message_id=screen["message_id"],
                caption=text,
                reply_markup=markup,
            )
        except Exception:
            try:
                await bot.edit_message_text(
                    chat_id=screen["chat_id"],
                    message_id=screen["message_id"],
                    text=text,
                    reply_markup=markup,
                )
            except Exception:
                # A user may have deleted the message or blocked the bot.
                pass


def payment_kb(order_id):
    b = InlineKeyboardBuilder()
    b.row(kb_button("Українська картка", emoji_id=EMOJI_POOL[0], style="danger", callback_data=f"pay:{order_id}:ua"))
    if ton_payment_configured():
        b.row(kb_button(
            "Tonkeeper (Gram)",
            emoji_id=MAIN_EMOJI["buy_gram"],
            style="primary",
            callback_data=f"pay:{order_id}:ton",
        ))
    if payment_setting_configured("CRYPTO_BOT_TOKEN"):
        b.row(kb_button(
            "CryptoBot",
            emoji_id=EMOJI_POOL[2],
            style="primary",
            callback_data=f"pay:{order_id}:crypto",
        ))
    custom_methods = db.execute(
        """SELECT id,name,method_type
           FROM payment_methods
           WHERE active=1
           ORDER BY id"""
    ).fetchall()
    for method in custom_methods:
        icon = EMOJI_POOL[2] if method["method_type"] == "crypto" else EMOJI_POOL[3]
        b.row(kb_button(
            method["name"],
            emoji_id=icon,
            style="primary",
            callback_data=f"pay_method:{order_id}:{method['id']}",
        ))
    b.row(kb_button("Скасувати замовлення", emoji_id=EMOJI_POOL[3], style="danger", callback_data=f"cancel_order:{order_id}"))
    return b.as_markup()


def crypto_currency_kb(order_id):
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        "Gram",
        emoji_id=MAIN_EMOJI["buy_gram"],
        style="primary",
        callback_data=f"crypto_currency:{order_id}:Gram",
    ))
    b.row(kb_button(
        "USDT",
        emoji_id=EMOJI_POOL[2],
        style="primary",
        callback_data=f"crypto_currency:{order_id}:USDT",
    ))
    b.row(back_inline(f"backpay:{order_id}"))
    return b.as_markup()


def ton_payment_configured():
    # Tonkeeper is enabled only when the receiving wallet and Gram Center API
    # key are both configured. The key is required for an automatic payment
    # check after the user returns from Tonkeeper.
    return bool(
        payment_setting("TON_WALLET_ADDRESS")
        and payment_setting("TONCENTER_API_KEY")
    )


def crypto_payment_configured():
    return payment_setting_configured("CRYPTO_BOT_TOKEN")


def payment_decimal(value):
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.000000001"))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Некоректна сума платежу")
    if amount <= 0:
        raise ValueError("Сума платежу повинна бути більшою за нуль")
    return amount


def order_crypto_amount(order_amount, currency):
    rate_value = (
        setting("ton_payment_rate")
        if currency == "Gram"
        else setting("usdt_rate")
    )
    rate = payment_decimal(rate_value)
    return (payment_decimal(order_amount) / rate).quantize(Decimal("0.000000001"))


def format_payment_amount(amount):
    return format(amount, "f").rstrip("0").rstrip(".") or "0"


def create_ton_payment_link(nanotons, comment):
    wallet = payment_setting("TON_WALLET_ADDRESS")
    return (
        f"https://app.tonkeeper.com/transfer/{quote(wallet, safe='')}"
        f"?amount={nanotons}&text={quote(comment, safe='')}"
    )


async def ton_api_call(method, params):
    api_key = payment_setting("TONCENTER_API_KEY")
    if not api_key:
        raise RuntimeError(
            "Не задан ключ Gram Center API для автоматичної перевірки платежу."
        )
    timeout = aiohttp.ClientTimeout(total=20)
    headers = {"X-API-Key": api_key} if api_key else {}
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(
            f"{TONCENTER_API_URL}/{method}",
            params=params,
            headers=headers,
        ) as response:
            result = await response.json(content_type=None)
            if response.status >= 400 or not result.get("ok"):
                raise RuntimeError(str(result))
            return result.get("result", [])


def transaction_comment(transaction):
    in_message = transaction.get("in_msg") or {}
    message = in_message.get("message")
    if message:
        return str(message)
    message_data = in_message.get("msg_data") or {}
    encoded_text = message_data.get("text")
    if message_data.get("@type") == "msg.dataText" and encoded_text:
        try:
            return base64.b64decode(encoded_text).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return ""
    return ""


async def find_ton_payment(comment, amount):
    transactions = await ton_api_call(
        "getTransactions",
        {"address": payment_setting("TON_WALLET_ADDRESS"), "limit": 100},
    )
    expected_nanotons = int(payment_decimal(amount) * Decimal("1000000000"))
    for transaction in transactions:
        if not isinstance(transaction, dict):
            continue
        in_message = transaction.get("in_msg") or {}
        try:
            received_nanotons = int(str(in_message.get("value", "0")))
        except (TypeError, ValueError):
            continue
        if (
            received_nanotons == expected_nanotons
            and transaction_comment(transaction) == comment
        ):
            return True
    return False


async def find_paid_ton_invoice(invoices):
    """Match one incoming Gram transaction against every saved order invoice."""
    expected = {}
    invoice_created_times = []
    for invoice in invoices:
        try:
            nanotons = int(
                payment_decimal(invoice["amount"]) * Decimal("1000000000")
            )
        except (KeyError, TypeError, ValueError, InvalidOperation):
            continue
        expected[(str(invoice["invoice_id"]), nanotons)] = invoice
        try:
            created_at = datetime.strptime(
                str(invoice["created_at"]), "%Y-%m-%d %H:%M:%S"
            )
            invoice_created_times.append(created_at.timestamp())
        except (KeyError, TypeError, ValueError, OSError):
            pass
    if not expected:
        return None

    oldest_invoice_time = min(invoice_created_times) if invoice_created_times else None
    cursor = None
    seen_cursors = set()
    # Gram Center returns newest-first. Continue into archival history until
    # every possible payment is older than the oldest invoice being checked.
    for _ in range(1000):
        params = {
            "address": payment_setting("TON_WALLET_ADDRESS"),
            "limit": 100,
            "archival": "true",
        }
        if cursor:
            params.update(cursor)
        transactions = await ton_api_call("getTransactions", params)
        if not transactions:
            break

        oldest_transaction_time = None
        for transaction in transactions:
            if not isinstance(transaction, dict):
                continue
            in_message = transaction.get("in_msg") or {}
            try:
                received_nanotons = int(str(in_message.get("value", "0")))
            except (TypeError, ValueError):
                received_nanotons = -1
            key = (transaction_comment(transaction), received_nanotons)
            if key in expected:
                return expected[key]
            try:
                transaction_time = float(transaction.get("utime"))
                oldest_transaction_time = (
                    transaction_time
                    if oldest_transaction_time is None
                    else min(oldest_transaction_time, transaction_time)
                )
            except (TypeError, ValueError):
                pass

        last_transaction = transactions[-1]
        transaction_id = (
            last_transaction.get("transaction_id")
            if isinstance(last_transaction, dict)
            else None
        )
        if not isinstance(transaction_id, dict):
            break
        next_cursor = {
            "lt": str(transaction_id.get("lt") or ""),
            "hash": str(transaction_id.get("hash") or ""),
        }
        if not all(next_cursor.values()):
            break
        cursor_key = (next_cursor["lt"], next_cursor["hash"])
        if cursor_key in seen_cursors:
            break
        seen_cursors.add(cursor_key)
        cursor = next_cursor

        if (
            oldest_invoice_time is not None
            and oldest_transaction_time is not None
            and oldest_transaction_time < oldest_invoice_time - 300
        ):
            break
    return None


async def crypto_api_call(method, payload):
    token = payment_setting("CRYPTO_BOT_TOKEN")
    if not token:
        raise RuntimeError("CRYPTO_BOT_TOKEN не налаштований")
    timeout = aiohttp.ClientTimeout(total=20)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(
            f"{CRYPTO_API_URL}/{method}",
            json=payload,
            headers={"Crypto-Pay-API-Token": token},
        ) as response:
            result = await response.json(content_type=None)
            if response.status >= 400 or not result.get("ok"):
                raise RuntimeError(str(result))
            return result.get("result")


async def create_crypto_invoice(order, currency):
    amount = order_crypto_amount(order["amount"], currency)
    invoice = await crypto_api_call(
        "createInvoice",
        {
            "asset": currency,
            "amount": format_payment_amount(amount),
            "description": f"Waneiru Store: замовлення #{order['id']}",
            "payload": f"spanix_order:{order['id']}",
        },
    )
    if not isinstance(invoice, dict):
        raise RuntimeError("CryptoBot повернув некоректну відповідь.")
    return invoice, amount


def crypto_invoice_paid(invoice):
    return str((invoice or {}).get("status", "")).lower() in {"paid", "completed"}


def payment_invoices_for_order(order, provider):
    rows = db.execute(
        """SELECT * FROM payment_invoices
           WHERE order_id=? AND provider=? AND status='pending'
           ORDER BY id""",
        (order["id"], provider),
    ).fetchall()
    if rows:
        return rows
    # Keep compatibility with databases created before invoice history existed.
    if order["payment_method"] == provider and order["invoice_id"]:
        return [{
            "order_id": order["id"],
            "provider": provider,
            "invoice_id": order["invoice_id"],
            "payment_url": order["payment_url"],
            "currency": order["payment_currency"],
            "amount": order["payment_amount"],
            "created_at": order["created_at"],
            "status": "pending",
        }]
    return []


def save_payment_invoice(order_id, provider, invoice_id, payment_url, currency, amount):
    """Persist a new invoice without discarding earlier invoice identifiers."""
    db.execute("BEGIN IMMEDIATE")
    try:
        cursor = db.execute(
            """UPDATE orders SET payment_method=?,invoice_id=?,payment_url=?,
                      payment_currency=?,payment_amount=?
               WHERE id=? AND status='waiting_payment'""",
            (provider, invoice_id, payment_url, currency, float(amount), order_id),
        )
        if cursor.rowcount != 1:
            db.rollback()
            return False
        db.execute(
            """INSERT INTO payment_invoices(
                   order_id,provider,invoice_id,payment_url,currency,amount,status,created_at
               ) VALUES(?,?,?,?,?,?,'pending',?)""",
            (
                order_id,
                provider,
                str(invoice_id),
                payment_url,
                currency,
                float(amount),
                now(),
            ),
        )
        db.commit()
        return True
    except Exception:
        db.rollback()
        raise


def mark_order_payment_found(order_id, invoice_id, provider):
    """Move an unpaid order to review exactly once after an invoice is verified."""
    db.execute("BEGIN IMMEDIATE")
    try:
        cursor = db.execute(
            """UPDATE orders SET status='waiting_review'
               WHERE id=? AND status='waiting_payment'""",
            (order_id,),
        )
        if cursor.rowcount != 1:
            db.rollback()
            return False
        db.execute(
            """UPDATE payment_invoices SET status='paid'
               WHERE order_id=? AND provider=? AND invoice_id=?""",
            (order_id, provider, str(invoice_id)),
        )
        db.commit()
        return True
    except Exception:
        db.rollback()
        raise


async def notify_paid_order(order, payment_label):
    user = user_row(order["user_id"])
    wallet_line = (
        f"🪙 Gram-адреса для переказу: <code>{esc(order['ton_wallet'])}</code>\n"
        if order["order_type"] == "buy_ton" and order["ton_wallet"]
        else ""
    )
    text = (
        f"🔔 <b>Оплата замовлення #{order['id']}</b>\n\n"
        f"👤 @{esc(user['username'] or 'без_username')}\n"
        f"🆔 <code>{user['id']}</code>\n"
        f"📦 {esc(order_type_title(order))}: <b>{esc(order_quantity_title(order))}</b>\n"
        f"{wallet_line}"
        f"{recipient_line(order)}"
        f"💰 <b>{order['amount']:.2f} грн</b>\n"
        f"💳 {esc(payment_label)}\n"
        f"🕒 {order['created_at']}\n\n"
        "Платіж знайдений автоматично. Потрібне підтвердження адміністратора."
    )
    await notify_admins(text, admin_order_kb(order["id"]))


def bank_kb(order_id):
    b = InlineKeyboardBuilder()
    for name, code, _ in BANK_OPTIONS:
        b.row(kb_button(name, emoji_id=EMOJI_POOL[3], style="danger", callback_data=f"bank:{order_id}:{code}"))
    b.row(back_inline(f"backpay:{order_id}"))
    b.row(kb_button("Скасувати", emoji_id=EMOJI_POOL[3], style="danger", callback_data=f"cancel_order:{order_id}"))
    return b.as_markup()


def receipt_kb(order_id):
    b = InlineKeyboardBuilder()
    b.row(kb_button("Я оплатив — надіслати квитанцію", emoji_id=EMOJI_POOL[0], style="success", callback_data=f"receipt:{order_id}"))
    b.row(kb_button("Скасувати", emoji_id=EMOJI_POOL[3], style="danger", callback_data=f"cancel_order:{order_id}"))
    return b.as_markup()


def admin_order_kb(order_id):
    b = InlineKeyboardBuilder()
    order = db.execute(
        "SELECT order_type FROM orders WHERE id=?",
        (order_id,),
    ).fetchone()
    button_text = (
        "📥 Взяти заявку в роботу"
        if order and order["order_type"] == "withdraw_stars"
        else "📥 Взяти квитанцію"
    )
    b.row(kb_button(
        button_text,
        emoji_id=EMOJI_POOL[5],
        style="primary",
        callback_data=f"admin_claim:{order_id}",
    ))
    return b.as_markup()


def admin_order_review_kb(order_id):
    b = InlineKeyboardBuilder()
    order = db.execute("SELECT delivery_data FROM orders WHERE id=?", (order_id,)).fetchone()
    try:
        details = json.loads(order["delivery_data"] or "{}") if order else {}
    except (TypeError, ValueError):
        details = {}
    confirm_label = "✅ Підтвердити замовлення" if details.get("type") == "standoff_boost" else "✅ Підтвердити"
    b.row(kb_button(
        confirm_label,
        emoji_id=EMOJI_POOL[0],
        style="success",
        callback_data=f"admin_ok:{order_id}",
    ))
    b.row(kb_button(
        "❌ Відхилити",
        emoji_id=EMOJI_POOL[3],
        style="danger",
        callback_data=f"admin_no:{order_id}",
    ))
    return b.as_markup()


def admin_ton_delivery_kb(order_id):
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        "✅ Gram відправлено",
        emoji_id=EMOJI_POOL[0],
        style="success",
        callback_data=f"admin_ton_sent:{order_id}",
    ))
    return b.as_markup()


def admin_premium_delivery_kb(order_id):
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        "✅ Telegram Premium активовано",
        emoji_id=EMOJI_POOL[0],
        style="success",
        callback_data=f"admin_premium_sent:{order_id}",
    ))
    return b.as_markup()


def referral_withdrawal_kb(request_id):
    b = InlineKeyboardBuilder()
    b.row(
        kb_button(
            "✅ Подтвердить выплату",
            emoji_id=EMOJI_POOL[0],
            style="success",
            callback_data=f"refwd:approve:{request_id}",
        )
    )
    b.row(
        kb_button(
            "❌ Отклонить",
            emoji_id=EMOJI_POOL[3],
            style="danger",
            callback_data=f"refwd:reject:{request_id}",
        )
    )
    return b.as_markup()


def raffle_consent_kb(raffle_id, order_id):
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        "Так, внести 3% з цього поповнення",
        emoji_id=EMOJI_POOL[0],
        style="success",
        callback_data=f"raffle_consent:{raffle_id}:{order_id}:yes",
    ))
    b.row(kb_button(
        "Відмовитись",
        emoji_id=EMOJI_POOL[3],
        style="danger",
        callback_data=f"raffle_consent:{raffle_id}:{order_id}:no",
    ))
    return b.as_markup()


def raffle_admin_kb(raffle):
    b = InlineKeyboardBuilder()
    if not raffle:
        b.row(kb_button("Створити розіграш", emoji_id=EMOJI_POOL[0], style="success", callback_data="adm:raffle:create"))
    elif raffle["status"] == "ready":
        b.row(kb_button("Провести розіграш", emoji_id=EMOJI_POOL[0], style="success", callback_data=f"raffle:draw:{raffle['id']}"))
    else:
        b.row(kb_button("Оновити дані", emoji_id=EMOJI_POOL[27], style="primary", callback_data="adm:raffle"))
    if raffle and raffle["status"] in {"active", "ready"}:
        b.row(kb_button(
            "Скасувати розіграш",
            emoji_id=EMOJI_POOL[3],
            style="danger",
            callback_data=f"raffle:cancel:{raffle['id']}",
        ))
    b.row(back_inline("admin:back"))
    return b.as_markup()


def raffle_cancel_confirm_kb(raffle_id):
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        "Так, скасувати й повернути Stars",
        emoji_id=EMOJI_POOL[3],
        style="danger",
        callback_data=f"raffle:cancel_confirm:{raffle_id}",
    ))
    b.row(back_inline("adm:raffle", "Ні, повернутись"))
    return b.as_markup()


def bank_details_kb():
    b = InlineKeyboardBuilder()
    for name, code, _ in BANK_OPTIONS:
        b.row(kb_button(name, emoji_id=EMOJI_POOL[3], style="primary", callback_data=f"adm_bank:{code}"))
    b.row(back_inline("admin:back"))
    return b.as_markup()


def support_reply_kb(user_id):
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        "📥 Взяти звернення",
        emoji_id=EMOJI_POOL[5],
        style="primary",
        callback_data=f"support_claim:{user_id}",
    ))
    return b.as_markup()


def support_reply_ready_kb(ticket_id):
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        "✍️ Відповісти",
        emoji_id=MAIN_EMOJI["support"],
        style="primary",
        callback_data=f"support_reply:{ticket_id}",
    ))
    return b.as_markup()


def ton_sell_admin_kb(ticket_id):
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        "📨 Надіслати Gram-адресу",
        emoji_id=MAIN_EMOJI["buy_gram"],
        style="primary",
        callback_data=f"ton_sell:address:{ticket_id}",
    ))
    return b.as_markup()


def ton_sell_paid_kb(ticket_id):
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        "✅ Виплату відправлено",
        emoji_id=EMOJI_POOL[0],
        style="success",
        callback_data=f"ton_sell:paid:{ticket_id}",
    ))
    return b.as_markup()


def required_channels_admin_kb():
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        "➕ Додати канал",
        emoji_id=EMOJI_POOL[0],
        style="success",
        callback_data="required_admin:add",
    ))
    for channel in db.execute(
        "SELECT * FROM required_channels ORDER BY id"
    ).fetchall():
        status = "увімкнено" if channel["active"] else "вимкнено"
        b.row(kb_button(
            f"#{channel['id']} {channel['title']} · {status}",
            emoji_id=EMOJI_POOL[27],
            style="primary",
            callback_data=f"required_admin:edit:{channel['id']}",
        ))
    b.row(back_inline("admin:back"))
    return b.as_markup()


def moderator_admin_kb():
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        "➕ Додати модератора",
        emoji_id=EMOJI_POOL[0],
        style="success",
        callback_data="moderator:add",
    ))
    for moderator in db.execute(
        "SELECT * FROM moderators ORDER BY created_at DESC"
    ).fetchall():
        label = f"@{moderator['username']}" if moderator["username"] else str(moderator["user_id"])
        b.row(kb_button(
            f"🛡 {label}",
            emoji_id=EMOJI_POOL[27],
            style="primary",
            callback_data=f"moderator:remove:{moderator['user_id']}",
        ))
    b.row(back_inline("admin:back"))
    return b.as_markup()


def admin_menu_kb():
    # Only chat workflows that are intentionally kept outside Mini App.
    b = InlineKeyboardBuilder()
    b.row(kb_button("👥 Користувачі", emoji_id=EMOJI_POOL[3], style="primary", callback_data="adm:users"))
    b.row(kb_button("📢 Розсилка", emoji_id=EMOJI_POOL[16], style="primary", callback_data="adm:broadcast"))
    b.row(kb_button("🧾 Отримання квитанцій", emoji_id=EMOJI_POOL[5], style="primary", callback_data="adm:receipts"))
    b.row(kb_button("💬 Відгуки", emoji_id=MAIN_EMOJI["reviews"], style="success", callback_data="adm:reviews"))
    b.row(kb_button("🆘 Черга підтримки", emoji_id=MAIN_EMOJI["support"], style="primary", callback_data="adm:support_queue"))
    b.row(kb_button("✏️ Стартове повідомлення та банер", emoji_id=EMOJI_POOL[27], style="primary", callback_data="adm:start_settings"))
    b.row(kb_button("🛠 Технічна перерва: " + ("УВІМКНЕНО" if tech_state()[0] else "вимкнено"), style="danger" if tech_state()[0] else "primary", callback_data="adm:tech"))
    b.row(kb_button("📢 Обов’язкові підписки", emoji_id=EMOJI_POOL[16], style="primary", callback_data="adm:required_channels"))
    return b.as_markup()


def moderator_menu_kb():
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        "🧾 Квитанції",
        emoji_id=EMOJI_POOL[5],
        style="primary",
        callback_data="adm:receipts",
    ))
    b.row(kb_button(
        "🆘 Підтримка",
        emoji_id=MAIN_EMOJI["support"],
        style="primary",
        callback_data="adm:support_queue",
    ))
    return b.as_markup()


def payment_settings_kb():
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        "⚡ Налаштувати все одним повідомленням",
        emoji_id=EMOJI_POOL[0],
        style="success",
        callback_data="adm:payment:bundle",
    ))
    b.row(kb_button(
        "Налаштувати CryptoBot",
        emoji_id=EMOJI_POOL[2],
        style="primary",
        callback_data="adm:payment:crypto",
    ))
    b.row(kb_button(
        "Налаштувати Gram Center API",
        emoji_id=MAIN_EMOJI["buy_gram"],
        style="primary",
        callback_data="adm:payment:ton_api",
    ))
    b.row(kb_button(
        "Налаштувати Gram-гаманець",
        emoji_id=MAIN_EMOJI["buy_gram"],
        style="primary",
        callback_data="adm:payment:ton_wallet",
    ))
    b.row(kb_button(
        "➕ Інші способи оплати",
        emoji_id=EMOJI_POOL[3],
        style="success",
        callback_data="adm:payment:methods",
    ))
    b.row(back_inline("admin:back"))
    return b.as_markup()


def payment_methods_admin_kb():
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        "➕ Додати спосіб оплати",
        emoji_id=EMOJI_POOL[0],
        style="success",
        callback_data="payment_method:add",
    ))
    for method in db.execute(
        "SELECT id,name,method_type,active FROM payment_methods ORDER BY id"
    ).fetchall():
        status = "увімкнено" if method["active"] else "вимкнено"
        b.row(kb_button(
            f"{method['name']} · {status}",
            emoji_id=EMOJI_POOL[27],
            style="primary",
            callback_data=f"payment_method:edit:{method['id']}",
        ))
    b.row(back_inline("adm:payment_settings"))
    return b.as_markup()


def payment_method_edit_kb(method_id):
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        "✏️ Змінити реквізити",
        emoji_id=EMOJI_POOL[27],
        style="primary",
        callback_data=f"payment_method:update:{method_id}",
    ))
    b.row(kb_button(
        "⏯ Увімкнути / вимкнути",
        emoji_id=EMOJI_POOL[16],
        style="primary",
        callback_data=f"payment_method:toggle:{method_id}",
    ))
    b.row(kb_button(
        "🗑 Видалити",
        emoji_id=EMOJI_POOL[3],
        style="danger",
        callback_data=f"payment_method:delete:{method_id}",
    ))
    b.row(back_inline("adm:payment:methods"))
    return b.as_markup()


def stats_kb():
    b = InlineKeyboardBuilder()
    b.row(kb_button("Оновити", emoji_id=EMOJI_POOL[27], style="primary", callback_data="adm:stats"))
    b.row(kb_button("Скинути статистику", emoji_id=EMOJI_POOL[3], style="danger", callback_data="adm:stats_reset"))
    b.row(back_inline("admin:back"))
    return b.as_markup()


def receipts_kb():
    b = InlineKeyboardBuilder()
    b.row(back_inline("admin:back"))
    return b.as_markup()


def receipts_reset_confirm_kb():
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        "Так, скинути архів",
        emoji_id=EMOJI_POOL[3],
        style="danger",
        callback_data="adm:receipts_reset_confirm",
    ))
    b.row(back_inline("adm:receipts"))
    return b.as_markup()


def premium_admin_kb():
    b = InlineKeyboardBuilder()
    for months in (1, 3, 6, 12):
        price = premium_price(months)
        price_text = f"{price:g} грн" if price else "не встановлена"
        b.row(kb_button(
            f"Змінити ціну · {months} міс. ({price_text})",
            emoji_id=EMOJI_POOL[4],
            style="primary",
            callback_data=f"premiumadm:price:{months}",
        ))
    b.row(back_inline("admin:back"))
    return b.as_markup()


def ui_admin_kb():
    b = InlineKeyboardBuilder()
    for key in UI_BANNER_KEYS:
        status = "✅" if setting(f"banner_{key}") else "▫️"
        b.row(
            kb_button(
                f"{status} 🖼 {UI_BANNER_TITLES[key]}",
                emoji_id=EMOJI_POOL[27],
                style="primary",
                callback_data=f"adm:ui:banner:{key}",
            ),
            kb_button(
                "♻️",
                emoji_id=EMOJI_POOL[3],
                style="danger",
                callback_data=f"adm:ui:banner_reset:{key}",
            ),
        )
    b.row(kb_button(
        "✏️ Кнопки головного меню",
        emoji_id=EMOJI_POOL[27],
        style="primary",
        callback_data="adm:ui:buttons",
    ))
    b.row(kb_button(
        "📝 Текст старту",
        emoji_id=EMOJI_POOL[27],
        style="primary",
        callback_data="adm:ui:welcome",
    ))
    b.row(kb_button(
        f"🛍 Кнопка магазину · {setting('start_button_text') or '🛍 Відкрити магазин'}",
        emoji_id=EMOJI_POOL[27],
        style="primary",
        callback_data="adm:ui:start_button",
    ))
    b.row(kb_button(
        "♻️ Скинути оформлення",
        emoji_id=EMOJI_POOL[3],
        style="danger",
        callback_data="adm:ui:reset",
    ))
    b.row(back_inline("admin:back"))
    return b.as_markup()


def ui_buttons_admin_kb():
    b = InlineKeyboardBuilder()
    for key, title in MENU_BUTTON_TITLES.items():
        style = menu_style(key)
        style_label = "без кольору" if style == "transparent" else style
        b.row(kb_button(
            f"{title} · {style_label}",
            emoji_id=menu_emoji(key),
            style="primary",
            callback_data=f"adm:ui:button:{key}",
        ))
    b.row(back_inline("adm:ui"))
    return b.as_markup()


def ui_button_admin_kb(key):
    b = InlineKeyboardBuilder()
    for language, title in LANGUAGE_NAMES.items():
        b.row(kb_button(
            f"✏️ Текст · {title}",
            emoji_id=menu_emoji(key),
            style="primary",
            callback_data=f"adm:ui:label:{key}:{language}",
        ))
    b.row(kb_button(
        "✨ Premium Emoji кнопки",
        emoji_id=menu_emoji(key),
        style="primary",
        callback_data=f"adm:ui:emoji:{key}",
    ))
    b.row(
        kb_button("🔵 Primary", style="primary", callback_data=f"adm:ui:style:{key}:primary"),
        kb_button("🟢 Success", style="success", callback_data=f"adm:ui:style:{key}:success"),
        kb_button("🔴 Danger", style="danger", callback_data=f"adm:ui:style:{key}:danger"),
    )
    b.row(kb_button(
        "▫️ Прозора — без кольору",
        callback_data=f"adm:ui:style:{key}:transparent",
    ))
    b.row(kb_button(
        "♻️ Скинути цю кнопку",
        emoji_id=EMOJI_POOL[3],
        style="danger",
        callback_data=f"adm:ui:reset_button:{key}",
    ))
    b.row(back_inline("adm:ui:buttons"))
    return b.as_markup()


def ui_reset_confirm_kb():
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        "Так, скинути оформлення",
        emoji_id=EMOJI_POOL[3],
        style="danger",
        callback_data="adm:ui:reset:confirm",
    ))
    b.row(back_inline("adm:ui"))
    return b.as_markup()


class Form(StatesGroup):
    tech_text = State()
    custom_stars = State()
    ton_amount = State()
    ton_wallet = State()
    calculator = State()
    support = State()
    withdraw = State()
    referral_withdraw_amount = State()
    sell_stars = State()
    broadcast = State()
    stars_rate = State()
    ton_rate = State()
    premium_price = State()
    ton_payment_rate = State()
    usdt_rate = State()
    referral_percent = State()
    support_setting = State()
    reject_reason = State()
    receipt = State()
    support_reply = State()
    bank_details = State()
    reviews_setting = State()
    review_number_setting = State()
    balance_target = State()
    balance_amount = State()
    raffle_target = State()
    raffle_rules = State()
    payment_crypto_token = State()
    payment_ton_api_key = State()
    payment_ton_wallet = State()
    payment_bundle = State()
    payment_method_name = State()
    payment_method_details = State()
    required_channel = State()
    moderator = State()
    ui_banner = State()
    ui_button_label = State()
    ui_button_emoji = State()
    ui_welcome_text = State()
    ui_start_button = State()
    ton_sell_amount = State()
    ton_sell_details = State()
    ton_sell_wallet = State()
    item_stock = State()
    item_new_stock = State()
    nftsell_confirm = State()
    nftprice = State()
    market_search = State()
    market_price = State()
    nftsell_link = State()
    nftsell_description = State()
    nftsell_uah = State()
    nftsell_stars = State()
    nftsell_ton = State()
    nftsell_card = State()
    nftsell_user = State()
    nftsell_wallet = State()
    setting_number = State()
    ton_buy_rate = State()
    mini_value = State()
    mini_logo = State()
    friend_username = State()
    item_title = State()
    item_price = State()
    item_desc = State()
    item_new_price = State()
    number_give = State()
    code_give = State()
    design_delivery = State()


_active_chat_id = contextvars.ContextVar("active_chat_id", default=None)


_EMOJI_PREFIX = re.compile(r"^[^\w«»“”\"'(\[#№+]+", re.UNICODE)
_RED_WORDS = (
    "скасув", "відхил", "відмов", "видалит", "зняти з продажу", "заблок", "відключ",
    "отмен", "отклон", "удалить", "снять с продажи", "cancel", "reject", "decline",
    "delete", "remove",
)
_GREEN_WORDS = (
    "підтверд", "схвал", "одобр", "подтверд", "confirm", "approve",
    "відправлено", "виконано", "видано", "повернуто", "все готово",
)
_RED_CALLBACKS = (
    "cancel_order:", "cancel_action", "admin_no:", "review:reject:", "refwd:reject:",
    "raffle:cancel", "payment_method:delete:", "required_admin:delete:",
    "moderator:remove:", "item:del", "nftl:removeok:", "balance_action:remove",
)
_GREEN_CALLBACKS = (
    "admin_ok:", "admin_item_sent:", "admin_ton_sent:", "admin_premium_sent:",
    "review:approve:", "refwd:approve:", "nftl:confirm:", "num:done:",
)


def button_style_for(text, callback_data):
    """Red = reject/cancel/delete, green = confirm, everything else neutral."""
    callback_data = callback_data or ""
    if callback_data.startswith(_RED_CALLBACKS):
        return "danger"
    if callback_data.startswith(_GREEN_CALLBACKS):
        return "success"
    lowered = (text or "").lower()
    if any(word in lowered for word in _RED_WORDS):
        return "danger"
    if any(word in lowered for word in _GREEN_WORDS):
        return "success"
    return None


def clean_inline_markup(markup):
    """Single icon per button and meaning-based colours for all keyboards."""
    rows = []
    for row in markup.inline_keyboard:
        new_row = []
        for button in row:
            update = {}
            text = button.text or ""
            if getattr(button, "icon_custom_emoji_id", None):
                stripped = _EMOJI_PREFIX.sub("", text).strip()
                if stripped and stripped != text:
                    update["text"] = stripped
            callback_data = button.callback_data or ""
            if not callback_data.startswith("menu:"):
                update["style"] = button_style_for(text, callback_data)
            new_row.append(button.model_copy(update=update) if update else button)
        rows.append(new_row)
    return markup.model_copy(update={"inline_keyboard": rows})


class LocalizedBot(Bot):
    """Translate all bot-controlled outgoing copy without touching user data."""

    async def __call__(self, method, request_timeout=None):
        # Every request (bot.send_* and Message.answer alike) passes here, so
        # this is the one place that cleans button icons and colours.
        markup = getattr(method, "reply_markup", None)
        if markup is not None and hasattr(markup, "inline_keyboard"):
            try:
                method = method.model_copy(update={"reply_markup": clean_inline_markup(markup)})
            except Exception as exc:
                print(f"Unable to clean keyboard: {exc}", flush=True)
        return await super().__call__(method, request_timeout=request_timeout)

    async def send_message(self, chat_id, text, *args, **kwargs):
        kwargs["reply_markup"] = localize_markup(chat_id, kwargs.get("reply_markup"))
        text = localize_text(chat_id, text)
        try:
            return await super().send_message(chat_id, text, *args, **kwargs)
        except TelegramBadRequest as exc:
            if not should_retry_without_custom_emoji(
                exc, text=text, reply_markup=kwargs.get("reply_markup")
            ):
                raise
            kwargs["reply_markup"] = strip_custom_emoji_button_icons(kwargs.get("reply_markup"))
            return await super().send_message(
                chat_id,
                strip_custom_emoji_tags(text),
                *args,
                **kwargs,
            )

    async def send_photo(self, chat_id, photo, *args, **kwargs):
        kwargs["caption"] = localize_text(chat_id, kwargs.get("caption"))
        kwargs["reply_markup"] = localize_markup(chat_id, kwargs.get("reply_markup"))
        try:
            return await super().send_photo(chat_id, photo, *args, **kwargs)
        except TelegramBadRequest as exc:
            if not should_retry_without_custom_emoji(
                exc,
                caption=kwargs.get("caption"),
                reply_markup=kwargs.get("reply_markup"),
            ):
                raise
            kwargs["caption"] = strip_custom_emoji_tags(kwargs.get("caption"))
            kwargs["reply_markup"] = strip_custom_emoji_button_icons(kwargs.get("reply_markup"))
            return await super().send_photo(chat_id, photo, *args, **kwargs)

    async def send_document(self, chat_id, document, *args, **kwargs):
        kwargs["caption"] = localize_text(chat_id, kwargs.get("caption"))
        kwargs["reply_markup"] = localize_markup(chat_id, kwargs.get("reply_markup"))
        try:
            return await super().send_document(chat_id, document, *args, **kwargs)
        except TelegramBadRequest as exc:
            if not should_retry_without_custom_emoji(
                exc,
                caption=kwargs.get("caption"),
                reply_markup=kwargs.get("reply_markup"),
            ):
                raise
            kwargs["caption"] = strip_custom_emoji_tags(kwargs.get("caption"))
            kwargs["reply_markup"] = strip_custom_emoji_button_icons(kwargs.get("reply_markup"))
            return await super().send_document(chat_id, document, *args, **kwargs)

    async def send_video(self, chat_id, video, *args, **kwargs):
        kwargs["caption"] = localize_text(chat_id, kwargs.get("caption"))
        kwargs["reply_markup"] = localize_markup(chat_id, kwargs.get("reply_markup"))
        try:
            return await super().send_video(chat_id, video, *args, **kwargs)
        except TelegramBadRequest as exc:
            if not should_retry_without_custom_emoji(
                exc,
                caption=kwargs.get("caption"),
                reply_markup=kwargs.get("reply_markup"),
            ):
                raise
            kwargs["caption"] = strip_custom_emoji_tags(kwargs.get("caption"))
            kwargs["reply_markup"] = strip_custom_emoji_button_icons(kwargs.get("reply_markup"))
            return await super().send_video(chat_id, video, *args, **kwargs)

    async def edit_message_text(self, chat_id, message_id, text, *args, **kwargs):
        kwargs["reply_markup"] = localize_markup(chat_id, kwargs.get("reply_markup"))
        text = localize_text(chat_id, text)
        try:
            return await super().edit_message_text(
                chat_id, message_id, text, *args, **kwargs
            )
        except TelegramBadRequest as exc:
            if not should_retry_without_custom_emoji(
                exc, text=text, reply_markup=kwargs.get("reply_markup")
            ):
                raise
            kwargs["reply_markup"] = strip_custom_emoji_button_icons(kwargs.get("reply_markup"))
            return await super().edit_message_text(
                chat_id,
                message_id,
                strip_custom_emoji_tags(text),
                *args,
                **kwargs,
            )

    async def edit_message_caption(self, chat_id, message_id, *args, **kwargs):
        kwargs["caption"] = localize_text(chat_id, kwargs.get("caption"))
        kwargs["reply_markup"] = localize_markup(chat_id, kwargs.get("reply_markup"))
        try:
            return await super().edit_message_caption(
                chat_id, message_id, *args, **kwargs
            )
        except TelegramBadRequest as exc:
            if not should_retry_without_custom_emoji(
                exc,
                caption=kwargs.get("caption"),
                reply_markup=kwargs.get("reply_markup"),
            ):
                raise
            kwargs["caption"] = strip_custom_emoji_tags(kwargs.get("caption"))
            kwargs["reply_markup"] = strip_custom_emoji_button_icons(kwargs.get("reply_markup"))
            return await super().edit_message_caption(
                chat_id, message_id, *args, **kwargs
            )

    async def edit_message_reply_markup(self, chat_id, message_id, *args, **kwargs):
        kwargs["reply_markup"] = localize_markup(
            chat_id, kwargs.get("reply_markup")
        )
        try:
            return await super().edit_message_reply_markup(
                chat_id, message_id, *args, **kwargs
            )
        except TelegramBadRequest:
            if not has_custom_emoji_button_icons(kwargs.get("reply_markup")):
                raise
            kwargs["reply_markup"] = strip_custom_emoji_button_icons(
                kwargs.get("reply_markup")
            )
            return await super().edit_message_reply_markup(
                chat_id, message_id, *args, **kwargs
            )

    async def copy_message(self, chat_id, from_chat_id, message_id, *args, **kwargs):
        kwargs["reply_markup"] = localize_markup(chat_id, kwargs.get("reply_markup"))
        try:
            return await super().copy_message(
                chat_id, from_chat_id, message_id, *args, **kwargs
            )
        except TelegramBadRequest:
            if not has_custom_emoji_button_icons(kwargs.get("reply_markup")):
                raise
            kwargs["reply_markup"] = strip_custom_emoji_button_icons(kwargs.get("reply_markup"))
            return await super().copy_message(
                chat_id, from_chat_id, message_id, *args, **kwargs
            )

    async def answer_callback_query(
        self, callback_query_id, *args, **kwargs
    ):
        active_chat_id = _active_chat_id.get()
        if active_chat_id is not None and kwargs.get("text"):
            kwargs["text"] = localize_text(active_chat_id, kwargs["text"])
        return await super().answer_callback_query(
            callback_query_id, *args, **kwargs
        )


bot = LocalizedBot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()
BOT_USERNAME = ""
_processed_start_messages: set[tuple[int, int]] = set()
_last_start_at: dict[int, float] = {}
START_DEDUP_SECONDS = 2.0


async def referral_link(user_id):
    global BOT_USERNAME
    if not BOT_USERNAME:
        try:
            me = await bot.get_me()
            BOT_USERNAME = me.username or ""
        except Exception as exc:
            print(f"Unable to resolve bot username for referral link: {exc}", flush=True)
    return (
        f"https://t.me/{BOT_USERNAME}?start=ref_{user_id}"
        if BOT_USERNAME else ""
    )


@dp.errors()
async def ignore_forbidden_delivery(event: ErrorEvent):
    if isinstance(event.exception, TelegramForbiddenError):
        return True


async def notify_admins(
    text,
    reply_markup=None,
    photo=None,
    document=None,
    recipient_ids=None,
):
    delivered = 0
    for aid in staff_ids() if recipient_ids is None else recipient_ids:
        try:
            if photo:
                await bot.send_photo(aid, photo=photo, caption=text, reply_markup=reply_markup)
            elif document:
                await bot.send_document(aid, document=document, caption=text, reply_markup=reply_markup)
            else:
                await bot.send_message(aid, text, reply_markup=reply_markup)
            delivered += 1
            print(f"Admin notification delivered for {aid}.", flush=True)
        except Exception as exc:
            # A file_id can occasionally fail while a plain message still
            # works. Never lose the payment request silently.
            print(f"Admin notification failed for {aid}: {exc}")
            if photo or document:
                try:
                    await bot.send_message(aid, text, reply_markup=reply_markup)
                    delivered += 1
                except Exception as fallback_exc:
                    print(f"Admin text notification failed for {aid}: {fallback_exc}")
    if not staff_ids():
        print("Admin notification skipped: ADMIN_IDS is empty.")
    return delivered


async def configure_bot_commands():
    try:
        await bot.set_my_commands(
            [BotCommand(command="start", description="Відкрити головне меню")],
            scope=BotCommandScopeAllPrivateChats(),
        )
    except Exception as exc:
        print(f"Unable to configure private commands: {exc}", flush=True)
    url = os.getenv("MINIAPP_URL", "").strip()
    if url.startswith("https://"):
        try:
            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(
                    text="Waneiru Store",
                    web_app=WebAppInfo(url=url),
                )
            )
        except Exception as exc:
            print(f"Unable to configure Mini App menu button: {exc}", flush=True)


async def show_welcome_screen(user_id, language):
    await replace_screen(
        user_id,
        welcome_text(language),
        image="welcome",
        reply_markup=main_menu(user_id),
    )


def review_app_purchase_kb():
    url = os.getenv("MINIAPP_URL", "").strip()
    if not url.startswith("https://"):
        return None
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(
        text="🛍 Відкрити Mini App і купити",
        web_app=WebAppInfo(url=url),
    ))
    return b.as_markup()


async def show_review_app_purchase_prompt(message: Message):
    markup = review_app_purchase_kb()
    if markup:
        await message.answer(
            "🛍 <b>Покупка оформлюється в Mini App.</b>\n\n"
            "Натисніть кнопку нижче, щоб відкрити Waneiru Store. "
            "У цьому чаті текстове оформлення покупки недоступне.",
            reply_markup=markup,
        )
    else:
        await message.answer(
            "🛍 <b>Покупка оформлюється тільки в Mini App.</b>\n\n"
            "Зараз кнопка застосунку недоступна. Спробуйте відкрити Waneiru Store "
            "через кнопку магазину в головному повідомленні бота."
        )


async def show_language_screen(user_id):
    await replace_screen(
        user_id,
        language_selection_text(),
        image="language",
        reply_markup=language_selection_kb(),
    )


async def show_required_subscription_screen(user_id):
    await replace_screen(
        user_id,
        required_subscription_text(),
        image="welcome",
        reply_markup=required_subscription_kb(),
    )


async def pending_review_gate(handler, event, data):
    user = getattr(event, "from_user", None)
    if not user:
        return await handler(event, data)
    staff_user = is_staff(user.id)
    ensure_required_review_rows(user.id)
    review = db.execute(
        """SELECT order_id,status FROM customer_reviews
           WHERE user_id=? AND status IN ('waiting_rating','waiting_comment')
           ORDER BY created_at,order_id LIMIT 1""",
        (user.id,),
    ).fetchone()
    if not review:
        return await handler(event, data)

    if isinstance(event, CallbackQuery):
        callback_data = event.data or ""
        parts = callback_data.split(":")
        if (
            len(parts) == 4
            and parts[:2] == ["review", "rate"]
            and review["status"] == "waiting_rating"
            and parts[2].isdigit()
            and int(parts[2]) == int(review["order_id"])
        ):
            return await handler(event, data)
        if staff_user and not callback_data.startswith(("menu:", "back_main")):
            # Admin tools stay usable; only the customer menu is locked.
            return await handler(event, data)
        await event.answer(
            "Спочатку залиште обов’язковий відгук.",
            show_alert=True,
        )
        await send_pending_review_prompt(user.id)
        return None

    if isinstance(event, Message):
        text = (event.text or "").strip()
        if staff_user and text.startswith("/admin"):
            return await handler(event, data)
        if staff_user:
            # Text typed inside an admin flow (rates, numbers, titles...).
            state = data.get("state")
            if state is not None and await state.get_state():
                return await handler(event, data)
        if (
            menu_key_from_text(text, user_language(user.id))
            or text in ALL_CANCEL_LABELS
            or text.startswith("/")
        ):
            await send_pending_review_prompt(user.id)
            return None
        # Route the user's content directly to the review collector so an
        # earlier menu/FSM handler cannot consume it while the account is locked.
        await collect_review_message(event)
        return None

    return await handler(event, data)


class RequiredSubscriptionMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        user = getattr(event, "from_user", None)
        if not user:
            return await handler(event, data)
        if is_staff(user.id):
            # Staff skip the subscription check but still must leave a review
            # for their own purchases (admin tools stay available).
            return await pending_review_gate(handler, event, data)

        if required_channels():
            if isinstance(event, CallbackQuery):
                callback_data = event.data or ""
                allowed = callback_data.startswith(("language:", "required:"))
            else:
                text = getattr(event, "text", "") or ""
                allowed = text.startswith("/start")

            if not allowed and not await user_has_required_subscriptions(user.id):
                await show_required_subscription_screen(user.id)
                if isinstance(event, CallbackQuery):
                    await event.answer(
                        "Спочатку підпишіться на всі канали.",
                        show_alert=True,
                    )
                return None

        return await pending_review_gate(handler, event, data)


class TechBreakMiddleware(BaseMiddleware):
    """Технічна перерва: усім, крім персоналу, показуємо текст замість роботи бота."""

    async def __call__(self, handler, event, data):
        user = getattr(event, "from_user", None)
        if user and tech_blocks(user.id):
            text = tech_state()[1]
            try:
                if isinstance(event, CallbackQuery):
                    await event.answer(text[:190], show_alert=True)
                elif isinstance(event, Message):
                    await event.answer(text)
            except Exception:
                pass
            return None
        return await handler(event, data)


class LocaleContextMiddleware(BaseMiddleware):
    """Make callback alerts localizable as well as regular bot messages."""

    async def __call__(self, handler, event, data):
        user = getattr(event, "from_user", None)
        token = _active_chat_id.set(user.id if user else None)
        try:
            return await handler(event, data)
        finally:
            _active_chat_id.reset(token)


class TextCheckoutDisabledMiddleware(BaseMiddleware):
    """Block all legacy customer checkout callbacks and stale checkout states."""
    PURCHASE_CALLBACK_PREFIXES = (
        "stars:", "pay:", "crypto_currency:", "ton_check:", "crypto_check:",
        "bank:", "backpay:", "receipt:", "cancel_order:", "premium:buy:",
        "ton:buy", "nft:buy", "nftl:buy:",
    )
    PURCHASE_MENU_KEYS = {"buy_stars", "buy_ton", "nft", "premium", "tg_accounts"}
    PURCHASE_STATES = {
        "Form:custom_stars", "Form:ton_amount", "Form:ton_wallet", "Form:receipt",
    }

    async def __call__(self, handler, event, data):
        user = getattr(event, "from_user", None)
        if user and is_staff(user.id) and isinstance(event, CallbackQuery):
            # Keep only chat-based operational tools; store configuration lives in Mini App.
            payload = event.data or ""
            chat_tools = (
                "adm:broadcast", "adm:receipts", "adm:receipts_export",
                "adm:receipts_reset", "adm:receipts_reset_confirm",
                "adm:support_queue", "adm:start_settings",
                "adm:start:banner", "adm:ui:welcome",
                "adm:tech", "adm:tech:toggle", "adm:tech:text",
                "adm:required_channels", "adm:reviews", "adm:reviews:queue",
            )
            # User directory and profile actions are also chat-only workflows.
            chat_user_tools = (
                payload == "adm:users"
                or payload.startswith(("adm:users:page:", "adm:user:", "adm:userbalance:"))
            )
            # Start text language selection is also a chat-only admin workflow.
            chat_start_text = payload.startswith("adm:ui:welcome:")
            # Nested settings and moderation callbacks remain available in the bot chat.
            chat_settings = payload.startswith(("required_admin:", "review:", "adm:reviews:"))
            if payload.startswith("adm:") and payload not in chat_tools and not chat_start_text and not chat_user_tools:
                if not chat_settings:
                    await event.answer("Цей розділ тепер у Mini App.", show_alert=True)
                    return None
        if user and not is_staff(user.id):
            if isinstance(event, CallbackQuery):
                payload = event.data or ""
                blocked = payload.startswith(self.PURCHASE_CALLBACK_PREFIXES)
                if payload.startswith("menu:"):
                    blocked = blocked or payload.split(":", 1)[1] in self.PURCHASE_MENU_KEYS
                if blocked:
                    await event.answer("Покупка доступна тільки в Mini App.", show_alert=True)
                    if event.message:
                        await show_review_app_purchase_prompt(event.message)
                    return None
            elif isinstance(event, Message):
                raw_state = str(data.get("raw_state") or "")
                if raw_state in self.PURCHASE_STATES:
                    state = data.get("state")
                    if state:
                        await state.clear()
                    await show_review_app_purchase_prompt(event)
                    return None
        return await handler(event, data)


dp.message.outer_middleware(TechBreakMiddleware())
dp.callback_query.outer_middleware(TechBreakMiddleware())
dp.message.outer_middleware(LocaleContextMiddleware())
dp.callback_query.outer_middleware(LocaleContextMiddleware())
dp.message.outer_middleware(RequiredSubscriptionMiddleware())
dp.callback_query.outer_middleware(RequiredSubscriptionMiddleware())
dp.message.outer_middleware(TextCheckoutDisabledMiddleware())
dp.callback_query.outer_middleware(TextCheckoutDisabledMiddleware())


from io import BytesIO
# ======================================================================
# Міні-застосунок (Telegram Mini App): сервер + налаштування з адмін-панелі
# Усе, що видно в застосунку (тексти, картки, заставка, Дід Мороз, сніг,
# кольори, логотип, посилання), змінюється в Адмін-панель → 📱 Міні-застосунок.
# ======================================================================
from aiohttp import web as _web

MINI_HTML_PATH = Path(os.getenv("MINIAPP_HTML", str(PROJECT_DIR / "index.html")))
_mini_base = Path(db_file).parent if DB_PATH != ":memory:" else PROJECT_DIR
MINI_LOGO_PATH = _mini_base / "miniapp_logo.bin"

MINI_GROUPS = [
    ("brand", "🏷 Бренд і тексти"),
    ("splash", "🎬 Заставка при вході"),
    ("santa", "🎅 Дід Мороз"),
    ("winter", "❄️🌴 Сезон та кольори"),
    ("card1", "🧩 Картка 1 · Telegram Товари"),
    ("card2", "🧩 Картка 2 · Номери та акаунти"),
    ("card3", "🧩 Картка 3 · NFT Маркет"),
    ("card4", "🧩 Картка 4 · Кодер"),
    ("earn", "💰 Заробіток (реферали)"),
    ("links", "🔗 Посилання"),
]

# (ключ, група, підпис, тип, значення за замовчуванням, (мін, макс))
MINI_FIELDS = [
    ("brand_name", "brand", "Назва бренду", "text", "WANEIRU", (1, 24)),
    ("brand_sub", "brand", "Підпис під назвою", "text", "STORE", (0, 16)),
    ("hero_1", "brand", "Заголовок, рядок 1", "text", "Що сьогодні", (1, 30)),
    ("hero_2", "brand", "Заголовок, рядок 2 (жовтий)", "text", "купуємо?", (1, 30)),
    ("hero_sub", "brand", "Підзаголовок", "text", "Обери розділ", (0, 50)),

    ("splash_on", "splash", "Заставка увімкнена", "bool", True, None),
    ("splash_once", "splash", "Показувати раз за сеанс", "bool", True, None),
    ("splash_sec", "splash", "Тривалість, с", "int", 6, (2, 20)),
    ("splash_skip", "splash", "Кнопка «Пропустити»", "bool", True, None),
    ("skip_text", "splash", "Текст кнопки пропуску", "text", "Пропустити", (1, 20)),
    ("music_on", "splash", "Зимова музика на заставці", "bool", True, None),
    ("splash_text", "splash", "Текст, що виїжджає на заставці", "text", "Stars • Premium • Gram • NFT", (0, 40)),

    ("santa_on", "santa", "Дід Мороз увімкнений", "bool", True, None),
    ("santa_fly", "santa", "Тривалість прольоту, с", "float", 2.7, (1.2, 10)),
    ("santa_size", "santa", "Розмір, px", "int", 280, (120, 420)),
    ("santa_y", "santa", "Висота польоту, % екрана", "int", 13, (3, 60)),
    ("santa_glasses", "santa", "Окуляри", "bool", True, None),
    ("santa_trail", "santa", "Іскри за санями", "bool", True, None),
    ("santa_home", "santa", "Літає по головній", "bool", True, None),
    ("santa_every", "santa", "Як часто на головній, с", "int", 45, (10, 600)),

    ("summer_on", "winter", "☀️ Літня тема (вимкнено = зима)", "bool", True, None),
    ("snow_on", "winter", "Сніг (зима)", "bool", True, None),
    ("snow_count", "winter", "Кількість сніжинок", "int", 70, (0, 200)),
    ("garland_on", "winter", "Гірлянда (зима)", "bool", True, None),
    ("accent", "winter", "Акцентний колір", "color", "#9b5de5", None),
    ("bg_top", "winter", "Колір фону (верх)", "color", "#1b1030", None),
    ("bg_mid", "winter", "Колір фону (середина)", "color", "#120b22", None),

    ("c1_on", "card1", "Показувати картку", "bool", True, None),
    ("c1_title", "card1", "Заголовок", "text", "Telegram|Товари", (1, 40)),
    ("c1_sub", "card1", "Опис", "text", "Stars, подарунки, Premium та Gram", (0, 80)),
    ("c1_tags", "card1", "Теги (через кому)", "tags", "STARS,GIFTS,PREMIUM,Gram", None),

    ("c2_on", "card2", "Показувати картку", "bool", True, None),
    ("c2_title", "card2", "Заголовок", "text", "Номери|та акаунти", (1, 40)),
    ("c2_sub", "card2", "Опис", "text", "Номери в наявності, видача одразу", (0, 80)),
    ("c2_tags", "card2", "Теги (через кому)", "tags", "TELEGRAM,НОМЕРИ", None),
    ("c2_codes", "card2", "Коди країн списком (до 4, через кому)", "tags", "+880,+380,+7,+1", None),

    ("c3_on", "card3", "Показувати картку", "bool", True, None),
    ("c3_title", "card3", "Заголовок", "text", "NFT|Маркет", (1, 40)),
    ("c3_sub", "card3", "Опис", "text", "Купити / продати", (0, 60)),

    ("c4_on", "card4", "Показувати картку", "bool", True, None),
    ("c4_title", "card4", "Заголовок", "text", "Кодер", (1, 40)),
    ("c4_sub", "card4", "Опис", "text", "Боти та сайти", (0, 60)),

    ("ref_on", "earn", "Показувати вкладку «Заробіток»", "bool", True, None),
    ("ref_goal", "earn", "Скільки друзів запросити", "int", 50, (1, 100000)),
    ("ref_reward", "earn", "Нагорода, Stars", "int", 50, (1, 1000000)),
    ("ref_min_pct", "earn", "Мін. % запрошених, що купили товар", "float", 3, (0, 100)),
    ("ref_title", "earn", "Заголовок вкладки", "text", "Заробіток", (1, 24)),

    ("bot_user", "links", "@username бота (порожньо = авто)", "user", "", None),
    ("support_user", "links", "@username підтримки", "user", "waneiru_support", None),
]
MINI_BY_KEY = {f[0]: f for f in MINI_FIELDS}
_MINI_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_MINI_USER = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,31}$")


def _mini_row(key):
    row = db.execute("SELECT value FROM settings WHERE key=?", (f"mini:{key}",)).fetchone()
    return None if row is None else row["value"]


def mini_parse(field, raw):
    """Перетворює текст в типізоване значення. Кидає ValueError з поясненням."""
    key, _group, _label, kind, default, lim = field
    raw = str(raw).strip()
    if kind == "bool":
        return raw in ("1", "true", "True")
    if kind in ("int", "float"):
        try:
            value = float(raw.replace(",", "."))
        except ValueError:
            raise ValueError("Потрібне число.")
        if not math.isfinite(value) or not (lim[0] <= value <= lim[1]):
            raise ValueError(f"Число має бути від {lim[0]} до {lim[1]}.")
        return int(round(value)) if kind == "int" else round(value, 2)
    if kind == "color":
        if not _MINI_COLOR.match(raw):
            raise ValueError("Колір у форматі #RRGGBB, наприклад #ffb020.")
        return raw.lower()
    if kind == "user":
        raw = raw.lstrip("@")
        if raw and not _MINI_USER.match(raw):
            raise ValueError("Username: 4–32 символи, латиниця, цифри, _.")
        return raw
    if kind == "tags":
        tags = [t.strip()[:14] for t in raw.split(",") if t.strip()]
        if len(tags) > 6:
            raise ValueError("Максимум 6 тегів.")
        return ",".join(tags)
    if "\n" in raw:
        raw = raw.replace("\n", "|")
    if not (lim[0] <= len(raw) <= lim[1]):
        raise ValueError(f"Довжина тексту: від {lim[0]} до {lim[1]} символів.")
    return raw


def mini_get(key):
    field = MINI_BY_KEY[key]
    raw = _mini_row(key)
    if raw is None:
        return field[4]
    try:
        if field[3] in ("text", "tags", "user") and raw == "":
            return ""
        return mini_parse(field, raw)
    except ValueError:
        return field[4]


def mini_set(key, value):
    field = MINI_BY_KEY[key]
    if field[3] == "bool":
        value = "1" if value else "0"
    set_setting(f"mini:{key}", value)


def mini_ui():
    return {f[0]: mini_get(f[0]) for f in MINI_FIELDS}


def mini_short(field):
    value = mini_get(field[0])
    if isinstance(value, bool):
        return "так" if value else "ні"
    text = str(value) if value != "" else "—"
    text = text.replace("|", " ⏎ ")
    return text if len(text) <= 22 else text[:21] + "…"


def mini_has_logo():
    return MINI_LOGO_PATH.exists()


def mini_main_kb():
    b = InlineKeyboardBuilder()
    for group, title in MINI_GROUPS:
        b.row(kb_button(title, style="primary", callback_data=f"mini:g:{group}"))
    b.row(kb_button("🖼 Логотип заставки" + (" ✅" if mini_has_logo() else ""), style="success", callback_data="mini:logo"))
    b.row(kb_button("📲 Кнопка застосунку в боті", style="success", callback_data="mini:menubtn"))
    b.row(kb_button("♻️ Скинути все", style="danger", callback_data="mini:reset"))
    b.row(back_inline("admin:back"))
    return b.as_markup()


def mini_group_kb(group):
    b = InlineKeyboardBuilder()
    for field in MINI_FIELDS:
        if field[1] != group:
            continue
        if field[3] == "bool":
            mark = "✅" if mini_get(field[0]) else "⛔"
            b.row(kb_button(f"{mark} {field[2]}", style="success" if mini_get(field[0]) else None,
                            callback_data=f"mini:t:{field[0]}"))
        else:
            b.row(kb_button(f"{field[2]}: {mini_short(field)}", callback_data=f"mini:e:{field[0]}"))
    b.row(back_inline("adm:mini"))
    return b.as_markup()


MINI_INTRO = (
    "📱 <b>Міні-застосунок</b>\n\n"
    "Тут налаштовується все, що бачить клієнт у застосунку: тексти, картки, заставка, "
    "Дід Мороз, сніг, кольори, логотип і посилання. Зміни діють одразу — клієнту достатньо "
    "відкрити застосунок знову."
)


async def _mini_show(call_or_msg, text, markup):
    if isinstance(call_or_msg, CallbackQuery):
        try:
            await call_or_msg.message.edit_text(text, reply_markup=markup)
            return
        except Exception:
            await call_or_msg.message.answer(text, reply_markup=markup)
    else:
        await call_or_msg.answer(text, reply_markup=markup)


@dp.callback_query(F.data.in_({"adm:mini", "mini:home"}))
async def mini_home(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()
    await state.clear()
    await _mini_show(call, MINI_INTRO, mini_main_kb())


@dp.callback_query(F.data.startswith("mini:g:"))
async def mini_group(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    group = call.data.split(":", 2)[2]
    title = dict(MINI_GROUPS).get(group)
    if not title:
        await call.answer()
        return
    await call.answer()
    await state.clear()
    await _mini_show(call, f"<b>{html.escape(title)}</b>\nНатисніть пункт, щоб змінити.", mini_group_kb(group))


@dp.callback_query(F.data.startswith("mini:t:"))
async def mini_toggle(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    key = call.data.split(":", 2)[2]
    field = MINI_BY_KEY.get(key)
    if not field or field[3] != "bool":
        await call.answer()
        return
    mini_set(key, not mini_get(key))
    await call.answer("Збережено")
    try:
        await call.message.edit_reply_markup(reply_markup=mini_group_kb(field[1]))
    except Exception:
        pass


@dp.callback_query(F.data.startswith("mini:e:"))
async def mini_edit(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    key = call.data.split(":", 2)[2]
    field = MINI_BY_KEY.get(key)
    if not field:
        await call.answer()
        return
    await call.answer()
    await state.set_state(Form.mini_value)
    await state.update_data(mini_key=key)
    kind, lim = field[3], field[5]
    hints = {
        "text": f"Текст, {lim[0]}–{lim[1]} символів. Символ <code>|</code> робить перенос рядка.",
        "tags": "Теги через кому, до 6 штук. Щоб прибрати всі — надішліть <code>_</code>.",
        "int": f"Ціле число від {lim[0]} до {lim[1]}." if lim else "",
        "float": f"Число від {lim[0]} до {lim[1]}." if lim else "",
        "color": "Колір у форматі <code>#RRGGBB</code>.",
        "user": "Username без @. Щоб очистити — надішліть <code>_</code>.",
    }
    default = field[4]
    await call.message.answer(
        f"✏️ <b>{html.escape(field[2])}</b>\n"
        f"Зараз: <code>{html.escape(str(mini_get(key)) or '—')}</code>\n"
        f"За замовчуванням: <code>{html.escape(str(default) or '—')}</code>\n\n"
        f"{hints.get(kind, '')}\nНадішліть <code>-</code>, щоб повернути значення за замовчуванням.",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.mini_value)
async def mini_value_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    data = await state.get_data()
    key = data.get("mini_key")
    field = MINI_BY_KEY.get(key or "")
    if not field:
        await state.clear()
        return
    text = (message.text or "").strip()
    if not text:
        await message.answer("Надішліть текстом.")
        return
    if text == "-":
        db.execute("DELETE FROM settings WHERE key=?", (f"mini:{key}",))
        db.commit()
    else:
        raw = "" if text == "_" and field[3] in ("tags", "user") else text
        try:
            value = mini_parse(field, raw)
        except ValueError as exc:
            await message.answer(f"❌ {html.escape(str(exc))} Спробуйте ще раз.")
            return
        set_setting(f"mini:{key}", value)
    await state.clear()
    title = dict(MINI_GROUPS)[field[1]]
    await message.answer(f"✅ Збережено.\n\n<b>{html.escape(title)}</b>", reply_markup=mini_group_kb(field[1]))


def _mini_image_kind(data):
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@dp.callback_query(F.data == "mini:logo")
async def mini_logo(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()
    await state.set_state(Form.mini_logo)
    b = InlineKeyboardBuilder()
    if mini_has_logo():
        b.row(kb_button("↩️ Повернути стандартний", style="danger", callback_data="mini:logo:reset"))
    b.row(kb_button("Скасувати", callback_data="mini:home"))
    await call.message.answer(
        "🖼 <b>Логотип заставки</b>\n\nНадішліть картинку (краще квадрат, від 700×700). "
        "Надсилайте <b>як файл</b>, щоб Telegram не стискав якість. JPG, PNG або WebP до 5 МБ.",
        reply_markup=b.as_markup(),
    )


@dp.callback_query(F.data == "mini:logo:reset")
async def mini_logo_reset(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    MINI_LOGO_PATH.unlink(missing_ok=True)
    set_setting("mini:logo_v", int(time.time()))
    await state.clear()
    await call.answer("Повернуто стандартний логотип")
    await _mini_show(call, MINI_INTRO, mini_main_kb())


@dp.message(Form.mini_logo, F.photo | F.document)
async def mini_logo_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    media = message.photo[-1] if message.photo else message.document
    if getattr(media, "file_size", 0) and media.file_size > 5 * 1024 * 1024:
        await message.answer("❌ Файл більший за 5 МБ.")
        return
    buf = BytesIO()
    await bot.download(media, destination=buf)
    data = buf.getvalue()
    if not _mini_image_kind(data):
        await message.answer("❌ Це не JPG/PNG/WebP. Надішліть зображення.")
        return
    MINI_LOGO_PATH.write_bytes(data)
    set_setting("mini:logo_v", int(time.time()))
    await state.clear()
    await message.answer("✅ Логотип оновлено. Він з'явиться в заставці та в шапці застосунку.", reply_markup=mini_main_kb())


@dp.message(Form.mini_logo)
async def mini_logo_wrong(message: Message):
    if is_admin(message.from_user.id):
        await message.answer("Надішліть картинку (фото або файл).")


@dp.callback_query(F.data == "mini:reset")
async def mini_reset_ask(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()
    b = InlineKeyboardBuilder()
    b.row(kb_button("Так, скинути все", style="danger", callback_data="mini:reset:yes"))
    b.row(kb_button("Скасувати", callback_data="mini:home"))
    await _mini_show(call, "♻️ Скинути <b>всі</b> налаштування застосунку (і логотип) до стандартних?", b.as_markup())


@dp.callback_query(F.data == "mini:reset:yes")
async def mini_reset_do(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    delete_settings_like("mini:%")
    MINI_LOGO_PATH.unlink(missing_ok=True)
    await call.answer("Скинуто")
    await _mini_show(call, MINI_INTRO, mini_main_kb())


@dp.callback_query(F.data == "mini:menubtn")
async def mini_menu_button(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    url = os.getenv("MINIAPP_URL", "").strip()
    if not url.startswith("https://"):
        await call.answer()
        await call.message.answer(
            "ℹ️ Щоб поставити кнопку застосунку біля поля вводу, задайте змінну "
            "<code>MINIAPP_URL</code> — публічна <b>https</b>-адреса, де працює бот "
            "(наприклад <code>https://ваш-домен.com</code>), і перезапустіть бота."
        )
        return
    from aiogram.types import MenuButtonWebApp, WebAppInfo
    try:
        await bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text=str(mini_get("brand_name"))[:16], web_app=WebAppInfo(url=url))
        )
    except Exception as exc:
        await call.answer("Не вдалося", show_alert=True)
        await call.message.answer(f"❌ Telegram відхилив: {html.escape(str(exc))}")
        return
    await call.answer("Кнопку встановлено", show_alert=True)


# ------------------------------------------------------------ веб-сервер

_mini_bot_username = {"v": ""}


def mini_catalog():
    premium = {}
    for months in (1, 3, 6, 12):
        price = premium_price(months)
        if price > 0:
            premium[str(months)] = price

    def items(kind):
        out = []
        for r in catalog_items(kind):
            out.append({"id": r["id"], "n": r["title"], "p": float(r["price"]),
                        "s": r["stock"] if kind == "tg_number" else None, "d": r["description"] or ""})
        return out

    nft = items("nft")
    for r in db.execute("SELECT * FROM nft_listings WHERE status='active' ORDER BY id DESC").fetchall():
        nft.append({"id": r["id"], "src": "listing", "n": listing_title(r), "link": r["nft_link"],
                     "d": r["description"] or "", "p": float(r["price_uah"])})
    categories = {
        "stars": (setting("catalog_stars_enabled") or "1") != "0",
        "ton": (setting("catalog_ton_enabled") or "1") != "0",
        "premium": (setting("catalog_premium_enabled") or "1") != "0",
        "nft": (setting("catalog_nft_enabled") or "1") != "0",
        "tg_number": (setting("catalog_tg_enabled") or "1") != "0",
        "coder": (setting("catalog_coder_enabled") or "1") != "0",
        "design": (setting("catalog_design_enabled") or "1") != "0",
        "boost": (setting("catalog_boost_enabled") or "1") != "0",
    }
    return {
        "stars_rate": float_setting("stars_rate"),
        "ton_rate": float_setting("ton_rate"),
        "ton_sell": float_setting("ton_buy_rate"),
        "premium": premium if categories["premium"] else {},
        "nft": nft if categories["nft"] else [],
        "tg": items("tg_number") if categories["tg_number"] else [],
        "coder": items("coder") if categories["coder"] else [],
        "categories": categories,
    }



# ------------------------------------------------- оформлення замовлень (API)

import hmac as _hmac
from urllib.parse import parse_qsl as _parse_qsl


def mini_check_init(init_data):
    """Перевіряє підпис Telegram.WebApp.initData; повертає dict користувача або None."""
    try:
        pairs = dict(_parse_qsl(init_data or "", keep_blank_values=True))
        got = pairs.pop("hash", "")
        if not got or not BOT_TOKEN:
            return None
        check = "\n".join(f"{k}={pairs[k]}" for k in sorted(pairs))
        secret = _hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        calc = _hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not _hmac.compare_digest(calc, got):
            return None
        if time.time() - int(pairs.get("auth_date", "0")) > 86400 * 2:
            return None
        user = json.loads(pairs.get("user", "{}"))
        if not user.get("id"):
            return None
        try:
            db.execute("INSERT OR IGNORE INTO mini_users(user_id,first_seen) VALUES(?,?)", (int(user["id"]), now()))
            db.commit()
        except Exception:
            pass
        return user
    except Exception:
        return None


def _mini_err(text, status=400):
    return _web.json_response({"error": text}, status=status)


async def _mini_h_order(request):
    try:
        body = await request.json()
    except Exception:
        return _mini_err("Некоректний запит")
    u = mini_check_init(body.get("init_data"))
    if not u:
        return _mini_err("Відкрийте застосунок через Telegram", 401)
    kind = str(body.get("kind") or "")
    category_key = {"stars":"catalog_stars_enabled","premium":"catalog_premium_enabled","ton":"catalog_ton_enabled","nft":"catalog_nft_enabled","tg_number":"catalog_tg_enabled","coder":"catalog_coder_enabled"}.get(kind)
    if category_key and setting(category_key) == "0":
        return _mini_err("Ця категорія тимчасово недоступна.")
    if kind == "design_service":
        service_id = str(body.get("service_id") or "")
        service_enabled_key = "catalog_boost_enabled" if service_id == "standoff_boost" else "catalog_design_enabled"
        if setting(service_enabled_key) == "0":
            return _mini_err("Ця послуга тимчасово недоступна.")
    uid = int(u["id"])
    ensure_user(SimpleNamespace(id=uid, username=u.get("username"), first_name=u.get("first_name") or ""))
    recipient = str(body.get("recipient") or "self").strip()
    item_id = None
    market = False
    try:
        if kind == "stars":
            qty = int(body.get("qty") or 0)
            if qty < 50 or qty > 1000000:
                return _mini_err("Мінімум 50 Stars")
            order_id = create_order(uid, "buy_stars", qty, round(qty * float(setting("stars_rate")), 2))
            if body.get("to_balance"):
                db.execute("UPDATE orders SET to_balance=1 WHERE id=?", (order_id,))
        elif kind == "premium":
            months = int(body.get("qty") or 0)
            price = premium_price(months) if months in (1, 3, 6, 12) else 0
            if not price:
                return _mini_err("Тариф недоступний")
            order_id = create_order(uid, "telegram_premium", months, price)
        elif kind == "gift":
            gift_catalog = {
                "heart": ("Сердечко", 15), "bear": ("Ведмедик", 15),
                "box": ("Подарункова коробка", 25), "rose": ("Червона троянда", 25),
                "cake": ("Торт", 50), "bouquet": ("Букет квітів", 50),
                "rocket": ("Ракета", 50), "trophy": ("Кубок", 100),
                "ring": ("Діамантова каблучка", 100), "gem": ("Дорогоцінний камінь", 100),
            }
            gift_id = str(body.get("gift_id") or "")
            gift = gift_catalog.get(gift_id)
            if not gift:
                return _mini_err("Невідомий Telegram-подарунок")
            gift_name, gift_stars = gift
            caption = re.sub(r"\s+", " ", str(body.get("gift_caption") or "")).strip()
            if len(caption) > 100:
                return _mini_err("Підпис має бути до 100 символів")
            amount = round(gift_stars * float_setting("stars_rate") + 3 + (10 if caption else 0), 2)
            order_id = create_order(uid, "telegram_gift", f"{gift_name} · {gift_stars} Stars", amount)
            db.execute("UPDATE orders SET delivery_data=? WHERE id=?", (json.dumps({"gift_id": gift_id, "gift_stars": gift_stars, "caption": caption}, ensure_ascii=False), order_id))
            db.execute("UPDATE orders SET cost_amount=? WHERE id=?", (round(gift_stars * float_setting("stars_cost_rate", 0.70), 2), order_id))
        elif kind == "design_service":
            services = {
                "standoff_boost": ("Буст Standoff 2", 0),
                "preview": ("Прев'ю для відео", 150),
                "montage": ("Монтаж відео", 250),
                "avatar": ("Аватарка", 100),
                "channel": ("Оформлення Telegram-каналу", 150),
            }
            service_id = str(body.get("service_id") or "")
            service = services.get(service_id)
            brief = re.sub(r"\s+", " ", str(body.get("brief") or "")).strip()
            material = str(body.get("material") or "").strip()
            if not service:
                return _mini_err("Невідома послуга.")
            if len(brief) < 5 or len(brief) > 1500:
                return _mini_err("Опишіть завдання (від 5 до 1500 символів).")
            if len(material) > 500:
                return _mini_err("Посилання або матеріал має бути до 500 символів.")
            title, price = service
            if service_id == "standoff_boost":
                ranks = ["Bronze I","Bronze II","Bronze III","Bronze IV","Silver I","Silver II","Silver III","Silver IV","Gold I","Gold II","Gold III","Gold IV","Phoenix","Ranger","Champion","Master","Elite","Legend"]
                steps = [20,20,20,20,20,20,20,20,20,20,20,100,200,200,200,300,600]
                try:
                    start_rank = int(body.get("boost_from"))
                    target_rank = int(body.get("boost_to"))
                except (TypeError, ValueError):
                    return _mini_err("Оберіть початкове та бажане звання.")
                if not (0 <= start_rank < target_rank < len(ranks)):
                    return _mini_err("Некоректний діапазон звань.")
                base_price = sum(steps[start_rank:target_rank])
                party = body.get("boost_party") is True
                price = round(base_price * (1.3 if party else 1), 2)
            order_id = create_order(uid, "coder", title, price)
            details = ({"type":"standoff_boost","service_id":service_id,"title":title,"start_rank":ranks[start_rank],"target_rank":ranks[target_rank],"party":party,"base_price":base_price,"brief":"У паті (+30%)" if party else "Звичайний буст","material":""} if service_id == "standoff_boost" else {"type":"spanix_design","service_id":service_id,"title":title,"brief":brief,"material":material})
            db.execute(
                "UPDATE orders SET delivery_data=?,cost_amount=0 WHERE id=?",
                (json.dumps(details, ensure_ascii=False), order_id),
            )
        elif kind == "ton":
            ton = float(body.get("qty") or 0)
            wallet = str(body.get("wallet") or "").strip()
            if not math.isfinite(ton) or ton < 0.25 or ton > 100000:
                return _mini_err("Мінімум 0.25 Gram")
            if not is_valid_ton_wallet(wallet):
                return _mini_err("Некоректна Gram-адреса (EQ…, UQ… або 0:…)")
            order_id = create_order(uid, "buy_ton", ton, round(ton * float(setting("ton_rate")), 2), ton_wallet=wallet)
        elif kind in ("nft", "tg_number", "coder"):
            iid = int(body.get("id") or 0)
            if kind == "nft" and body.get("src") == "listing":
                listing = get_listing(iid)
                if not listing or listing["status"] != "active":
                    return _mini_err("Цей NFT вже недоступний")
                if listing["seller_id"] == uid:
                    return _mini_err("Це ваш власний лот")
                amount = round(float(listing["price_uah"]) + nft_fee(), 2)
                order_id = create_order(uid, "nft", f"NFT #{listing['id']}", amount)
                item_id, market = listing["id"], True
            else:
                item = db.execute("SELECT * FROM catalog_items WHERE id=? AND kind=? AND active=1", (iid, kind)).fetchone()
                if not item or (kind == "tg_number" and item["stock"] is not None and item["stock"] <= 0):
                    return _mini_err("Цей товар більше недоступний")
                order_id = create_order(uid, kind, item["title"], item["price"])
                item_id = item["id"]
                db.execute("UPDATE orders SET cost_amount=? WHERE id=?",
                           (calculate_order_cost(kind, item["title"], item["price"], item), order_id))
        else:
            return _mini_err("Невідомий тип замовлення")
    except (TypeError, ValueError):
        return _mini_err("Некоректні дані")
    # Enforce a hard per-order payment ceiling for every Mini App purchase.
    created_order = get_order(order_id)
    if not created_order:
        return _mini_err("Не вдалося створити замовлення. Спробуйте ще раз.", 500)
    order_amount = round(float(created_order["amount"] or 0), 2)
    if order_amount > 3500:
        db.execute("UPDATE orders SET status='cancelled' WHERE id=? AND status='waiting_payment'", (order_id,))
        db.commit()
        return _mini_err(
            "Помилка Mini App: максимальна сума одного платежу — 3500 грн. "
            "Зменште суму покупки та спробуйте ще раз."
        )
    if item_id is not None:
        db.execute("UPDATE orders SET item_id=?,delivery_data=? WHERE id=?",
                   (item_id, "market" if market else None, order_id))
    if kind == "stars" and body.get("to_balance"):
        db.execute("UPDATE orders SET recipient=? WHERE id=?",
                   ("🎮 БАЛАНС ІГОР — Stars зарахуються автоматично після підтвердження, НЕ надсилайте їх вручну", order_id))
    elif kind in ("stars", "premium", "nft", "gift"):
        if recipient.lower() == "self":
            rec = f"@{u['username']}" if kind in ("stars", "gift") and u.get("username") else None
            if kind in ("stars", "gift") and not rec:
                db.execute("UPDATE orders SET status='cancelled' WHERE id=?", (order_id,))
                db.commit()
                return _mini_err("Вкажіть @username одержувача")
            db.execute("UPDATE orders SET recipient=? WHERE id=?", (rec, order_id))
        else:
            m = re.fullmatch(r"(?:https?://t\.me/|@)?([A-Za-z][A-Za-z0-9_]{4,31})", recipient)
            if not m:
                db.execute("UPDATE orders SET status='cancelled' WHERE id=?", (order_id,))
                db.commit()
                return _mini_err("Некоректний @username")
            friend = find_user_by_identifier(m.group(1))
            db.execute("UPDATE orders SET recipient=?,recipient_id=? WHERE id=?",
                       (f"@{m.group(1)}", friend["id"] if friend else None, order_id))
    db.commit()
    created_order = get_order(order_id)
    usr = user_row(uid)
    order_notice = (
        f"🛒 <b>Нове замовлення #{order_id} з Mini App</b>\\n"
        f"👤 @{esc(usr['username'] or 'без_username')} · <code>{uid}</code>\\n"
        f"📦 {esc(order_type_title(created_order))}: <b>{esc(order_quantity_title(created_order))}</b>\\n"
        + (f"🎯 Отримувач: <b>{esc(created_order['recipient'] or '—')}</b>\\n📝 Підпис: <b>{esc(json.loads(created_order['delivery_data'] or '{}').get('caption') or 'без підпису')}</b>\\n" if kind == "gift" else "")
        + (f"🎨 <b>{esc(json.loads(created_order['delivery_data'] or '{}').get('title') or created_order['quantity'])}</b>\\n📝 {esc(json.loads(created_order['delivery_data'] or '{}').get('brief') or '')}\\n🔗 {esc(json.loads(created_order['delivery_data'] or '{}').get('material') or 'Матеріали не додано')}\\n" if kind == "design_service" else "")
        + f"💰 <b>{float(created_order['amount'] or 0):.2f} грн</b>\\n"
        f"🕒 {esc(created_order['created_at'] or now())}\\n"
        f"⏳ Очікує оплату та квитанцію."
    )
    await notify_admins(order_notice, admin_order_kb(order_id))
    return _web.json_response({"order_id": order_id})


def _mini_own_order(body):
    u = mini_check_init(body.get("init_data"))
    if not u:
        return None, None, _mini_err("Відкрийте застосунок через Telegram", 401)
    try:
        order = get_order(int(body.get("order_id") or 0))
    except (TypeError, ValueError):
        order = None
    if not order or order["user_id"] != int(u["id"]):
        return None, None, _mini_err("Замовлення не знайдено", 404)
    if order["status"] != "waiting_payment":
        return None, None, _mini_err("Це замовлення вже оброблено або скасоване")
    return u, order, None


async def _mini_h_pay(request):
    try:
        body = await request.json()
    except Exception:
        return _mini_err("Некоректний запит")
    u, order, err = _mini_own_order(body)
    if err:
        return err
    code = str(body.get("bank") or "")
    if code not in BANK_DISPLAY_NAMES:
        return _mini_err("Невідомий банк")
    details = setting(f"bank_{code}") or BANK_DETAILS.get(code, "")
    if not details or "не налаштован" in details:
        return _mini_err("Реквізити цього банку ще не налаштовані. Оберіть інший.")
    db.execute("UPDATE orders SET payment_method=? WHERE id=?", (code, order["id"]))
    db.commit()
    return _web.json_response({"details": details, "amount": float(order["amount"])})


async def _mini_h_receipt(request):
    try:
        form = await request.post()
    except Exception:
        return _mini_err("Некоректний запит")
    body = {"init_data": form.get("init_data"), "order_id": form.get("order_id")}
    u, order, err = _mini_own_order(body)
    if err:
        return err
    f = form.get("file")
    if f is None or not hasattr(f, "file"):
        return _mini_err("Додайте файл квитанції")
    data = f.file.read(10 * 1024 * 1024 + 1)
    if not data or len(data) > 10 * 1024 * 1024:
        return _mini_err("Файл порожній або більший за 10 МБ")

    from aiogram.types import BufferedInputFile
    name = getattr(f, "filename", "") or "receipt"
    uid = int(u["id"])
    is_photo = (getattr(f, "content_type", "") or "").startswith("image/")
    oid = int(order["id"])
    usr = user_row(uid)
    receipt_data = {"verification": "manual"}
    wallet_line = ("🪙 Gram-адреса: <code>" + esc(order["ton_wallet"]) + "</code>\n") if order["order_type"] == "buy_ton" and order["ton_wallet"] else ""
    service_line = ""
    if order["order_type"] == "coder":
        try:
            service_details = json.loads(order["delivery_data"] or "{}")
            if service_details.get("type") == "standoff_boost":
                service_line = (f"🎯 <b>Буст Standoff 2</b>\n" f"🏅 {esc(service_details.get('start_rank') or '—')} → {esc(service_details.get('target_rank') or '—')}\n" f"🎮 Формат: {'У паті (+30%)' if service_details.get('party') else 'Звичайний буст'}\n")
            elif service_details.get("type") == "spanix_design":
                service_line = (
                    f"🎨 <b>{esc(service_details.get('title') or order['quantity'])}</b>\n"
                    f"📝 {esc(service_details.get('brief') or '')}\n"
                    f"🔗 {esc(service_details.get('material') or 'Матеріали не додано')}\n"
                )
        except (TypeError, ValueError):
            pass
    text = (
        f"🔔 <b>Нове замовлення #{oid}</b> (Mini App)\n\n"
        f"👤 @{esc(usr['username'] or 'без_username')}\n"
        f"🆔 <code>{usr['id']}</code>\n"
        f"📦 {esc('Gram' if order['order_type'] == 'buy_ton' else order_type_title(order))}: <b>{esc(order_quantity_title(order))}</b>\n"
        f"{wallet_line}{recipient_line(order)}{service_line}"
        f"💰 <b>{order['amount']:.2f} грн</b>\n"
        f"💳 {esc(order['payment_method'] or '—')}\n"
        f"🕒 {order['created_at']}\n\n"
        f"{receipt_summary(receipt_data, '')}"
    )

    # Claim the order before any Telegram network call. Concurrent uploads for
    # the same order can no longer both notify staff.
    try:
        db.execute("BEGIN IMMEDIATE")
        claimed = db.execute(
            """UPDATE orders SET status='receipt_sending'
               WHERE id=? AND user_id=? AND status='waiting_payment'""",
            (oid, uid),
        )
        if claimed.rowcount != 1:
            db.rollback()
            return _mini_err("Це замовлення вже обробляється або оброблено")
        db.commit()
    except Exception as exc:
        db.rollback()
        print(f"Mini receipt claim failed for order {oid}: {exc}", flush=True)
        return _mini_err("Не вдалося зарезервувати замовлення. Спробуйте ще раз.", 503)

    file_id, ftype = None, ("photo" if is_photo else "document")
    delivered = 0
    print(f"Mini receipt upload started: order={oid}, user={uid}, bytes={len(data)}, type={ftype}, staff={len(staff_ids())}", flush=True)
    for aid in sorted(staff_ids()):
        try:
            if file_id is None:
                inp = BufferedInputFile(data, name)
                if is_photo:
                    sent = await asyncio.wait_for(
                        bot.send_photo(aid, inp, caption=text, reply_markup=admin_order_kb(oid)),
                        timeout=45,
                    )
                    file_id = sent.photo[-1].file_id
                else:
                    sent = await asyncio.wait_for(
                        bot.send_document(aid, inp, caption=text, reply_markup=admin_order_kb(oid)),
                        timeout=45,
                    )
                    file_id = sent.document.file_id
            else:
                if is_photo:
                    await asyncio.wait_for(
                        bot.send_photo(aid, photo=file_id, caption=text, reply_markup=admin_order_kb(oid)),
                        timeout=25,
                    )
                else:
                    await asyncio.wait_for(
                        bot.send_document(aid, document=file_id, caption=text, reply_markup=admin_order_kb(oid)),
                        timeout=25,
                    )
            delivered += 1
            print(f"Mini receipt delivered: order={oid}, admin={aid}", flush=True)
        except Exception as exc:
            print(f"Mini receipt delivery to {aid} failed for order {oid} ({len(data)} bytes): {type(exc).__name__}: {exc}", flush=True)

    if not file_id or delivered == 0:
        try:
            db.execute(
                """UPDATE orders SET status='waiting_payment'
                   WHERE id=? AND user_id=? AND status='receipt_sending'""",
                (oid, uid),
            )
            db.commit()
        except Exception:
            db.rollback()
        return _mini_err("Не вдалося передати квитанцію адміну. Спробуйте ще раз пізніше.", 502)

    stamp = now()
    try:
        db.execute("BEGIN IMMEDIATE")
        cur = db.execute(
            """UPDATE orders SET receipt_file_id=?,receipt_type=?,receipt_ocr_text='',
                   receipt_data_json=?,receipt_parsed_at=?,receipt_error='',status='waiting_review'
               WHERE id=? AND user_id=? AND status='receipt_sending'""",
            (file_id, ftype, json.dumps(receipt_data), stamp, oid, uid),
        )
        if cur.rowcount != 1:
            db.rollback()
            print(f"Mini receipt finalize skipped for order {oid}: status changed", flush=True)
            return _mini_err("Квитанцію передано адміну, але статус замовлення змінився. Зверніться в підтримку.", 409)
        db.execute(
            """INSERT INTO receipt_archive(order_id,user_id,receipt_file_id,receipt_type,receipt_file_name,
                   receipt_ocr_text,receipt_data_json,receipt_parsed_at,receipt_error,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (oid, uid, file_id, ftype, name, "", json.dumps(receipt_data), stamp, "", stamp),
        )
        db.commit()
    except Exception as exc:
        db.rollback()
        print(f"Mini receipt DB finalize failed for order {oid}: {exc}", flush=True)
        return _mini_err("Квитанцію передано адміну, але не вдалося оновити статус. Повідомте підтримку.", 500)

    return _web.json_response({"ok": True})



MINI_STATUS = {
    "waiting_payment": ("Очікує оплату", "wait"), "waiting_review": ("На перевірці", "wait"),
    "completed": ("Виконано", "ok"), "cancelled": ("Скасовано", "bad"), "rejected": ("Відхилено", "bad"),
}


async def _mini_h_profile(request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    u = mini_check_init(body.get("init_data"))
    if not u:
        return _mini_err("Відкрийте застосунок через Telegram", 401)
    uid = int(u["id"])
    rows = db.execute("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC", (uid,)).fetchall()
    shop = [r for r in rows if r["order_type"] != "withdraw_stars"]
    done = [r for r in shop if r["status"] == "completed"]
    closed = {"completed", "cancelled", "rejected"}
    spent = round(sum(float(r["amount"] or 0) for r in done), 2)
    stars = 0
    for r in done:
        if r["order_type"] == "buy_stars":
            try:
                stars += int(float(r["quantity"]))
            except (TypeError, ValueError):
                pass
    usr = user_row(uid)
    hist = []
    for r in rows[:40]:
        label, tone = MINI_STATUS.get(r["status"], ("В обробці", "wait"))
        hist.append({
            "id": r["id"],
            "t": {"buy_ton": "Gram", "withdraw_stars": "Вивід Stars"}.get(r["order_type"]) or order_type_title(r),
            "q": f"{r['quantity']} Gram" if r["order_type"] == "buy_ton" else (f"{r['quantity']} ⭐" if r["order_type"] == "withdraw_stars" else order_quantity_title(r)),
            "a": float(r["amount"] or 0), "s": label, "tone": tone,
            "d": str(r["created_at"] or "")[:16],
        })
    return _web.json_response({
        "spent": spent, "orders": len(shop), "done": len(done),
        "active": len([r for r in shop if r["status"] not in closed]),
        "stars": stars, "avg": round(spent / len(done), 2) if done else 0,
        "balance": int(usr["balance_stars"] or 0) if usr else 0,
        "invited": int(usr["invited"] or 0) if usr else 0,
        "since": str(usr["registered_at"] or "")[:10] if usr else "",
        "history": hist,
        "inbox": [{"t": x["text"], "d": str(x["created_at"])[:16]} for x in db.execute(
            "SELECT text,created_at FROM mini_inbox WHERE user_id=? ORDER BY id DESC LIMIT 15", (uid,)).fetchall()],
    }, headers={"Cache-Control": "no-store"})


# ------------------------------------------- звернення, заявки, відгуки (API)

db.execute("""CREATE TABLE IF NOT EXISTS mini_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, kind TEXT NOT NULL,
    text TEXT NOT NULL, ticket_id INTEGER, reply TEXT, created_at TEXT NOT NULL)""")
db.execute("""CREATE TABLE IF NOT EXISTS ton_sell_requests (
    ticket_id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, amount REAL NOT NULL,
    rate REAL NOT NULL, total_uah REAL NOT NULL, payout_details TEXT NOT NULL,
    wallet_address TEXT, status TEXT NOT NULL DEFAULT 'new', created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL)""")
db.execute("""CREATE TABLE IF NOT EXISTS stars_sell_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id INTEGER NOT NULL UNIQUE,
    user_id INTEGER NOT NULL,
    stars_sent INTEGER NOT NULL,
    stars_received INTEGER NOT NULL,
    payout_uah REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'waiting_transfer',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)""")
db.execute("""CREATE TABLE IF NOT EXISTS stars_sell_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id INTEGER NOT NULL UNIQUE,
    user_id INTEGER NOT NULL,
    rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
    comment TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
)""")
db.commit()

MINI_REQ_TITLES = {"support": "Підтримка", "ton_sell": "Продаж Gram", "nft_sell": "Продаж NFT", "stars_sell": "Продай свої зірки", "advertising": "Реклама"}


def mini_is_mini_ticket(ticket_id):
    try:
        return db.execute("SELECT 1 FROM mini_requests WHERE ticket_id=?", (ticket_id,)).fetchone() is not None
    except Exception:
        return False


def mini_store_reply(ticket_id, text):
    try:
        db.execute("UPDATE mini_requests SET reply=? WHERE ticket_id=?", (str(text)[:3000], ticket_id))
        db.commit()
    except Exception:
        pass


async def _mini_h_request(request):
    try:
        body = await request.json()
    except Exception:
        return _mini_err("Некоректний запит")
    u = mini_check_init(body.get("init_data"))
    if not u:
        return _mini_err("Відкрийте застосунок через Telegram", 401)
    uid = int(u["id"])
    kind = str(body.get("kind") or "support")
    clean = lambda v, n: re.sub(r"\s+", " ", str(v or "")).strip()[:n]
    if kind == "support":
        text = str(body.get("text") or "").strip()[:1500]
        if len(text) < 3:
            return _mini_err("Опишіть питання (мінімум 3 символи)")
    elif kind == "advertising":
        text = str(body.get("text") or "").strip()[:1200]
        if len(text) < 5:
            return _mini_err("Опишіть, що саме потрібно рекламувати.")
    elif kind == "ton_sell":
        try:
            amount = float(body.get("amount") or 0)
        except (TypeError, ValueError):
            amount = 0
        details = clean(body.get("details"), 200)
        if not math.isfinite(amount) or amount < 0.25 or amount > 100000:
            return _mini_err("Мінімум 0.25 Gram")
        if len(details) < 5:
            return _mini_err("Вкажіть реквізити для виплати (картка або банк)")
        rate = float_setting("ton_buy_rate")
        text = f"Продаж {amount:g} Gram · орієнтовно {amount * rate:.2f} грн (курс {rate:g})\nРеквізити виплати: {details}"
    elif kind == "stars_sell":
        try:
            stars_sent = int(body.get("stars") or 0)
        except (TypeError, ValueError):
            stars_sent = 0
        if stars_sent < 300 or stars_sent > 1000000:
            return _mini_err("Мінімум для продажу — 300 Stars; максимум — 1 000 000.")
        # Telegram credits 83 Stars per 100 transferred: the 17% fee is
        # charged to the seller. Payout is calculated on the credited amount.
        stars_received = (stars_sent * 83) // 100
        payout_uah = round(stars_received * 0.40, 2)
        text = (
            f"Продаж {stars_sent} Stars. Після комісії 17% зарахування: "
            f"{stars_received} Stars. Курс: 0,40 грн за отриману Star. "
            f"До виплати: {payout_uah:.2f} грн. Очікує передачі Stars."
        )
    elif kind == "nft_sell":
        link = clean(body.get("link"), 300)
        details = clean(body.get("details"), 200)
        try:
            price = float(body.get("price") or 0)
        except (TypeError, ValueError):
            price = 0
        if not re.match(r"^(https?://)?(t\.me|telegram\.me)/\S+$", link, re.I):
            return _mini_err("Вставте посилання на NFT (t.me/nft/…)")
        if not math.isfinite(price) or price <= 0:
            return _mini_err("Вкажіть ціну в гривнях")
        text = f"Продаж NFT: {link}\nБажана ціна: {price:g} грн" + (f"\nКоментар: {details}" if details else "")
    else:
        return _mini_err("Невідомий тип звернення")
    recent = db.execute(
        "SELECT COUNT(*) c FROM mini_requests WHERE user_id=? AND created_at>=?",
        (uid, datetime.fromtimestamp(time.time() - 3600).strftime("%Y-%m-%d %H:%M:%S"))).fetchone()["c"]
    if recent >= 5:
        return _mini_err("Забагато звернень. Спробуйте за годину.", 429)
    ensure_user(SimpleNamespace(id=uid, username=u.get("username"), first_name=u.get("first_name") or ""))
    t = db.execute("INSERT INTO support_tickets(user_id,source_message_id,status,created_at) VALUES(?,NULL,'open',?)",
                   (uid, now()))
    ticket_id = t.lastrowid
    db.execute("INSERT INTO mini_requests(user_id,kind,text,ticket_id,created_at) VALUES(?,?,?,?,?)",
               (uid, kind, text, ticket_id, now()))
    if kind == "ton_sell":
        db.execute(
            """INSERT INTO ton_sell_requests(ticket_id,user_id,amount,rate,total_uah,payout_details,status,created_at,updated_at)
               VALUES(?,?,?,?,?,?,'new',?,?)""",
            (ticket_id, uid, amount, rate, amount * rate, details, now(), now()),
        )
    elif kind == "stars_sell":
        db.execute(
            """INSERT INTO stars_sell_requests(ticket_id,user_id,stars_sent,stars_received,payout_uah,status,created_at,updated_at)
               VALUES(?,?,?,?,?,'waiting_transfer',?,?)""",
            (ticket_id, uid, stars_sent, stars_received, payout_uah, now(), now()),
        )
    db.commit()
    usr = user_row(uid)
    if kind == "stars_sell":
        msg = (
            f"⭐ <b>Нова заявка на продаж Stars #{ticket_id}</b> (Mini App)\n"
            f"👤 <a href=\"tg://user?id={uid}\">@{esc(usr['username'] or 'відкрити профіль')}</a> · "
            f"<code>{uid}</code>\n\n{esc(text)}"
        )
    else:
        msg = (f"🆘 <b>{MINI_REQ_TITLES[kind]} · звернення #{ticket_id}</b> (Mini App)\n"
               f"👤 @{esc(usr['username'] or 'без_username')}\n🆔 <code>{usr['id']}</code>\n\n{esc(text)}")
    markup = ton_sell_admin_kb(ticket_id) if kind == "ton_sell" else (None if kind == "stars_sell" else support_reply_kb(ticket_id))
    delivered = await notify_admins(msg, markup)
    if kind == "ton_sell":
        await user_send(uid, f"💎 Заявку на продаж {amount:g} Gram прийнято. Очікуйте повідомлення з Gram-адресою для переказу.")
    elif kind == "stars_sell":
        await user_send(
            uid,
            f"⭐ <b>Заявку на продаж Stars #{ticket_id} створено.</b>\n"
            f"Передаєте: <b>{stars_sent} Stars</b>\n"
            f"Очікуване зарахування після комісії 17%: <b>{stars_received} Stars</b>\n"
            f"Виплата: <b>{payout_uah:.2f} грн</b>\n\n"
            "Перед передачею узгодьте з адміністратором спосіб переказу. Не надсилайте Stars, поки не отримали інструкцію. "
            "Після фактичної передачі натисніть кнопку нижче.",
            reply_markup=stars_sell_user_kb(ticket_id),
        )
    return _web.json_response({"ok": True, "id": ticket_id, "delivered": bool(delivered)})


def stars_sell_user_kb(ticket_id):
    b = InlineKeyboardBuilder()
    b.row(kb_button("⭐ Я передав Stars", style="success", callback_data=f"stars_sell:sent:{ticket_id}"))
    return b.as_markup()


def stars_sell_admin_kb(ticket_id, stage):
    b = InlineKeyboardBuilder()
    if stage == "seller_sent":
        b.row(kb_button("✅ Stars отримано", style="success", callback_data=f"stars_sell:received:{ticket_id}"))
        b.row(kb_button("❌ Скасувати заявку", style="danger", callback_data=f"stars_sell:cancel:{ticket_id}"))
    elif stage == "received":
        b.row(kb_button("💸 Виплату відправлено", style="success", callback_data=f"stars_sell:paid:{ticket_id}"))
        b.row(kb_button("❌ Скасувати заявку", style="danger", callback_data=f"stars_sell:cancel:{ticket_id}"))
    return b.as_markup()


async def stars_sell_set_status(ticket_id, status, actor_id=None):
    row = db.execute("SELECT * FROM stars_sell_requests WHERE ticket_id=?", (int(ticket_id),)).fetchone()
    if not row:
        return False
    expected = {"received": "seller_sent", "paid": "received"}
    if status in expected and row["status"] != expected[status]:
        return False
    if status == "cancelled" and row["status"] in {"paid", "cancelled"}:
        return False
    if status not in {"received", "paid", "cancelled"}:
        return False
    cur = db.execute(
        "UPDATE stars_sell_requests SET status=?,updated_at=? WHERE ticket_id=? AND status=?",
        (status, now(), int(ticket_id), row["status"]),
    )
    if cur.rowcount != 1:
        db.commit()
        return False
    if status in {"paid", "cancelled"}:
        db.execute("UPDATE support_tickets SET status='closed' WHERE id=?", (int(ticket_id),))
    db.commit()
    if status == "received":
        await user_send(row["user_id"],
            f"✅ Stars за заявкою #{ticket_id} отримано та підтверджено. "
            f"Готуємо виплату <b>{float(row['payout_uah']):.2f} грн</b>.")
    elif status == "paid":
        await user_send(row["user_id"],
            f"💸 <b>Виплату {float(row['payout_uah']):.2f} грн за заявкою #{ticket_id} позначено як відправлену.</b>\n"
            "Дякуємо за угоду! Після отримання виплати залиште відгук у розділі «Продай свої зірки» в Mini App.")
    elif status == "cancelled":
        await user_send(row["user_id"], f"❌ Заявку на продаж Stars #{ticket_id} скасовано. Якщо це помилка — зверніться до підтримки.")
    return True


async def _mini_h_stars_sell_state(request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    user = mini_check_init(body.get("init_data"))
    if not user:
        return _mini_err("Відкрийте застосунок через Telegram", 401)
    uid = int(user["id"])
    rows = db.execute(
        """SELECT s.*, COALESCE(r.id,0) AS review_id, r.rating, r.comment
           FROM stars_sell_requests s LEFT JOIN stars_sell_reviews r ON r.request_id=s.id
           WHERE s.user_id=? ORDER BY s.id DESC LIMIT 20""", (uid,)
    ).fetchall()
    return _web.json_response({"items": [{
        "id": int(x["id"]), "ticket_id": int(x["ticket_id"]),
        "sent": int(x["stars_sent"]), "received": int(x["stars_received"]),
        "payout": float(x["payout_uah"]), "status": x["status"],
        "reviewed": bool(x["review_id"]), "rating": int(x["rating"] or 0),
        "comment": x["comment"] or "", "date": str(x["created_at"] or "")[:16]
    } for x in rows]}, headers={"Cache-Control": "no-store"})


async def _mini_h_stars_sell_review(request):
    try:
        body = await request.json()
    except Exception:
        return _mini_err("Некоректний запит")
    user = mini_check_init(body.get("init_data"))
    if not user:
        return _mini_err("Відкрийте застосунок через Telegram", 401)
    uid = int(user["id"])
    try:
        request_id = int(body.get("request_id") or 0)
        rating = int(body.get("rating") or 0)
    except (TypeError, ValueError):
        return _mini_err("Некоректний відгук")
    comment = str(body.get("comment") or "").strip()[:500]
    row = db.execute("SELECT * FROM stars_sell_requests WHERE id=? AND user_id=?", (request_id, uid)).fetchone()
    if not row or row["status"] != "paid":
        return _mini_err("Відгук можна залишити після завершеної виплати.")
    if not 1 <= rating <= 5 or len(comment) < 3:
        return _mini_err("Оберіть оцінку від 1 до 5 та напишіть відгук від 3 символів.")
    try:
        db.execute(
            "INSERT INTO stars_sell_reviews(request_id,user_id,rating,comment,created_at) VALUES(?,?,?,?,?)",
            (request_id, uid, rating, comment, now()),
        )
        db.commit()
    except sqlite3.IntegrityError:
        return _mini_err("Ви вже залишили відгук за цією угодою.")
    await notify_admins(
        f"⭐ <b>Новий відгук про продаж Stars · заявка #{row['ticket_id']}</b>\n"
        f"Користувач: <code>{uid}</code>\nОцінка: {rating}/5\n{esc(comment)}"
    )
    return _web.json_response({"ok": True})


async def _mini_h_tickets(request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    u = mini_check_init(body.get("init_data"))
    if not u:
        return _mini_err("Відкрийте застосунок через Telegram", 401)
    rows = db.execute(
        """SELECT r.id, r.kind, r.text, r.reply, r.created_at, t.status
           FROM mini_requests r LEFT JOIN support_tickets t ON t.id=r.ticket_id
           WHERE r.user_id=? ORDER BY r.id DESC LIMIT 20""", (int(u["id"]),)).fetchall()
    out = []
    for r in rows:
        st = "Є відповідь" if r["reply"] else ("В роботі" if r["status"] == "claimed" else "Очікує відповіді")
        out.append({"id": r["id"], "k": MINI_REQ_TITLES.get(r["kind"], "Звернення"), "text": r["text"],
                    "reply": r["reply"] or "", "s": st, "d": str(r["created_at"])[:16]})
    return _web.json_response({"items": out}, headers={"Cache-Control": "no-store"})


async def _mini_h_reviews(request):
    rows = db.execute(
        """SELECT r.rating, r.comment, r.review_no, r.published_at, r.created_at, u.first_name
           FROM customer_reviews r LEFT JOIN users u ON u.id=r.user_id
           WHERE r.status='published' ORDER BY COALESCE(r.review_no, 0) DESC, r.created_at DESC LIMIT 30""").fetchall()
    items = [{"r": int(x["rating"] or 5), "c": str(x["comment"] or "")[:400],
              "n": (x["first_name"] or "Клієнт")[:20], "d": str(x["published_at"] or x["created_at"] or "")[:10]}
             for x in rows]
    sale_reviews = db.execute(
        """SELECT rating,comment,created_at FROM stars_sell_reviews
           ORDER BY id DESC LIMIT 30"""
    ).fetchall()
    items.extend([{"r": int(x["rating"]), "c": str(x["comment"] or "")[:400],
                   "n": "Продавець Stars", "d": str(x["created_at"] or "")[:10]}
                  for x in sale_reviews])
    items.sort(key=lambda x: x["d"], reverse=True)
    items = items[:30]
    return _web.json_response({"items": items, "url": setting("reviews_url") or ""},
                              headers={"Cache-Control": "no-store"})


# ------------------------------------- повідомлення в застосунку замість чату

db.execute("""CREATE TABLE IF NOT EXISTS mini_users (user_id INTEGER PRIMARY KEY, first_seen TEXT NOT NULL)""")
db.execute("""CREATE TABLE IF NOT EXISTS mini_inbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, text TEXT NOT NULL, created_at TEXT NOT NULL)""")
db.execute("""CREATE TABLE IF NOT EXISTS mini_ref_claims (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, reward INTEGER NOT NULL, created_at TEXT NOT NULL)""")
db.commit()


def mini_is_user(uid):
    try:
        return db.execute("SELECT 1 FROM mini_users WHERE user_id=?", (int(uid),)).fetchone() is not None
    except Exception:
        return False


def mini_inbox_add(uid, text):
    plain = html.unescape(re.sub(r"<[^>]+>", "", str(text or ""))).strip()
    if not plain:
        return
    db.execute("INSERT INTO mini_inbox(user_id,text,created_at) VALUES(?,?,?)", (int(uid), plain[:2000], now()))
    db.commit()


async def user_send(chat_id, text=None, *args, **kwargs):
    """Доставляє повідомлення користувачу і в Telegram, і в Mini App inbox."""
    try:
        uid = int(chat_id)
    except (TypeError, ValueError):
        return await bot.send_message(chat_id, text, *args, **kwargs)
    if uid > 0 and not is_staff(uid) and mini_is_user(uid):
        mini_inbox_add(uid, text)
        try:
            return await bot.send_message(chat_id, text, *args, **kwargs)
        except Exception as exc:
            print(f"Telegram notification failed for Mini App user {uid}: {exc}", flush=True)
            return None
    return await bot.send_message(chat_id, text, *args, **kwargs)


# ------------------------------------------------ продаж NFT (лот → передача → адмін)

MINI_LISTING_STATUS = {
    "awaiting_transfer": ("Передайте NFT адміну", "todo"), "transfer_claimed": ("Адмін перевіряє", "wait"),
    "active": ("На маркеті", "ok"), "sold": ("Продано", "ok"), "return_requested": ("Запит на повернення", "wait"),
    "returned": ("Повернено", "bad"), "rejected": ("Відхилено адміном", "bad"),
}


async def _mini_h_nft_sell(request):
    try:
        body = await request.json()
    except Exception:
        return _mini_err("Некоректний запит")
    u = mini_check_init(body.get("init_data"))
    if not u:
        return _mini_err("Відкрийте застосунок через Telegram", 401)
    uid = int(u["id"])
    clean = lambda v, n: re.sub(r"\s+", " ", str(v or "")).strip()[:n]
    link = clean(body.get("link"), 300)
    description = clean(body.get("description"), 500)
    if len(description) < 3:
        return _mini_err("Додайте опис NFT від 3 до 500 символів")
    if not re.match(r"^(https?://)?(t\.me|telegram\.me)/\S+$", link, re.I):
        return _mini_err("Вставте посилання на NFT (t.me/nft/…)")
    if not link.lower().startswith("http"):
        link = "https://" + link
    try:
        price = float(body.get("price") or 0)
    except (TypeError, ValueError):
        price = 0
    if not math.isfinite(price) or price <= 0 or price > 10_000_000:
        return _mini_err("Вкажіть ціну в гривнях")
    card = re.sub(r"[\s-]", "", str(body.get("card") or ""))
    if not re.fullmatch(r"\d{12,19}", card):
        return _mini_err("Вкажіть номер картки для виплати (цифри)")
    wallet = clean(body.get("wallet"), 80) or "—"
    if wallet != "—" and not is_valid_ton_wallet(wallet):
        return _mini_err("Некоректна Gram-адреса (або залиште порожнім)")
    open_cnt = db.execute("SELECT COUNT(*) c FROM nft_listings WHERE seller_id=? AND status IN ('awaiting_transfer','transfer_claimed')", (uid,)).fetchone()["c"]
    if open_cnt >= 5:
        return _mini_err("Забагато незавершених лотів. Дочекайтесь підтвердження.")
    ensure_user(SimpleNamespace(id=uid, username=u.get("username"), first_name=u.get("first_name") or ""))
    sr, tr = float_setting("stars_rate"), float_setting("ton_rate")
    cur = db.execute(
        """INSERT INTO nft_listings(seller_id,nft_link,description,price_uah,price_stars,price_ton,seller_card,
               seller_stars_user,seller_ton_wallet,status,created_at)
           VALUES(?,?,?,?,?,?,?,?,?,'awaiting_transfer',?)""",
        (uid, link, description, price, round(price / sr, 2) if sr > 0 else 0, round(price / tr, 3) if tr > 0 else 0,
         card, f"@{u['username']}" if u.get("username") else "—", wallet, now()))
    db.commit()
    return _web.json_response({"id": cur.lastrowid, "to": support_handle()})


async def _mini_h_nft_mine(request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    u = mini_check_init(body.get("init_data"))
    if not u:
        return _mini_err("Відкрийте застосунок через Telegram", 401)
    rows = db.execute("SELECT * FROM nft_listings WHERE seller_id=? ORDER BY id DESC LIMIT 20", (int(u["id"]),)).fetchall()
    items = []
    for r in rows:
        label, tone = MINI_LISTING_STATUS.get(r["status"], (r["status"], "wait"))
        items.append({"id": r["id"], "link": r["nft_link"], "description": r["description"] or "",
                      "p": float(r["price_uah"]), "s": label, "tone": tone,
                      "st": r["status"], "d": str(r["created_at"])[:16]})
    return _web.json_response({"items": items, "to": support_handle()}, headers={"Cache-Control": "no-store"})


def mini_listing_admin_kb(listing_id):
    b = InlineKeyboardBuilder()
    b.row(kb_button("✅ Підтвердити отримання", style="success", callback_data=f"nftl:confirm:{listing_id}"))
    b.row(kb_button("❌ Відхилити", style="danger", callback_data=f"nftl:reject:{listing_id}"))
    return b.as_markup()


async def _mini_h_nft_sent(request):
    try:
        body = await request.json()
    except Exception:
        return _mini_err("Некоректний запит")
    u = mini_check_init(body.get("init_data"))
    if not u:
        return _mini_err("Відкрийте застосунок через Telegram", 401)
    try:
        listing = get_listing(int(body.get("id") or 0))
    except (TypeError, ValueError):
        listing = None
    if not listing or listing["seller_id"] != int(u["id"]) or listing["status"] != "awaiting_transfer":
        return _mini_err("Лот недоступний")
    db.execute("UPDATE nft_listings SET status='transfer_claimed' WHERE id=?", (listing["id"],))
    db.commit()
    await notify_admins(
        listing_staff_text(listing, "📥 <b>Продавець передав NFT (Mini App) — перевірте та підтвердіть</b>"),
        mini_listing_admin_kb(listing["id"]))
    return _web.json_response({"ok": True})


@dp.callback_query(F.data.startswith("nftl:reject:"))
async def mini_nft_listing_reject(call: CallbackQuery):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    listing_id = int(call.data.rsplit(":", 1)[1])
    cur = db.execute("UPDATE nft_listings SET status='rejected' WHERE id=? AND status IN ('transfer_claimed','awaiting_transfer')", (listing_id,))
    db.commit()
    if cur.rowcount != 1:
        await call.answer("Лот вже оброблено.", show_alert=True)
        return
    await call.answer("Відхилено.")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await call.message.answer(f"❌ Лот #{listing_id} відхилено.")
    listing = get_listing(listing_id)
    await user_send(listing["seller_id"], f"❌ Лот #{listing_id} відхилено: NFT не отримано або не пройшло перевірку. Зверніться в підтримку.")


# ------------------------------------------------------ заробіток, баланс, вивід

def mini_earn_state(uid):
    invited = referral_invited_count(uid)
    buyers = referral_report(uid)[1]
    goal = max(1, int(mini_get("ref_goal")))
    reward = max(1, int(mini_get("ref_reward")))
    need_pct = float(mini_get("ref_min_pct"))
    rounds = db.execute("SELECT COUNT(*) c FROM mini_ref_claims WHERE user_id=?", (uid,)).fetchone()["c"]
    have = max(0, invited - goal * rounds)
    pct = round(buyers * 100.0 / invited, 1) if invited else 0.0
    enough = have >= goal
    quality = invited > 0 and buyers * 100.0 >= need_pct * invited
    return {"invited": invited, "buyers": buyers, "pct": pct, "goal": goal, "reward": reward, "min_pct": need_pct,
            "rounds": rounds, "have": min(have, goal), "enough": enough, "quality": quality,
            "can_claim": bool(enough and quality)}


async def _mini_h_earn(request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    u = mini_check_init(body.get("init_data"))
    if not u:
        return _mini_err("Відкрийте застосунок через Telegram", 401)
    uid = int(u["id"])
    ensure_user(SimpleNamespace(id=uid, username=u.get("username"), first_name=u.get("first_name") or ""))
    if not _mini_bot_username["v"]:
        try:
            _mini_bot_username["v"] = (await bot.get_me()).username or ""
        except Exception:
            pass
    uname = mini_get("bot_user") or _mini_bot_username["v"]
    st = mini_earn_state(uid)
    usr = user_row(uid)
    st.update({
        "link": f"https://t.me/{uname}?start=ref_{uid}" if uname else "",
        "balance": int(usr["balance_stars"] or 0),
        "commission_pct": referral_percent(),
        "commission": referral_available_stars(uid),
        "min_withdraw": int(float(setting("min_withdraw") or 50)),
    })
    return _web.json_response(st, headers={"Cache-Control": "no-store"})


async def _mini_h_earn_claim(request):
    try:
        body = await request.json()
    except Exception:
        return _mini_err("Некоректний запит")
    u = mini_check_init(body.get("init_data"))
    if not u:
        return _mini_err("Відкрийте застосунок через Telegram", 401)
    uid = int(u["id"])
    st = mini_earn_state(uid)
    if not st["enough"]:
        return _mini_err(f"Потрібно запросити ще {st['goal'] - st['have']} друзів")
    if not st["quality"]:
        return _mini_err(f"Потрібно, щоб хоча б {st['min_pct']:g}% запрошених купили щось у магазині (зараз {st['pct']:g}%)")
    db.execute("BEGIN IMMEDIATE")
    try:
        again = db.execute("SELECT COUNT(*) c FROM mini_ref_claims WHERE user_id=?", (uid,)).fetchone()["c"]
        if again != st["rounds"]:
            db.rollback()
            return _mini_err("Нагороду вже отримано")
        db.execute("INSERT INTO mini_ref_claims(user_id,reward,created_at) VALUES(?,?,?)", (uid, st["reward"], now()))
        db.execute("UPDATE users SET balance_stars=balance_stars+? WHERE id=?", (st["reward"], uid))
        db.commit()
    except Exception:
        db.rollback()
        raise
    usr = user_row(uid)
    await notify_admins(f"🎁 <b>Нагорода за запрошення</b>\n👤 @{esc(usr['username'] or 'без_username')} · <code>{uid}</code>\n"
                        f"Запрошено: {st['invited']}, купили: {st['buyers']} ({st['pct']:g}%)\n⭐ Нараховано: <b>{st['reward']}</b>")
    return _web.json_response({"ok": True, "reward": st["reward"], "balance": int(usr["balance_stars"] or 0)})


async def _mini_h_withdraw(request):
    try:
        body = await request.json()
    except Exception:
        return _mini_err("Некоректний запит")
    u = mini_check_init(body.get("init_data"))
    if not u:
        return _mini_err("Відкрийте застосунок через Telegram", 401)
    uid = int(u["id"])
    try:
        amount = int(body.get("amount") or 0)
    except (TypeError, ValueError):
        return _mini_err("Введіть ціле число")
    minimum = int(float(setting("min_withdraw") or 50))
    if amount < minimum:
        return _mini_err(f"Мінімальна сума для виводу — {minimum} Stars")
    ensure_user(SimpleNamespace(id=uid, username=u.get("username"), first_name=u.get("first_name") or ""))
    db.execute("BEGIN IMMEDIATE")
    try:
        debit = db.execute("UPDATE users SET balance_stars=balance_stars-? WHERE id=? AND balance_stars>=?", (amount, uid, amount))
        if debit.rowcount != 1:
            db.rollback()
            return _mini_err("Недостатньо коштів на балансі")
        cur = db.execute(
            """INSERT INTO orders(user_id,order_type,quantity,amount,status,created_at,withdrawal_source,withdrawal_reserved)
               VALUES(?, 'withdraw_stars', ?, 0, 'waiting_review', ?, 'main', 1)""", (uid, str(amount), now()))
        oid = cur.lastrowid
        db.commit()
    except Exception:
        db.rollback()
        raise
    await notify_admins(
        f"📤 <b>Запит на вивід #{oid}</b> (Mini App)\n👤 @{esc(u.get('username') or 'без_username')}\n🆔 <code>{uid}</code>\n⭐ Кількість: <b>{amount}</b>",
        admin_order_kb(oid))
    return _web.json_response({"ok": True, "order_id": oid, "balance": int(user_row(uid)["balance_stars"] or 0)})


async def _mini_h_index(request):
    if not MINI_HTML_PATH.exists():
        return _web.Response(status=404, text="index.html не знайдено поруч із ботом")
    return _web.Response(
        body=MINI_HTML_PATH.read_bytes(),
        content_type="text/html", charset="utf-8",
        headers={"Cache-Control": "no-store"},
    )


async def _mini_h_access(request):
    user = mini_check_init(request.query.get("init_data", ""))
    if not user:
        return _mini_err("Відкрийте застосунок через Telegram", 401)
    uid = int(user["id"])
    if tech_blocks(uid):
        return _web.json_response({"tech": {"text": tech_state()[1]}, "allowed": False,
                                   "subscribed": True, "channels": [], "review": None},
                                  headers={"Cache-Control": "no-store"})
    channels = []
    subscribed = await user_has_required_subscriptions(uid)
    for channel in required_channels():
        channels.append({
            "title": str(channel["title"]),
            "url": str(channel["invite_url"]),
        })
    ensure_required_review_rows(uid)
    pending = db.execute(
        """SELECT r.order_id,r.status,r.rating,o.order_type,o.quantity,o.amount
           FROM customer_reviews r JOIN orders o ON o.id=r.order_id
           WHERE r.user_id=? AND r.status IN ('waiting_rating','waiting_comment')
           ORDER BY r.created_at,r.order_id LIMIT 1""",
        (uid,),
    ).fetchone()
    return _web.json_response({
        "subscribed": bool(subscribed),
        "channels": channels,
        "review": ({
            "order_id": int(pending["order_id"]),
            "status": str(pending["status"]),
            "rating": int(pending["rating"] or 0),
            "item": review_purchase_line(pending),
        } if pending else None),
        "allowed": bool(subscribed and not pending),
    }, headers={"Cache-Control": "no-store"})


async def _mini_h_review_submit(request):
    user = mini_check_init(request.headers.get("X-Telegram-Init-Data", ""))
    if not user:
        return _mini_err("Відкрийте застосунок через Telegram", 401)
    uid = int(user["id"])
    if is_owner(uid):
        return await handler(request)
    if not await user_has_required_subscriptions(uid):
        return _mini_err("Спочатку підпишіться на всі обов’язкові канали.")
    ensure_required_review_rows(uid)
    review = db.execute(
        """SELECT * FROM customer_reviews WHERE user_id=?
           AND status IN ('waiting_rating','waiting_comment')
           ORDER BY created_at,order_id LIMIT 1""",
        (uid,),
    ).fetchone()
    if not review:
        return _mini_err("Немає незавершеного відгуку.")
    try:
        data = await request.post()
        rating = int(data.get("rating") or 0)
        comment = str(data.get("comment") or "").strip()
        photo = data.get("photo")
    except Exception:
        return _mini_err("Не вдалося прочитати відгук.")
    if not 1 <= rating <= 5:
        return _mini_err("Оберіть оцінку від 1 до 5.")
    if len(comment) < 3 or len(comment) > 500:
        return _mini_err("Коментар має містити від 3 до 500 символів.")
    if not photo or not getattr(photo, "file", None):
        return _mini_err("Додайте фото або скриншот покупки.")
    image = photo.file.read(8 * 1024 * 1024 + 1)
    content_type = str(getattr(photo, "content_type", "") or "")
    if not image or len(image) > 8 * 1024 * 1024 or not content_type.startswith("image/"):
        return _mini_err("Фото має бути зображенням до 8 МБ.")
    try:
        from aiogram.types import BufferedInputFile
        target = next(iter(sorted(ADMIN_IDS)), uid)
        sent = await bot.send_photo(
            target,
            BufferedInputFile(image, filename="review.jpg"),
            caption=f"📷 Фото до відгуку клієнта <code>{uid}</code>, замовлення #{review['order_id']}",
        )
        photo_id = sent.photo[-1].file_id
        cursor = db.execute(
            """UPDATE customer_reviews
               SET rating=?,comment=?,comment_html=?,screenshot_file_id=?,
                   screenshot_type='photo',status='pending_moderation'
               WHERE order_id=? AND user_id=?
                 AND status IN ('waiting_rating','waiting_comment')""",
            (rating, comment, esc(comment), photo_id, review["order_id"], uid),
        )
        db.commit()
        if cursor.rowcount != 1:
            return _mini_err("Цей запит на відгук уже оброблено.")
        await send_review_moderation_notice(int(review["order_id"]))
        await notify_review_submitted(uid)
        return _web.json_response({"ok": True})
    except Exception as exc:
        print(f"Mini App review submit failed for {uid}: {exc}", flush=True)
        return _mini_err("Не вдалося надіслати відгук. Спробуйте ще раз.", 500)


async def _mini_h_config(request):
    owner_user = mini_check_init(request.query.get("init_data", ""))
    is_owner_user = bool(owner_user and is_owner(int(owner_user["id"])))
    if not _mini_bot_username["v"]:
        try:
            _mini_bot_username["v"] = (await bot.get_me()).username or ""
        except Exception:
            pass
    ui = mini_ui()
    ver = _mini_row("logo_v") or "0"
    return _web.json_response(
        {
            "ui": ui,
            "bot": ui["bot_user"] or _mini_bot_username["v"],
            "support": str(setting("support") or "").strip(),
            "logo": f"/logo?v={ver}" if mini_has_logo() else "",
            "orders": True,
            "marathon_on": setting("marathon_on") != "0",
            "casino_on": casino.get_cfg(db)["enabled"],
            "is_owner": is_owner_user,
        },
        headers={"Cache-Control": "no-store"},
    )


async def _mini_h_catalog(request):
    data = mini_catalog()
    user = mini_check_init(request.query.get("init_data", ""))
    data["is_owner"] = bool(user and is_owner(int(user["id"])))
    return _web.json_response(data, headers={"Cache-Control": "no-store"})


async def _mini_h_nft_admin_remove(request):
    try:
        body = await request.json()
    except Exception:
        return _mini_err("Некоректний запит")
    user = mini_check_init(body.get("init_data"))
    if not user or not is_owner(int(user["id"])):
        return _mini_err("Немає доступу.", 403)
    try:
        listing_id = int(body.get("id") or 0)
    except (TypeError, ValueError):
        return _mini_err("Некоректний номер лота")
    listing = get_listing(listing_id)
    if not listing or listing["status"] != "active":
        return _mini_err("Лот вже не активний або не знайдений")
    cursor = db.execute(
        "UPDATE nft_listings SET status='return_requested' WHERE id=? AND status='active'",
        (listing_id,),
    )
    db.commit()
    if cursor.rowcount != 1:
        return _mini_err("Лот вже не активний")
    try:
        await user_send(
            listing["seller_id"],
            f"↩️ <b>Лот #{listing_id}</b> знято з маркету адміністратором. NFT буде повернено вам.",
            reply_markup=menu_button_kb(),
        )
    except Exception as exc:
        print(f"Unable to notify NFT seller {listing['seller_id']}: {exc}", flush=True)
    return _web.json_response({"ok": True, "id": listing_id})



# ===== Spanix referral marathon =====
MARATHON_FMT = "%Y-%m-%d %H:%M:%S"
MARATHON_DEFAULT_PRIZES = [75, 50, 25]


def _marathon_dt(value):
    value = str(value or "").strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            pass
    return None


def _marathon_nick(name):
    name = " ".join(str(name or "").split())[:20]
    return name or "Користувач"


def marathon_cfg():
    start = setting("marathon_start")
    if not _marathon_dt(start):
        start = now()
        set_setting("marathon_start", start)
    end = setting("marathon_end")
    if not _marathon_dt(end):
        end = (_marathon_dt(start) + timedelta(days=7)).strftime(MARATHON_FMT)
        set_setting("marathon_end", end)
    try:
        prizes = [max(0, int(x)) for x in json.loads(setting("marathon_prizes") or "[]")][:30]
    except Exception:
        prizes = []
    if not prizes:
        prizes = list(MARATHON_DEFAULT_PRIZES)
    try:
        result = json.loads(setting("marathon_result") or "null")
    except Exception:
        result = None
    try:
        days = int(setting("marathon_days") or 7)
    except (TypeError, ValueError):
        days = 7
    days = min(90, max(1, days))
    start_dt = _marathon_dt(start)
    end_dt = _marathon_dt(end)
    # Recover invalid legacy date settings without touching user balances or records.
    if not start_dt:
        start_dt = datetime.now().replace(microsecond=0)
        start = start_dt.strftime(MARATHON_FMT)
        set_setting("marathon_start", start)
    if not end_dt or end_dt <= start_dt:
        end_dt = start_dt + timedelta(days=days)
        end = end_dt.strftime(MARATHON_FMT)
        set_setting("marathon_end", end)
    return {
        "on": setting("marathon_on") != "0",
        "title": (setting("marathon_title") or "Реферальний марафон").strip()[:60],
        "start": start_dt.strftime(MARATHON_FMT),
        "end": end_dt.strftime(MARATHON_FMT),
        "prizes": prizes,
        "days": days,
        "finished": setting("marathon_finished") == "1",
        "result": result,
    }


def marathon_board(start, end, limit=20):
    rows = db.execute(
        """SELECT r.id AS uid, r.first_name AS first_name, COUNT(*) AS c, MAX(u.registered_at) AS last_at
           FROM users u JOIN users r ON r.id = u.referrer_id
           WHERE u.registered_at >= ? AND u.registered_at < ? AND u.id != r.id
           GROUP BY r.id ORDER BY c DESC, last_at ASC LIMIT ?""",
        (start, end, int(limit)),
    ).fetchall()
    return [
        {"uid": int(row["uid"]), "nick": _marathon_nick(row["first_name"]), "invites": int(row["c"])}
        for row in rows
    ]


async def marathon_finalize(force=False):
    cfg = marathon_cfg()
    if cfg["finished"]:
        return cfg
    end_dt = _marathon_dt(cfg["end"])
    if datetime.now() < end_dt:
        if not force:
            return cfg
        cfg["end"] = now()
        set_setting("marathon_end", cfg["end"])
    board = marathon_board(cfg["start"], cfg["end"], len(cfg["prizes"]))
    winners = [
        {"place": i + 1, **row, "prize": cfg["prizes"][i]}
        for i, row in enumerate(board)
    ]
    set_setting("marathon_result", json.dumps(winners, ensure_ascii=False))
    set_setting("marathon_finished", "1")
    for winner in winners:
        if winner["prize"] > 0:
            db.execute(
                "UPDATE users SET balance_stars = COALESCE(balance_stars,0) + ? WHERE id=?",
                (winner["prize"], winner["uid"]),
            )
    db.commit()
    for winner in winners:
        try:
            await user_send(
                winner["uid"],
                f"🏆 <b>Марафон «{esc(cfg['title'])}» завершено!</b>\n\n"
                f"Ти посів(ла) <b>{winner['place']} місце</b> — запрошено: <b>{winner['invites']}</b>.\n"
                f"Приз <b>{winner['prize']} ⭐</b> вже на твоєму балансі.",
            )
        except Exception as exc:
            print(f"Unable to notify marathon winner {winner['uid']}: {exc}", flush=True)
    return marathon_cfg()


async def _mini_h_marathon(request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    user = mini_check_init(body.get("init_data"))
    if not user:
        return _mini_err("Відкрийте застосунок через Telegram", 401)
    uid = int(user["id"])
    ensure_user(SimpleNamespace(
        id=uid, username=user.get("username"), first_name=user.get("first_name") or ""
    ))
    cfg = marathon_cfg()
    if cfg["on"] and not cfg["finished"]:
        cfg = await marathon_finalize()
    if not _mini_bot_username["v"]:
        try:
            _mini_bot_username["v"] = (await bot.get_me()).username or ""
        except Exception:
            pass
    start_dt = _marathon_dt(cfg["start"])
    end_dt = _marathon_dt(cfg["end"])
    current = datetime.now()
    if not cfg["on"]:
        status = "off"
    elif cfg["finished"]:
        status = "finished"
    elif current < start_dt:
        status = "soon"
    else:
        status = "active"
    full = marathon_board(cfg["start"], cfg["end"], 1000)
    shown = max(10, len(cfg["prizes"]))
    board = []
    for i, row in enumerate(full[:shown]):
        board.append({
            "place": i + 1,
            "nick": row["nick"],
            "invites": row["invites"],
            "prize": cfg["prizes"][i] if i < len(cfg["prizes"]) else 0,
            "me": row["uid"] == uid,
        })
    mine = next((row for row in full if row["uid"] == uid), None)
    my_place = (full.index(mine) + 1) if mine else 0
    return _web.json_response({
        "on": cfg["on"],
        "status": status,
        "title": cfg["title"],
        "prizes": cfg["prizes"],
        "start": cfg["start"],
        "end": cfg["end"],
        "ends_in": max(0, int((end_dt - current).total_seconds())),
        "starts_in": max(0, int((start_dt - current).total_seconds())),
        "board": board,
        "result": cfg["result"] if cfg["finished"] else None,
        "me": {"invites": mine["invites"] if mine else 0, "place": my_place},
        "link": (
            f"https://t.me/{_mini_bot_username['v']}?start=ref_{uid}"
            if _mini_bot_username["v"] else ""
        ),
    }, headers={"Cache-Control": "no-store"})


async def _marathon_admin(action, body):
    cfg = marathon_cfg()
    if action == "marathon_save":
        set_setting("marathon_on", "1" if body.get("on") else "0")
        title = " ".join(str(body.get("title") or "").split())[:60]
        if title:
            set_setting("marathon_title", title)
        if not cfg["finished"]:
            start = _marathon_dt(body.get("start"))
            end = _marathon_dt(body.get("end"))
            if not start or not end:
                return _mini_err("Вкажи правильні дати початку та підсумків.")
            if end <= start:
                return _mini_err("Дата підсумків має бути пізніше за початок.")
            try:
                prizes = [max(0, int(x)) for x in (body.get("prizes") or [])][:30]
            except (TypeError, ValueError):
                return _mini_err("Призи мають бути числами.")
            if not prizes:
                return _mini_err("Додай хоча б одне призове місце.")
            try:
                days = min(90, max(1, int(body.get("days") or cfg.get("days") or 7)))
            except (TypeError, ValueError):
                return _mini_err("Тривалість марафону має бути від 1 до 90 днів.")
            set_setting("marathon_days", str(days))
            set_setting("marathon_start", start.strftime(MARATHON_FMT))
            set_setting("marathon_end", end.strftime(MARATHON_FMT))
            set_setting("marathon_prizes", json.dumps(prizes))
    elif action == "marathon_new":
        try:
            days = min(90, max(1, int(body.get("days") or 7)))
        except (TypeError, ValueError):
            days = 7
        set_setting("marathon_days", str(days))
        start = datetime.now().replace(microsecond=0)
        set_setting("marathon_start", start.strftime(MARATHON_FMT))
        set_setting("marathon_end", (start + timedelta(days=days)).strftime(MARATHON_FMT))
        set_setting("marathon_finished", "0")
        set_setting("marathon_result", "")
        set_setting("marathon_on", "1")
    elif action == "marathon_finish":
        await marathon_finalize(force=True)
    cfg = marathon_cfg()
    return _web.json_response({
        "ok": True,
        "cfg": cfg,
        "board": marathon_board(cfg["start"], cfg["end"], 30),
        "now": now(),
    })


async def _mini_h_admin(request):
    try:
        body = await request.json()
    except Exception:
        return _mini_err("Некоректний запит")
    user = mini_check_init(body.get("init_data"))
    if not user:
        return _mini_err("Відкрийте застосунок через Telegram", 401)
    uid = int(user["id"])
    if not is_owner(uid):
        return _mini_err("Адмін-панель доступна лише власнику.", 403)
    action = str(body.get("action") or "dashboard")
    if action.startswith("marathon_"):
        return await _marathon_admin(action, body)
    if action == "dashboard":
        period = str(body.get("period") or "30d")
        current = datetime.now()
        if period == "today":
            start_dt = current.replace(hour=0, minute=0, second=0, microsecond=0)
        elif period in {"7d", "30d", "90d"}:
            start_dt = current - timedelta(days=int(period[:-1]))
        elif period == "all":
            start_dt = None
        else:
            period = "30d"
            start_dt = current - timedelta(days=30)
        start_text = start_dt.strftime("%Y-%m-%d %H:%M:%S") if start_dt else None
        where_period = " AND created_at>=?" if start_text else ""
        args_period = (start_text,) if start_text else ()
        completed_rows = db.execute(
            "SELECT * FROM orders WHERE status='completed' AND order_type!='withdraw_stars'" + where_period + " ORDER BY id",
            args_period,
        ).fetchall()
        revenue = costs = 0.0
        service_totals = {}
        for order in completed_rows:
            order_revenue = float(order["amount"] or 0)
            if order["cost_amount"] is not None:
                order_cost = float(order["cost_amount"] or 0)
            else:
                item = None
                if order["item_id"]:
                    item = db.execute("SELECT * FROM catalog_items WHERE id=?", (order["item_id"],)).fetchone()
                order_cost = calculate_order_cost(order["order_type"], order["quantity"], order["amount"], item)
            revenue += order_revenue
            costs += order_cost
            if order["order_type"] == "coder":
                try:
                    details = json.loads(order["delivery_data"] or "{}")
                except (TypeError, ValueError):
                    details = {}
                service_type = details.get("type")
                if service_type == "standoff_boost":
                    service_title = "Буст Standoff 2"
                elif service_type == "spanix_design":
                    service_title = "Дизайн та монтаж"
                else:
                    service_title = "Інші послуги"
                bucket = service_totals.setdefault(service_title, {"title": service_title, "revenue": 0.0, "costs": 0.0, "profit": 0.0, "orders": 0})
                bucket["revenue"] += order_revenue
                bucket["costs"] += order_cost
                bucket["profit"] += order_revenue - order_cost
                bucket["orders"] += 1
        total_orders = int(db.execute("SELECT COUNT(*) c FROM orders WHERE 1=1" + where_period, args_period).fetchone()["c"])
        completed_orders = len(completed_rows)
        pending_orders = int(db.execute("SELECT COUNT(*) c FROM orders WHERE status IN ('waiting_payment','waiting_review')").fetchone()["c"])
        total_users = int(db.execute("SELECT COUNT(*) c FROM users").fetchone()["c"])
        pending_requests = int(db.execute("SELECT COUNT(*) c FROM mini_requests WHERE COALESCE(reply,'')=''").fetchone()["c"])
        item_columns = {r["name"] for r in db.execute("PRAGMA table_info(catalog_items)").fetchall()}
        items = []
        for kind in ("nft", "tg_number", "coder"):
            for row in catalog_items(kind, only_active=False):
                items.append({"id": int(row["id"]), "kind": kind, "title": row["title"],
                    "description": row["description"] or "", "price": float(row["price"] or 0),
                    "cost_price": float(row["cost_price"] or 0) if "cost_price" in item_columns else 0,
                    "active": bool(row["active"]), "stock": row["stock"] if "stock" in item_columns else None})
        orders = []
        order_sql = "SELECT id,user_id,order_type,quantity,amount,status,created_at,delivery_data FROM orders WHERE 1=1" + where_period + " ORDER BY id DESC LIMIT 40"
        for row in db.execute(order_sql, args_period).fetchall():
            orders.append({"id": int(row["id"]), "user_id": int(row["user_id"]),
                "type": order_type_title(row), "quantity": str(row["quantity"]),
                "amount": float(row["amount"] or 0), "status": str(row["status"] or ""),
                "created_at": str(row["created_at"] or "")})
        category_keys = ("catalog_stars_enabled","catalog_ton_enabled","catalog_premium_enabled","catalog_nft_enabled","catalog_tg_enabled","catalog_coder_enabled","catalog_design_enabled","catalog_boost_enabled")
        keys = ("stars_rate","ton_rate","ton_buy_rate","ton_payment_rate","usdt_rate",
            "stars_cost_rate","ton_cost_rate","premium_margin_1","premium_margin_other",
            "min_withdraw","referral_percent","support","reviews_url","nft_fee","nft_return_fee",
            "premium_price_1","premium_price_3","premium_price_6","premium_price_12",
            "bank_private","bank_mono","bank_pumb","bank_alliance","bank_abank","tech_on","tech_text") + category_keys
        labels = {"today":"сьогодні","7d":"останні 7 днів","30d":"останні 30 днів","90d":"останні 90 днів","all":"за весь час"}
        return _web.json_response({"stats":{"users":total_users,"orders":total_orders,
            "completed_orders":completed_orders,"pending_orders":pending_orders,
            "revenue":round(revenue,2),"costs":round(costs,2),"profit":round(revenue-costs,2),
            "pending_requests":pending_requests,"period_label":labels.get(period,period),
            "service_breakdown":[{**v,"revenue":round(v["revenue"],2),"costs":round(v["costs"],2),"profit":round(v["profit"],2)} for v in service_totals.values()]},
            "settings":{key:setting(key) for key in keys},"items":items,"orders_list":orders,
            "stars_sell_list":[{
                "id":int(x["id"]),"ticket_id":int(x["ticket_id"]),"user_id":int(x["user_id"]),
                "username":x["username"] or "без username","sent":int(x["stars_sent"]),
                "received":int(x["stars_received"]),"payout":float(x["payout_uah"]),
                "status":x["status"],"created_at":str(x["created_at"] or "")[:16]
            } for x in db.execute(
                """SELECT s.*,u.username FROM stars_sell_requests s
                   LEFT JOIN users u ON u.id=s.user_id ORDER BY s.id DESC LIMIT 50"""
            ).fetchall()],
            "stars_sell_reviews":[{
                "ticket_id":int(x["ticket_id"]),"user_id":int(x["user_id"]),
                "rating":int(x["rating"]),"comment":str(x["comment"] or "")[:500]
            } for x in db.execute(
                """SELECT r.*,s.ticket_id FROM stars_sell_reviews r
                   JOIN stars_sell_requests s ON s.id=r.request_id
                   ORDER BY r.id DESC LIMIT 30"""
            ).fetchall()]},
            headers={"Cache-Control":"no-store"})
    if action == "reset_purchase_data":
        # Keep customer_reviews and settings.review_next_number intact.
        # Do not reset sqlite_sequence: future order IDs must not collide with retained reviews.
        try:
            db.execute("BEGIN IMMEDIATE")
            invoices = int(db.execute("SELECT COUNT(*) FROM payment_invoices").fetchone()[0])
            receipts = int(db.execute("SELECT COUNT(*) FROM receipt_archive").fetchone()[0])
            orders_count = int(db.execute("SELECT COUNT(*) FROM orders").fetchone()[0])
            db.execute("DELETE FROM payment_invoices")
            db.execute("DELETE FROM receipt_archive")
            db.execute("DELETE FROM orders")
            db.commit()
        except Exception:
            db.rollback()
            raise
        return _web.json_response({
            "ok": True,
            "deleted": {"orders": orders_count, "receipts": receipts, "invoices": invoices},
            "reviews_preserved": True,
            "review_sequence_preserved": True
        })
    if action == "save_settings":
        values = body.get("values")
        if not isinstance(values, dict):
            return _mini_err("Немає параметрів для збереження.")
        allowed = {"stars_rate","ton_rate","ton_buy_rate","ton_payment_rate","usdt_rate",
            "stars_cost_rate","ton_cost_rate","premium_margin_1","premium_margin_other",
            "min_withdraw","referral_percent","support","reviews_url","nft_fee","nft_return_fee",
            "premium_price_1","premium_price_3","premium_price_6","premium_price_12",
            "bank_private","bank_mono","bank_pumb","bank_alliance","bank_abank",
            "catalog_stars_enabled","catalog_ton_enabled","catalog_premium_enabled","catalog_nft_enabled","catalog_tg_enabled","catalog_coder_enabled","catalog_design_enabled","catalog_boost_enabled"}
        text_keys = {"support","reviews_url","bank_private","bank_mono","bank_pumb","bank_alliance","bank_abank"}
        if "tech_on" in values:
            set_setting("tech_on", "1" if str(values["tech_on"]).strip() == "1" else "0")
        if "tech_text" in values:
            set_setting("tech_text", str(values["tech_text"] or "").strip()[:1000])
        for key, raw in values.items():
            if key not in allowed:
                continue
            value = str(raw or "").strip()
            if len(value) > 1000:
                return _mini_err(f"Значення «{key}» задовге.")
            if key.startswith("catalog_"):
                if value not in {"0","1"}:
                    return _mini_err("Для доступності категорії використовуйте 0 або 1.")
            elif key not in text_keys:
                try:
                    number = float(value)
                    if not math.isfinite(number) or number < 0:
                        raise ValueError()
                except (TypeError, ValueError):
                    return _mini_err(f"Некоректне числове значення: {key}.")
            set_setting(key, value)
        return _web.json_response({"ok":True})
    if action == "item_save":
        kind = str(body.get("kind") or "")
        title = str(body.get("title") or "").strip()[:120]
        description = str(body.get("description") or "").strip()[:1000]
        try:
            price = float(body.get("price"))
            cost_price = float(body.get("cost_price") or 0)
            item_id = int(body.get("id") or 0)
            stock = max(0, int(body.get("stock") or 0))
        except (TypeError, ValueError):
            return _mini_err("Перевір ціну, собівартість, залишок і номер товару.")
        if kind not in {"nft","tg_number","coder"} or not title or not math.isfinite(price) or price < 0 or not math.isfinite(cost_price) or cost_price < 0:
            return _mini_err("Перевір тип, назву, ціну та собівартість товару.")
        if item_id:
            existing = db.execute("SELECT id FROM catalog_items WHERE id=? AND kind=?", (item_id,kind)).fetchone()
            if not existing:
                return _mini_err("Товар не знайдено.")
            db.execute("UPDATE catalog_items SET title=?,description=?,price=?,cost_price=?,stock=? WHERE id=? AND kind=?",
                (title,description,price,cost_price,stock,item_id,kind))
        else:
            db.execute("INSERT INTO catalog_items(kind,title,description,price,cost_price,active,created_at,stock) VALUES(?,?,?,?,?,1,?,?)",
                (kind,title,description,price,cost_price,now(),stock))
        db.commit()
        return _web.json_response({"ok":True})
    if action == "item_toggle":
        try:
            item_id = int(body.get("id") or 0)
        except (TypeError, ValueError):
            return _mini_err("Некоректний товар.")
        row = db.execute("SELECT active FROM catalog_items WHERE id=?", (item_id,)).fetchone()
        if not row:
            return _mini_err("Товар не знайдено.")
        db.execute("UPDATE catalog_items SET active=? WHERE id=?", (0 if row["active"] else 1,item_id))
        db.commit()
        return _web.json_response({"ok":True})
    if action == "stars_sell_status":
        try:
            ticket_id = int(body.get("id") or 0)
        except (TypeError, ValueError):
            return _mini_err("Некоректна заявка.")
        status = str(body.get("status") or "")
        if not await stars_sell_set_status(ticket_id, status, uid):
            return _mini_err("Статус уже змінено або перехід недоступний.")
        return _web.json_response({"ok": True})
    if action == "order_status":
        try:
            order_id = int(body.get("id") or 0)
        except (TypeError, ValueError):
            return _mini_err("Некоректне замовлення.")
        status = str(body.get("status") or "")
        labels = {"completed":"виконано","cancelled":"скасовано","rejected":"відхилено"}
        if status not in labels:
            return _mini_err("Невідомий статус.")
        row = db.execute("SELECT user_id FROM orders WHERE id=?", (order_id,)).fetchone()
        if not row:
            return _mini_err("Замовлення не знайдено.")
        db.execute("UPDATE orders SET status=? WHERE id=?", (status,order_id))
        db.commit()
        await user_send(int(row["user_id"]), f"📦 Статус замовлення #{order_id} змінено: {labels[status]}.")
        return _web.json_response({"ok":True})
    return _mini_err("Невідома дія адміністратора.")


async def _mini_h_logo(request):
    if not mini_has_logo():
        return _web.Response(status=404)
    data = MINI_LOGO_PATH.read_bytes()
    return _web.Response(body=data, content_type=_mini_image_kind(data) or "image/jpeg",
                         headers={"Cache-Control": "public, max-age=300"})


@_web.middleware
async def mini_access_middleware(request, handler):
    # Public boot/access endpoints and the gated review form remain reachable.
    if not request.path.startswith("/api/") or request.path in {
        "/api/config", "/api/access", "/api/reviews", "/api/review/submit"
    }:
        return await handler(request)
    init_data = request.query.get("init_data", "") or request.headers.get("X-Telegram-Init-Data", "")
    if request.method == "POST":
        try:
            if request.content_type == "application/json":
                body = await request.json()
                init_data = body.get("init_data") or init_data
            elif request.content_type.startswith(("multipart/", "application/x-www-form-urlencoded")):
                fields = await request.post()
                init_data = fields.get("init_data") or init_data
        except Exception:
            pass
    user = mini_check_init(init_data)
    if not user:
        return _mini_err("Відкрийте застосунок через Telegram", 401)
    uid = int(user["id"])
    if tech_blocks(uid):
        return _web.json_response({"error": tech_state()[1], "tech": 1}, status=503,
                                  headers={"Cache-Control": "no-store"})
    if not await user_has_required_subscriptions(uid):
        return _mini_err("Для користування застосунком підпишіться на всі обов’язкові канали.", 403)
    ensure_required_review_rows(uid)
    pending = db.execute(
        """SELECT 1 FROM customer_reviews
           WHERE user_id=? AND status IN ('waiting_rating','waiting_comment')
           LIMIT 1""",
        (uid,),
    ).fetchone()
    if pending:
        return _mini_err("Щоб продовжити, спочатку залиште обов’язковий відгук.", 403)
    return await handler(request)


async def start_miniapp_server():
    if os.getenv("MINIAPP_ENABLED", "1") == "0":
        return None
    app = _web.Application(client_max_size=12 * 1024 * 1024, middlewares=[mini_access_middleware])
    app.router.add_get("/", _mini_h_index)
    app.router.add_get("/index.html", _mini_h_index)
    app.router.add_get("/games", _mini_h_index)
    app.router.add_get("/api/access", _mini_h_access)
    app.router.add_post("/api/review/submit", _mini_h_review_submit)
    app.router.add_get("/api/config", _mini_h_config)
    app.router.add_get("/api/catalog", _mini_h_catalog)
    app.router.add_post("/api/admin", _mini_h_admin)
    app.router.add_post("/api/marathon", _mini_h_marathon)
    app.router.add_get("/logo", _mini_h_logo)
    app.router.add_post("/api/order", _mini_h_order)
    app.router.add_post("/api/profile", _mini_h_profile)
    app.router.add_post("/api/nft/sell", _mini_h_nft_sell)
    app.router.add_post("/api/nft/admin/remove", _mini_h_nft_admin_remove)
    app.router.add_post("/api/nft/mine", _mini_h_nft_mine)
    app.router.add_post("/api/nft/sent", _mini_h_nft_sent)
    app.router.add_post("/api/earn", _mini_h_earn)
    app.router.add_post("/api/earn/claim", _mini_h_earn_claim)

    app.router.add_post("/api/dice/state", _mini_h_dice_state)
    app.router.add_post("/api/dice/claim", _mini_h_dice_claim)
    app.router.add_post("/api/dice/spin", _mini_h_dice_spin)
    app.router.add_post("/api/dice/test-redeem", _mini_h_dice_test_redeem)
    app.router.add_post("/api/bonus/redeem", _mini_h_bonus_redeem)
    app.router.add_post("/api/withdraw", _mini_h_withdraw)
    app.router.add_post("/api/casino/{action}", _casino_h)
    app.router.add_get("/casino_skin/{sid}", _casino_skin_h)
    app.router.add_post("/api/request", _mini_h_request)
    app.router.add_post("/api/stars-sell/state", _mini_h_stars_sell_state)
    app.router.add_post("/api/stars-sell/review", _mini_h_stars_sell_review)
    app.router.add_post("/api/tickets", _mini_h_tickets)
    app.router.add_get("/api/reviews", _mini_h_reviews)
    app.router.add_post("/api/pay", _mini_h_pay)
    app.router.add_post("/api/receipt", _mini_h_receipt)
    app.router.add_get("/healthz", lambda r: _web.Response(text="ok"))
    runner = _web.AppRunner(app)
    await runner.setup()
    port = int(os.getenv("PORT", "8080"))
    try:
        await _web.TCPSite(runner, "0.0.0.0", port).start()
    except OSError as exc:
        print(f"Mini App сервер не запущено (порт {port}): {exc}", flush=True)
        await runner.cleanup()
        return None
    print(f"Mini App: http://0.0.0.0:{port}/", flush=True)
    return runner


@dp.message(Command("miniapp"))
async def mini_command(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await state.clear()
    await message.answer(MINI_INTRO, reply_markup=mini_main_kb())


@dp.message(Command("admin"))
async def admin_tools(message: Message):
    if not is_staff(message.from_user.id):
        return
    markup = admin_menu_kb() if is_admin(message.from_user.id) else moderator_menu_kb()
    await message.answer(
        "⚙️ <b>Службові інструменти бота</b>\n"
        "Налаштування магазину, каталог і ціни — у Mini App. "
        "Розсилка, квитанції та черга підтримки залишилися тут.",
        reply_markup=markup,
    )


@dp.message(CommandStart())
async def start(message: Message, state: FSMContext):
    now = asyncio.get_running_loop().time()
    start_key = (message.chat.id, message.message_id)
    last_start = _last_start_at.get(message.chat.id)
    if start_key in _processed_start_messages or (
        last_start is not None and now - last_start < START_DEDUP_SECONDS
    ):
        print(
            f"Ignored duplicate /start from chat {message.chat.id}.",
            flush=True,
        )
        return
    _processed_start_messages.add(start_key)
    _last_start_at[message.chat.id] = now
    if len(_processed_start_messages) > 5000:
        _processed_start_messages.clear()
    ensure_user(message.from_user, referrer_id_from_start(message.text))
    await state.clear()
    selected_language = user_language(message.from_user.id)
    stored_language = db.execute(
        "SELECT language FROM users WHERE id=?",
        (message.from_user.id,),
    ).fetchone()["language"]
    if stored_language != "uk":
        db.execute("UPDATE users SET language='uk' WHERE id=?", (message.from_user.id,))
        db.commit()
    if required_channels() and not await user_has_required_subscriptions(message.from_user.id):
        await show_required_subscription_screen(message.from_user.id)
        return
    await show_welcome_screen(message.from_user.id, selected_language)
    start_payload = (message.text or "").split(maxsplit=1)
    payload = start_payload[1].strip() if len(start_payload) == 2 else ""
    if payload == "appbuy":
        await show_review_app_purchase_prompt(message)
        return
    go_key = go_key_from_start(message.text)
    if go_key:
        await run_menu_action(go_key, message, state)


@dp.callback_query(F.data.startswith("language:"))
async def choose_language(call: CallbackQuery, state: FSMContext):
    language = call.data.split(":", 1)[1]
    if language not in LANGUAGE_NAMES:
        await call.answer("Невідома мова.", show_alert=True)
        return
    ensure_user(call.from_user)
    current_language = db.execute(
        "SELECT language FROM users WHERE id=?",
        (call.from_user.id,),
    ).fetchone()["language"]
    if current_language in LANGUAGE_NAMES:
        await call.answer(
            "Мову можна вибрати лише під час першого запуску.",
            show_alert=True,
        )
        return
    db.execute("UPDATE users SET language=? WHERE id=?", (language, call.from_user.id))
    db.commit()
    await state.clear()
    await call.answer(f"Мова: {LANGUAGE_NAMES[language]}")
    if required_channels() and not await user_has_required_subscriptions(call.from_user.id):
        await show_required_subscription_screen(call.from_user.id)
    else:
        await show_welcome_screen(call.from_user.id, language)


@dp.callback_query(F.data == "required:check")
async def check_required_subscriptions(call: CallbackQuery):
    if await user_has_required_subscriptions(call.from_user.id):
        await call.answer("✅ Підписку підтверджено!")
        await show_welcome_screen(call.from_user.id, user_language(call.from_user.id))
    else:
        await call.answer(
            "❌ Підпишіться на всі канали та спробуйте ще раз.",
            show_alert=True,
        )


@dp.message(Command("id"))
async def show_user_id(message: Message):
    await message.answer(
        f"🆔 Ваш Telegram ID: <code>{message.from_user.id}</code>\n\n"
        "Цей ID можна додати до змінної ADMIN_IDS."
    )


@dp.message(F.text.in_(ALL_CANCEL_LABELS))
async def cancel_state(message: Message, state: FSMContext):
    await state.clear()
    if message.from_user.id in ADMIN_IDS:
        delete_setting(f"pending_bank:{message.from_user.id}")
    await replace_screen(
        message.from_user.id,
        "✅ Дію скасовано.\n\nОберіть потрібний розділ нижче 👇",
        image="welcome",
        reply_markup=main_menu(message.from_user.id),
    )


@dp.callback_query(F.data == "back_main")
async def back_main(call: CallbackQuery, state: FSMContext):
    await call.answer()
    await state.clear()
    await replace_screen(
        call.from_user.id,
        "🏠 <b>Головне меню</b>\n\nОберіть потрібний розділ нижче 👇",
        image="welcome",
        reply_markup=main_menu(call.from_user.id),
    )


async def buy_stars(message: Message):
    rate = float(setting("stars_rate"))
    await replace_screen(
        message.from_user.id,
        stars_catalog_text(rate),
        image="stars",
        reply_markup=stars_kb(),
        screen_key="stars_catalog",
    )


@dp.callback_query(F.data.startswith("stars:"))
async def stars_select(call: CallbackQuery, state: FSMContext):
    await call.answer()
    value = call.data.split(":", 1)[1]
    if value == "custom":
        await state.set_state(Form.custom_stars)
        await replace_screen(
            call.from_user.id,
            "⭐ Вкажіть кількість Stars від <b>50</b>.",
            image="stars",
            reply_markup=cancel_kb(),
        )
        return
    stars = int(value)
    amount = round(stars * float(setting("stars_rate")), 2)
    oid = create_order(call.from_user.id, "buy_stars", stars, amount)
    await show_recipient_choice(call.from_user.id, oid, "stars")


@dp.message(Form.custom_stars)
async def custom_stars(message: Message, state: FSMContext):
    try:
        stars = int(message.text.strip())
        if stars < 50:
            raise ValueError
    except (ValueError, TypeError):
        await replace_screen(
            message.from_user.id,
            "❌ Введіть коректну кількість Stars від 50.",
            image="stars",
            reply_markup=cancel_kb(),
        )
        return
    amount = round(stars * float(setting("stars_rate")), 2)
    oid = create_order(message.from_user.id, "buy_stars", stars, amount)
    await state.clear()
    await show_recipient_choice(message.from_user.id, oid, "stars")


@dp.callback_query(F.data.startswith("pay:"))
async def choose_payment(call: CallbackQuery):
    await call.answer()
    _, oid_s, method = call.data.split(":")
    oid = int(oid_s)
    order = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    if not order or order["user_id"] != call.from_user.id:
        await replace_screen(
            call.from_user.id,
            "❌ Замовлення не знайдено.",
            image="stars",
            reply_markup=menu_button_kb(call.from_user.id),
        )
        return
    if order["status"] != "waiting_payment":
        await call.message.answer("Це замовлення вже не очікує на оплату.")
        return
    if method == "ton":
        if not ton_payment_configured():
            await call.message.answer("❌ Оплата через Tonkeeper ще не налаштована адміністратором.")
            return
        try:
            existing_invoice = db.execute(
                """SELECT invoice_id,payment_url,amount
                   FROM payment_invoices
                   WHERE order_id=? AND provider='tonkeeper' AND currency='Gram'
                     AND status='pending' AND payment_url IS NOT NULL
                   ORDER BY id DESC LIMIT 1""",
                (oid,),
            ).fetchone()
            if existing_invoice:
                ton_amount = payment_decimal(existing_invoice["amount"])
                pay_url = existing_invoice["payment_url"]
            else:
                ton_amount = order_crypto_amount(order["amount"], "Gram")
                comment = f"spanix_order_{oid}_{secrets.token_hex(4)}"
                nanotons = int(ton_amount * Decimal("1000000000"))
                pay_url = create_ton_payment_link(nanotons, comment)
                if not save_payment_invoice(
                    oid, "tonkeeper", comment, pay_url, "Gram", ton_amount
                ):
                    await call.message.answer("Це замовлення вже не очікує на оплату.")
                    return
        except (ValueError, RuntimeError) as exc:
            await call.message.answer(f"❌ Не вдалося створити платіж Gram: {esc(str(exc))}")
            return
        b = InlineKeyboardBuilder()
        b.row(kb_button(
            "Перейти в Tonkeeper",
            emoji_id=MAIN_EMOJI["buy_gram"],
            style="success",
            url=pay_url,
        ))
        b.row(kb_button(
            "Перевірити оплату",
            emoji_id=EMOJI_POOL[27],
            style="primary",
            callback_data=f"ton_check:{oid}",
        ))
        b.row(kb_button(
            "Скасувати замовлення",
            emoji_id=EMOJI_POOL[3],
            style="danger",
            callback_data=f"cancel_order:{oid}",
        ))
        await replace_screen(
            call.from_user.id,
            f"🪙 <b>Оплата через Tonkeeper</b>\n\n"
            f"До оплати: <b>{format_payment_amount(ton_amount)} Gram</b>\n"
            f"Замовлення: <b>#{oid}</b>\n\n"
            "Перейдіть у Tonkeeper, виконайте оплату та натисніть «Перевірити оплату».",
            image="stars",
            reply_markup=b.as_markup(),
        )
        return
    if method == "crypto":
        if not crypto_payment_configured():
            await call.message.answer("❌ CryptoBot ще не налаштований адміністратором.")
            return
        await replace_screen(
            call.from_user.id,
            f"🤖 <b>Оплата через CryptoBot</b>\n\n"
            f"Замовлення: <b>#{oid}</b>\n"
            "Оберіть валюту рахунку:",
            image="stars",
            reply_markup=crypto_currency_kb(oid),
        )
        return
    if method != "ua":
        return
    await replace_screen(
        call.from_user.id,
        "🏦 <b>Оберіть банк для оплати</b>",
        image="stars",
        reply_markup=bank_kb(oid),
    )


@dp.callback_query(F.data.startswith("crypto_currency:"))
async def choose_crypto_currency(call: CallbackQuery):
    await call.answer()
    _, oid_s, currency = call.data.split(":")
    oid = int(oid_s)
    order = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    if not order or order["user_id"] != call.from_user.id:
        return
    if order["status"] != "waiting_payment":
        await call.message.answer("Це замовлення вже не очікує на оплату.")
        return
    if currency not in {"Gram", "USDT"}:
        return
    try:
        existing_invoice = db.execute(
            """SELECT invoice_id,payment_url,amount
               FROM payment_invoices
               WHERE order_id=? AND provider='cryptobot' AND currency=?
                 AND status='pending' AND payment_url IS NOT NULL
               ORDER BY id DESC LIMIT 1""",
            (oid, currency),
        ).fetchone()
        if existing_invoice:
            invoice_id = str(existing_invoice["invoice_id"])
            pay_url = existing_invoice["payment_url"]
            crypto_amount = payment_decimal(existing_invoice["amount"])
        else:
            invoice, crypto_amount = await create_crypto_invoice(order, currency)
            invoice_id = str(invoice.get("invoice_id") or invoice.get("id") or "")
            pay_url = invoice.get("bot_invoice_url") or invoice.get("mini_app_invoice_url")
            if not invoice_id or not pay_url:
                raise RuntimeError("CryptoBot не повернув посилання на рахунок.")
            if not save_payment_invoice(
                oid, "cryptobot", invoice_id, pay_url, currency, crypto_amount
            ):
                await call.message.answer("Це замовлення вже не очікує на оплату.")
                return
    except (ValueError, RuntimeError, aiohttp.ClientError, asyncio.TimeoutError) as exc:
        await call.message.answer(f"❌ Не вдалося створити рахунок CryptoBot: {esc(str(exc))}")
        return

    b = InlineKeyboardBuilder()
    b.row(kb_button(
        "Оплатити рахунок",
        emoji_id=EMOJI_POOL[2],
        style="success",
        url=pay_url,
    ))
    b.row(kb_button(
        "Перевірити оплату",
        emoji_id=EMOJI_POOL[27],
        style="primary",
        callback_data=f"crypto_check:{oid}",
    ))
    b.row(kb_button(
        "Скасувати замовлення",
        emoji_id=EMOJI_POOL[3],
        style="danger",
        callback_data=f"cancel_order:{oid}",
    ))
    await replace_screen(
        call.from_user.id,
        f"🤖 <b>Рахунок CryptoBot</b>\n\n"
        f"До оплати: <b>{format_payment_amount(crypto_amount)} {currency}</b>\n"
        f"Замовлення: <b>#{oid}</b>\n\n"
        "Відкрийте рахунок, оплатіть його та натисніть «Перевірити оплату».",
        image="stars",
        reply_markup=b.as_markup(),
    )


@dp.callback_query(F.data.startswith("pay_method:"))
async def choose_custom_payment_method(call: CallbackQuery):
    await call.answer()
    _, oid_s, method_s = call.data.split(":")
    oid = int(oid_s)
    method_id = int(method_s)
    order = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    method = db.execute(
        "SELECT id,name,method_type FROM payment_methods WHERE id=? AND active=1",
        (method_id,),
    ).fetchone()
    if not order or order["user_id"] != call.from_user.id or not method:
        await call.answer("Замовлення або спосіб оплати не знайдено.", show_alert=True)
        return
    if order["status"] != "waiting_payment":
        await call.message.answer("Це замовлення вже не очікує на оплату.")
        return
    details = payment_method_details(method_id)
    if not details:
        await call.message.answer(
            "❌ Реквізити цього способу оплати тимчасово недоступні."
        )
        return
    db.execute(
        "UPDATE orders SET payment_method=? WHERE id=?",
        (f"manual:{method_id}", oid),
    )
    db.commit()
    await replace_screen(
        call.from_user.id,
        f"💳 <b>{esc(method['name'])}</b>\n\n"
        f"Замовлення: <b>#{oid}</b>\n"
        f"Сума до оплати: <b>{order['amount']:.2f} грн</b>\n\n"
        f"📌 <b>Реквізити:</b>\n<code>{esc(details)}</code>\n\n"
        "Після оплати натисніть кнопку нижче та надішліть квитанцію.",
        image="stars",
        reply_markup=receipt_kb(oid),
    )


@dp.callback_query(F.data.startswith("ton_check:"))
async def check_ton_payment(call: CallbackQuery):
    await call.answer()
    oid = int(call.data.split(":")[1])
    order = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    if not order or order["user_id"] != call.from_user.id:
        return
    if order["status"] != "waiting_payment":
        await call.message.answer("✅ Платіж уже знайдений і замовлення передано в обробку.")
        return
    invoices = payment_invoices_for_order(order, "tonkeeper")
    if not invoices:
        await call.message.answer("❌ Спочатку створіть рахунок через Tonkeeper.")
        return
    try:
        paid_invoice = await find_paid_ton_invoice(invoices)
    except (RuntimeError, aiohttp.ClientError, asyncio.TimeoutError) as exc:
        await call.message.answer(f"❌ Не вдалося перевірити Gram-платіж: {esc(str(exc))}")
        return
    if not paid_invoice:
        await call.message.answer("Платіж поки не знайдений.")
        return
    if not mark_order_payment_found(
        oid, paid_invoice["invoice_id"], "tonkeeper"
    ):
        await call.message.answer("Це замовлення вже обробляється.")
        return
    fresh_order = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    await notify_paid_order(fresh_order, "Tonkeeper (Gram)")
    await replace_screen(
        call.from_user.id,
        f"✅ <b>Платіж знайдений</b>\n\nЗамовлення #{oid} передано адміністратору на підтвердження.",
        image="stars",
        reply_markup=menu_button_kb(call.from_user.id),
    )


@dp.callback_query(F.data.startswith("crypto_check:"))
async def check_crypto_payment(call: CallbackQuery):
    await call.answer()
    oid = int(call.data.split(":")[1])
    order = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    if not order or order["user_id"] != call.from_user.id:
        return
    if order["status"] != "waiting_payment":
        await call.message.answer("✅ Платіж уже знайдений і замовлення передано в обробку.")
        return
    invoices = payment_invoices_for_order(order, "cryptobot")
    if not invoices:
        await call.message.answer("❌ Спочатку створіть рахунок CryptoBot.")
        return
    try:
        paid_invoice = None
        for start in range(0, len(invoices), 100):
            batch = invoices[start:start + 100]
            result = await crypto_api_call(
                "getInvoices",
                {
                    "invoice_ids": ",".join(
                        str(invoice["invoice_id"]) for invoice in batch
                    )
                },
            )
            returned = result if isinstance(result, list) else [result]
            returned_by_id = {
                str(item.get("invoice_id")): item
                for item in returned
                if isinstance(item, dict)
            }
            for saved_invoice in batch:
                invoice = returned_by_id.get(str(saved_invoice["invoice_id"]))
                if not invoice:
                    continue
                invoice_status = str(invoice.get("status", "")).lower()
                if invoice_status in {"expired", "cancelled"}:
                    db.execute(
                        """UPDATE payment_invoices SET status='expired'
                           WHERE order_id=? AND provider='cryptobot'
                             AND invoice_id=? AND status='pending'""",
                        (oid, str(saved_invoice["invoice_id"])),
                    )
                    db.commit()
                if crypto_invoice_paid(invoice):
                    paid_invoice = saved_invoice
                    break
            if paid_invoice:
                break
    except (RuntimeError, aiohttp.ClientError, asyncio.TimeoutError) as exc:
        await call.message.answer(f"❌ Не вдалося перевірити рахунок CryptoBot: {esc(str(exc))}")
        return
    if not paid_invoice:
        await call.message.answer("Рахунок ще не оплачений.")
        return
    if not mark_order_payment_found(
        oid, paid_invoice["invoice_id"], "cryptobot"
    ):
        await call.message.answer("Це замовлення вже обробляється.")
        return
    fresh_order = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    await notify_paid_order(
        fresh_order,
        f"CryptoBot ({paid_invoice['currency'] or order['payment_currency'] or '—'})",
    )
    await replace_screen(
        call.from_user.id,
        f"✅ <b>Платіж знайдений</b>\n\nЗамовлення #{oid} передано адміністратору на підтвердження.",
        image="stars",
        reply_markup=menu_button_kb(call.from_user.id),
    )


@dp.callback_query(F.data.startswith("bank:"))
async def choose_bank(call: CallbackQuery):
    await call.answer()
    _, oid_s, method = call.data.split(":")
    oid = int(oid_s)
    order = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    if not order or order["user_id"] != call.from_user.id:
        return
    if order["status"] != "waiting_payment":
        await call.message.answer("Це замовлення вже не очікує на оплату.")
        return
    db.execute("UPDATE orders SET payment_method=? WHERE id=?", (method, oid))
    db.commit()
    details = setting(f"bank_{method}") or BANK_DETAILS.get(method, "Реквізити не налаштовані.")
    await replace_screen(
        call.from_user.id,
        f"💳 <b>Замовлення #{oid}</b>\n"
        f"💰 Сума до оплати: <b>{order['amount']:.2f} грн</b>\n\n"
        f"📌 <b>Реквізити:</b>\n<code>{esc(details)}</code>\n\n"
        "Після оплати надішліть квитанцію.",
        image="stars",
        reply_markup=receipt_kb(oid),
    )


@dp.callback_query(F.data.startswith("backpay:"))
async def back_payment(call: CallbackQuery):
    await call.answer()
    oid = int(call.data.split(":")[1])
    await replace_screen(
        call.from_user.id,
        "💳 <b>Оберіть спосіб оплати</b>",
        image="stars",
        reply_markup=payment_kb(oid),
    )


@dp.callback_query(F.data.startswith("receipt:"))
async def receipt_start(call: CallbackQuery, state: FSMContext):
    await call.answer()
    oid = int(call.data.split(":")[1])
    order = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    if not order or order["user_id"] != call.from_user.id:
        return
    if order["status"] != "waiting_payment":
        await call.message.answer("Це замовлення вже не очікує на квитанцію.")
        return
    await state.update_data(receipt_order=oid)
    await state.set_state(Form.receipt)
    await replace_screen(
        call.from_user.id,
        "🧾 Надішліть фото або документ квитанції.",
        image="stars",
        reply_markup=cancel_kb(),
    )


async def save_receipt(
    message: Message,
    state: FSMContext,
    file_id: str,
    file_type: str,
    file_name: str = "",
):
    data = await state.get_data()
    oid = data.get("receipt_order")
    if not oid:
        await state.clear()
        return
    order = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    if not order or order["user_id"] != message.from_user.id:
        await state.clear()
        return

    # Квитанції навмисно не розпізнаються автоматично: перевірку виконує
    # адміністратор або модератор у Telegram.
    receipt_data = {"verification": "manual"}
    ocr_text = ""
    receipt_error = ""
    parsed_at = now()
    db.execute("BEGIN IMMEDIATE")
    try:
        cursor = db.execute(
            """UPDATE orders
               SET receipt_file_id=?,receipt_type=?,receipt_ocr_text=?,
                   receipt_data_json=?,receipt_parsed_at=?,receipt_error=?,
                   status='waiting_review'
               WHERE id=? AND user_id=? AND status='waiting_payment'""",
            (
                file_id,
                file_type,
                ocr_text,
                json.dumps(receipt_data, ensure_ascii=False),
                parsed_at,
                receipt_error,
                oid,
                message.from_user.id,
            ),
        )
        if cursor.rowcount != 1:
            db.rollback()
            await state.clear()
            await message.answer("Це замовлення вже оброблено; квитанцію не прийнято.")
            return
        db.execute(
            """INSERT INTO receipt_archive(
                   order_id,user_id,receipt_file_id,receipt_type,receipt_file_name,
                   receipt_ocr_text,receipt_data_json,receipt_parsed_at,
                   receipt_error,created_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                oid,
                order["user_id"],
                file_id,
                file_type,
                file_name,
                ocr_text,
                json.dumps(receipt_data, ensure_ascii=False),
                parsed_at,
                receipt_error,
                parsed_at,
            ),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    await state.clear()
    await replace_screen(
        message.from_user.id,
        f"{pe(EMOJI_POOL[5], '✅')} Квитанцію отримано.\n"
        f"📦 Замовлення #{oid} передано на перевірку.",
        image="stars",
        reply_markup=menu_button_kb(message.from_user.id),
    )
    u = user_row(message.from_user.id)
    wallet_line = (
        f"🪙 Gram-адреса для переказу: <code>{esc(order['ton_wallet'])}</code>\n"
        if order["order_type"] == "buy_ton" and order["ton_wallet"]
        else ""
    )
    text = (
        f"🔔 <b>Нове замовлення #{oid}</b>\n\n"
        f"👤 @{esc(u['username'] or 'без_username')}\n"
        f"🆔 <code>{u['id']}</code>\n"
        f"📦 {esc(order_type_title(order))}: <b>{esc(order_quantity_title(order))}</b>\n"
        f"{wallet_line}"
        f"{recipient_line(order)}"
        f"💰 <b>{order['amount']:.2f} грн</b>\n"
        f"💳 {esc(order['payment_method'] or '—')}\n"
        f"🕒 {order['created_at']}\n\n"
        f"{receipt_summary(receipt_data, receipt_error)}"
    )
    sender_is_admin = is_staff(message.from_user.id)
    other_admin_ids = staff_ids() - {message.from_user.id} if sender_is_admin else None
    if file_type == "photo":
        delivered = await notify_admins(
            text,
            admin_order_kb(oid),
            photo=file_id,
            recipient_ids=other_admin_ids,
        )
    else:
        delivered = await notify_admins(
            text,
            admin_order_kb(oid),
            document=file_id,
            recipient_ids=other_admin_ids,
        )
    if sender_is_admin:
        try:
            if file_type == "photo":
                await bot.send_photo(
                    message.from_user.id,
                    photo=file_id,
                    caption=text,
                    reply_markup=admin_order_kb(oid),
                )
            else:
                await bot.send_document(
                    message.from_user.id,
                    document=file_id,
                    caption=text,
                    reply_markup=admin_order_kb(oid),
                )
            delivered += 1
            print(
                f"Admin notification delivered directly to sender {message.from_user.id}.",
                flush=True,
            )
        except Exception as exc:
            print(
                f"Direct admin notification failed for {message.from_user.id}: {exc}",
                flush=True,
            )
    if not delivered:
        await message.answer(
            "⚠️ Квитанцію збережено, але повідомлення адміністратору не доставлено.\n"
            "Перевірте, що ваш Telegram ID доданий у ADMIN_IDS, а адмін відкрив боту "
            "та натиснув /start.",
            reply_markup=menu_button_kb(message.from_user.id),
        )


@dp.message(Form.receipt, F.photo)
async def receipt_photo(message: Message, state: FSMContext):
    await save_receipt(message, state, message.photo[-1].file_id, "photo")


@dp.message(Form.receipt, F.document)
async def receipt_document(message: Message, state: FSMContext):
    await save_receipt(
        message,
        state,
        message.document.file_id,
        "document",
        message.document.file_name or "",
    )


@dp.message(Form.receipt)
async def receipt_invalid(message: Message):
    await replace_screen(
        message.from_user.id,
        "❌ Надішліть саме фото або документ квитанції.",
        image="stars",
        reply_markup=cancel_kb(),
    )


@dp.callback_query(F.data.startswith("cancel_order:"))
async def cancel_order(call: CallbackQuery):
    await call.answer()
    oid = int(call.data.split(":")[1])
    order = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    if not order or order["user_id"] != call.from_user.id:
        return
    if order["status"] != "waiting_payment":
        await call.message.answer("Це замовлення вже оброблено або скасоване.")
        return
    active_invoice = db.execute(
        """SELECT 1 FROM payment_invoices
           WHERE order_id=? AND status='pending' LIMIT 1""",
        (oid,),
    ).fetchone()
    if active_invoice:
        await call.message.answer(
            "Для цього замовлення створено активний платіжний рахунок. "
            "Щоб не втратити можливу оплату, спочатку перевірте рахунок."
        )
        return
    db.execute("BEGIN IMMEDIATE")
    try:
        cursor = db.execute(
            """UPDATE orders SET status='cancelled'
               WHERE id=? AND user_id=? AND status='waiting_payment'""",
            (oid, call.from_user.id),
        )
        if cursor.rowcount != 1:
            db.rollback()
            await call.message.answer("Це замовлення вже оброблено або скасоване.")
            return
        db.commit()
    except Exception:
        db.rollback()
        raise
    await replace_screen(
        call.from_user.id,
        "❌ Дію скасовано.\n\nОберіть потрібний розділ нижче 👇",
        image="welcome",
        reply_markup=menu_button_kb(call.from_user.id),
    )


async def buy_ton(message: Message, state: FSMContext):
    await state.set_state(Form.ton_amount)
    await replace_screen(
        message.from_user.id,
        f"{pe(MAIN_EMOJI['buy_gram'], '💎')} <b>Курс Gram: {setting('ton_rate')} грн</b>\n\n"
        "💎 Вкажіть кількість Gram для покупки.\n"
        "📌 Мінімальна кількість: <b>0.25 Gram</b>",
        image="ton",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.ton_amount)
async def ton_amount(message: Message, state: FSMContext):
    try:
        ton = float(message.text.replace(",", "."))
        if not math.isfinite(ton) or ton < 0.25:
            raise ValueError
    except (ValueError, AttributeError):
        await replace_screen(
            message.from_user.id,
            "❌ Введіть коректну кількість Gram від 0.25.",
            image="ton",
            reply_markup=cancel_kb(),
        )
        return
    amount = round(ton * float(setting("ton_rate")), 2)
    await state.update_data(buy_ton_amount=ton, buy_ton_total=amount)
    await state.set_state(Form.ton_wallet)
    await replace_screen(
        message.from_user.id,
        "🪙 <b>Надішліть Gram-адресу для отримання Gram</b>\n\n"
        "Підтримуються стандартні адреси <code>EQ…</code>, <code>UQ…</code>, <code>kQ…</code> та raw-формат <code>0:…</code>.\n"
        "Не надсилайте seed-фразу чи приватний ключ.",
        image="ton",
        reply_markup=cancel_kb(user_language(message.from_user.id)),
    )


@dp.message(Form.ton_wallet)
async def ton_wallet(message: Message, state: FSMContext):
    wallet = (message.text or "").strip()
    if not is_valid_ton_wallet(wallet):
        await replace_screen(
            message.from_user.id,
            "❌ Це не схоже на Gram-адресу. Надішліть адресу у форматі EQ…, UQ… або 0:….\n"
            "Не надсилайте seed-фразу чи приватний ключ.",
            image="ton",
            reply_markup=cancel_kb(user_language(message.from_user.id)),
        )
        return
    data = await state.get_data()
    ton = float(data.get("buy_ton_amount") or 0)
    amount = float(data.get("buy_ton_total") or 0)
    if not math.isfinite(ton) or ton < 0.25 or not math.isfinite(amount) or amount <= 0:
        await state.clear()
        await replace_screen(
            message.from_user.id,
            "❌ Не вдалося зберегти суму замовлення Gram. Створіть замовлення ще раз.",
            image="ton",
            reply_markup=menu_button_kb(message.from_user.id),
        )
        return
    oid = create_order(
        message.from_user.id,
        "buy_ton",
        ton,
        amount,
        ton_wallet=wallet,
    )
    await state.clear()
    await replace_screen(
        message.from_user.id,
        f"💳 До оплати: <b>{amount:.2f} грн</b>\n"
        f"💎 Кількість: <b>{ton:g} Gram</b>\n\n"
        f"🪙 Адреса отримання: <code>{esc(wallet)}</code>\n\n"
        "💳 Оберіть спосіб оплати:",
        image="ton",
        reply_markup=payment_kb(oid),
    )


async def withdraw(message: Message, state: FSMContext):
    ensure_user(message.from_user)
    u = user_row(message.from_user.id)
    minimum = int(setting("min_withdraw"))
    balance = int(u["balance_stars"])
    if balance < minimum:
        await state.clear()
        await replace_screen(
            message.from_user.id,
            f"❌ <b>Недостатньо коштів</b>\n\n"
            f"Ваш баланс: <b>{balance} Stars</b>\n"
            f"Мінімум для виводу: <b>{minimum} Stars</b>.",
            image="withdraw",
            reply_markup=menu_button_kb(message.from_user.id),
        )
        return
    await state.set_state(Form.withdraw)
    await replace_screen(
        message.from_user.id,
        f"⭐ Ваш баланс: <b>{balance} Stars</b>\n"
        f"📌 Мінімум для виводу: <b>{minimum} Stars</b>\n\n"
        "⭐ Вкажіть кількість Stars для виводу.",
        image="withdraw",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.withdraw)
async def withdraw_amount(message: Message, state: FSMContext):
    ensure_user(message.from_user)
    u = user_row(message.from_user.id)
    minimum = int(setting("min_withdraw"))
    balance = int(u["balance_stars"])
    try:
        amount = int((message.text or "").strip())
    except (ValueError, TypeError, AttributeError):
        await replace_screen(
            message.from_user.id,
            f"❌ Введіть ціле число. Мінімум для виводу — {minimum} Stars.",
            image="withdraw",
            reply_markup=cancel_kb(),
        )
        return
    if amount < minimum:
        await replace_screen(
            message.from_user.id,
            f"❌ Мінімальна сума для виводу — {minimum} Stars.",
            image="withdraw",
            reply_markup=cancel_kb(),
        )
        return
    if amount > balance:
        await replace_screen(
            message.from_user.id,
            f"❌ <b>Недостатньо коштів</b>\nВаш баланс: <b>{balance} Stars</b>.",
            image="withdraw",
            reply_markup=cancel_kb(),
        )
        return
    try:
        db.execute("BEGIN IMMEDIATE")
        debit = db.execute(
            """UPDATE users SET balance_stars=balance_stars-?
               WHERE id=? AND balance_stars>=?""",
            (amount, message.from_user.id, amount),
        )
        if debit.rowcount != 1:
            db.rollback()
            latest = user_row(message.from_user.id)
            current_balance = int(latest["balance_stars"] or 0) if latest else 0
            await replace_screen(
                message.from_user.id,
                f"❌ <b>Недостатньо коштів</b>\n"
                f"Ваш баланс: <b>{current_balance} Stars</b>.",
                image="withdraw",
                reply_markup=cancel_kb(),
            )
            return
        cur = db.execute(
            """INSERT INTO orders(
                   user_id,order_type,quantity,amount,status,created_at,
                   withdrawal_source,withdrawal_reserved
               ) VALUES(?, 'withdraw_stars', ?, 0, 'waiting_review', ?, 'main', 1)""",
            (message.from_user.id, str(amount), now()),
        )
        oid = cur.lastrowid
        db.commit()
    except Exception:
        db.rollback()
        raise
    await state.clear()
    await replace_screen(
        message.from_user.id,
        f"{pe(EMOJI_POOL[5], '✅')} Запит на вивід <b>#{oid}</b> створено.\n"
        "⏳ Очікуйте обробки заявки адміністратором.",
        image="withdraw",
        reply_markup=menu_button_kb(message.from_user.id),
    )
    await notify_admins(
        f"📤 <b>Запит на вивід #{oid}</b>\n"
        f"👤 @{esc(message.from_user.username or 'без_username')}\n"
        f"🆔 <code>{message.from_user.id}</code>\n"
        f"⭐ Кількість: <b>{amount}</b>",
        admin_order_kb(oid),
    )


async def sell_stars(message: Message, state: FSMContext):
    await state.set_state(Form.sell_stars)
    await replace_screen(
        message.from_user.id,
        "⭐ Вкажіть кількість Stars, яку бажаєте продати.",
        image="sell",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.sell_stars)
async def sell_stars_amount(message: Message, state: FSMContext):
    try:
        amount = int(message.text)
        if amount <= 0:
            raise ValueError
    except (ValueError, TypeError):
        await replace_screen(
            message.from_user.id,
            "❌ Вкажіть коректну кількість Stars.",
            image="sell",
            reply_markup=cancel_kb(),
        )
        return
    await state.clear()
    await replace_screen(
        message.from_user.id,
        f"{pe(EMOJI_POOL[5], '✅')} Запит на продаж <b>{amount} Stars</b> прийнято.\n"
        f"🆘 Для отримання реквізитів зверніться до підтримки: {esc(setting('support'))}",
        image="sell",
        reply_markup=menu_button_kb(message.from_user.id),
    )


def premium_catalog_text(user_id):
    language = user_language(user_id)
    texts = {
        "uk": (
            "⭐ <b>Telegram Premium</b>\n\n"
            "Оберіть термін підписки. Ціни встановлюються адміністратором."
        ),
        "ru": (
            "⭐ <b>Telegram Premium</b>\n\n"
            "Выберите срок подписки. Цены устанавливает администратор."
        ),
        "en": (
            "⭐ <b>Telegram Premium</b>\n\n"
            "Choose a subscription term. Prices are set by the administrator."
        ),
    }
    return texts[language]


def premium_catalog_kb(user_id):
    language = user_language(user_id)
    b = InlineKeyboardBuilder()
    for months in (1, 3, 6, 12):
        price = premium_price(months)
        if price:
            b.row(kb_button(
                f"{premium_duration_label(months, language)} — {price:g} грн",
                emoji_id=MAIN_EMOJI["premium"],
                style="primary",
                callback_data=f"premium:buy:{months}",
            ))
    if not any(premium_price(months) for months in (1, 3, 6, 12)):
        b.row(kb_button(
            {
                "uk": "Тарифи ще не налаштовані",
                "ru": "Тарифы ещё не настроены",
                "en": "Plans are not configured yet",
            }[language],
            callback_data="premium:price_missing",
        ))
    b.row(back_inline())
    return b.as_markup()


async def premium_menu(message: Message):
    await replace_screen(
        message.from_user.id,
        premium_catalog_text(message.from_user.id),
        image="premium",
        reply_markup=premium_catalog_kb(message.from_user.id),
    )


@dp.callback_query(F.data == "premium:price_missing")
async def premium_price_missing(call: CallbackQuery):
    await call.answer(
        {
            "uk": "Адміністратор ще не встановив ціни на тарифи.",
            "ru": "Администратор ещё не установил цены на тарифы.",
            "en": "The administrator has not set plan prices yet.",
        }[user_language(call.from_user.id)],
        show_alert=True,
    )


@dp.callback_query(F.data.startswith("premium:buy:"))
async def premium_buy(call: CallbackQuery):
    try:
        months = int(call.data.rsplit(":", 1)[1])
    except (AttributeError, TypeError, ValueError):
        await call.answer("Некоректний тариф.", show_alert=True)
        return
    if months not in {1, 3, 6, 12}:
        await call.answer("Некоректний тариф.", show_alert=True)
        return
    price = premium_price(months)
    if not price:
        await call.answer("Цей тариф ще не має встановленої ціни.", show_alert=True)
        return
    order_id = create_order(
        call.from_user.id,
        "telegram_premium",
        months,
        price,
    )
    await call.answer()
    language = user_language(call.from_user.id)
    text = {
        "uk": (
            f"⭐ <b>Telegram Premium на {premium_duration_label(months, language)}</b>\n"
            f"💰 До сплати: <b>{price:g} грн</b>\n\n"
            "💳 Оберіть спосіб оплати:"
        ),
        "ru": (
            f"⭐ <b>Telegram Premium на {premium_duration_label(months, language)}</b>\n"
            f"💰 К оплате: <b>{price:g} грн</b>\n\n"
            "💳 Выберите способ оплаты:"
        ),
        "en": (
            f"⭐ <b>Telegram Premium for {premium_duration_label(months, language)}</b>\n"
            f"💰 Total: <b>{price:g} UAH</b>\n\n"
            "💳 Choose a payment method:"
        ),
    }[language]
    await show_recipient_choice(call.from_user.id, order_id, "premium")


def referral_screen_text(user_id, referral_url, page=0):
    invited, buyers, total_earned, available, _ = referral_report(user_id)
    page_size = 10
    page_count = max(1, math.ceil(invited / page_size))
    page = max(0, min(int(page), page_count - 1))
    people = referral_people_lines(user_id, page_size, page * page_size)
    language = user_language(user_id)
    referral_link_unavailable = {
        "uk": "Посилання тимчасово недоступне",
        "ru": "Ссылка временно недоступна",
        "en": "Referral link temporarily unavailable",
    }[language]
    if language == "ru":
        title = "👥 <b>Реферальная программа</b>"
        rules = (
            "📝 <b>Условия</b>\n"
            f"• Вы получаете <b>{referral_percent():g}%</b> с каждой подтверждённой покупки приглашённого пользователя.\n"
            "• Начисление происходит только после проверки оплаты.\n"
            "• Вывод реферальных Stars оформляется так же, как обычный вывод Stars.\n"
            f"• Минимальная сумма вывода: <b>{int(setting('min_withdraw'))} Stars</b>."
        )
        people_title = "🛍 <b>Ваши приглашённые</b>"
        empty = "Пока никто не приглашён."
        stats = (
            f"👤 Приглашено: <b>{invited}</b>\n"
            f"🛍 Покупали: <b>{buyers}</b>\n"
            f"💰 Всего заработано: <b>{total_earned} Stars</b>\n"
            f"💳 Доступно для вывода реферальных Stars: <b>{available} Stars</b>"
        )
        link_title = "🔗 <b>Ваша реферальная ссылка</b>"
    elif language == "en":
        title = "👥 <b>Referral program</b>"
        rules = (
            "📝 <b>Terms</b>\n"
            f"• You receive <b>{referral_percent():g}%</b> from each confirmed purchase by an invited user.\n"
            "• Rewards are credited after payment approval.\n"
            "• Referral Stars are withdrawn through the same process as regular Stars.\n"
            f"• Minimum withdrawal: <b>{int(setting('min_withdraw'))} Stars</b>."
        )
        people_title = "🛍 <b>Your referrals</b>"
        empty = "No one has joined yet."
        stats = (
            f"👤 Invited: <b>{invited}</b>\n"
            f"🛍 Buyers: <b>{buyers}</b>\n"
            f"💰 Earned: <b>{total_earned} Stars</b>\n"
            f"💳 Referral Stars available to withdraw: <b>{available} Stars</b>"
        )
        link_title = "🔗 <b>Your referral link</b>"
    else:
        title = "👥 <b>Реферальна програма</b>"
        rules = (
            "📝 <b>Умови</b>\n"
            f"• Ви отримуєте <b>{referral_percent():g}%</b> з кожної підтвердженої покупки запрошеного користувача.\n"
            "• Нарахування відбувається після перевірки оплати.\n"
            "• Виведення реферальних Stars оформлюється так само, як звичайне виведення Stars.\n"
            f"• Мінімальна сума виводу: <b>{int(setting('min_withdraw'))} Stars</b>."
        )
        people_title = "🛍 <b>Ваші запрошені</b>"
        empty = "Поки ніхто не запрошений."
        stats = (
            f"👤 Запрошено: <b>{invited}</b>\n"
            f"🛍 Купували: <b>{buyers}</b>\n"
            f"💰 Всього зароблено: <b>{total_earned} Stars</b>\n"
            f"💳 Доступно для виводу реферальних Stars: <b>{available} Stars</b>"
        )
        link_title = "🔗 <b>Ваше реферальне посилання</b>"
    people_text = "\n".join(people) if people else empty
    if language == "ru":
        page_note = f"\n\n📄 Страница {page + 1} из {page_count}"
    elif language == "en":
        page_note = f"\n\n📄 Page {page + 1} of {page_count}"
    else:
        page_note = f"\n\n📄 Сторінка {page + 1} з {page_count}"
    return (
        f"{title}\n\n"
        f"{link_title}\n<code>{esc(referral_url or referral_link_unavailable)}</code>\n\n"
        f"📊 <b>Статистика</b>\n{stats}\n\n"
        f"{rules}\n\n"
        f"{people_title}\n{people_text}{page_note}"
    )


def referrals_kb(user_id, page=0, total_pages=1):
    b = InlineKeyboardBuilder()
    available = referral_available_stars(user_id)
    language = user_language(user_id)
    withdraw_labels = {
        "uk": "💸 Вивести реферальні Stars",
        "ru": "💸 Вывести реферальные Stars",
        "en": "💸 Withdraw referral Stars",
    }
    if available >= int(setting("min_withdraw")):
        b.row(
            kb_button(
                withdraw_labels[language],
                emoji_id=MAIN_EMOJI["withdraw_stars"],
                style="success",
                callback_data="ref:withdraw",
            )
        )
    navigation = []
    if page > 0:
        navigation.append(
            kb_button(
                "⬅️ Попередня" if language == "uk" else
                "⬅️ Предыдущая" if language == "ru" else "⬅️ Previous",
                callback_data=f"ref:list:{page - 1}",
            )
        )
    if page + 1 < total_pages:
        navigation.append(
            kb_button(
                "Наступна ➡️" if language == "uk" else
                "Следующая ➡️" if language == "ru" else "Next ➡️",
                callback_data=f"ref:list:{page + 1}",
            )
        )
    if navigation:
        b.row(*navigation)
    back_labels = {
        "uk": "Назад",
        "ru": "Назад",
        "en": "Back",
    }
    b.row(back_inline(text=back_labels[language]))
    return b.as_markup()


def profile_referral_kb(user_id, available=None):
    available = (
        referral_available_stars(user_id)
        if available is None
        else int(available)
    )
    labels = {
        "uk": "💸 Вивести реферальні Stars",
        "ru": "💸 Вывести реферальные Stars",
        "en": "💸 Withdraw referral Stars",
    }
    referrals_labels = {
        "uk": "👥 Мої реферали",
        "ru": "👥 Мои рефералы",
        "en": "👥 My referrals",
    }
    language = user_language(user_id)
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        referrals_labels[language],
        emoji_id=MENU_DEFAULT_EMOJI["referrals"],
        style="primary",
        callback_data="ref:list:0",
    ))
    if available >= int(setting("min_withdraw")):
        b.row(kb_button(
            labels[language],
            emoji_id=MAIN_EMOJI["withdraw_stars"],
            style="success",
            callback_data="ref:withdraw",
        ))
    return b.as_markup()


async def referrals(message: Message):
    ensure_user(message.from_user)
    referral_url = await referral_link(message.from_user.id)
    invited, _, _, _, _ = referral_report(message.from_user.id)
    pages = max(1, math.ceil(invited / 10))
    await replace_screen(
        message.from_user.id,
        referral_screen_text(message.from_user.id, referral_url, page=0),
        image="referrals",
        reply_markup=referrals_kb(message.from_user.id, 0, pages),
    )


@dp.callback_query(F.data.startswith("ref:list:"))
async def referral_list_page(call: CallbackQuery):
    try:
        page = max(0, int(call.data.rsplit(":", 1)[1]))
    except (AttributeError, TypeError, ValueError):
        language = user_language(call.from_user.id)
        invalid_page = {
            "uk": "Некоректний номер сторінки.",
            "ru": "Некорректный номер страницы.",
            "en": "Invalid page number.",
        }[language]
        await call.answer(invalid_page, show_alert=True)
        return
    await call.answer()
    ensure_user(call.from_user)
    referral_url = await referral_link(call.from_user.id)
    invited, _, _, _, _ = referral_report(call.from_user.id)
    pages = max(1, math.ceil(invited / 10))
    page = min(page, pages - 1)
    await replace_screen(
        call.from_user.id,
        referral_screen_text(call.from_user.id, referral_url, page=page),
        image="referrals",
        reply_markup=referrals_kb(call.from_user.id, page, pages),
    )


@dp.callback_query(F.data == "ref:withdraw")
async def referral_withdraw_start(call: CallbackQuery, state: FSMContext):
    ensure_user(call.from_user)
    available = referral_available_stars(call.from_user.id)
    minimum = int(setting("min_withdraw"))
    if available < minimum:
        language = user_language(call.from_user.id)
        message = {
            "uk": f"Мінімум для виводу — {minimum} Stars.",
            "ru": f"Минимум для вывода — {minimum} Stars.",
            "en": f"Minimum withdrawal is {minimum} Stars.",
        }[language]
        await call.answer(
            message,
            show_alert=True,
        )
        return
    await call.answer()
    await state.set_state(Form.referral_withdraw_amount)
    language = user_language(call.from_user.id)
    if language == "ru":
        prompt = (
            "💸 <b>Вывод реферальных Stars</b>\n\n"
            f"Доступно для вывода реферальных Stars: <b>{available} Stars</b>\n"
            f"Минимум: <b>{minimum} Stars</b>\n\n"
            "Введите количество Stars для вывода. Заявка будет обработана так же, "
            "как обычный вывод Stars."
        )
    elif language == "en":
        prompt = (
            "💸 <b>Withdraw referral Stars</b>\n\n"
            f"Referral Stars available to withdraw: <b>{available} Stars</b>\n"
            f"Minimum: <b>{minimum} Stars</b>\n\n"
            "Enter the amount. The request will use the same process as a regular "
            "Stars withdrawal."
        )
    else:
        prompt = (
            "💸 <b>Вивід реферальних Stars</b>\n\n"
            f"Доступно для виводу реферальних Stars: <b>{available} Stars</b>\n"
            f"Мінімум: <b>{minimum} Stars</b>\n\n"
            "Вкажіть кількість Stars. Заявка обробляється так само, як звичайне "
            "виведення Stars."
        )
    await replace_screen(
        call.from_user.id,
        prompt,
        image="referrals",
        reply_markup=cancel_kb(user_language(call.from_user.id)),
    )


@dp.message(Form.referral_withdraw_amount)
async def referral_withdraw_amount(message: Message, state: FSMContext):
    amount_raw = (message.text or "").strip()
    try:
        amount = int(amount_raw)
    except (TypeError, ValueError):
        amount = 0
    language = user_language(message.from_user.id)
    minimum = int(setting("min_withdraw"))
    available = referral_available_stars(message.from_user.id)
    if amount < minimum:
        error = {
            "uk": f"❌ Мінімальна сума виводу — <b>{minimum} Stars</b>.",
            "ru": f"❌ Минимальная сумма вывода — <b>{minimum} Stars</b>.",
            "en": f"❌ Minimum withdrawal is <b>{minimum} Stars</b>.",
        }[language]
        await replace_screen(
            message.from_user.id,
            error,
            image="referrals",
            reply_markup=cancel_kb(language),
        )
        return
    if amount > available:
        error = {
            "uk": f"❌ Доступно лише <b>{available} реферальних Stars</b>.",
            "ru": f"❌ Доступно только <b>{available} реферальных Stars</b>.",
            "en": f"❌ Only <b>{available} referral Stars</b> are available.",
        }[language]
        await replace_screen(
            message.from_user.id,
            error,
            image="referrals",
            reply_markup=cancel_kb(language),
        )
        return
    request_id = None
    try:
        db.execute("BEGIN IMMEDIATE")
        available = referral_available_stars(message.from_user.id)
        if amount < int(setting("min_withdraw")) or amount > available:
            db.rollback()
            await state.clear()
            retry_message = {
                "uk": "❌ Доступний баланс змінився. Перевірте його в розділі "
                "«Реферали» та створіть заявку ще раз.",
                "ru": "❌ Доступный баланс изменился. Проверьте его в разделе "
                "«Рефералы» и создайте заявку ещё раз.",
                "en": "❌ Your available balance changed. Check the Referrals "
                "section and submit the request again.",
            }[language]
            await replace_screen(
                message.from_user.id,
                retry_message,
                image="referrals",
                reply_markup=menu_button_kb(message.from_user.id),
            )
            return
        cur = db.execute(
            """INSERT INTO orders(
                   user_id,order_type,quantity,amount,status,created_at,
                   withdrawal_source
               ) VALUES(?,'withdraw_stars',?,0,'waiting_review',?,'referral')""",
            (message.from_user.id, str(amount), now()),
        )
        request_id = cur.lastrowid
        db.commit()
    except Exception:
        db.rollback()
        raise
    await state.clear()
    if language == "ru":
        confirmation = (
            f"✅ <b>Заявка на вывод реферальных Stars #{request_id} создана</b>\n\n"
            f"💰 Сумма: <b>{amount} Stars</b>\n"
            "Администратор обработает её так же, как обычный вывод Stars."
        )
    elif language == "en":
        confirmation = (
            f"✅ <b>Referral Stars withdrawal request #{request_id} created</b>\n\n"
            f"💰 Amount: <b>{amount} Stars</b>\n"
            "An administrator will process it like a regular Stars withdrawal."
        )
    else:
        confirmation = (
            f"✅ <b>Заявку на вивід реферальних Stars #{request_id} створено</b>\n\n"
            f"💰 Сума: <b>{amount} Stars</b>\n"
            "Адміністратор обробить її так само, як звичайне виведення Stars."
        )
    await replace_screen(
        message.from_user.id,
        confirmation,
        image="referrals",
        reply_markup=menu_button_kb(message.from_user.id),
    )
    user_label = (
        f"@{esc(message.from_user.username)}"
        if message.from_user.username
        else esc(message.from_user.first_name or "без username")
    )
    await notify_admins(
        f"💸 <b>Заявка на вивід реферальних Stars #{request_id}</b>\n\n"
        f"👤 Користувач: {user_label}\n"
        f"🆔 ID: <code>{message.from_user.id}</code>\n"
        f"💰 Сума: <b>{amount} Stars</b>\n"
        f"💳 Доступно після заявки: "
        f"<b>{referral_available_stars(message.from_user.id)} Stars</b>\n"
        f"📌 Джерело балансу: <b>реферальні Stars</b>",
        admin_order_kb(request_id),
    )


async def profile(message: Message):
    ensure_user(message.from_user)
    u = user_row(message.from_user.id)
    language = user_language(message.from_user.id)
    referral_url = await referral_link(message.from_user.id)
    referral_link_text = esc(referral_url) if referral_url else {
        "uk": "Посилання тимчасово недоступне",
        "ru": "Ссылка временно недоступна",
        "en": "Referral link temporarily unavailable",
    }[language]
    ref_available = referral_available_stars(message.from_user.id)
    invited_count = referral_invited_count(message.from_user.id)
    labels = {
        "uk": {
            "title": "Ваш профіль",
            "status": "Статус",
            "registered": "Реєстрація",
            "balance": "Баланс",
            "available": "Доступно",
            "purchases": "Покупки",
            "bought_stars": "Придбано Stars",
            "bought_ton": "Придбано Gram",
            "premium_months": "Telegram Premium (місяців)",
            "spent": "Витрачено",
            "referral_info": "Реферальна інформація",
            "invited": "Запрошено людей",
            "earned": "Зароблено",
            "referral_available": "Доступно для виводу реферальних Stars",
            "link": "Ваше посилання",
            "currency": "грн",
        },
        "ru": {
            "title": "Ваш профиль",
            "status": "Статус",
            "registered": "Регистрация",
            "balance": "Баланс",
            "available": "Доступно",
            "purchases": "Покупки",
            "bought_stars": "Куплено Stars",
            "bought_ton": "Куплено Gram",
            "premium_months": "Telegram Premium (месяцев)",
            "spent": "Потрачено",
            "referral_info": "Реферальная информация",
            "invited": "Приглашено людей",
            "earned": "Заработано",
            "referral_available": "Доступно для вывода реферальных Stars",
            "link": "Ваша ссылка",
            "currency": "грн",
        },
        "en": {
            "title": "Your profile",
            "status": "Status",
            "registered": "Registered",
            "balance": "Balance",
            "available": "Available",
            "purchases": "Purchases",
            "bought_stars": "Stars purchased",
            "bought_ton": "Gram purchased",
            "premium_months": "Telegram Premium (months)",
            "spent": "Spent",
            "referral_info": "Referral information",
            "invited": "People invited",
            "earned": "Earned",
            "referral_available": "Referral Stars available to withdraw",
            "link": "Your referral link",
            "currency": "UAH",
        },
    }[language]
    status_labels = {
        "uk": {"Новачок": "Новачок", "Клієнт": "Клієнт"},
        "ru": {"Новачок": "Новичок", "Клієнт": "Клиент"},
        "en": {"Новачок": "New user", "Клієнт": "Customer"},
    }
    status = status_labels[language].get(u["status"], u["status"] or "—")
    profile_text = (
        f"{pe(MAIN_EMOJI['profile'], '👤')} <b>{labels['title']}</b>\n\n"
        f"{pe(EMOJI_POOL[0], '🆔')} ID: <code>{u['id']}</code>\n"
        f"{pe(EMOJI_POOL[1], '👤')} Username: @{esc(u['username'] or '—')}\n"
        f"{pe(EMOJI_POOL[2], '📊')} {labels['status']}: <b>{esc(status)}</b>\n"
        f"{pe(EMOJI_POOL[3], '📅')} {labels['registered']}: "
        f"<b>{esc(u['registered_at'])}</b>\n\n"
        f"{pe(EMOJI_POOL[4], '💳')} <b>{labels['balance']}</b>\n"
        f"{pe(MAIN_EMOJI['buy_stars'], '⭐')} {labels['available']}: "
        f"<b>{int(u['balance_stars'] or 0)} Stars</b>\n\n"
        f"{pe(EMOJI_POOL[5], '📈')} <b>{labels['purchases']}</b>\n"
        f"{pe(MAIN_EMOJI['buy_stars'], '⭐')} {labels['bought_stars']}: "
        f"<b>{int(u['bought_stars'] or 0)}</b>\n"
        f"{pe(MAIN_EMOJI['buy_gram'], '💎')} {labels['bought_ton']}: "
        f"<b>{float(u['bought_ton'] or 0):g}</b>\n"
        f"{pe(MAIN_EMOJI['premium'], '⭐')} {labels['premium_months']}: "
        f"<b>{int(u['premium_months'] or 0)}</b>\n"
        f"{pe(EMOJI_POOL[7], '💰')} {labels['spent']}: "
        f"<b>{float(u['spent_uah'] or 0):.2f} {labels['currency']}</b>\n\n"
        f"{pe(EMOJI_POOL[8], '👥')} <b>{labels['referral_info']}</b>\n"
        f"• {labels['invited']}: <b>{invited_count}</b>\n"
        f"• {labels['earned']}: "
        f"<b>{int(u['referral_earnings_stars'] or 0)} Stars</b>\n"
        f"• {labels['referral_available']}: <b>{ref_available} Stars</b>\n"
        f"• {labels['link']}:\n{referral_link_text}"
    )
    await replace_screen(
        message.from_user.id,
        profile_text,
        image="profile",
        reply_markup=profile_referral_kb(message.from_user.id, ref_available),
    )


async def calculator(message: Message, state: FSMContext):
    await state.set_state(Form.calculator)
    await replace_screen(
        message.from_user.id,
        "🧮 Вкажіть кількість Stars для розрахунку.",
        image="calculator",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.calculator)
async def calculator_value(message: Message, state: FSMContext):
    try:
        stars = int(message.text)
        if stars < 1:
            raise ValueError
    except (ValueError, TypeError):
        await replace_screen(
            message.from_user.id,
            "❌ Введіть коректне ціле число.",
            image="calculator",
            reply_markup=cancel_kb(),
        )
        return
    amount = stars * float(setting("stars_rate"))
    await state.clear()
    await replace_screen(
        message.from_user.id,
        f"🧮 <b>Розрахунок</b>\n\n⭐ Stars: <b>{stars}</b>\n💰 Вартість: <b>{amount:.2f} грн</b>",
        image="calculator",
        reply_markup=menu_button_kb(message.from_user.id),
    )


async def reviews(message: Message):
    b = InlineKeyboardMarkup(inline_keyboard=[[
        kb_button("Переглянути відгуки", emoji_id=MAIN_EMOJI["reviews"], style="primary", url=setting("reviews_url"))
    ]])
    await replace_screen(
        message.from_user.id,
        f"{pe(MAIN_EMOJI['reviews'], '💬')} <b>Відгуки наших клієнтів</b>\n\n"
        "Тут ви можете переглянути відгуки наших клієнтів 👇",
        image="reviews",
        reply_markup=b,
    )


async def support(message: Message, state: FSMContext):
    await state.set_state(Form.support)
    await replace_screen(
        message.from_user.id,
        f"{pe(MAIN_EMOJI['support'], '🆘')} <b>Опишіть ваше питання або проблему</b>\n\n"
        "За потреби можете додати фото або відео.",
        image="support",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.support)
async def support_message(message: Message, state: FSMContext):
    if message.content_type not in {ContentType.TEXT, ContentType.PHOTO, ContentType.VIDEO}:
        await message.answer("❌ Надішліть текст, фото або відео.")
        return
    await state.clear()
    ensure_user(message.from_user)
    u = user_row(message.from_user.id)
    ticket = db.execute(
        """INSERT INTO support_tickets(user_id,source_message_id,status,created_at)
           VALUES(?,?, 'open', ?)""",
        (message.from_user.id, message.message_id, now()),
    )
    db.commit()
    ticket_id = ticket.lastrowid
    reply_markup = support_reply_kb(ticket_id)
    text = (
        f"🆘 <b>Нове звернення в підтримку</b>\n"
        f"👤 @{esc(u['username'] or 'без_username')}\n"
        f"🆔 <code>{u['id']}</code>\n\n"
        f"{message_html(message) if message.text or message.caption else '[медіа]'}"
    )
    for aid in staff_ids():
        try:
            if message.photo:
                await bot.send_photo(aid, message.photo[-1].file_id, caption=text, reply_markup=reply_markup)
            elif message.video:
                await bot.send_video(aid, message.video.file_id, caption=text, reply_markup=reply_markup)
            else:
                await bot.send_message(aid, text, reply_markup=reply_markup)
        except Exception:
            pass
    await replace_screen(
        message.from_user.id,
        "✅ Звернення передано в підтримку.",
        image="support",
        reply_markup=menu_button_kb(message.from_user.id),
    )


@dp.callback_query(F.data.startswith("support_claim:"))
async def support_claim(call: CallbackQuery):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    ticket_id = int(call.data.split(":", 1)[1])
    ticket = db.execute(
        "SELECT * FROM support_tickets WHERE id=?", (ticket_id,)
    ).fetchone()
    if not ticket or ticket["status"] != "open":
        await call.answer("Звернення вже взято або закрито.", show_alert=True)
        return
    db.execute(
        """UPDATE support_tickets SET status='claimed',claimed_by=?,claimed_at=?
           WHERE id=? AND status='open'""",
        (call.from_user.id, now(), ticket_id),
    )
    db.commit()
    await call.answer("Звернення взято в роботу.")
    try:
        await call.message.edit_reply_markup(
            reply_markup=support_reply_ready_kb(ticket_id)
        )
    except Exception:
        pass
    await call.message.answer(
        f"📥 Звернення #{ticket_id} взято модератором <code>{call.from_user.id}</code>.\n"
        "Тепер можна відповісти клієнту."
    )


@dp.callback_query(F.data.startswith("support_reply:"))
async def support_reply_start(call: CallbackQuery, state: FSMContext):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    ticket_id = int(call.data.split(":", 1)[1])
    ticket = db.execute(
        "SELECT * FROM support_tickets WHERE id=?", (ticket_id,)
    ).fetchone()
    if not ticket or ticket["status"] != "claimed" or ticket["claimed_by"] != call.from_user.id:
        await call.answer("Звернення вже закрито або ще не взяте в роботу.", show_alert=True)
        return
    await call.answer()
    await state.update_data(
        support_reply_ticket_id=ticket_id,
        support_reply_user_id=ticket["user_id"],
    )
    await state.set_state(Form.support_reply)
    await call.message.answer(
        "✍️ Напишіть відповідь клієнту.\nМожна надіслати текст, фото або відео.",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.support_reply)
async def send_support_reply(message: Message, state: FSMContext):
    if not is_staff(message.from_user.id):
        return
    data = await state.get_data()
    ticket_id = data.get("support_reply_ticket_id")
    user_id = data.get("support_reply_user_id")
    ticket = db.execute(
        "SELECT * FROM support_tickets WHERE id=?", (ticket_id,)
    ).fetchone() if ticket_id else None
    if not user_id or not ticket or ticket["claimed_by"] != message.from_user.id:
        await state.clear()
        await message.answer("❌ Звернення не взяте вами в роботу.")
        return
    await state.clear()
    reply_text = message.text or message.caption or "[медіаповідомлення від підтримки]"
    try:
        if message.text:
            await user_send(user_id, message_html(message))
        else:
            await bot.copy_message(chat_id=user_id, from_chat_id=message.chat.id, message_id=message.message_id)
            await user_send(user_id, "📩 Підтримка надіслала тобі медіаповідомлення. Переглянь його в чаті з ботом.")
    except Exception as exc:
        await message.answer(
            f"❌ Не вдалося надіслати відповідь клієнту: {esc(exc)}",
            reply_markup=menu_button_kb(message.from_user.id),
        )
        return
    db.execute(
        "UPDATE support_tickets SET status='closed' WHERE id=?",
        (ticket_id,),
    )
    db.commit()
    mini_store_reply(ticket_id, reply_text)
    await message.answer(
        f"✅ Відповідь на звернення #{ticket_id} надіслано клієнту.",
        reply_markup=moderator_menu_kb() if not is_admin(message.from_user.id) else admin_menu_kb(),
    )


@dp.callback_query(F.data.startswith("stars_sell:sent:"))
async def stars_sell_user_mark_sent(call: CallbackQuery):
    try:
        ticket_id = int(call.data.rsplit(":", 1)[1])
    except ValueError:
        await call.answer("Некоректна заявка.", show_alert=True)
        return
    row = db.execute("SELECT * FROM stars_sell_requests WHERE ticket_id=?", (ticket_id,)).fetchone()
    if not row or int(row["user_id"]) != call.from_user.id:
        await call.answer("Ця заявка не належить вам.", show_alert=True)
        return
    if row["status"] != "waiting_transfer":
        await call.answer("Заявку вже оновлено.", show_alert=True)
        return
    cur = db.execute("UPDATE stars_sell_requests SET status='seller_sent',updated_at=? WHERE ticket_id=? AND status='waiting_transfer'",
                     (now(), ticket_id))
    db.commit()
    if cur.rowcount != 1:
        await call.answer("Заявку вже оновлено.", show_alert=True)
        return
    await call.answer("Повідомлення надіслано адміністратору.")
    await user_send(row["user_id"], f"📨 Ви повідомили, що передали Stars за заявкою #{ticket_id}. Очікуйте ручної перевірки надходження.")
    await notify_admins(
        f"⭐ <b>Продавець повідомив про передачу Stars · заявка #{ticket_id}</b>\n"
        f"Користувач: <code>{row['user_id']}</code>\n"
        f"Передано: <b>{row['stars_sent']} Stars</b> · очікуване зарахування: <b>{row['stars_received']} Stars</b>\n"
        f"До виплати: <b>{float(row['payout_uah']):.2f} грн</b>\n"
        "Перевірте фактичне надходження перед підтвердженням.",
        stars_sell_admin_kb(ticket_id, "seller_sent"),
    )
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass


@dp.callback_query(F.data.startswith("stars_sell:received:"))
async def stars_sell_admin_received(call: CallbackQuery):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    try:
        ticket_id = int(call.data.rsplit(":", 1)[1])
    except ValueError:
        await call.answer("Некоректна заявка.", show_alert=True)
        return
    if not await stars_sell_set_status(ticket_id, "received", call.from_user.id):
        await call.answer("Заявка вже оброблена або ще не підтверджена продавцем.", show_alert=True)
        return
    await call.answer("Отримання підтверджено.")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await call.message.answer(f"Заявка на продаж Stars #{ticket_id}: отримання підтверджено.",
                              reply_markup=stars_sell_admin_kb(ticket_id, "received"))


@dp.callback_query(F.data.startswith("stars_sell:paid:"))
async def stars_sell_admin_paid(call: CallbackQuery):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    try:
        ticket_id = int(call.data.rsplit(":", 1)[1])
    except ValueError:
        await call.answer("Некоректна заявка.", show_alert=True)
        return
    if not await stars_sell_set_status(ticket_id, "paid", call.from_user.id):
        await call.answer("Спочатку підтвердьте отримання Stars.", show_alert=True)
        return
    row = db.execute("SELECT * FROM stars_sell_requests WHERE ticket_id=?", (ticket_id,)).fetchone()
    if not row:
        await call.answer("Заявку не знайдено.", show_alert=True)
        return
    db.execute(
        """INSERT INTO orders(user_id,order_type,quantity,amount,status,created_at,admin_note)
           VALUES(?,?,?,?,?,?,?)""",
        (row["user_id"], "sell_stars", f"{int(row['stars_sent'])} Stars",
         0, "completed", now(), f"stars_sell_ticket:{ticket_id}"),
    )
    db.commit()
    review_row = db.execute(
        "SELECT id FROM orders WHERE order_type='sell_stars' AND admin_note=?",
        (f"stars_sell_ticket:{ticket_id}",),
    ).fetchone()
    if review_row:
        await send_review_request({"id": review_row["id"]})
    await call.answer("Виплату позначено як відправлену.")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await call.message.answer(f"Заявку на продаж Stars #{ticket_id} завершено.")


@dp.callback_query(F.data.startswith("stars_sell:cancel:"))
async def stars_sell_admin_cancel(call: CallbackQuery):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    try:
        ticket_id = int(call.data.rsplit(":", 1)[1])
    except ValueError:
        await call.answer("Некоректна заявка.", show_alert=True)
        return
    if not await stars_sell_set_status(ticket_id, "cancelled", call.from_user.id):
        await call.answer("Не вдалося скасувати заявку.", show_alert=True)
        return
    await call.answer("Заявку скасовано.")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await call.message.answer(f"Заявку на продаж Stars #{ticket_id} скасовано.")


@dp.callback_query(F.data.startswith("ton_sell:address:"))
async def ton_sell_address_start(call: CallbackQuery, state: FSMContext):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    try:
        ticket_id = int(call.data.rsplit(":", 1)[1])
    except ValueError:
        await call.answer("Некоректна заявка.", show_alert=True)
        return
    row = db.execute("SELECT * FROM ton_sell_requests WHERE ticket_id=?", (ticket_id,)).fetchone()
    if not row or row["status"] != "new":
        await call.answer("Заявку вже оброблено або адресу надіслано.", show_alert=True)
        return
    await call.answer()
    await state.update_data(ton_sell_ticket_id=ticket_id, ton_sell_user_id=int(row["user_id"]))
    await state.set_state(Form.ton_sell_wallet)
    await call.message.answer(f"Введіть Gram-адресу для заявки #{ticket_id}. Вона буде надіслана клієнту.")


@dp.message(Form.ton_sell_wallet)
async def ton_sell_wallet_entered(message: Message, state: FSMContext):
    if not is_staff(message.from_user.id):
        return
    wallet = (message.text or "").strip()
    if len(wallet) < 10 or len(wallet) > 200:
        await message.answer("❌ Перевірте Gram-адресу та надішліть її ще раз.")
        return
    data = await state.get_data()
    ticket_id = int(data.get("ton_sell_ticket_id") or 0)
    user_id = int(data.get("ton_sell_user_id") or 0)
    row = db.execute("SELECT * FROM ton_sell_requests WHERE ticket_id=?", (ticket_id,)).fetchone()
    if not row or row["user_id"] != user_id or row["status"] != "new":
        await state.clear()
        await message.answer("Заявку вже змінено або не знайдено.")
        return
    db.execute("UPDATE ton_sell_requests SET wallet_address=?,status='awaiting_transfer',updated_at=? WHERE ticket_id=? AND status='new'",
               (wallet, now(), ticket_id))
    db.commit()
    await state.clear()
    mini_store_reply(ticket_id, f"Gram-адреса для переказу: {wallet}")
    await user_send(user_id,
        f"💎 <b>Gram-адреса для заявки #{ticket_id}</b>\n\n"
        f"<code>{esc(wallet)}</code>\n\n"
        "Після переказу дочекайтеся перевірки адміністратором. Не надсилайте кошти, якщо адреса або умови не збігаються з вашою заявкою."
    )
    await notify_admins(
        f"📨 Gram-адресу для заявки #{ticket_id} надіслано клієнту.\n"
        f"Клієнт: <code>{user_id}</code>\nАдреса: <code>{esc(wallet)}</code>\n"
        "Після перевірки надходження Gram натисніть кнопку виплати.",
        ton_sell_paid_kb(ticket_id),
    )
    await message.answer(f"✅ Gram-адресу для заявки #{ticket_id} надіслано клієнту.")


@dp.callback_query(F.data.startswith("ton_sell:paid:"))
async def ton_sell_mark_paid(call: CallbackQuery):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    try:
        ticket_id = int(call.data.rsplit(":", 1)[1])
    except ValueError:
        await call.answer("Некоректна заявка.", show_alert=True)
        return
    db.execute("BEGIN IMMEDIATE")
    try:
        row = db.execute("SELECT * FROM ton_sell_requests WHERE ticket_id=?", (ticket_id,)).fetchone()
        if not row or row["status"] != "awaiting_transfer":
            db.rollback()
            await call.answer("Заявка вже оброблена або ще не має Gram-адреси.", show_alert=True)
            return
        db.execute("UPDATE ton_sell_requests SET status='paid',updated_at=? WHERE ticket_id=? AND status='awaiting_transfer'",
                   (now(), ticket_id))
        # The paid acquisition rate becomes the current Gram inventory cost basis.
        db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", ("ton_cost_rate", str(row["rate"])))
        db.execute("UPDATE support_tickets SET status='closed' WHERE id=?", (ticket_id,))
        review_order = db.execute(
            """INSERT INTO orders(user_id,order_type,quantity,amount,status,created_at,admin_note,cost_amount)
               VALUES(?,?,?,?,?,?,?,?)""",
            (row["user_id"], "sell_ton",
             f"{float(row['amount']):g} Gram · виплата {float(row['total_uah']):g} грн",
             0, "completed", now(), f"ton_sell_ticket:{ticket_id}", float(row["total_uah"] or 0)),
        )
        review_order_id = review_order.lastrowid
        db.commit()
    except Exception:
        db.rollback()
        raise
    previous = db.execute("SELECT reply FROM mini_requests WHERE ticket_id=?", (ticket_id,)).fetchone()
    old_reply = str(previous["reply"] or "") if previous else ""
    mini_store_reply(ticket_id, (old_reply + "\n\n✅ Виплату відправлено. Заявку завершено.").strip())
    await user_send(row["user_id"], f"✅ <b>Виплату за продаж Gram у заявці #{ticket_id} відправлено.</b> Дякуємо!")
    await send_review_request({"id": review_order_id})
    await call.answer("Виплату позначено як відправлену.")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await call.message.answer(f"Заявку на продаж Gram #{ticket_id} завершено.")


async def send_pending_support_tickets(admin_chat_id):
    tickets = db.execute(
        """SELECT * FROM support_tickets
           WHERE status='open' ORDER BY id ASC"""
    ).fetchall()
    delivered = 0
    for ticket in tickets:
        markup = support_reply_kb(ticket["id"])
        try:
            await bot.copy_message(
                chat_id=admin_chat_id,
                from_chat_id=ticket["user_id"],
                message_id=ticket["source_message_id"],
                reply_markup=markup,
            )
            delivered += 1
        except Exception:
            await bot.send_message(
                admin_chat_id,
                f"🆘 <b>Звернення #{ticket['id']}</b>\n"
                f"🆔 Користувач: <code>{ticket['user_id']}</code>",
                reply_markup=markup,
            )
    return delivered


@dp.callback_query(F.data == "adm:support_queue")
async def adm_support_queue(call: CallbackQuery):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()
    delivered = await send_pending_support_tickets(call.message.chat.id)
    count = db.execute(
        "SELECT COUNT(*) AS c FROM support_tickets WHERE status='open'"
    ).fetchone()["c"]
    await call.message.answer(
        f"🆘 Відкритих звернень: <b>{count}</b>\n"
        f"Повторно надіслано вам: <b>{delivered}</b>.",
        reply_markup=moderator_menu_kb() if not is_admin(call.from_user.id) else admin_menu_kb(),
    )


@dp.callback_query(F.data == "admin:back")
async def admin_back(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.clear()
    await call.message.edit_text("⚙️ <b>Адмін-панель</b>", reply_markup=admin_menu_kb())


@dp.message(Command("setstart"))
async def command_set_start_text(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await state.clear()
    b = InlineKeyboardBuilder()
    for language, title in LANGUAGE_NAMES.items():
        b.row(kb_button(
            f"📝 {title}",
            emoji_id=EMOJI_POOL[27],
            style="primary",
            callback_data=f"adm:ui:welcome:{language}",
        ))
    await message.answer(
        "📝 <b>Зміна стартового повідомлення</b>\n\n"
        "Оберіть мову, а потім надішліть повідомлення з потрібним форматуванням. "
        "Можна використовувати жирний/курсив, посилання, звичайні та Premium Emoji.",
        reply_markup=b.as_markup(),
    )


@dp.message(Command("setbanner"))
async def command_set_start_banner(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await state.clear()
    await state.update_data(ui_banner_key="welcome")
    await state.set_state(Form.ui_banner)
    await message.answer(
        "🖼 <b>Зміна стартового банера</b>\n\n"
        "Надішліть сюди фото одним повідомленням. Воно стане банером стартового повідомлення "
        "в самому Telegram-боті. Фото збережеться після перезапуску.",
        reply_markup=cancel_kb(),
    )


def tech_panel_markup():
    on = tech_state()[0]
    b = InlineKeyboardBuilder()
    b.row(kb_button("🟢 Вимкнути технічну перерву" if on else "🔴 Увімкнути технічну перерву",
                    style="success" if on else "danger", callback_data="adm:tech:toggle"))
    b.row(kb_button("📝 Змінити текст", style="primary", callback_data="adm:tech:text"))
    b.row(back_inline("admin:back"))
    return b.as_markup()


def tech_panel_text():
    on, text = tech_state()
    return ("🛠 <b>Технічна перерва</b>\n\n"
            f"Стан: <b>{'УВІМКНЕНО — бот і Mini App закриті для користувачів' if on else 'вимкнено'}</b>\n"
            "Адміністратори та персонал працюють як зазвичай.\n\n"
            "<b>Текст для користувачів:</b>\n" + html.escape(text))


@dp.callback_query(F.data == "adm:tech")
async def adm_tech(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()
    await state.clear()
    await call.message.answer(tech_panel_text(), reply_markup=tech_panel_markup())


@dp.callback_query(F.data == "adm:tech:toggle")
async def adm_tech_toggle(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    set_setting("tech_on", "0" if tech_state()[0] else "1")
    await call.answer("Технічну перерву " + ("увімкнено" if tech_state()[0] else "вимкнено"))
    try:
        await call.message.edit_text(tech_panel_text(), reply_markup=tech_panel_markup())
    except Exception:
        await call.message.answer(tech_panel_text(), reply_markup=tech_panel_markup())


@dp.callback_query(F.data == "adm:tech:text")
async def adm_tech_text(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()
    await state.set_state(Form.tech_text)
    await call.message.answer(
        "📝 Надішліть текст, який побачать користувачі під час технічної перерви (до 1000 символів).\n"
        "Щоб повернути стандартний текст — надішліть «-».",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.tech_text)
async def adm_tech_text_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    raw = (message.text or "").strip()
    if not raw:
        await message.answer("Надішліть текстове повідомлення.")
        return
    set_setting("tech_text", "" if raw == "-" else raw[:1000])
    await state.clear()
    await message.answer("✅ Текст збережено.\n\n" + tech_panel_text(), reply_markup=tech_panel_markup())


@dp.callback_query(F.data == "adm:start_settings")
async def adm_start_settings(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()
    await state.clear()
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        "📝 Змінити стартовий текст",
        emoji_id=EMOJI_POOL[27],
        style="primary",
        callback_data="adm:ui:welcome",
    ))
    b.row(kb_button(
        "🖼 Змінити стартовий банер",
        emoji_id=EMOJI_POOL[27],
        style="primary",
        callback_data="adm:start:banner",
    ))
    b.row(back_inline("admin:back"))
    await call.message.answer(
        "⚙️ <b>Стартове повідомлення бота</b>\n\n"
        "Усе змінюється прямо тут, у чаті з ботом — не в Mini App.\n"
        "Також доступні команди: <code>/setstart</code> і <code>/setbanner</code>.",
        reply_markup=b.as_markup(),
    )


@dp.callback_query(F.data == "adm:start:banner")
async def adm_start_banner_from_menu(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()
    await state.clear()
    await state.update_data(ui_banner_key="welcome")
    await state.set_state(Form.ui_banner)
    await call.message.answer(
        "🖼 <b>Зміна стартового банера</b>\n\n"
        "Надішліть фото одним повідомленням прямо сюди в чат. "
        "Воно буде показуватися над стартовим текстом у боті.",
        reply_markup=cancel_kb(),
    )


@dp.callback_query(F.data == "adm:ui")
async def adm_ui(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()
    await state.clear()
    await call.message.edit_text(
        "🎨 <b>Оформлення бота</b>\n\n"
        "Тут можна змінити банери стартових екранів, тексти кнопок, "
        "кольори та Telegram Premium Emoji.\n\n"
        "Усі зміни зберігаються в SQLite і не скидаються після перезапуску.",
        reply_markup=ui_admin_kb(),
    )


@dp.callback_query(F.data.startswith("adm:ui:banner:"))
async def adm_ui_banner_start(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    banner_key = call.data.rsplit(":", 1)[1]
    if banner_key not in UI_BANNER_KEYS:
        await call.answer("Невідомий банер.", show_alert=True)
        return
    await call.answer()
    await state.update_data(ui_banner_key=banner_key)
    await state.set_state(Form.ui_banner)
    current = setting(f"banner_{banner_key}")
    label = UI_BANNER_TITLES[banner_key]
    await call.message.answer(
        f"🖼 <b>Банер: {esc(label)}</b>\n\n"
        f"Поточний стан: <b>{'власний банер' if current else 'стандартний банер'}</b>\n\n"
        "Надішліть нове фото одним повідомленням. Telegram file_id буде "
        "збережено, тому банер не зникне після перезапуску.",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.ui_banner, F.photo)
async def adm_ui_banner_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    data = await state.get_data()
    banner_key = data.get("ui_banner_key")
    if banner_key not in UI_BANNER_KEYS:
        await state.clear()
        await message.answer("❌ Не вдалося визначити банер.", reply_markup=admin_menu_kb())
        return
    set_setting(f"banner_{banner_key}", message.photo[-1].file_id)
    await state.clear()
    await message.answer(
        "✅ Банер збережено. Він використовуватиметься надалі й не скинеться сам.",
        reply_markup=ui_admin_kb(),
    )


@dp.message(Form.ui_banner)
async def adm_ui_banner_invalid(message: Message):
    if is_admin(message.from_user.id):
        await message.answer("❌ Надішліть саме фото банера або натисніть «Скасувати».")


@dp.callback_query(F.data.startswith("adm:ui:banner_reset:"))
async def adm_ui_banner_reset(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    banner_key = call.data.rsplit(":", 1)[1]
    if banner_key not in UI_BANNER_KEYS:
        await call.answer("Невідомий банер.", show_alert=True)
        return
    await state.clear()
    delete_setting(f"banner_{banner_key}")
    await call.answer("Банер скинуто.")
    await call.message.edit_text(
        "🎨 <b>Оформлення бота</b>\n\n"
        "Виберіть банер для зміни. ✅ означає, що встановлено власне фото; "
        "▫️ — використовується стандартне зображення.",
        reply_markup=ui_admin_kb(),
    )


@dp.callback_query(F.data == "adm:ui:buttons")
async def adm_ui_buttons(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()
    await call.message.edit_text(
        "✏️ <b>Кнопки головного меню</b>\n\n"
        "Оберіть кнопку. Для кожної можна змінити колір, текст і Premium Emoji. "
        "Виберіть «Прозора — без кольору», щоб повернути стандартне оформлення Telegram.",
        reply_markup=ui_buttons_admin_kb(),
    )


@dp.callback_query(F.data.startswith("adm:ui:button:"))
async def adm_ui_button(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    key = call.data.rsplit(":", 1)[1]
    if key not in MENU_BUTTON_TITLES:
        await call.answer("Кнопку не знайдено.", show_alert=True)
        return
    await call.answer()
    label_lines = "\n".join(
        f"• {LANGUAGE_NAMES[language]}: <code>{esc(menu_label(key, language))}</code>"
        for language in LANGUAGE_NAMES
    )
    custom_emoji = setting(f"menu_emoji:{key}")
    emoji_status = custom_emoji or f"стандартний ({MENU_DEFAULT_EMOJI[key]})"
    await call.message.edit_text(
        f"✏️ <b>{esc(MENU_BUTTON_TITLES[key])}</b>\n\n"
        f"{label_lines}\n\n"
        f"🎨 Стиль: <b>{'без кольору' if menu_style(key) == 'transparent' else menu_style(key)}</b>\n"
        f"✨ Premium Emoji: <code>{esc(emoji_status)}</code>\n\n"
        "Premium Emoji надсилається окремим повідомленням у відповідному пункті.",
        reply_markup=ui_button_admin_kb(key),
    )


@dp.callback_query(F.data.startswith("adm:ui:label:"))
async def adm_ui_button_label_start(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    parts = call.data.split(":")
    if len(parts) != 5:
        await call.answer("Некоректні дані.", show_alert=True)
        return
    _, _, _, key, language = parts
    if key not in MENU_BUTTON_TITLES or language not in LANGUAGE_NAMES:
        await call.answer("Кнопку або мову не знайдено.", show_alert=True)
        return
    await call.answer()
    await state.update_data(ui_button_key=key, ui_button_language=language)
    await state.set_state(Form.ui_button_label)
    await call.message.answer(
        f"✏️ Надішліть новий текст кнопки <b>{esc(MENU_BUTTON_TITLES[key])}</b> "
        f"мовою <b>{LANGUAGE_NAMES[language]}</b>.\n\n"
        "Telegram-кнопки підтримують лише звичайний текст і Premium Emoji; "
        "жирний шрифт та цитати для напису кнопки недоступні.\n\n"
        "Можна додати Telegram Premium Emoji до повідомлення — він буде "
        "збережений як іконка кнопки.",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.ui_button_label)
async def adm_ui_button_label_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    value = (message.text or "").strip()
    if not value:
        await message.answer("❌ Текст кнопки не може бути порожнім.")
        return
    data = await state.get_data()
    key = data.get("ui_button_key")
    language = data.get("ui_button_language")
    if key not in MENU_BUTTON_TITLES or language not in LANGUAGE_NAMES:
        await state.clear()
        await message.answer("❌ Налаштування кнопки втрачено.", reply_markup=ui_admin_kb())
        return
    set_setting(f"menu_label:{key}:{language}", value)
    emoji_id = custom_emoji_id_from_message(message)
    if emoji_id:
        set_setting(f"menu_emoji:{key}", emoji_id)
    await state.clear()
    await message.answer(
        f"✅ Текст кнопки для {LANGUAGE_NAMES[language]} збережено.",
        reply_markup=ui_button_admin_kb(key),
    )


@dp.callback_query(F.data.startswith("adm:ui:emoji:"))
async def adm_ui_button_emoji_start(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    key = call.data.rsplit(":", 1)[1]
    if key not in MENU_BUTTON_TITLES:
        await call.answer("Кнопку не знайдено.", show_alert=True)
        return
    await call.answer()
    await state.update_data(ui_button_key=key)
    await state.set_state(Form.ui_button_emoji)
    await call.message.answer(
        f"✨ Надішліть одним повідомленням Telegram Premium Emoji "
        f"для кнопки «{esc(MENU_BUTTON_TITLES[key])}».",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.ui_button_emoji)
async def adm_ui_button_emoji_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    emoji_id = custom_emoji_id_from_message(message)
    if not emoji_id:
        await message.answer("❌ Не бачу Telegram Premium Emoji. Надішліть саме Premium Emoji.")
        return
    key = (await state.get_data()).get("ui_button_key")
    if key not in MENU_BUTTON_TITLES:
        await state.clear()
        await message.answer("❌ Налаштування кнопки втрачено.", reply_markup=ui_admin_kb())
        return
    set_setting(f"menu_emoji:{key}", emoji_id)
    await state.clear()
    await message.answer("✅ Premium Emoji кнопки збережено.", reply_markup=ui_button_admin_kb(key))


@dp.callback_query(F.data.startswith("adm:ui:style:"))
async def adm_ui_button_style(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    parts = call.data.split(":")
    if len(parts) != 5:
        await call.answer("Некоректні дані.", show_alert=True)
        return
    key, style = parts[3], parts[4]
    if key not in MENU_BUTTON_TITLES or style not in {
        "primary", "success", "danger", "transparent"
    }:
        await call.answer("Некоректний колір кнопки.", show_alert=True)
        return
    set_setting(f"menu_style:{key}", style)
    await adm_ui_button(call)


@dp.callback_query(F.data.startswith("adm:ui:reset_button:"))
async def adm_ui_reset_button(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    key = call.data.rsplit(":", 1)[1]
    if key not in MENU_BUTTON_TITLES:
        await call.answer("Кнопку не знайдено.", show_alert=True)
        return
    for language in LANGUAGE_NAMES:
        delete_setting(f"menu_label:{key}:{language}")
    delete_setting(f"menu_emoji:{key}")
    delete_setting(f"menu_style:{key}")
    await adm_ui_button(call)


@dp.callback_query(F.data == "adm:ui:welcome")
async def adm_ui_welcome_start(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()
    b = InlineKeyboardBuilder()
    for language, title in LANGUAGE_NAMES.items():
        b.row(kb_button(
            f"📝 {title}",
            emoji_id=EMOJI_POOL[27],
            style="primary",
            callback_data=f"adm:ui:welcome:{language}",
        ))
    b.row(back_inline("adm:ui"))
    await call.message.edit_text(
        "📝 <b>Текст стартового меню</b>\n\nОберіть мову для редагування тексту.",
        reply_markup=b.as_markup(),
    )


@dp.callback_query(F.data.startswith("adm:ui:welcome:"))
async def adm_ui_welcome_language(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    language = call.data.rsplit(":", 1)[1]
    if language not in LANGUAGE_NAMES:
        await call.answer("Мову не знайдено.", show_alert=True)
        return
    await call.answer()
    await state.update_data(ui_welcome_language=language)
    await state.set_state(Form.ui_welcome_text)
    current = setting(f"welcome_text:{language}") or "стандартний текст"
    await call.message.answer(
        f"📝 Надішліть новий текст старту для <b>{LANGUAGE_NAMES[language]}</b>.\n\n"
        f"Поточне значення: <code>{esc(current)}</code>\n\n"
        "Перед відправленням виділіть потрібні фрагменти та застосуйте "
        "форматування Telegram — жирний шрифт, курсив, цитату, посилання тощо. "
        "Бот збереже його автоматично; HTML-теги вводити не потрібно.",
        reply_markup=cancel_kb(),
    )


@dp.callback_query(F.data == "adm:ui:start_button")
async def adm_ui_start_button_start(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()
    await state.set_state(Form.ui_start_button)
    current = setting("start_button_text") or "🛍 Відкрити магазин"
    await call.message.answer(
        f"🛍 Надішліть новий текст кнопки, що відкриває магазин.\n\n"
        "Це напис на самій кнопці — Telegram не підтримує в ньому Premium Emoji "
        "чи форматування, лише звичайний текст і звичайні emoji.\n\n"
        f"Поточний: <code>{esc(current)}</code>",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.ui_start_button)
async def adm_ui_start_button_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    value = (message.text or "").strip()
    if not value:
        await message.answer("❌ Надішліть текст кнопки одним повідомленням.")
        return
    set_setting("start_button_text", value)
    await state.clear()
    await message.answer("✅ Текст кнопки збережено.", reply_markup=ui_admin_kb())


@dp.message(Form.ui_welcome_text)
async def adm_ui_welcome_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    # aiogram serializes Telegram entities to safe HTML, preserving the
    # formatting the administrator applied in Telegram (bold, quotes, links,
    # custom emoji, and other supported entities).
    value = message_html(message).strip()
    language = (await state.get_data()).get("ui_welcome_language")
    if language not in LANGUAGE_NAMES or not value:
        await message.answer("❌ Надішліть текст старту одним повідомленням.")
        return
    set_setting(f"welcome_text:{language}", value)
    await state.clear()
    await message.answer("✅ Текст стартового меню збережено.", reply_markup=ui_admin_kb())


@dp.callback_query(F.data == "adm:ui:reset")
async def adm_ui_reset(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()
    await call.message.edit_text(
        "⚠️ <b>Скинути все оформлення?</b>\n\n"
        "Буде скинуто лише банери, тексти старту, тексти кнопок, кольори "
        "та Premium Emoji. Платежі, користувачі й замовлення не зміняться.",
        reply_markup=ui_reset_confirm_kb(),
    )


@dp.callback_query(F.data == "adm:ui:reset:confirm")
async def adm_ui_reset_confirm(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    for banner_key in UI_BANNER_KEYS:
        delete_setting(f"banner_{banner_key}")
    delete_settings_like("menu_label:%")
    delete_settings_like("menu_emoji:%")
    delete_settings_like("menu_style:%")
    delete_settings_like("welcome_text:%")
    await call.answer("Оформлення скинуто.")
    await call.message.edit_text(
        "✅ Оформлення повернуто до стандартних значень.",
        reply_markup=ui_admin_kb(),
    )


@dp.callback_query(F.data == "adm:required_channels")
async def adm_required_channels(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    channels = db.execute(
        "SELECT * FROM required_channels ORDER BY id"
    ).fetchall()
    if channels:
        lines = "\n".join(
            f"• <b>#{row['id']} {esc(row['title'])}</b> — "
            f"<code>{esc(row['chat_id'])}</code> — "
            f"{'увімкнено' if row['active'] else 'вимкнено'}"
            for row in channels
        )
    else:
        lines = "Канали ще не додані."
    await call.message.edit_text(
        "📢 <b>Обов’язкові підписки</b>\n\n"
        f"{lines}\n\n"
        "Бот має бути адміністратором кожного каналу або групи, "
        "інакше Telegram не зможе перевірити підписку.",
        reply_markup=required_channels_admin_kb(),
    )


@dp.callback_query(F.data == "required_admin:add")
async def required_channel_add_start(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.update_data(required_channel_id=None)
    await state.set_state(Form.required_channel)
    await call.message.answer(
        "➕ <b>Додати обов’язковий канал або групу</b>\n\n"
        "Надішліть одним повідомленням тільки публічне посилання:\n"
        "<code>https://t.me/username</code>\n\n"
        "Бот сам отримає назву, ID і перевірить, що він адміністратор "
        "каналу або групи.",
        reply_markup=cancel_kb(),
    )


@dp.callback_query(F.data.startswith("required_admin:edit:"))
async def required_channel_edit_menu(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        return
    channel_id = int(call.data.rsplit(":", 1)[1])
    channel = db.execute(
        "SELECT * FROM required_channels WHERE id=?", (channel_id,)
    ).fetchone()
    if not channel:
        await call.answer("Канал не знайдено.", show_alert=True)
        return
    await call.answer()
    builder = InlineKeyboardBuilder()
    builder.row(kb_button(
        "✏️ Змінити дані",
        emoji_id=EMOJI_POOL[27],
        style="primary",
        callback_data=f"required_admin:update:{channel_id}",
    ))
    builder.row(kb_button(
        "⏯ Увімкнути / вимкнути",
        emoji_id=EMOJI_POOL[16],
        style="primary",
        callback_data=f"required_admin:toggle:{channel_id}",
    ))
    builder.row(kb_button(
        "🗑 Видалити",
        emoji_id=EMOJI_POOL[3],
        style="danger",
        callback_data=f"required_admin:delete:{channel_id}",
    ))
    builder.row(back_inline("adm:required_channels"))
    await call.message.edit_text(
        f"📢 <b>{esc(channel['title'])}</b>\n\n"
        f"Chat ID: <code>{esc(channel['chat_id'])}</code>\n"
        f"Посилання: {esc(channel['invite_url'])}\n"
        f"Статус: <b>{'увімкнено' if channel['active'] else 'вимкнено'}</b>",
        reply_markup=builder.as_markup(),
    )


@dp.callback_query(F.data.startswith("required_admin:update:"))
async def required_channel_update_start(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    channel_id = int(call.data.rsplit(":", 1)[1])
    if not db.execute("SELECT 1 FROM required_channels WHERE id=?", (channel_id,)).fetchone():
        await call.answer("Канал не знайдено.", show_alert=True)
        return
    await call.answer()
    await state.update_data(required_channel_id=channel_id)
    await state.set_state(Form.required_channel)
    await call.message.answer(
        "✏️ Надішліть тільки нове публічне посилання:\n"
        "<code>https://t.me/username</code>",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.required_channel)
async def required_channel_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    raw_link = (message.text or "").strip()
    if not raw_link or "|" in raw_link:
        await message.answer(
            "❌ Надішліть тільки одне публічне посилання виду "
            "<code>https://t.me/username</code>."
        )
        return

    try:
        chat_id, title, invite_url = await resolve_required_chat_link(raw_link)
    except ValueError as exc:
        await message.answer(f"❌ {esc(exc)}")
        return
    except Exception as exc:
        print(f"Unable to resolve required chat link {raw_link!r}: {exc}", flush=True)
        await message.answer(
            "❌ Не вдалося знайти цей канал або групу. Перевірте посилання і "
            "права адміністратора бота."
        )
        return

    data = await state.get_data()
    channel_id = data.get("required_channel_id")
    try:
        if channel_id:
            db.execute(
                """UPDATE required_channels
                   SET title=?,chat_id=?,invite_url=?,updated_at=?
                   WHERE id=?""",
                (title, chat_id, invite_url, now(), channel_id),
            )
        else:
            db.execute(
                """INSERT INTO required_channels
                   (title,chat_id,invite_url,active,created_at,updated_at)
                   VALUES(?,?,?,1,?,?)""",
                (title, chat_id, invite_url, now(), now()),
            )
        db.commit()
    except sqlite3.IntegrityError:
        await message.answer("❌ Такий chat_id уже є в списку каналів.")
        return
    await state.clear()
    await message.answer(
        "✅ Обов’язковий канал збережено. Налаштування не скинеться після перезапуску.",
        reply_markup=required_channels_admin_kb(),
    )


@dp.callback_query(F.data.startswith("required_admin:toggle:"))
async def required_channel_toggle(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        return
    channel_id = int(call.data.rsplit(":", 1)[1])
    db.execute(
        "UPDATE required_channels SET active=CASE active WHEN 1 THEN 0 ELSE 1 END, updated_at=? WHERE id=?",
        (now(), channel_id),
    )
    db.commit()
    await call.answer("Статус каналу оновлено.")
    await adm_required_channels(call)


@dp.callback_query(F.data.startswith("required_admin:delete:"))
async def required_channel_delete(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        return
    channel_id = int(call.data.rsplit(":", 1)[1])
    db.execute("DELETE FROM required_channels WHERE id=?", (channel_id,))
    db.commit()
    await call.answer("Канал видалено.")
    await adm_required_channels(call)


@dp.callback_query(F.data == "adm:moderators")
async def adm_moderators(call: CallbackQuery):
    if not is_owner(call.from_user.id):
        await call.answer("Цей розділ доступний тільки головному адміністратору.", show_alert=True)
        return
    await call.answer()
    moderators = db.execute(
        "SELECT * FROM moderators ORDER BY created_at DESC"
    ).fetchall()
    lines = "\n".join(
        f"• @{esc(row['username']) if row['username'] else 'без username'} "
        f"— <code>{row['user_id']}</code>"
        for row in moderators
    ) or "Модератори ще не додані."
    await call.message.edit_text(
        "🛡 <b>Модератори</b>\n\n"
        f"{lines}\n\n"
        "Модератор бачить квитанції та звернення підтримки, "
        "але не має доступу до налаштувань бота.",
        reply_markup=moderator_admin_kb(),
    )


@dp.callback_query(F.data == "moderator:add")
async def moderator_add_start(call: CallbackQuery, state: FSMContext):
    if not is_owner(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()
    await state.set_state(Form.moderator)
    await call.message.answer(
        "➕ Надішліть Telegram ID або username користувача.\n"
        "Користувач має хоча б раз відкрити бота командою /start.",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.moderator)
async def moderator_save(message: Message, state: FSMContext):
    if not is_owner(message.from_user.id):
        return
    target = find_user_by_identifier(message.text or "")
    if not target or target["id"] in OWNER_IDS:
        await message.answer("❌ Користувача не знайдено або це головний адміністратор.")
        return
    db.execute(
        """INSERT INTO moderators(user_id,username,first_name,added_by,created_at)
           VALUES(?,?,?,?,?)
           ON CONFLICT(user_id) DO UPDATE SET
             username=excluded.username,first_name=excluded.first_name""",
        (
            target["id"],
            target["username"],
            target["first_name"],
            message.from_user.id,
            now(),
        ),
    )
    db.commit()
    refresh_staff_ids()
    await configure_bot_commands()
    await state.clear()
    await message.answer(
        f"✅ Модератора <code>{target['id']}</code> додано.",
        reply_markup=moderator_admin_kb(),
    )


@dp.callback_query(F.data.startswith("moderator:remove:"))
async def moderator_remove(call: CallbackQuery):
    if not is_owner(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    moderator_id = int(call.data.rsplit(":", 1)[1])
    db.execute("DELETE FROM moderators WHERE user_id=?", (moderator_id,))
    db.commit()
    refresh_staff_ids()
    await configure_bot_commands()
    await call.answer("Модератора видалено.")
    await adm_moderators(call)


@dp.callback_query(F.data == "adm:raffle")
async def adm_raffle(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()
    raffle = current_raffle()
    if not raffle:
        text = (
            "🎁 <b>Розіграші</b>\n\n"
            "Активного розіграшу зараз немає.\n"
            "Створіть його, задайте ціль у Stars і напишіть умови."
        )
    else:
        entries = db.execute(
            "SELECT COUNT(*) AS total FROM raffle_entries WHERE raffle_id=?",
            (raffle["id"],),
        ).fetchone()["total"]
        status_text = "Ціль досягнута — можна проводити розіграш." if raffle["status"] == "ready" else "Набираються внески."
        text = (
            f"🎁 <b>Розіграш #{raffle['id']}</b>\n\n"
            f"📊 Статус: {status_text}\n"
            f"⭐ Пул: <b>{raffle['pool_stars']} / {raffle['target_stars']} Stars</b>\n"
            f"👥 Учасників: <b>{entries}</b>\n\n"
            f"📜 <b>Умови:</b>\n{esc(raffle['rules'])}"
        )
    await call.message.edit_text(text, reply_markup=raffle_admin_kb(raffle))


@dp.callback_query(F.data == "adm:raffle:create")
async def raffle_create_start(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Немає доступу.", show_alert=True)
        return
    if current_raffle():
        await call.answer("Спочатку завершіть поточний розіграш.", show_alert=True)
        return
    await call.answer()
    await state.set_state(Form.raffle_target)
    await call.message.answer(
        "🎁 <b>Новий розіграш</b>\n\n"
        "Введіть ціль пулу в цілих Stars. Коли внески досягнуть цієї суми, "
        "у меню з'явиться кнопка для випадкового вибору переможця.",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.raffle_target)
async def raffle_target_entered(message: Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    try:
        target = int((message.text or "").strip())
        if target < 1 or target > 100_000_000:
            raise ValueError
    except (ValueError, TypeError):
        await message.answer("❌ Введіть ціле число Stars від 1 до 100 000 000.")
        return
    await state.update_data(raffle_target=target)
    await state.set_state(Form.raffle_rules)
    await message.answer(
        "📜 Надішліть умови участі одним повідомленням.\n"
        "Надішліть <code>-</code>, щоб використати стандартні умови.",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.raffle_rules)
async def raffle_rules_entered(message: Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    rules = (message.text or "").strip()
    if rules == "-":
        rules = (
            "Участь добровільна. Один запис на користувача. "
            "Після кожного підтвердженого поповнення Stars бот окремо запитує згоду. "
            "Лише після натискання кнопки згоди 3% саме з цього поповнення "
            "(округлення до цілої Stars) надходять у спільний пул. "
            "Відмова не списує Stars. "
            "Після досягнення цілі адмін проводить випадковий розіграш. "
            "Переможець отримує весь пул Stars на баланс."
        )
    if not rules or len(rules) > 3000:
        await message.answer("❌ Умови мають містити до 3000 символів.")
        return
    data = await state.get_data()
    target = int(data.get("raffle_target", 0))
    if current_raffle():
        await state.clear()
        await message.answer(
            "❌ Інший розіграш уже активний. Спочатку завершіть його.",
            reply_markup=admin_menu_kb(),
        )
        return
    cur = db.execute(
        """INSERT INTO raffles(target_stars,pool_stars,rules,status,created_by,created_at)
           VALUES(?,0,?,'active',?,?)""",
        (target, rules, message.from_user.id, now()),
    )
    db.commit()
    raffle_id = cur.lastrowid
    await state.clear()
    await message.answer(
        f"✅ <b>Розіграш #{raffle_id} створено</b>\n"
        f"🎯 Ціль: <b>{target} Stars</b>\n"
        "Запрошення надсилатиметься після підтвердження поповнення Stars.",
        reply_markup=raffle_admin_kb(current_raffle()),
    )


def raffle_consent_text(raffle, order, user_id):
    already_entered = db.execute(
        "SELECT 1 FROM raffle_entries WHERE raffle_id=? AND user_id=?",
        (raffle["id"], user_id),
    ).fetchone()
    contribution = raffle_fee(int(order["quantity"]))
    if already_entered:
        intro = (
            "Ви вже маєте один квиток у цьому розіграші. "
            "Вирішіть, чи внести 3% саме з цього поповнення."
        )
        refusal = "Якщо відмовитесь, ваш квиток залишиться, але з цього поповнення нічого не спишеться."
    else:
        intro = "Згода оформить вам один квиток у цьому розіграші."
        refusal = "Якщо відмовитесь, ви не будете додані до учасників і списання не буде."
    return (
        f"🎁 <b>Внесок у розіграш #{raffle['id']} з поповнення #{order['id']}?</b>\n\n"
        f"{esc(intro)}\n"
        f"⭐ Згода спише <b>{contribution} Stars</b> — 3% саме з поповнення "
        f"на {int(order['quantity'])} Stars, округлено до цілої Stars.\n"
        f"🔁 Для кожного наступного поповнення бот запитає дозвіл окремо.\n"
        f"↩️ {esc(refusal)}\n\n"
        f"🎯 Ціль пулу: <b>{raffle['target_stars']} Stars</b>\n"
        f"📜 <b>Умови:</b>\n{esc(raffle['rules'])}"
    )


@dp.callback_query(F.data.startswith("raffle_consent:"))
async def raffle_consent(call: CallbackQuery):
    try:
        _, raffle_s, order_s, decision = call.data.split(":")
        raffle_id, order_id = int(raffle_s), int(order_s)
    except (AttributeError, TypeError, ValueError):
        await call.answer("Не вдалося перевірити відповідь.", show_alert=True)
        return

    if decision not in {"yes", "no"} or not call.from_user:
        await call.answer("Некоректна відповідь.", show_alert=True)
        return

    contribution = 0
    already_contributed = False
    already_entered = False
    try:
        db.execute("BEGIN IMMEDIATE")
        raffle = db.execute("SELECT * FROM raffles WHERE id=?", (raffle_id,)).fetchone()
        order = db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if (
            not raffle
            or raffle["status"] not in {"active", "ready", "completed"}
            or not order
            or order["user_id"] != call.from_user.id
            or order["order_type"] != "buy_stars"
            or order["status"] != "completed"
        ):
            db.rollback()
            await call.answer("Не вдалося перевірити це поповнення або розіграш.", show_alert=True)
            return

        previous_response = db.execute(
            "SELECT decision FROM raffle_consents WHERE raffle_id=? AND order_id=?",
            (raffle_id, order_id),
        ).fetchone()
        if previous_response:
            db.rollback()
            await call.answer("Відповідь для цього поповнення вже збережена.", show_alert=True)
            return

        if decision == "no":
            db.execute(
                """INSERT INTO raffle_consents(raffle_id,order_id,user_id,decision,created_at)
                   VALUES(?,?,?,'declined',?)""",
                (raffle_id, order_id, call.from_user.id, now()),
            )
            db.commit()
        else:
            if raffle["status"] != "active":
                db.rollback()
                await call.answer("Цей розіграш уже не приймає внески.", show_alert=True)
                return

            prior_contribution = db.execute(
                "SELECT contributed_stars FROM raffle_contributions WHERE raffle_id=? AND order_id=?",
                (raffle_id, order_id),
            ).fetchone()
            already_contributed = prior_contribution is not None
            contribution = int(prior_contribution["contributed_stars"]) if prior_contribution else raffle_fee(
                int(order["quantity"])
            )
            entered = db.execute(
                "SELECT 1 FROM raffle_entries WHERE raffle_id=? AND user_id=?",
                (raffle_id, call.from_user.id),
            ).fetchone()
            already_entered = entered is not None
            if not entered:
                db.execute(
                    "INSERT INTO raffle_entries(raffle_id,user_id,joined_at) VALUES(?,?,?)",
                    (raffle_id, call.from_user.id, now()),
                )

            if not already_contributed:
                cursor = db.execute(
                    "UPDATE users SET balance_stars=balance_stars-? WHERE id=? AND balance_stars>=?",
                    (contribution, call.from_user.id, contribution),
                )
                if cursor.rowcount != 1:
                    db.rollback()
                    await call.answer(
                        "На балансі недостатньо Stars. Нічого не списано.",
                        show_alert=True,
                    )
                    return
                recorded = record_raffle_contribution(
                    raffle_id,
                    order_id,
                    call.from_user.id,
                    int(order["quantity"]),
                )
                if recorded != contribution:
                    raise RuntimeError("Raffle contribution could not be recorded exactly once")

            db.execute(
                """INSERT INTO raffle_consents(raffle_id,order_id,user_id,decision,created_at)
                   VALUES(?,?,?,'accepted',?)""",
                (raffle_id, order_id, call.from_user.id, now()),
            )
            db.commit()
    except Exception:
        db.rollback()
        raise

    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    if decision == "no":
        await call.answer("Відмову збережено. 0 Stars списано.")
        await call.message.answer(
            f"✅ Ви відмовились від внеску з поповнення #{order_id}. "
            "Списання не було."
        )
        return

    updated_user = user_row(call.from_user.id)
    updated_raffle = db.execute("SELECT * FROM raffles WHERE id=?", (raffle_id,)).fetchone()
    if already_contributed:
        contribution_line = (
            f"Ці <b>{contribution} Stars</b> з цього поповнення вже були враховані раніше; "
            "повторного списання не було."
        )
    else:
        contribution_line = (
            f"До пулу додано <b>{contribution} Stars</b> з цього поповнення."
        )
    entry_line = "Ваш квиток збережено." if already_entered else "Ви отримали один квиток."
    await call.answer("Згоду збережено для цього поповнення.")
    await call.message.answer(
        f"🎟 <b>Згоду на внесок з поповнення #{order_id} збережено.</b>\n\n"
        f"{entry_line}\n"
        f"{contribution_line}\n"
        f"💳 Баланс: <b>{updated_user['balance_stars']} Stars</b>\n"
        f"🎁 Пул: <b>{updated_raffle['pool_stars']} / "
        f"{updated_raffle['target_stars']} Stars</b>\n\n"
        "Наступного разу бот знову окремо запитає ваш дозвіл."
    )


@dp.callback_query(F.data.startswith("raffle_join:"))
async def refresh_legacy_raffle_invite(call: CallbackQuery):
    try:
        _, raffle_s, order_s = call.data.split(":")
        raffle_id, order_id = int(raffle_s), int(order_s)
    except (AttributeError, TypeError, ValueError):
        await call.answer("Це старе запрошення більше не діє.", show_alert=True)
        return

    raffle = db.execute("SELECT * FROM raffles WHERE id=?", (raffle_id,)).fetchone()
    order = db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
    if (
        not call.from_user
        or not raffle
        or raffle["status"] != "active"
        or not order
        or order["user_id"] != call.from_user.id
        or order["order_type"] != "buy_stars"
        or order["status"] != "completed"
    ):
        await call.answer("Це запрошення більше неактивне.", show_alert=True)
        return

    previous_contribution = db.execute(
        "SELECT contributed_stars FROM raffle_contributions WHERE raffle_id=? AND order_id=?",
        (raffle_id, order_id),
    ).fetchone()
    if previous_contribution:
        await call.answer(
            "Цей внесок уже врахований. Повторного списання не буде.",
            show_alert=True,
        )
        try:
            await call.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        return

    await call.answer(
        "Умови оновлено: тепер кожне поповнення потребує окремої згоди.",
        show_alert=True,
    )
    await call.message.edit_text(
        raffle_consent_text(raffle, order, call.from_user.id),
        reply_markup=raffle_consent_kb(raffle_id, order_id),
    )


@dp.callback_query(F.data.startswith("raffle:cancel:"))
async def raffle_cancel_start(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Немає доступу.", show_alert=True)
        return
    try:
        raffle_id = int(call.data.rsplit(":", 1)[1])
    except (AttributeError, TypeError, ValueError):
        await call.answer("Некоректний номер розіграшу.", show_alert=True)
        return
    raffle = db.execute(
        "SELECT * FROM raffles WHERE id=? AND status IN ('active','ready')",
        (raffle_id,),
    ).fetchone()
    if not raffle:
        await call.answer("Цей розіграш уже завершений або скасований.", show_alert=True)
        return
    await call.answer()
    await call.message.edit_text(
        f"⚠️ <b>Скасувати розіграш #{raffle_id}?</b>\n\n"
        f"Пул: <b>{int(raffle['pool_stars'])} Stars</b>.\n"
        "Після підтвердження всі внесені в пул Stars будуть повернуті учасникам, "
        "а розіграш більше не прийматиме внески.",
        reply_markup=raffle_cancel_confirm_kb(raffle_id),
    )


@dp.callback_query(F.data.startswith("raffle:cancel_confirm:"))
async def raffle_cancel_confirm(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Немає доступу.", show_alert=True)
        return
    try:
        raffle_id = int(call.data.rsplit(":", 1)[1])
    except (AttributeError, TypeError, ValueError):
        await call.answer("Некоректний номер розіграшу.", show_alert=True)
        return

    refunds = []
    try:
        db.execute("BEGIN IMMEDIATE")
        raffle = db.execute(
            "SELECT * FROM raffles WHERE id=? AND status IN ('active','ready')",
            (raffle_id,),
        ).fetchone()
        if not raffle:
            db.rollback()
            await call.answer("Цей розіграш уже завершений або скасований.", show_alert=True)
            return

        refunds = db.execute(
            """SELECT e.user_id,COALESCE(SUM(c.contributed_stars),0) AS stars
               FROM raffle_entries e
               LEFT JOIN raffle_contributions c
                 ON c.raffle_id=e.raffle_id AND c.user_id=e.user_id
               WHERE e.raffle_id=?
               GROUP BY e.user_id""",
            (raffle_id,),
        ).fetchall()
        cursor = db.execute(
            """UPDATE raffles SET status='cancelled'
               WHERE id=? AND status IN ('active','ready')""",
            (raffle_id,),
        )
        if cursor.rowcount != 1:
            db.rollback()
            await call.answer("Не вдалося скасувати цей розіграш.", show_alert=True)
            return
        for row in refunds:
            amount = int(row["stars"] or 0)
            if amount:
                db.execute(
                    "UPDATE users SET balance_stars=balance_stars+? WHERE id=?",
                    (amount, row["user_id"]),
                )
        db.commit()
    except Exception:
        db.rollback()
        raise

    await call.answer("Розіграш скасовано, внески повернуто.")
    total_refunded = sum(int(row["stars"] or 0) for row in refunds)
    await call.message.edit_text(
        f"✅ <b>Розіграш #{raffle_id} скасовано.</b>\n\n"
        f"Повернуто учасникам: <b>{total_refunded} Stars</b>.",
        reply_markup=raffle_admin_kb(None),
    )
    for row in refunds:
        try:
            amount = int(row["stars"] or 0)
            if amount:
                message = (
                    f"↩️ Розіграш #{raffle_id} скасовано. "
                    f"На ваш баланс повернуто <b>{amount} Stars</b>."
                )
            else:
                message = (
                    f"ℹ️ Розіграш #{raffle_id} скасовано. "
                    "Ваш квиток не мав внеску, тому баланс не змінювався."
                )
            await user_send(
                int(row["user_id"]),
                message,
                reply_markup=menu_button_kb(int(row["user_id"])),
            )
        except Exception as exc:
            print(
                f"Unable to notify raffle participant {row['user_id']} "
                f"about cancellation of raffle {raffle_id}: {exc}",
                flush=True,
            )


@dp.callback_query(F.data.startswith("raffle:draw:"))
async def raffle_draw(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Немає доступу.", show_alert=True)
        return
    raffle_id = int(call.data.split(":")[2])
    await call.answer()

    try:
        db.execute("BEGIN IMMEDIATE")
        raffle = db.execute("SELECT * FROM raffles WHERE id=?", (raffle_id,)).fetchone()
        if not raffle or raffle["status"] != "ready" or raffle["pool_stars"] < raffle["target_stars"]:
            db.rollback()
            await call.message.answer("❌ Розіграш ще не досяг цілі або вже оброблений.")
            return
        participants = db.execute(
            "SELECT user_id FROM raffle_entries WHERE raffle_id=? ORDER BY joined_at,user_id",
            (raffle_id,),
        ).fetchall()
        if not participants:
            db.rollback()
            await call.message.answer("❌ У розіграші ще немає учасників.")
            return

        participant_ids = [int(row["user_id"]) for row in participants]
        winner_id = secrets.choice(participant_ids)
        prize_stars = int(raffle["pool_stars"])
        db.execute(
            "UPDATE users SET balance_stars=balance_stars+? WHERE id=?",
            (prize_stars, winner_id),
        )
        db.execute(
            """UPDATE raffles SET status='completed',winner_id=?,prize_stars=?,completed_at=?
               WHERE id=? AND status='ready'""",
            (winner_id, prize_stars, now(), raffle_id),
        )
        winner = user_row(winner_id)
        winner_balance = int(winner["balance_stars"])
        db.commit()
    except Exception:
        db.rollback()
        raise

    winner_label = f"@{winner['username']}" if winner["username"] else f"ID {winner_id}"
    await call.message.edit_text(
        f"🏆 <b>Розіграш #{raffle_id} завершено!</b>\n\n"
        f"Переможець: <b>{esc(winner_label)}</b>\n"
        f"Приз зараховано: <b>{prize_stars} Stars</b>\n"
        f"Учасників: <b>{len(participant_ids)}</b>",
        reply_markup=admin_menu_kb(),
    )
    try:
        await bot.send_message(
            winner_id,
            f"🎉 <b>Вітаємо! Ви перемогли в розіграші #{raffle_id}!</b>\n\n"
            f"⭐ На ваш баланс зараховано <b>{prize_stars} Stars</b>.\n"
            f"Поточний баланс: <b>{winner_balance} Stars</b>.",
            reply_markup=menu_button_kb(winner_id),
        )
    except Exception:
        pass

    for participant_id in participant_ids:
        if participant_id == winner_id:
            continue
        try:
            await bot.send_message(
                participant_id,
                f"🏁 Розіграш #{raffle_id} завершено.\n"
                f"Переможець: <b>{esc(winner_label)}</b>.\n"
                f"Приз <b>{prize_stars} Stars</b> зараховано на його баланс.",
            )
        except Exception:
            pass


@dp.callback_query(F.data == "adm:stars_rate")
async def adm_stars_rate(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        return
    await call.answer()
    await state.set_state(Form.stars_rate)
    await call.message.answer(
        f"⭐ Поточний курс Stars: <b>{setting('stars_rate')} грн</b>\nВведіть новий курс:",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.stars_rate)
async def set_stars_rate(message: Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    try:
        value = float(message.text.replace(",", "."))
        if not math.isfinite(value) or value <= 0:
            raise ValueError
    except (ValueError, AttributeError):
        await message.answer("❌ Введіть коректне додатне число.")
        return
    set_setting("stars_rate", value)
    await refresh_stars_catalog_screens()
    await state.clear()
    await message.answer(
        f"{pe(EMOJI_POOL[5], '✅')} Курс Stars успішно оновлено: <b>{value:g} грн</b>",
        reply_markup=menu_button_kb(message.from_user.id),
    )


@dp.callback_query(F.data == "adm:ton_rate")
async def adm_ton_rate(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        return
    await call.answer()
    await state.set_state(Form.ton_rate)
    await call.message.answer(
        f"💎 Поточний курс Gram: <b>{setting('ton_rate')} грн</b>\nВведіть новий курс:",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.ton_rate)
async def set_ton_rate(message: Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    try:
        value = float(message.text.replace(",", "."))
        if not math.isfinite(value) or value <= 0:
            raise ValueError
    except (ValueError, AttributeError):
        await message.answer("❌ Введіть коректне додатне число.")
        return
    set_setting("ton_rate", value)
    await state.clear()
    await message.answer(
        f"{pe(EMOJI_POOL[5], '✅')} Курс Gram успішно оновлено: <b>{value:g} грн</b>",
        reply_markup=menu_button_kb(message.from_user.id),
    )


@dp.callback_query(F.data == "adm:ton_payment_rate")
async def adm_ton_payment_rate(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        return
    await call.answer()
    await state.set_state(Form.ton_payment_rate)
    await call.message.answer(
        f"🪙 Поточний курс Gram для оплати: "
        f"<b>{setting('ton_payment_rate')} грн за 1 Gram</b>\n"
        "Введіть окремий курс для оплат через Tonkeeper та CryptoBot:",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.ton_payment_rate)
async def set_ton_payment_rate(message: Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    try:
        value = float(message.text.replace(",", "."))
        if not math.isfinite(value) or value <= 0:
            raise ValueError
    except (ValueError, AttributeError):
        await message.answer("❌ Введіть коректне додатне число.")
        return
    set_setting("ton_payment_rate", value)
    await state.clear()
    await message.answer(
        f"{pe(EMOJI_POOL[5], '✅')} Курс Gram для криптооплати оновлено: "
        f"<b>{value:g} грн за 1 Gram</b>",
        reply_markup=admin_menu_kb(),
    )


@dp.callback_query(F.data == "adm:usdt_rate")
async def adm_usdt_rate(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        return
    await call.answer()
    await state.set_state(Form.usdt_rate)
    await call.message.answer(
        f"💵 Поточний курс USDT: <b>{setting('usdt_rate')} грн</b>\nВведіть новий курс:",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.usdt_rate)
async def set_usdt_rate(message: Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    try:
        value = float(message.text.replace(",", "."))
        if not math.isfinite(value) or value <= 0:
            raise ValueError
    except (ValueError, AttributeError):
        await message.answer("❌ Введіть коректне додатне число.")
        return
    set_setting("usdt_rate", value)
    await state.clear()
    await message.answer(
        f"{pe(EMOJI_POOL[5], '✅')} Курс USDT успішно оновлено: <b>{value:g} грн</b>",
        reply_markup=admin_menu_kb(),
    )


@dp.callback_query(F.data == "adm:referral_percent")
async def adm_referral_percent(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        return
    await call.answer()
    await state.set_state(Form.referral_percent)
    await call.message.answer(
        f"👥 <b>Реферальная ставка</b>\n\n"
        f"Сейчас: <b>{referral_percent():g}%</b>\n"
        "Введите новый процент от 0 до 100.\n"
        "Изменение применяется только к новым подтверждённым покупкам.",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.referral_percent)
async def set_referral_percent(message: Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    try:
        value = float((message.text or "").replace(",", "."))
        if not math.isfinite(value) or value < 0 or value > 100:
            raise ValueError
    except (TypeError, ValueError, AttributeError):
        await message.answer("❌ Введите процент от 0 до 100.")
        return
    set_setting("referral_percent", value)
    await state.clear()
    await message.answer(
        f"✅ Реферальная ставка изменена на <b>{value:g}%</b>.",
        reply_markup=admin_menu_kb(),
    )


@dp.callback_query(F.data == "adm:support")
async def adm_support(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        return
    await call.answer()
    await state.set_state(Form.support_setting)
    await call.message.answer(
        f"🆘 Поточний контакт підтримки: <b>{esc(setting('support'))}</b>\nВведіть новий @username:",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.support_setting)
async def set_support(message: Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    value = message.text.strip()
    if not value.startswith("@"):
        await message.answer("❌ Вкажіть username у форматі @username.")
        return
    set_setting("support", value)
    await state.clear()
    await message.answer(
        "✅ Контакт підтримки оновлено.",
        reply_markup=menu_button_kb(message.from_user.id),
    )


@dp.callback_query(F.data == "adm:reviews")
async def adm_reviews(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        return
    await call.answer()
    await call.message.answer(
        "💬 <b>Налаштування відгуків</b>\n\n"
        f"Канал: <code>{esc(setting('reviews_url'))}</code>\n"
        f"Наступний номер: <b>{review_next_number()}</b>\n\n"
        "Налаштуйте канал і номер або відкрийте чергу модерації.",
        reply_markup=review_admin_settings_kb(),
    )


@dp.callback_query(F.data == "adm:reviews:channel")
async def adm_review_channel_start(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()
    await state.set_state(Form.reviews_setting)
    await call.message.answer(
        "💬 <b>Канал відгуків</b>\n\n"
        f"Поточне посилання:\n<code>{esc(setting('reviews_url'))}</code>\n\n"
        "Надішліть @username каналу або посилання, наприклад:\n"
        "<code>@spanix_reviews</code>\n"
        "<code>https://t.me/spanix_reviews</code>\n\n"
        "Перед збереженням додайте бота адміністратором каналу з правом публікувати повідомлення.",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.reviews_setting)
async def set_reviews(message: Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    if not message.text:
        await message.answer("❌ Надішліть username або посилання на Telegram-канал.")
        return
    url = normalize_reviews_url(message.text)
    if not url:
        await message.answer("❌ Не вдалося розпізнати канал.\nВикористайте @username або посилання https://t.me/...")
        return
    try:
        await resolve_reviews_channel(url)
    except ValueError as exc:
        await message.answer(f"❌ {esc(exc)}")
        return
    set_setting("reviews_url", url)
    await state.clear()
    await message.answer(
        "✅ Канал відгуків оновлено.",
        reply_markup=review_admin_settings_kb(),
    )


@dp.callback_query(F.data == "adm:reviews:number")
async def adm_review_number_start(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()
    await state.set_state(Form.review_number_setting)
    await call.message.answer(
        "🔢 <b>Нумерація відгуків</b>\n\n"
        f"Наступний номер зараз: <b>{review_next_number()}</b>\n"
        "Надішліть номер, з якого починати наступну публікацію. "
        "Наприклад: <code>15</code>. Бот використає саме цей номер, "
        "навіть якщо він уже зустрічався.",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.review_number_setting)
async def set_review_number(message: Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    value = (message.text or "").strip()
    if not value.isdigit() or not 1 <= int(value) <= 2_000_000_000:
        await message.answer("❌ Надішліть ціле число від 1 до 2 000 000 000.")
        return
    number = int(value)
    set_setting("review_next_number", number)
    await state.clear()
    await message.answer(
        f"✅ Наступний опублікований відгук отримає номер <b>{number}</b>.\n"
        "Нумерація далі продовжиться з наступного числа.",
        reply_markup=review_admin_settings_kb(),
    )


@dp.callback_query(F.data.in_({"adm:reviews:queue", "adm:reviews:publish_queue"}))
async def adm_review_queue(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()
    pending_count = db.execute(
        """SELECT COUNT(*) AS total FROM customer_reviews
           WHERE status IN ('pending_moderation','publish_failed')"""
    ).fetchone()["total"]
    if not pending_count:
        await call.message.answer(
            "✅ Черга модерації порожня.",
            reply_markup=review_admin_settings_kb(),
        )
        return
    reviews = db.execute(
        """SELECT order_id,status,publish_error
           FROM customer_reviews
           WHERE status IN ('pending_moderation','publish_failed')
           ORDER BY created_at,order_id"""
    ).fetchall()
    await call.message.answer(
        f"📤 <b>Публікація відгуків: {pending_count}</b>\n"
        "Нижче показані всі відгуки, які ще очікують перевірки або повторної публікації. "
        "Порядок — від найстарішого до найновішого. Публікуйте послідовно."
    )
    for review in reviews:
        if review["status"] == "pending_moderation":
            await send_review_moderation_notice(
                review["order_id"],
                recipient_ids=[call.from_user.id],
            )
        else:
            await bot.send_message(
                call.from_user.id,
                f"⚠️ Публікація відгуку для замовлення "
                f"#{review['order_id']} не вдалася.\n"
                f"<code>{esc(review['publish_error'] or 'Невідома помилка')}</code>",
                reply_markup=review_retry_kb(review["order_id"]),
            )


@dp.callback_query(F.data.startswith("review:rate:"))
async def review_rate(call: CallbackQuery):
    try:
        _, _, order_id_text, rating_text = call.data.split(":")
        order_id = int(order_id_text)
        rating = int(rating_text)
    except (AttributeError, TypeError, ValueError):
        await call.answer("Некоректна оцінка.", show_alert=True)
        return
    if not 1 <= rating <= 5:
        await call.answer("Оцінка має бути від 1 до 5.", show_alert=True)
        return
    cursor = db.execute(
        """UPDATE customer_reviews
           SET rating=?,
               status=CASE
                   WHEN NULLIF(TRIM(COALESCE(comment,'')),'') IS NOT NULL
                       THEN 'pending_moderation'
                   ELSE 'waiting_comment'
               END
           WHERE order_id=? AND user_id=? AND status='waiting_rating'""",
        (rating, order_id, call.from_user.id),
    )
    db.commit()
    if cursor.rowcount != 1:
        await clear_review_inline_keyboard(call)
        await call.answer("Цей запит на відгук уже недоступний.", show_alert=True)
        return
    # Removing the buttons prevents a second tap from submitting a stale
    # rating after the review has advanced to its comment step.
    await clear_review_inline_keyboard(call)
    await call.answer(f"Оцінка: {rating}/5")
    review = db.execute(
        "SELECT status FROM customer_reviews WHERE order_id=? AND user_id=?",
        (order_id, call.from_user.id),
    ).fetchone()
    if review and review["status"] == "pending_moderation":
        await send_review_moderation_notice(order_id)
        await notify_review_submitted(call.from_user.id)
        await send_pending_review_prompt(call.from_user.id)
        return
    await bot.send_message(
        call.from_user.id,
        review_comment_prompt(call.from_user.id),
    )


async def resend_required_review_step(order_id, user_id):
    review = db.execute(
        "SELECT status FROM customer_reviews WHERE order_id=? AND user_id=?",
        (order_id, user_id),
    ).fetchone()
    if not review:
        return False
    status = review["status"]
    if status == "waiting_screenshot":
        db.execute(
            """UPDATE customer_reviews SET status='waiting_rating'
               WHERE order_id=? AND user_id=? AND status='waiting_screenshot'""",
            (order_id, user_id),
        )
        db.commit()
        status = "waiting_rating"
    if status == "waiting_rating":
        await bot.send_message(
            user_id,
            review_rating_prompt(user_id),
            reply_markup=review_rating_kb(order_id, user_id),
        )
    elif status == "waiting_comment":
        await bot.send_message(
            user_id,
            review_comment_prompt(user_id),
        )
    else:
        return False
    return True


@dp.callback_query(F.data.startswith("review:skip_photo:"))
async def review_skip_photo(call: CallbackQuery):
    try:
        order_id = int(call.data.rsplit(":", 1)[1])
    except (AttributeError, TypeError, ValueError):
        await call.answer("Некоректний запит.", show_alert=True)
        return
    await clear_review_inline_keyboard(call)
    if not await resend_required_review_step(order_id, call.from_user.id):
        await call.answer("Цей запит на відгук уже недоступний.", show_alert=True)
        return
    await call.answer("Фото не потрібне — оберіть оцінку.")


@dp.callback_query(F.data.startswith("review:skip_all:"))
async def review_skip_all(call: CallbackQuery):
    try:
        order_id = int(call.data.rsplit(":", 1)[1])
    except (AttributeError, TypeError, ValueError):
        await call.answer("Некоректний запит.", show_alert=True)
        return
    await clear_review_inline_keyboard(call)
    if not await resend_required_review_step(order_id, call.from_user.id):
        await call.answer("Цей запит на відгук уже недоступний.", show_alert=True)
        return
    await call.answer("Оцініть замовлення й завершіть відгук.")


@dp.callback_query(F.data.startswith("review:skip:"))
async def review_skip_comment(call: CallbackQuery):
    try:
        order_id = int(call.data.rsplit(":", 1)[1])
    except (AttributeError, TypeError, ValueError):
        await call.answer("Некоректний запит.", show_alert=True)
        return
    review = db.execute(
        "SELECT status FROM customer_reviews WHERE order_id=? AND user_id=?",
        (order_id, call.from_user.id),
    ).fetchone()
    if not review or review["status"] != "waiting_comment":
        await clear_review_inline_keyboard(call)
        await call.answer("Цей запит на відгук уже недоступний.", show_alert=True)
        return
    await clear_review_inline_keyboard(call)
    await call.answer(
        "Коментар обов’язковий. Надішліть його одним повідомленням.",
        show_alert=True,
    )
    await bot.send_message(
        call.from_user.id,
        review_comment_prompt(call.from_user.id),
    )


@dp.callback_query(F.data.startswith("review:approve:"))
async def review_approve(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    try:
        order_id = int(call.data.rsplit(":", 1)[1])
    except (AttributeError, TypeError, ValueError):
        await call.answer("Некоректний номер замовлення.", show_alert=True)
        return
    review = db.execute(
        "SELECT status FROM customer_reviews WHERE order_id=?",
        (order_id,),
    ).fetchone()
    if not review or review["status"] not in {"pending_moderation", "publish_failed"}:
        await call.answer("Цей відгук уже оброблено.", show_alert=True)
        await clear_review_inline_keyboard(call)
        return
    first = db.execute(
        """SELECT order_id,status FROM customer_reviews
           WHERE status IN ('pending_moderation','publish_failed')
           ORDER BY created_at,order_id LIMIT 1"""
    ).fetchone()
    if first and int(first["order_id"]) != order_id:
        await call.answer(
            f"Спочатку обробіть відгук #{first['order_id']} — "
            "нумерація публікацій іде послідовно.",
            show_alert=True,
        )
        return
    await call.answer("Публікую відгук…")
    await clear_review_inline_keyboard(call)
    published = await publish_review(order_id)
    if not published:
        current = db.execute(
            "SELECT status FROM customer_reviews WHERE order_id=?",
            (order_id,),
        ).fetchone()
        if current and current["status"] == "publish_failed":
            try:
                await call.message.answer(
                    f"⚠️ Публікація відгуку для замовлення #{order_id} не вдалася. "
                    "Можна повторити після виправлення налаштувань.",
                    reply_markup=review_retry_kb(order_id),
                )
            except Exception:
                pass


@dp.callback_query(F.data.startswith("review:reject:"))
async def review_reject(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    try:
        order_id = int(call.data.rsplit(":", 1)[1])
    except (AttributeError, TypeError, ValueError):
        await call.answer("Некоректний номер замовлення.", show_alert=True)
        return
    cursor = db.execute(
        """UPDATE customer_reviews SET status='rejected'
           WHERE order_id=? AND status='pending_moderation'""",
        (order_id,),
    )
    db.commit()
    if cursor.rowcount != 1:
        await call.answer("Цей відгук уже оброблено.", show_alert=True)
        await clear_review_inline_keyboard(call)
        return
    await clear_review_inline_keyboard(call)
    await call.answer("Відгук відхилено.")
    review = db.execute(
        "SELECT user_id FROM customer_reviews WHERE order_id=?",
        (order_id,),
    ).fetchone()
    if review:
        try:
            await user_send(
                review["user_id"],
                review_text(
                    review["user_id"],
                    "Ваш відгук не опубліковано після модерації. Ви можете й надалі користуватися ботом.",
                    "Ваш отзыв не опубликован после модерации. Вы можете продолжать пользоваться ботом.",
                    "Your review was not published after moderation. You can continue using the bot.",
                ),
            )
        except Exception:
            pass


@dp.callback_query(F.data.startswith("review:retry:"))
async def review_retry(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    try:
        order_id = int(call.data.rsplit(":", 1)[1])
    except (AttributeError, TypeError, ValueError):
        await call.answer("Некоректний запит.", show_alert=True)
        return
    review = db.execute(
        "SELECT status FROM customer_reviews WHERE order_id=?",
        (order_id,),
    ).fetchone()
    if not review or review["status"] != "publish_failed":
        await call.answer("Цей відгук не очікує повторної публікації.", show_alert=True)
        return
    await call.answer("Повторюю публікацію…")
    await publish_review(order_id)
    review = db.execute(
        "SELECT status FROM customer_reviews WHERE order_id=?",
        (order_id,),
    ).fetchone()
    if review and review["status"] == "published":
        try:
            await call.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass


@dp.callback_query(F.data == "adm:bank_details")
async def adm_bank_details(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    await call.answer()
    await call.message.answer(
        "💳 <b>Реквізити карток</b>\n\nОберіть банк, щоб переглянути або змінити реквізити:",
        reply_markup=bank_details_kb(),
    )


@dp.callback_query(F.data.startswith("adm_bank:"))
async def adm_bank_choose(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        return
    await call.answer()
    method = call.data.split(":", 1)[1]
    bank_names = {code: name for name, code, _ in BANK_OPTIONS}
    if method not in bank_names:
        await call.message.answer("❌ Банк не знайдено.")
        return
    current = setting(f"bank_{method}") or "не налаштовані"
    await state.update_data(bank_method=method)
    await state.set_state(Form.bank_details)
    set_setting(f"pending_bank:{call.from_user.id}", method)
    await call.message.answer(
        f"💳 <b>{bank_names[method]}</b>\n\n"
        f"Поточні реквізити:\n<code>{esc(current)}</code>\n\n"
        "Надішліть нові реквізити одним повідомленням.\n"
        "Можна вказати номер картки, ім'я отримувача та додаткову інформацію.",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.bank_details)
async def set_bank_details(message: Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    value = (message.text or "").strip()
    if len(value) < 3:
        await message.answer("❌ Вкажіть коректні реквізити одним повідомленням.")
        return
    data = await state.get_data()
    pending_key = f"pending_bank:{message.from_user.id}"
    method = data.get("bank_method") or setting(pending_key)
    if not method:
        await state.clear()
        await message.answer("❌ Не вдалося визначити банк.")
        return
    set_setting(f"bank_{method}", value)
    delete_setting(pending_key)
    await state.clear()
    await message.answer(
        "✅ Реквізити збережено. Вони вже використовуються в нових замовленнях.",
        reply_markup=admin_menu_kb(),
    )


@dp.callback_query(F.data == "adm:payment_settings")
async def adm_payment_settings(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    await call.answer()
    crypto_status = "налаштований" if crypto_payment_configured() else "не налаштований"
    ton_api_status = (
        "налаштований"
        if payment_setting_configured("TONCENTER_API_KEY")
        else "не налаштований"
    )
    ton_wallet_status = (
        "налаштований"
        if payment_setting_configured("TON_WALLET_ADDRESS")
        else "не налаштований"
    )
    await call.message.answer(
        "💳 <b>Платіжні сервіси</b>\n\n"
        f"CryptoBot: <b>{crypto_status}</b>\n"
        f"Gram Center API: <b>{ton_api_status}</b> (обов'язково для Tonkeeper)\n"
        f"Gram-гаманець: <b>{ton_wallet_status}</b>\n\n"
        "Для Tonkeeper обов'язково вказати і адресу Gram-гаманця, і ключ Gram Center API. "
        "Тільки після цього бот покаже оплату через Tonkeeper та зробить автоматичну перевірку. "
        "Значення зберігаються зашифровано та не показуються в чаті.",
        reply_markup=payment_settings_kb(),
    )


@dp.callback_query(F.data == "adm:payment:methods")
async def adm_payment_methods(
    call: CallbackQuery,
    state: FSMContext | None = None,
    *,
    answer_callback: bool = True,
):
    if call.from_user.id not in ADMIN_IDS:
        return
    if answer_callback:
        await call.answer()
    if state is not None:
        await state.clear()
    methods = db.execute(
        "SELECT id,name,method_type,active FROM payment_methods ORDER BY id"
    ).fetchall()
    if methods:
        summary = "\n".join(
            f"• <b>{esc(row['name'])}</b> — {esc(row['method_type'])}, "
            f"{'увімкнено' if row['active'] else 'вимкнено'}"
            for row in methods
        )
    else:
        summary = "Інші способи оплати ще не додані."
    await call.message.edit_text(
        "💳 <b>Інші способи оплати</b>\n\n"
        f"{summary}\n\n"
        "Додавайте банки, криптовалюти або будь-які ручні способи. "
        "Клієнт побачить реквізити та зможе надіслати квитанцію на ручну перевірку.",
        reply_markup=payment_methods_admin_kb(),
    )


def parse_payment_bundle(raw_text):
    aliases = {
        "cryptobot": "CRYPTO_BOT_TOKEN",
        "cryptobot_token": "CRYPTO_BOT_TOKEN",
        "crypto_bot_token": "CRYPTO_BOT_TOKEN",
        "crypto_pay_api_token": "CRYPTO_BOT_TOKEN",
        "toncenter": "TONCENTER_API_KEY",
        "toncenter_api": "TONCENTER_API_KEY",
        "toncenter_api_key": "TONCENTER_API_KEY",
        "ton_api_key": "TONCENTER_API_KEY",
        "tonwallet": "TON_WALLET_ADDRESS",
        "ton_wallet": "TON_WALLET_ADDRESS",
        "ton_wallet_address": "TON_WALLET_ADDRESS",
        "wallet": "TON_WALLET_ADDRESS",
    }
    values = {}
    chunks = re.split(r"[\r\n;]+", raw_text or "")
    for chunk in chunks:
        line = chunk.strip()
        if not line:
            continue
        if "=" in line:
            key, value = line.split("=", 1)
        elif ":" in line:
            key, value = line.split(":", 1)
        else:
            continue
        normalized_key = re.sub(r"[^a-z0-9_]+", "_", key.strip().lower()).strip("_")
        setting_name = aliases.get(normalized_key)
        value = value.strip().strip("`'\"")
        if setting_name and value:
            values[setting_name] = value
    return values


@dp.callback_query(F.data == "adm:payment:bundle")
async def adm_payment_bundle_start(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        return
    await call.answer()
    await state.set_state(Form.payment_bundle)
    await call.message.answer(
        "⚡ <b>Налаштувати платежі одним повідомленням</b>\n\n"
        "Вставте потрібні рядки у форматі:\n"
        "<code>CRYPTO_BOT_TOKEN=ваш_токен</code>\n"
        "<code>TONCENTER_API_KEY=ваш_ключ</code>\n"
        "<code>TON_WALLET_ADDRESS=ваша_адреса</code>\n\n"
        "Для Tonkeeper потрібні обидва рядки: TONCENTER_API_KEY і TON_WALLET_ADDRESS. "
        "Повідомлення буде видалено після збереження.",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.payment_bundle)
async def save_payment_bundle(message: Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    values = parse_payment_bundle(message.text or "")
    if not values:
        await message.answer(
            "❌ Не знайдено жодного параметра. Надішліть рядки "
            "CRYPTO_BOT_TOKEN=..., TONCENTER_API_KEY=... або TON_WALLET_ADDRESS=..."
        )
        return
    try:
        for setting_name, value in values.items():
            if len(value) < 6:
                raise ValueError(f"{setting_name} занадто короткий")
            save_payment_setting(setting_name, value, message.from_user.id)
    except (RuntimeError, ValueError) as exc:
        await message.answer(f"❌ Налаштування не збережено: {esc(str(exc))}")
        return
    try:
        await message.delete()
    except Exception:
        pass
    await state.clear()
    configured = []
    if payment_setting_configured("CRYPTO_BOT_TOKEN"):
        configured.append("CryptoBot")
    if ton_payment_configured():
        configured.append("Tonkeeper")
    elif (
        payment_setting_configured("TON_WALLET_ADDRESS")
        or payment_setting_configured("TONCENTER_API_KEY")
    ):
        configured.append("Tonkeeper: потрібні TONCENTER_API_KEY + TON_WALLET_ADDRESS")
    await message.answer(
        "✅ Платежі налаштовано без SESSION_SECRET.\n"
        f"Активовано: <b>{esc(', '.join(configured) or '—')}</b>\n"
        "Тепер клієнтам доступні автоматичні рахунки та перевірка оплати.",
        reply_markup=admin_menu_kb(),
    )


@dp.callback_query(F.data == "payment_method:add")
async def payment_method_add_start(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        return
    await call.answer()
    await state.set_state(Form.payment_method_name)
    await call.message.answer(
        "➕ <b>Новий спосіб оплати</b>\n\n"
        "Надішліть назву та тип одним повідомленням у форматі:\n"
        "<code>Назва | bank</code>\n\n"
        "Доступні типи: <code>bank</code>, <code>crypto</code>, <code>other</code>.",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.payment_method_name)
async def payment_method_name_save(message: Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    parts = [part.strip() for part in (message.text or "").split("|", 1)]
    name = parts[0] if parts else ""
    method_type = parts[1].lower() if len(parts) == 2 else "other"
    if not name or len(name) > 60 or method_type not in {"bank", "crypto", "other"}:
        await message.answer(
            "❌ Формат: <code>Назва | bank</code>. "
            "Тип має бути bank, crypto або other."
        )
        return
    await state.update_data(payment_method_name=name, payment_method_type=method_type)
    await state.set_state(Form.payment_method_details)
    await message.answer(
        f"✅ Назву «{esc(name)}» збережено.\n\n"
        "Тепер надішліть реквізити або інструкцію для клієнта одним повідомленням. "
        "Наприклад: номер картки, адресу гаманця, мережу та коментар.",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.payment_method_details)
async def payment_method_details_save(message: Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    details = (message.text or "").strip()
    if len(details) < 3 or len(details) > 4000:
        await message.answer("❌ Реквізити мають містити від 3 до 4000 символів.")
        return
    data = await state.get_data()
    method_id = data.get("payment_method_id")
    if method_id:
        existing = db.execute(
            "SELECT name,method_type FROM payment_methods WHERE id=?",
            (method_id,),
        ).fetchone()
        if not existing:
            await state.clear()
            await message.answer(
                "❌ Спосіб оплати не знайдено.",
                reply_markup=payment_methods_admin_kb(),
            )
            return
        name = existing["name"]
        method_type = existing["method_type"]
    else:
        name = data.get("payment_method_name")
        method_type = data.get("payment_method_type", "other")
    try:
        save_payment_method(name, method_type, details, method_id=method_id)
    except (RuntimeError, sqlite3.IntegrityError) as exc:
        await message.answer(
            "❌ Не вдалося зберегти спосіб оплати. "
            "Перевірте, що назва не дублюється.\n"
            f"<code>{esc(str(exc))}</code>"
        )
        return
    try:
        await message.delete()
    except Exception:
        pass
    await state.clear()
    await message.answer(
        "✅ Спосіб оплати додано. Він уже доступний клієнтам.",
        reply_markup=payment_methods_admin_kb(),
    )


@dp.callback_query(F.data.startswith("payment_method:edit:"))
async def payment_method_edit(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    method_id = int(call.data.rsplit(":", 1)[1])
    method = db.execute(
        "SELECT id,name,method_type,active FROM payment_methods WHERE id=?",
        (method_id,),
    ).fetchone()
    if not method:
        await call.answer("Спосіб оплати не знайдено.", show_alert=True)
        return
    await call.answer()
    await call.message.edit_text(
        f"💳 <b>{esc(method['name'])}</b>\n\n"
        f"Тип: <b>{esc(method['method_type'])}</b>\n"
        f"Статус: <b>{'увімкнено' if method['active'] else 'вимкнено'}</b>\n\n"
        "Реквізити приховані та зберігаються зашифровано.",
        reply_markup=payment_method_edit_kb(method_id),
    )


@dp.callback_query(F.data.startswith("payment_method:update:"))
async def payment_method_update_start(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        return
    method_id = int(call.data.rsplit(":", 1)[1])
    method = db.execute(
        "SELECT id,name FROM payment_methods WHERE id=?", (method_id,)
    ).fetchone()
    if not method:
        await call.answer("Спосіб оплати не знайдено.", show_alert=True)
        return
    await call.answer()
    await state.update_data(payment_method_id=method_id)
    await state.set_state(Form.payment_method_details)
    await call.message.answer(
        f"✏️ Надішліть нові реквізити для «{esc(method['name'])}».",
        reply_markup=cancel_kb(),
    )


@dp.callback_query(F.data.startswith("payment_method:toggle:"))
async def payment_method_toggle(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    method_id = int(call.data.rsplit(":", 1)[1])
    db.execute(
        "UPDATE payment_methods SET active=CASE active WHEN 1 THEN 0 ELSE 1 END, updated_at=? WHERE id=?",
        (now(), method_id),
    )
    db.commit()
    await call.answer("Статус способу оплати оновлено.")
    method_id = int(call.data.rsplit(":", 1)[1])
    method = db.execute(
        "SELECT id,name,method_type,active FROM payment_methods WHERE id=?",
        (method_id,),
    ).fetchone()
    if method:
        await call.message.edit_text(
            f"💳 <b>{esc(method['name'])}</b>\n\n"
            f"Тип: <b>{esc(method['method_type'])}</b>\n"
            f"Статус: <b>{'увімкнено' if method['active'] else 'вимкнено'}</b>\n\n"
            "Реквізити приховані та зберігаються зашифровано.",
            reply_markup=payment_method_edit_kb(method_id),
        )


@dp.callback_query(F.data.startswith("payment_method:delete:"))
async def payment_method_delete(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    method_id = int(call.data.rsplit(":", 1)[1])
    db.execute("DELETE FROM payment_methods WHERE id=?", (method_id,))
    db.commit()
    await call.answer("Спосіб оплати видалено.")
    await adm_payment_methods(call, answer_callback=False)


@dp.callback_query(F.data == "adm:payment:crypto")
async def adm_payment_crypto(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        return
    await call.answer()
    await state.set_state(Form.payment_crypto_token)
    await call.message.answer(
        "🤖 Надішліть Crypto Pay API Token одним повідомленням.\n"
        "Його можна отримати у @CryptoBot → Crypto Pay → My Apps.",
        reply_markup=cancel_kb(),
    )


@dp.callback_query(F.data == "adm:payment:ton_api")
async def adm_payment_ton_api(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        return
    await call.answer()
    await state.set_state(Form.payment_ton_api_key)
    await call.message.answer(
        "🪙 Надішліть ключ Gram Center API одним повідомленням.\n\n"
        "Це поле обов'язкове для автоматичної перевірки платежів через Tonkeeper. "
        "Без нього кнопка Tonkeeper у способах оплати не активується.",
        reply_markup=cancel_kb(),
    )


@dp.callback_query(F.data == "adm:payment:ton_wallet")
async def adm_payment_ton_wallet(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        return
    await call.answer()
    await state.set_state(Form.payment_ton_wallet)
    await call.message.answer(
        "🪙 Надішліть адресу Gram-гаманця для отримання платежів.",
        reply_markup=cancel_kb(),
    )


async def save_payment_secret_from_message(message, state, setting_name, label):
    if message.from_user.id not in ADMIN_IDS:
        return
    value = (message.text or "").strip()
    if len(value) < 6:
        await message.answer("❌ Значення занадто коротке. Спробуйте ще раз.")
        return
    try:
        save_payment_setting(setting_name, value, message.from_user.id)
    except RuntimeError as exc:
        await message.answer(f"❌ {esc(str(exc))}")
        return
    try:
        await message.delete()
    except Exception:
        pass
    await state.clear()
    await message.answer(
        f"✅ {label} збережено. Значення не показується в адмін-панелі.",
        reply_markup=admin_menu_kb(),
    )


@dp.message(Form.payment_crypto_token)
async def save_crypto_token(message: Message, state: FSMContext):
    await save_payment_secret_from_message(
        message,
        state,
        "CRYPTO_BOT_TOKEN",
        "Токен CryptoBot",
    )


@dp.message(Form.payment_ton_api_key)
async def save_ton_api_key(message: Message, state: FSMContext):
    await save_payment_secret_from_message(
        message,
        state,
        "TONCENTER_API_KEY",
        "Ключ Gram Center API",
    )


@dp.message(Form.payment_ton_wallet)
async def save_ton_wallet(message: Message, state: FSMContext):
    await save_payment_secret_from_message(
        message,
        state,
        "TON_WALLET_ADDRESS",
        "Адресу Gram-гаманця",
    )


@dp.callback_query(F.data == "adm:broadcast")
async def adm_broadcast(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        return
    await call.answer()
    await state.set_state(Form.broadcast)
    await call.message.answer(
        "📢 Надішліть повідомлення для розсилки: текст, фото або відео з підписом.",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.broadcast)
async def do_broadcast(message: Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    users = db.execute("SELECT id FROM users").fetchall()
    ok = 0
    for row in users:
        try:
            await bot.copy_message(chat_id=row["id"], from_chat_id=message.chat.id, message_id=message.message_id)
            ok += 1
            await asyncio.sleep(0.04)
        except Exception:
            pass
    await state.clear()
    await message.answer(
        f"📢 Розсилку завершено.\n✅ Доставлено: {ok}",
        reply_markup=menu_button_kb(message.from_user.id),
    )


@dp.callback_query(F.data == "adm:balance")
async def adm_balance(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()
    await state.clear()
    await state.set_state(Form.balance_target)
    await call.message.answer(
        "⭐ <b>Зміна балансу Stars</b>\n\n"
        "Надішліть числовий Telegram ID або username користувача "
        "(наприклад, <code>123456789</code> чи <code>@username</code>).\n"
        "Користувач має хоча б раз відкрити бота командою /start.",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.balance_target)
async def balance_target(message: Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    if not message.text:
        await message.answer("❌ Надішліть ID або username текстом.")
        return
    target = find_user_by_identifier(message.text)
    if not target:
        await message.answer(
            "❌ Користувача не знайдено. Перевірте ID/username або попросіть його "
            "спочатку надіслати боту /start."
        )
        return

    await state.update_data(balance_target_id=target["id"])
    username = f"@{esc(target['username'])}" if target["username"] else esc(target["first_name"] or "без username")
    b = InlineKeyboardBuilder()
    b.row(
        kb_button("Додати Stars", emoji_id=EMOJI_POOL[0], style="success", callback_data="balance_action:add"),
        kb_button("Забрати Stars", emoji_id=EMOJI_POOL[3], style="danger", callback_data="balance_action:remove"),
    )
    await message.answer(
        f"👤 Користувач: <b>{username}</b>\n"
        f"🆔 ID: <code>{target['id']}</code>\n"
        f"⭐ Поточний баланс: <b>{target['balance_stars']} Stars</b>\n\n"
        "Оберіть дію:",
        reply_markup=b.as_markup(),
    )


@dp.callback_query(F.data.startswith("balance_action:"))
async def balance_action(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Немає доступу.", show_alert=True)
        return
    data = await state.get_data()
    target_id = data.get("balance_target_id")
    action = call.data.split(":", 1)[1]
    if action not in {"add", "remove"} or not target_id or not user_row(target_id):
        await call.answer("Спочатку виберіть користувача.", show_alert=True)
        return

    await call.answer()
    await state.update_data(balance_action=action)
    await state.set_state(Form.balance_amount)
    verb = "додати" if action == "add" else "забрати"
    await call.message.answer(
        f"Введіть цілу кількість Stars, яку потрібно {verb}.",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.balance_amount)
async def balance_amount(message: Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    try:
        amount = int(message.text.strip())
        if amount <= 0:
            raise ValueError
    except (ValueError, AttributeError):
        await message.answer("❌ Введіть додатне ціле число Stars.")
        return

    data = await state.get_data()
    target_id = data.get("balance_target_id")
    action = data.get("balance_action")
    if not target_id or action not in {"add", "remove"}:
        await state.clear()
        await message.answer("❌ Сеанс зміни балансу завершився. Почніть знову в адмін-панелі.")
        return

    db.execute("BEGIN IMMEDIATE")
    try:
        target = db.execute(
            "SELECT balance_stars FROM users WHERE id=?",
            (target_id,),
        ).fetchone()
        if not target:
            db.rollback()
            await state.clear()
            await message.answer("❌ Користувача більше немає в базі.")
            return

        before = int(target["balance_stars"] or 0)
        if action == "remove" and amount > before:
            db.rollback()
            await message.answer(
                f"❌ У користувача лише <b>{before} Stars</b>. Введіть меншу кількість "
                "або натисніть «Скасувати»."
            )
            return

        after = before + amount if action == "add" else before - amount
        if after > 9_223_372_036_854_775_807:
            db.rollback()
            await message.answer("❌ Такий баланс завеликий.")
            return
        db.execute("UPDATE users SET balance_stars=? WHERE id=?", (after, target_id))
        db.execute(
            """INSERT INTO balance_adjustments
               (user_id,admin_id,action,amount,balance_before,balance_after,created_at)
               VALUES(?,?,?,?,?,?,?)""",
            (target_id, message.from_user.id, action, amount, before, after, now()),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    await state.clear()
    operation = "додано" if action == "add" else "забрано"
    notification_error = False
    try:
        await bot.send_message(
            target_id,
            f"⭐ Адміністратор змінив ваш баланс: {operation} <b>{amount} Stars</b>.\n"
            f"Поточний баланс: <b>{after} Stars</b>.",
        )
    except Exception:
        notification_error = True

    result = (
        f"✅ {operation.capitalize()} <b>{amount} Stars</b> користувачу "
        f"<code>{target_id}</code>.\n"
        f"Баланс: <b>{before} → {after} Stars</b>."
    )
    if notification_error:
        result += "\n⚠️ Баланс змінено, але повідомлення користувачу надіслати не вдалося."
    await message.answer(result, reply_markup=admin_menu_kb())


def admin_users_kb(page=0, page_size=15):
    total = int(db.execute("SELECT COUNT(*) c FROM users").fetchone()["c"] or 0)
    pages = max(1, (total + page_size - 1) // page_size)
    page = max(0, min(int(page), pages - 1))
    rows = db.execute(
        """SELECT id,username,first_name,balance_stars FROM users
           ORDER BY registered_at DESC, id DESC LIMIT ? OFFSET ?""",
        (page_size, page * page_size),
    ).fetchall()
    b = InlineKeyboardBuilder()
    for user in rows:
        name = ("@" + user["username"]) if user["username"] else (user["first_name"] or "Без username")
        label = f"👤 {name[:24]} · {user['id']}"
        b.row(kb_button(label, callback_data=f"adm:user:{user['id']}"))
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(kb_button("⬅️ Назад", callback_data=f"adm:users:page:{page-1}"))
        nav.append(kb_button(f"{page+1}/{pages}", callback_data="adm:users:page:noop"))
        if page + 1 < pages:
            nav.append(kb_button("Далі ➡️", callback_data=f"adm:users:page:{page+1}"))
        b.row(*nav)
    b.row(back_inline("adm:sec:users"))
    return b.as_markup(), total, len(rows), page, pages


async def show_admin_users(call, page=0):
    markup, total, shown, page, pages = admin_users_kb(page)
    text = (
        f"👥 <b>Користувачі бота: {total}</b>\n"
        f"Сторінка {page+1} з {pages}. Показано: {shown}.\n\n"
        "Натисніть на користувача, щоб відкрити його профіль, покупки та керування балансом."
    )
    try:
        await call.message.edit_text(text, reply_markup=markup)
    except Exception:
        await call.message.answer(text, reply_markup=markup)


@dp.callback_query(F.data == "adm:users")
async def adm_users(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()
    await show_admin_users(call, 0)


@dp.callback_query(F.data.startswith("adm:users:page:"))
async def adm_users_page(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Немає доступу.", show_alert=True)
        return
    try:
        page = int(call.data.rsplit(":", 1)[1])
    except (TypeError, ValueError):
        await call.answer()
        return
    await call.answer()
    await show_admin_users(call, page)


@dp.callback_query(F.data == "adm:users:page:noop")
async def adm_users_page_noop(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()


def admin_user_profile_text(user_id):
    user = db.execute("SELECT * FROM users WHERE id=?", (int(user_id),)).fetchone()
    if not user:
        return None
    orders = db.execute(
        """SELECT id,order_type,quantity,amount,status,created_at
           FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 8""",
        (int(user_id),),
    ).fetchall()
    order_count = db.execute(
        "SELECT COUNT(*) c FROM orders WHERE user_id=?", (int(user_id),)
    ).fetchone()["c"]
    referral_count = db.execute(
        "SELECT COUNT(*) c FROM users WHERE referrer_id=?", (int(user_id),)
    ).fetchone()["c"]
    name = user["first_name"] or "Без імені"
    username = f"@{esc(user['username'])}" if user["username"] else "немає"
    order_labels = {
        "buy_stars": "Купівля Stars", "buy_ton": "Купівля Gram",
        "telegram_premium": "Telegram Premium", "nft": "NFT",
        "coder": "Послуга кодера", "tg_number": "ТГ акаунт",
        "withdraw_stars": "Виведення Stars", "sell_stars": "Продаж Stars",
        "sell_ton": "Продаж Gram", "nft_return": "Повернення NFT",
    }
    status_labels = {
        "completed": "Виконано", "paid": "Оплачено", "cancelled": "Скасовано",
        "rejected": "Відхилено", "waiting_payment": "Очікує оплату",
        "waiting_review": "Перевірка оплати", "waiting_item_delivery": "Очікує видачу",
        "waiting_ton_delivery": "Очікує Gram", "waiting_premium_delivery": "Очікує Premium",
    }
    order_lines = []
    for order in orders:
        kind = order_labels.get(order["order_type"], order["order_type"])
        status = status_labels.get(order["status"], order["status"])
        order_lines.append(
            f"• <b>#{order['id']}</b> {esc(kind)} · {esc(order['quantity'])}\n"
            f"  {float(order['amount'] or 0):.2f} грн · {esc(status)} · {esc(order['created_at'])}"
        )
    recent = "\n".join(order_lines) if order_lines else "Замовлень поки немає."
    return (
        f"👤 <b>Профіль користувача</b>\n\n"
        f"Ім’я: <b>{esc(name)}</b>\n"
        f"Username: {username}\n"
        f"Telegram ID: <code>{user['id']}</code>\n"
        f"Реєстрація: {esc(user['registered_at'] or '—')}\n"
        f"Статус: <b>{esc(user['status'] or 'Новачок')}</b>\n\n"
        f"⭐ <b>Баланс та покупки</b>\n"
        f"Баланс: <b>{int(user['balance_stars'] or 0)} Stars</b>\n"
        f"Придбано Stars: <b>{int(user['bought_stars'] or 0)}</b>\n"
        f"Придбано Gram: <b>{float(user['bought_ton'] or 0):g}</b>\n"
        f"Premium: <b>{int(user['premium_months'] or 0)} міс.</b>\n"
        f"Витрачено: <b>{float(user['spent_uah'] or 0):.2f} грн</b>\n"
        f"Замовлень: <b>{int(order_count or 0)}</b>\n"
        f"Запрошено: <b>{int(referral_count or 0)}</b>\n\n"
        f"📦 <b>Останні замовлення</b>\n{recent}"
    )


def admin_user_profile_kb(user):
    b = InlineKeyboardBuilder()
    b.row(
        kb_button("➕ Додати Stars", emoji_id=EMOJI_POOL[0], style="success",
                  callback_data=f"adm:userbalance:add:{user['id']}"),
        kb_button("➖ Забрати Stars", emoji_id=EMOJI_POOL[3], style="danger",
                  callback_data=f"adm:userbalance:remove:{user['id']}"),
    )
    if user["username"]:
        b.row(kb_button("💬 Відкрити чат", url=f"https://t.me/{user['username']}"))
    b.row(back_inline("adm:users"))
    return b.as_markup()


@dp.callback_query(F.data.startswith("adm:user:"))
async def adm_user_detail(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Немає доступу.", show_alert=True)
        return
    try:
        user_id = int(call.data.rsplit(":", 1)[1])
    except (TypeError, ValueError):
        await call.answer("Некоректний користувач.", show_alert=True)
        return
    user = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    profile_text = admin_user_profile_text(user_id)
    if not user or not profile_text:
        await call.answer("Користувача не знайдено.", show_alert=True)
        return
    await call.answer()
    try:
        await call.message.edit_text(profile_text, reply_markup=admin_user_profile_kb(user))
    except Exception:
        await call.message.answer(profile_text, reply_markup=admin_user_profile_kb(user))


@dp.callback_query(F.data.startswith("adm:userbalance:"))
async def adm_user_balance_start(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Немає доступу.", show_alert=True)
        return
    parts = call.data.split(":")
    if len(parts) != 4 or parts[2] not in {"add", "remove"}:
        await call.answer("Некоректна дія.", show_alert=True)
        return
    action, user_id = parts[2], int(parts[3])
    user = user_row(user_id)
    if not user:
        await call.answer("Користувача не знайдено.", show_alert=True)
        return
    await call.answer()
    await state.clear()
    await state.update_data(balance_target_id=user_id, balance_action=action)
    await state.set_state(Form.balance_amount)
    verb = "додати" if action == "add" else "забрати"
    await call.message.answer(
        f"👤 Користувач <code>{user_id}</code> · поточний баланс "
        f"<b>{int(user['balance_stars'] or 0)} Stars</b>\n"
        f"Введіть кількість Stars, яку потрібно {verb}.",
        reply_markup=cancel_kb(),
    )


RECEIPT_EXPORT_HEADERS = [
    "№",
    "№ замовлення",
    "Дата замовлення",
    "ID користувача",
    "Username",
    "Тип замовлення",
    "Кількість",
    "Сума замовлення, грн",
    "Спосіб оплати",
    "Статус замовлення",
    "Статус OCR",
    "№ квитанції",
    "Банк",
    "Очікуваний банк",
    "Перевірка банку",
    "ID транзакції",
    "ID операції",
    "RRN",
    "Статус платежу",
    "Дата/час операції",
    "Валюта",
    "Відправник",
    "Банк відправника",
    "Код банку відправника",
    "Рахунок відправника",
    "Картка відправника",
    "Платіжна система відправника",
    "Платіжний інструмент відправника",
    "Одержувач",
    "Банк одержувача",
    "Код банку одержувача",
    "Рахунок одержувача",
    "Картка одержувача",
    "Платіжна система одержувача",
    "Платіжний інструмент одержувача",
    "Сума з квитанції, грн",
    "Перевірка суми",
    "Комісія, грн",
    "Сума з комісією, грн",
    "Код авторизації",
    "Призначення платежу",
    "Коментар",
    "Торговець",
    "Ідентифікатор пристрою",
    "Тип файлу квитанції",
    "Ім'я файлу квитанції",
    "ID файлу квитанції",
    "Дата розбору OCR",
    "Помилка OCR",
    "Повний OCR текст",
]


def export_receipts_csv():
    export_dir = PROJECT_DIR / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)
    export_path = export_dir / f"receipts_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    reset_at = setting("receipts_reset_at")
    receipt_filter = ""
    receipt_params = ()
    if reset_at:
        receipt_filter = " AND archive.created_at >= ?"
        receipt_params = (reset_at,)
    rows = db.execute(
        f"""SELECT orders.*, users.username,
                   archive.receipt_file_id AS archive_file_id,
                   archive.receipt_type AS archive_receipt_type,
                   archive.receipt_file_name AS archive_file_name,
                   archive.receipt_ocr_text AS archive_ocr_text,
                   archive.receipt_data_json AS archive_data_json,
                   archive.receipt_error AS archive_error,
                   archive.receipt_parsed_at AS archive_receipt_parsed_at,
                   archive.created_at AS archive_created_at
            FROM receipt_archive AS archive
            JOIN orders ON orders.id=archive.order_id
            LEFT JOIN users ON users.id=archive.user_id
            WHERE 1=1{receipt_filter}
            ORDER BY archive.id ASC""",
        receipt_params,
    ).fetchall()
    with export_path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=RECEIPT_EXPORT_HEADERS)
        writer.writeheader()
        for row_number, order in enumerate(rows, start=1):
            try:
                receipt = json.loads(order["archive_data_json"] or "{}")
            except (TypeError, json.JSONDecodeError):
                receipt = {}
            writer.writerow({
                "№": row_number,
                "№ замовлення": order["id"],
                "Дата замовлення": order["archive_created_at"] or order["created_at"],
                "ID користувача": order["user_id"],
                "Username": f"@{order['username']}" if order["username"] else "",
                "Тип замовлення": order["order_type"],
                "Кількість": order["quantity"],
                "Сума замовлення, грн": f"{order['amount']:.2f}",
                "Спосіб оплати": order["payment_method"] or "",
                "Статус замовлення": order["status"],
                "Статус OCR": receipt.get("ocr_status", "Потрібна перевірка"),
                "№ квитанції": receipt.get("receipt_number", ""),
                "Банк": receipt.get("bank", ""),
                "Очікуваний банк": receipt.get("expected_bank", ""),
                "Перевірка банку": receipt.get("bank_match", ""),
                "ID транзакції": receipt.get("transaction_id", ""),
                "ID операції": receipt.get("operation_id", ""),
                "RRN": receipt.get("rrn", ""),
                "Статус платежу": receipt.get("status", ""),
                "Дата/час операції": receipt.get("operation_datetime", ""),
                "Валюта": receipt.get("currency", ""),
                "Відправник": receipt.get("sender_name", ""),
                "Банк відправника": receipt.get("sender_bank", ""),
                "Код банку відправника": receipt.get("sender_bank_code", ""),
                "Рахунок відправника": receipt.get("sender_account", ""),
                "Картка відправника": receipt.get("sender_card", ""),
                "Платіжна система відправника": receipt.get("sender_payment_system", ""),
                "Платіжний інструмент відправника": receipt.get("sender_instrument", ""),
                "Одержувач": receipt.get("receiver_name", ""),
                "Банк одержувача": receipt.get("receiver_bank", ""),
                "Код банку одержувача": receipt.get("receiver_bank_code", ""),
                "Рахунок одержувача": receipt.get("receiver_account", ""),
                "Картка одержувача": receipt.get("receiver_card", ""),
                "Платіжна система одержувача": receipt.get("receiver_payment_system", ""),
                "Платіжний інструмент одержувача": receipt.get("receiver_instrument", ""),
                "Сума з квитанції, грн": receipt.get("amount", ""),
                "Перевірка суми": receipt.get("amount_match", ""),
                "Комісія, грн": receipt.get("fee", ""),
                "Сума з комісією, грн": receipt.get("total_amount", ""),
                "Код авторизації": receipt.get("authorization_code", ""),
                "Призначення платежу": receipt.get("payment_purpose", ""),
                "Коментар": receipt.get("comment", ""),
                "Торговець": receipt.get("merchant", ""),
                "Ідентифікатор пристрою": receipt.get("device_id", ""),
                "Тип файлу квитанції": order["archive_receipt_type"] or "",
                "Ім'я файлу квитанції": order["archive_file_name"] or "",
                "ID файлу квитанції": order["archive_file_id"] or "",
                "Дата розбору OCR": order["archive_receipt_parsed_at"] or "",
                "Помилка OCR": order["archive_error"] or "",
                "Повний OCR текст": order["archive_ocr_text"] or "",
            })
    return export_path, len(rows)


async def send_pending_receipts(admin_chat_id):
    rows = db.execute(
        """SELECT orders.*, users.username, users.first_name
           FROM orders
           LEFT JOIN users ON users.id=orders.user_id
           WHERE orders.status='waiting_review'
             AND (
                 orders.receipt_file_id IS NOT NULL
                 OR orders.payment_method IN ('tonkeeper', 'cryptobot')
             )
           ORDER BY orders.id ASC"""
    ).fetchall()
    delivered = 0
    for order in rows:
        try:
            try:
                receipt_data = json.loads(order["receipt_data_json"] or "{}")
            except (TypeError, json.JSONDecodeError):
                receipt_data = {}
            username = f"@{esc(order['username'])}" if order["username"] else "без username"
            wallet_line = (
                f"🪙 Gram-адреса для переказу: <code>{esc(order['ton_wallet'])}</code>\n"
                if order["order_type"] == "buy_ton" and order["ton_wallet"]
                else ""
            )
            text = (
                f"🧾 <b>Очікує підтвердження: замовлення #{order['id']}</b>\n\n"
                f"👤 {username}\n"
                f"🆔 <code>{order['user_id']}</code>\n"
                f"📦 {esc(order_type_title(order))}: <b>{esc(order_quantity_title(order))}</b>\n"
                f"{wallet_line}"
                f"{recipient_line(order)}"
                f"💰 <b>{order['amount']:.2f} грн</b>\n"
                f"💳 {esc(order['payment_method'] or '—')}\n"
            )
            if order["payment_currency"] and order["payment_amount"]:
                text += (
                    f"🪙 Оплачено: <b>{order['payment_amount']:g} "
                    f"{esc(order['payment_currency'])}</b>\n"
                )
            text += f"🕒 {order['created_at']}\n\n"
            if order["receipt_file_id"]:
                text += receipt_summary(receipt_data, order["receipt_error"] or "")
            else:
                text += "Платіж перевірено через платіжний сервіс."

            markup = admin_order_kb(order["id"])
            if order["receipt_file_id"] and order["receipt_type"] == "photo":
                await bot.send_photo(
                    admin_chat_id,
                    photo=order["receipt_file_id"],
                    caption=text,
                    reply_markup=markup,
                )
            elif order["receipt_file_id"]:
                await bot.send_document(
                    admin_chat_id,
                    document=order["receipt_file_id"],
                    caption=text,
                    reply_markup=markup,
                )
            else:
                await bot.send_message(admin_chat_id, text, reply_markup=markup)
            delivered += 1
        except Exception as exc:
            print(f"Unable to send pending receipt #{order['id']}: {exc}", flush=True)
    return delivered


async def send_all_receipts(admin_chat_id):
    """Send every stored receipt file, oldest first, without an archive reset."""
    rows = db.execute(
        """SELECT archive.*, orders.order_type, orders.quantity, orders.amount,
                  orders.payment_method, orders.status AS order_status,
                  orders.claimed_by, users.username
           FROM receipt_archive AS archive
           JOIN orders ON orders.id=archive.order_id
           LEFT JOIN users ON users.id=archive.user_id
           ORDER BY archive.id ASC"""
    ).fetchall()
    delivered = 0
    for row in rows:
        text = (
            f"🧾 <b>Квитанція #{row['id']}</b>\n"
            f"📦 Замовлення: <b>#{row['order_id']}</b>\n"
            f"👤 @{esc(row['username'] or 'без_username')} "
            f"(<code>{row['user_id']}</code>)\n"
            f"💰 Сума замовлення: <b>{row['amount']:.2f} грн</b>\n"
            f"💳 Оплата: {esc(row['payment_method'] or '—')}\n"
            f"📊 Статус: <b>{esc(row['order_status'])}</b>\n"
            f"🕒 Отримано: {esc(row['created_at'])}\n\n"
            "🔎 Перевірка виконується вручну."
        )
        markup = (
            admin_order_kb(row["order_id"])
            if row["order_status"] == "waiting_review" and not row["claimed_by"]
            else None
        )
        try:
            if row["receipt_type"] == "photo":
                await bot.send_photo(
                    admin_chat_id,
                    photo=row["receipt_file_id"],
                    caption=text,
                    reply_markup=markup,
                )
            else:
                await bot.send_document(
                    admin_chat_id,
                    document=row["receipt_file_id"],
                    caption=text,
                    reply_markup=markup,
                )
            delivered += 1
            await asyncio.sleep(0.04)
        except Exception as exc:
            print(f"Unable to send archived receipt #{row['id']}: {exc}", flush=True)
    return delivered, len(rows)


@dp.callback_query(F.data == "adm:receipts")
async def adm_receipts(call: CallbackQuery):
    if not is_staff(call.from_user.id):
        return
    await call.answer("Надсилаю всі квитанції за весь час…")
    sent_count, total_count = await send_all_receipts(call.message.chat.id)
    await call.message.answer(
        f"🧾 <b>Квитанції</b>\n\n"
        f"За весь час у базі: <b>{total_count}</b>\n"
        f"Успішно надіслано: <b>{sent_count}</b>\n\n"
        "Старі записи не видаляються і не скидаються автоматично.",
        reply_markup=moderator_menu_kb() if not is_admin(call.from_user.id) else admin_menu_kb(),
    )


@dp.callback_query(F.data == "adm:receipts_export")
async def adm_receipts_export(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    await call.answer("Формую таблицю квитанцій…")
    export_path, exported_count = export_receipts_csv()
    if not exported_count:
        await call.message.answer(
            "🧾 Поточний архів квитанцій порожній.",
            reply_markup=receipts_kb(),
        )
        return
    await bot.send_document(
        call.message.chat.id,
        FSInputFile(str(export_path)),
        caption=f"📄 Таблиця квитанцій: {exported_count} записів.",
    )


@dp.callback_query(F.data == "adm:receipts_reset")
async def adm_receipts_reset(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    await call.answer()
    await call.message.answer(
        "⚠️ <b>Скинути поточний архів квитанцій?</b>\n\n"
        "Старі записи не будуть видалені з бази, але зникнуть із поточного "
        "списку та наступної вигрузки. Нові квитанції почнуть новий архів.",
        reply_markup=receipts_reset_confirm_kb(),
    )


@dp.callback_query(F.data == "adm:receipts_reset_confirm")
async def adm_receipts_reset_confirm(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    set_setting("receipts_reset_at", now())
    await call.answer("Архів квитанцій скинуто")
    await call.message.answer(
        "✅ Поточний архів квитанцій скинуто. Старі записи залишилися в базі.",
        reply_markup=receipts_kb(),
    )


@dp.callback_query(F.data == "adm:stats")
async def adm_stats(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    await call.answer()
    await render_admin_stats(call.message)


@dp.callback_query(F.data == "adm:referral_withdrawals")
async def adm_referral_withdrawals(call: CallbackQuery):
    if not is_staff(call.from_user.id):
        return
    await call.answer()
    rows = db.execute(
        """SELECT rw.*,u.username,u.first_name
           FROM referral_withdrawals rw
           JOIN users u ON u.id=rw.user_id
           WHERE rw.status='pending'
           ORDER BY rw.id DESC
           LIMIT 30"""
    ).fetchall()
    if not rows:
        await call.message.answer(
            "💸 Нет заявок на реферальный вывод, ожидающих обработки.",
            reply_markup=admin_menu_kb(),
        )
        return
    await call.message.answer(
        f"💸 <b>Заявки на реферальный вывод</b>\n"
        f"📌 Текущая ставка: <b>{referral_percent():g}%</b>"
    )
    for request in rows:
        invited, buyers, total_earned, available, people = referral_report(
            request["user_id"]
        )
        user_label = (
            f"@{esc(request['username'])}"
            if request["username"]
            else esc(request["first_name"] or "без username")
        )
        people_text = "\n".join(people[:10]) if people else "• Нет приглашённых пользователей."
        await call.message.answer(
            f"💸 <b>Заявка #{request['id']}</b>\n"
            f"👤 {user_label} · <code>{request['user_id']}</code>\n"
            f"💰 Сумма: <b>{request['amount_stars']} Stars</b>\n"
            f"🪙 Gram-кошелёк: <code>{esc(request['ton_wallet'])}</code>\n"
            f"🕒 {esc(request['created_at'])}\n\n"
            f"👥 Приглашено: <b>{invited}</b> · Покупали: <b>{buyers}</b>\n"
            f"📈 Всего заработано: <b>{total_earned} Stars</b>\n"
            f"💳 Доступно сейчас: <b>{available} Stars</b>\n\n"
            "🛍 <b>Приглашённые и покупки:</b>\n" + people_text,
            reply_markup=referral_withdrawal_kb(request["id"]),
        )


async def render_admin_stats(message: Message):
    reset_at = setting("stats_reset_at")
    user_where = "WHERE registered_at >= ?" if reset_at else ""
    order_where = "WHERE created_at >= ?" if reset_at else ""
    user_params = (reset_at,) if reset_at else ()
    order_params = (reset_at,) if reset_at else ()
    users = db.execute(
        f"SELECT COUNT(*) c FROM users {user_where}", user_params
    ).fetchone()["c"]
    orders = db.execute(
        f"SELECT COUNT(*) c FROM orders {order_where}", order_params
    ).fetchone()["c"]
    done = db.execute(
        f"SELECT COUNT(*) c FROM orders {order_where}"
        f"{' AND' if order_where else ' WHERE'} status='completed'",
        order_params,
    ).fetchone()["c"]
    waiting = db.execute(
        f"SELECT COUNT(*) c FROM orders {order_where}"
        f"{' AND' if order_where else ' WHERE'} "
        "status IN ('waiting_payment','waiting_review','waiting_ton_delivery',"
        "'waiting_premium_delivery','waiting_item_delivery','waiting_number_request',"
        "'number_requested','number_issued')",
        order_params,
    ).fetchone()["c"]
    rejected = db.execute(
        f"SELECT COUNT(*) c FROM orders {order_where}"
        f"{' AND' if order_where else ' WHERE'} status='rejected'",
        order_params,
    ).fetchone()["c"]
    money = db.execute(
        f"SELECT COALESCE(SUM(amount),0) s FROM orders {order_where}"
        f"{' AND' if order_where else ' WHERE'} status='completed'",
        order_params,
    ).fetchone()["s"]
    receipt_where = "WHERE created_at >= ?" if reset_at else ""
    receipt_params = (reset_at,) if reset_at else ()
    receipt_count = db.execute(
        f"SELECT COUNT(*) c FROM receipt_archive {receipt_where}",
        receipt_params,
    ).fetchone()["c"]
    recent_users = db.execute(
        f"SELECT id,username,first_name FROM users "
        f"{user_where} ORDER BY registered_at DESC,id DESC LIMIT 10",
        user_params,
    ).fetchall()
    user_lines = []
    for user in recent_users:
        label = f"@{esc(user['username'])}" if user["username"] else esc(user["first_name"] or "без username")
        user_lines.append(f"• {label} — <code>{user['id']}</code>")
    recent_user_list = "\n".join(user_lines) if user_lines else "Поки немає користувачів."
    period = (
        f"з {esc(reset_at)}"
        if reset_at
        else "за весь час"
    )
    await message.answer(
        f"📊 <b>Статистика</b>\n\n"
        f"🗓 Період: <b>{period}</b>\n\n"
        f"👥 Користувачів: {users}\n"
        f"📦 Замовлень: {orders}\n"
        f"✅ Виконано: {done}\n"
        f"⏳ Очікують перевірки або переказу: {waiting}\n"
        f"🔴 Відхилено: {rejected}\n"
        f"💰 Підтверджено оплат: {money:.2f} грн\n\n"
        f"🧾 Квитанцій: {receipt_count} (перевірка вручну)\n"
        "🔒 Налаштування та статистика зберігаються в SQLite і не скидаються самі.\n\n"
        f"👤 <b>Останні користувачі</b>\n{recent_user_list}"
        ,
        reply_markup=stats_kb(),
    )


@dp.callback_query(F.data == "adm:stats_reset")
async def adm_stats_reset(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    reset_at = now()
    # This changes only the reporting period. Historical rows and settings stay
    # in the database and are never deleted by a restart.
    set_setting("stats_reset_at", reset_at)
    await call.answer("Період статистики оновлено")
    await render_admin_stats(call.message)


@dp.callback_query(F.data == "adm:orders")
async def adm_orders(call: CallbackQuery):
    if not is_staff(call.from_user.id):
        return
    await call.answer()
    # Show unpaid receipts and products awaiting manual delivery.
    rows = db.execute(
        "SELECT * FROM orders WHERE status IN "
        "('waiting_review','waiting_ton_delivery','waiting_premium_delivery',"
        "'waiting_item_delivery','number_requested','number_issued') "
        "ORDER BY id DESC LIMIT 30"
    ).fetchall()
    if not rows:
        await call.message.answer("📦 Немає заявок на перевірку чи видачу.")
        return
    for order in rows:
        u = user_row(order["user_id"])
        order_label = (
            "Вивід реферальних Stars"
            if order["order_type"] == "withdraw_stars"
            and order["withdrawal_source"] == "referral"
            else "Вивід Stars"
            if order["order_type"] == "withdraw_stars"
            else "Telegram Premium"
            if order["order_type"] == "telegram_premium"
            else order_type_title(order)
        )
        quantity_label = (
            esc(premium_months_uk(order["quantity"]))
            if order["order_type"] == "telegram_premium"
            else esc(order["quantity"])
        )
        wallet_line = (
            f"🪙 Gram-адреса для переказу: <code>{esc(order['ton_wallet'])}</code>\n"
            if order["order_type"] == "buy_ton" and order["ton_wallet"]
            else ""
        )
        if order["status"] == "waiting_ton_delivery":
            action_markup = admin_ton_delivery_kb(order["id"])
        elif order["status"] == "waiting_premium_delivery":
            action_markup = admin_premium_delivery_kb(order["id"])
        elif order["status"] == "waiting_item_delivery":
            action_markup = staff_item_delivery_kb(order["id"], order["order_type"])
        elif order["status"] == "number_requested":
            action_markup = staff_number_kb(order["id"])
        elif order["status"] == "number_issued":
            action_markup = staff_code_kb(order["id"])
        elif not order["claimed_by"]:
            action_markup = admin_order_kb(order["id"])
        else:
            action_markup = None
        await call.message.answer(
            f"📦 <b>Замовлення #{order['id']}</b>\n"
            f"👤 @{esc(u['username'] or 'без_username')}\n"
            f"🆔 <code>{order['user_id']}</code>\n"
            f"📌 Тип: {esc(order_label)}\n"
            f"📌 Кількість: {quantity_label}\n"
            f"{wallet_line}"
            f"{recipient_line(order)}"
            f"💰 Сума: <b>{order['amount']:.2f} грн</b>\n"
            f"📊 Статус: {esc(order['status'])}\n"
            f"📥 Взяв у роботу: <code>{order['claimed_by']}</code>\n"
            f"💳 Оплата: {esc(order['payment_method'] or '—')}",
            reply_markup=action_markup,
        )


@dp.callback_query(F.data == "adm:premium")
async def adm_premium(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()
    prices_text = "\n".join(
        f"• {months} міс.: <b>{premium_price(months):g} грн</b>"
        if premium_price(months)
        else f"• {months} міс.: <i>ціну не встановлено</i>"
        for months in (1, 3, 6, 12)
    )
    await call.message.answer(
        "⭐ <b>Telegram Premium</b>\n\n"
        f"{prices_text}\n\n"
        "Оберіть тариф, щоб встановити або змінити ціну:",
        reply_markup=premium_admin_kb(),
    )


@dp.callback_query(F.data.startswith("premiumadm:price:"))
async def premium_price_start(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Немає доступу.", show_alert=True)
        return
    try:
        months = int(call.data.rsplit(":", 1)[1])
    except (AttributeError, TypeError, ValueError):
        await call.answer("Некоректний термін.", show_alert=True)
        return
    if months not in {1, 3, 6, 12}:
        await call.answer("Некоректний термін.", show_alert=True)
        return
    await call.answer()
    await state.update_data(premium_price_months=months)
    await state.set_state(Form.premium_price)
    current_price = premium_price(months)
    await call.message.answer(
        f"⭐ <b>Telegram Premium на {premium_months_uk(months)}</b>\n"
        f"Поточна ціна: <b>{current_price:g} грн</b>\n\n"
        "Надішліть нову ціну в гривнях. Для активації тарифу введіть суму більше нуля.",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.premium_price)
async def premium_price_save(message: Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    try:
        price = float((message.text or "").strip().replace(",", "."))
        if not math.isfinite(price) or price <= 0:
            raise ValueError
    except (ValueError, AttributeError):
        await message.answer("❌ Ціна має бути додатним числом, наприклад 499 або 499.50.")
        return
    data = await state.get_data()
    months = int(data.get("premium_price_months", 0))
    if months not in {1, 3, 6, 12}:
        await state.clear()
        await message.answer("❌ Тариф не знайдено.", reply_markup=admin_menu_kb())
        return
    set_setting(f"premium_price_{months}", f"{price:.2f}")
    await state.clear()
    await message.answer(
        f"✅ Ціну Telegram Premium на {months} міс. встановлено: <b>{price:g} грн</b>.",
        reply_markup=premium_admin_kb(),
    )


@dp.callback_query(F.data.startswith("admin_claim:"))
async def admin_claim(call: CallbackQuery):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    oid = int(call.data.split(":")[1])
    try:
        db.execute("BEGIN IMMEDIATE")
        order = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        if not order or order["status"] != "waiting_review":
            db.rollback()
            await call.answer("Цю заявку вже оброблено.", show_alert=True)
            return
        if order["claimed_by"] and order["claimed_by"] != call.from_user.id:
            db.rollback()
            await call.answer("Цю заявку вже взяв інший модератор.", show_alert=True)
            return
        db.execute(
            "UPDATE orders SET claimed_by=?,claimed_at=? WHERE id=? AND claimed_by IS NULL",
            (call.from_user.id, now(), oid),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    await call.answer("Заявку взято в роботу.")
    try:
        await call.message.edit_reply_markup(reply_markup=admin_order_review_kb(oid))
    except Exception:
        pass
    await call.message.answer(
        f"📥 Заявку #{oid} взяв у роботу модератор <code>{call.from_user.id}</code>.\n"
        "Тепер доступні кнопки підтвердження або відхилення."
    )


@dp.callback_query(F.data.startswith("admin_ok:"))
async def admin_ok(call: CallbackQuery):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    oid = int(call.data.split(":")[1])
    stars_credited = None
    raffle_offer = None
    referral_bonus = 0
    referral_recipient_id = None
    try:
        db.execute("BEGIN IMMEDIATE")
        order = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        if not order or order["status"] not in ("waiting_review", "waiting_payment"):
            db.rollback()
            await call.answer("Замовлення вже оброблене або не існує.", show_alert=True)
            return
        if order["claimed_by"] != call.from_user.id:
            db.rollback()
            await call.answer("Спочатку натисніть «Взяти квитанцію».", show_alert=True)
            return
        if order["order_type"] == "buy_ton" and not is_valid_ton_wallet(
            order["ton_wallet"]
        ):
            db.rollback()
            await call.answer(
                "У замовленні немає коректної Gram-адреси. Не підтверджуйте переказ.",
                show_alert=True,
            )
            return

        if order["order_type"] == "buy_stars":
            if not order["recipient"]:
                db.rollback()
                await call.answer("У замовленні немає @username отримувача Stars.", show_alert=True)
                return
            # Stars are sent by hand to the @username chosen by the buyer.
            db.execute(
                "UPDATE orders SET status='waiting_item_delivery' WHERE id=?",
                (oid,),
            )
        elif order["order_type"] == "buy_ton":
            # Payment approval is not delivery approval. Keep the order
            # pending until staff confirms the Gram was sent to the buyer.
            db.execute(
                "UPDATE orders SET status='waiting_ton_delivery' WHERE id=?",
                (oid,),
            )
        elif order["order_type"] == "telegram_premium":
            months = int(order["quantity"])
            if months not in {1, 3, 6, 12}:
                db.rollback()
                await call.answer("Некоректний термін Telegram Premium.", show_alert=True)
                return
            # Payment confirmation and actual Premium activation are separate.
            db.execute(
                "UPDATE orders SET status='waiting_premium_delivery' WHERE id=?",
                (oid,),
            )
        elif order["order_type"] in ("nft", "coder", "nft_return"):
            # Paid, but the item/service still has to be delivered by hand.
            if order["order_type"] == "nft" and order["delivery_data"] == "market":
                sold = db.execute(
                    "UPDATE nft_listings SET status='sold',buyer_order_id=? WHERE id=? AND status='active'",
                    (oid, order["item_id"]),
                )
                if sold.rowcount != 1:
                    db.rollback()
                    await call.answer(
                        "Цей NFT вже продано або знято з продажу. Поверніть кошти клієнту.",
                        show_alert=True,
                    )
                    return
            elif order["order_type"] == "nft_return":
                held = db.execute(
                    "UPDATE nft_listings SET status='return_requested' WHERE id=? AND status='active'",
                    (order["item_id"],),
                )
                if held.rowcount != 1:
                    db.rollback()
                    await call.answer("Лот вже не активний.", show_alert=True)
                    return
            db.execute(
                "UPDATE orders SET status='waiting_item_delivery' WHERE id=?",
                (oid,),
            )
        elif order["order_type"] == "tg_number":
            if order["item_id"]:
                db.execute(
                    "UPDATE catalog_items SET stock=stock-1 WHERE id=? AND stock IS NOT NULL AND stock>0",
                    (order["item_id"],),
                )
            next_status = (
                "waiting_number_request"
                if setting("tg_account_mode") == "bot"
                else "waiting_item_delivery"
            )
            db.execute("UPDATE orders SET status=? WHERE id=?", (next_status, oid))
        elif order["order_type"] == "withdraw_stars":
            if order["withdrawal_source"] == "referral":
                referral_balance = db.execute(
                    "SELECT referral_balance_stars FROM users WHERE id=?",
                    (order["user_id"],),
                ).fetchone()
                amount = int(order["quantity"])
                if (
                    not referral_balance
                    or int(referral_balance["referral_balance_stars"] or 0) < amount
                ):
                    db.rollback()
                    await call.answer(
                        "Недостатньо реферальних Stars для підтвердження заявки.",
                        show_alert=True,
                    )
                    return
                db.execute(
                    """UPDATE users
                       SET referral_balance_stars=referral_balance_stars-?
                       WHERE id=? AND referral_balance_stars>=?""",
                    (amount, order["user_id"], amount),
                )
            else:
                amount = int(order["quantity"])
                if not order["withdrawal_reserved"]:
                    # Older pending requests were not reserved at creation.
                    # Debit them conditionally now so they cannot overdraw.
                    debit = db.execute(
                        """UPDATE users SET balance_stars=balance_stars-?
                           WHERE id=? AND balance_stars>=?""",
                        (amount, order["user_id"], amount),
                    )
                    if debit.rowcount != 1:
                        db.rollback()
                        await call.answer(
                            "Недостатньо Stars на балансі для підтвердження цієї заявки.",
                            show_alert=True,
                        )
                        return
                cursor = db.execute(
                    """UPDATE orders
                       SET status='completed',withdrawal_reserved=0
                       WHERE id=? AND status='waiting_review'""",
                    (oid,),
                )
                if cursor.rowcount != 1:
                    db.rollback()
                    await call.answer("Заявку вже оброблено.", show_alert=True)
                    return
            if order["withdrawal_source"] == "referral":
                db.execute(
                    "UPDATE orders SET status='completed' WHERE id=?",
                    (oid,),
                )
        else:
            db.execute("UPDATE orders SET status='completed' WHERE id=?", (oid,))

        if order["order_type"] == "withdraw_stars":
            db.execute(
                """INSERT OR IGNORE INTO customer_reviews(order_id,user_id,status,created_at)
                   VALUES(?,?,?,?)""",
                (oid, order["user_id"], "waiting_rating", now()),
            )

        # Premium referral credit is awarded only after staff confirms
        # activation, not merely when the payment is approved.
        referral_base_stars = (
            0
            if order["order_type"] in ("telegram_premium", "nft", "coder", "tg_number", "buy_stars")
            else referral_purchase_stars(order)
        )
        buyer = db.execute(
            "SELECT referrer_id FROM users WHERE id=?", (order["user_id"],)
        ).fetchone()
        referral_recipient_id = buyer["referrer_id"] if buyer else None
        if (
            referral_base_stars > 0
            and referral_recipient_id
            and referral_recipient_id != order["user_id"]
            and not order["referral_rewarded"]
        ):
            referral_bonus = int(
                referral_base_stars * referral_percent() / 100
            )
            referrer_exists = db.execute(
                "SELECT 1 FROM users WHERE id=?", (referral_recipient_id,)
            ).fetchone()
            if referral_bonus > 0 and referrer_exists:
                db.execute(
                    """UPDATE users
                       SET referral_balance_stars=referral_balance_stars+?,
                           referral_earnings_stars=referral_earnings_stars+?
                       WHERE id=?""",
                    (referral_bonus, referral_bonus, referral_recipient_id),
                )
            else:
                referral_bonus = 0
            db.execute(
                "UPDATE orders SET referral_rewarded=1 WHERE id=?",
                (oid,),
            )
        db.commit()
    except Exception:
        db.rollback()
        raise

    await call.answer()
    await call.message.edit_reply_markup(reply_markup=None)
    if order["order_type"] == "buy_ton":
        await call.message.answer(
            f"✅ <b>Оплату замовлення Gram #{oid} підтверджено.</b>\n\n"
            f"💎 Кількість: <b>{esc(order['quantity'])} Gram</b>\n"
            f"🪙 Адреса отримувача: <code>{esc(order['ton_wallet'] or '—')}</code>\n\n"
            "Після фактичного переказу натисніть кнопку нижче.",
            reply_markup=admin_ton_delivery_kb(oid),
        )
    elif order["order_type"] == "telegram_premium":
        await call.message.answer(
            f"✅ <b>Оплату Telegram Premium #{oid} підтверджено.</b>\n"
            f"Термін: <b>{premium_months_uk(order['quantity'])}</b>\n"
            f"{recipient_line(order)}"
            "Після активації натисніть кнопку нижче.",
            reply_markup=admin_premium_delivery_kb(oid),
        )
    elif order["order_type"] in ("buy_stars", "nft", "coder", "nft_return") or (
        order["order_type"] == "tg_number" and setting("tg_account_mode") != "bot"
    ):
        await call.message.answer(
            staff_delivery_text(order),
            reply_markup=staff_item_delivery_kb(oid, order["order_type"]),
        )
    elif order["order_type"] == "tg_number":
        await call.message.answer(
            f"✅ <b>Оплату #{oid} підтверджено.</b>\n"
            f"📱 {esc(order['quantity'])}\n"
            "Очікуємо, поки клієнт натисне «Запросити номер» — тоді прийде сповіщення."
        )
    else:
        await call.message.answer(
            f"{pe(EMOJI_POOL[5], '✅')} Замовлення #{oid} підтверджено."
        )

    if order["order_type"] == "buy_stars":
        await bot.send_message(
            order["user_id"],
            f"{pe(EMOJI_POOL[5], '✅')} <b>Оплату замовлення #{oid} підтверджено!</b>\n\n"
            f"⭐ Кількість: <b>{esc(order['quantity'])} Stars</b>\n"
            f"🎯 Отримувач: <b>{esc(order['recipient'])}</b>\n\n"
            "Адміністратор відправляє Stars. Ми повідомимо, щойно все буде готово.",
            reply_markup=menu_button_kb(order["user_id"]),
        )
    elif order["order_type"] == "buy_ton":
        try:
            await bot.send_message(
                order["user_id"],
                f"✅ <b>Оплату замовлення #{oid} підтверджено.</b>\n\n"
                f"💎 До відправлення: <b>{esc(order['quantity'])} Gram</b>\n"
                f"🪙 Адреса отримання: <code>{esc(order['ton_wallet'] or '—')}</code>\n\n"
                "Очікуйте повідомлення після переказу Gram.",
                reply_markup=menu_button_kb(order["user_id"]),
            )
        except Exception as exc:
            print(
                f"Unable to notify buyer {order['user_id']} about Gram payment approval: {exc}",
                flush=True,
            )
    elif order["order_type"] == "telegram_premium":
        await bot.send_message(
            order["user_id"],
            f"✅ <b>Оплату замовлення Telegram Premium #{oid} підтверджено.</b>\n\n"
            f"⭐ Термін: <b>{premium_months_uk(order['quantity'])}</b>\n"
            f"{recipient_line(order)}"
            "Адміністратор готує активацію. Ми надішлемо повідомлення після її завершення.",
            reply_markup=menu_button_kb(order["user_id"]),
        )
    elif order["order_type"] == "withdraw_stars":
        # The payout confirmation and review request are combined below so
        # the customer receives the requested single, complete message.
        pass
    elif order["order_type"] == "coder" and json.loads(order["delivery_data"] or "{}").get("type") == "standoff_boost":
        await bot.send_message(order["user_id"], "✅ Вашу квитанцію підтверджено. Зв'яжіться з адміністратором для виконання замовлення.", reply_markup=menu_button_kb(order["user_id"]))
    elif order["order_type"] in ("nft", "coder", "nft_return"):
        await bot.send_message(
            order["user_id"],
            f"✅ <b>Оплату замовлення #{oid} підтверджено.</b>\n\n"
            f"📦 {esc(order['quantity'])}\n"
            f"{recipient_line(order)}"
            "Адміністратор виконує замовлення. Ми надішлемо повідомлення, щойно все буде готово.",
            reply_markup=menu_button_kb(order["user_id"]),
        )
    elif order["order_type"] == "tg_number":
        if setting("tg_account_mode") == "bot":
            await bot.send_message(
                order["user_id"],
                f"✅ <b>Оплату замовлення #{oid} підтверджено.</b>\n\n"
                f"📱 {esc(order['quantity'])}\n\n"
                "Натисніть «Запросити номер» — адміністратор надішле вам номер.",
                reply_markup=number_request_kb(oid),
            )
        else:
            await bot.send_message(
                order["user_id"],
                f"✅ <b>Оплату замовлення #{oid} підтверджено.</b>\n\n"
                f"📱 {esc(order['quantity'])}\n\n"
                "Щоб отримати номер, натисніть кнопку нижче й напишіть у підтримку 👇",
                reply_markup=contact_kb(
                    "Отримати номер",
                    back="back_main",
                    prefill=f"Привіт! Оплатив замовлення #{oid}: {order['quantity']}. Хочу отримати номер.",
                ),
            )
    else:
        await bot.send_message(
            order["user_id"],
            f"{pe(EMOJI_POOL[5], '✅')} <b>Замовлення #{oid} підтверджено!</b>",
            reply_markup=menu_button_kb(order["user_id"]),
        )

    if referral_bonus and referral_recipient_id:
        try:
            language = user_language(referral_recipient_id)
            reward_message = {
                "uk": (
                    "🎉 <b>Нова реферальна винагорода!</b>\n\n"
                    "Ваш запрошений користувач здійснив покупку.\n"
                    f"💰 На реферальний баланс зараховано: <b>{referral_bonus} Stars</b>\n"
                    "💳 Доступно для виводу реферальних Stars: "
                    f"<b>{referral_available_stars(referral_recipient_id)} Stars</b>"
                ),
                "ru": (
                    "🎉 <b>Новая реферальная награда!</b>\n\n"
                    "Ваш приглашённый пользователь совершил покупку.\n"
                    f"💰 На реферальный баланс начислено: <b>{referral_bonus} Stars</b>\n"
                    "💳 Доступно для вывода реферальных Stars: "
                    f"<b>{referral_available_stars(referral_recipient_id)} Stars</b>"
                ),
                "en": (
                    "🎉 <b>New referral reward!</b>\n\n"
                    "Someone you invited made a purchase.\n"
                    f"💰 Added to your referral balance: <b>{referral_bonus} Stars</b>\n"
                    "💳 Referral Stars available to withdraw: "
                    f"<b>{referral_available_stars(referral_recipient_id)} Stars</b>"
                ),
            }[language]
            await bot.send_message(
                referral_recipient_id,
                reward_message,
                reply_markup=menu_button_kb(referral_recipient_id),
            )
        except Exception as exc:
            print(
                f"Unable to notify referrer {referral_recipient_id}: {exc}",
                flush=True,
            )

    if order["order_type"] == "withdraw_stars" or order["order_type"] not in (
        "buy_ton", "telegram_premium", "buy_stars", "nft", "coder",
        "nft_return", "tg_number",
    ):
        # These order types are completed at approval time rather than through
        # a later delivery callback, so request the review right here.
        await send_review_request(order)


@dp.callback_query(F.data.startswith("admin_ton_sent:"))
async def admin_ton_sent(call: CallbackQuery):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    try:
        order_id = int(call.data.rsplit(":", 1)[1])
    except (AttributeError, TypeError, ValueError):
        await call.answer("Некоректний номер замовлення.", show_alert=True)
        return

    try:
        db.execute("BEGIN IMMEDIATE")
        order = db.execute(
            "SELECT * FROM orders WHERE id=? AND order_type='buy_ton'",
            (order_id,),
        ).fetchone()
        if not order or order["status"] != "waiting_ton_delivery":
            db.rollback()
            await call.answer(
                "Це замовлення вже оброблено або не очікує переказу.",
                show_alert=True,
            )
            return
        if not is_valid_ton_wallet(order["ton_wallet"]):
            db.rollback()
            await call.answer(
                "У замовленні немає коректної Gram-адреси.",
                show_alert=True,
            )
            return
        cursor = db.execute(
            """UPDATE orders SET status='completed'
               WHERE id=? AND order_type='buy_ton' AND status='waiting_ton_delivery'""",
            (order_id,),
        )
        if cursor.rowcount != 1:
            db.rollback()
            await call.answer("Замовлення вже оброблено.", show_alert=True)
            return
        db.execute(
            """UPDATE users
               SET bought_ton=bought_ton+?,spent_uah=spent_uah+?,status='Клієнт'
               WHERE id=?""",
            (float(order["quantity"]), order["amount"], order["user_id"]),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    await call.answer("Переказ Gram підтверджено.")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await call.message.answer(f"✅ Переказ Gram за замовленням #{order_id} відмічено.")
    try:
        await bot.send_message(
            order["user_id"],
            f"✅ <b>Gram за замовленням #{order_id} відправлено!</b>\n\n"
            f"💎 Сума: <b>{esc(order['quantity'])} Gram</b>\n"
            f"🪙 Адреса отримання: <code>{esc(order['ton_wallet'] or '—')}</code>",
            reply_markup=menu_button_kb(order["user_id"]),
        )
    except Exception as exc:
        print(
            f"Unable to notify buyer {order['user_id']} about Gram delivery: {exc}",
            flush=True,
        )
    await send_review_request(order)


@dp.callback_query(F.data.startswith("admin_premium_sent:"))
async def admin_premium_sent(call: CallbackQuery):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    try:
        order_id = int(call.data.rsplit(":", 1)[1])
    except (AttributeError, TypeError, ValueError):
        await call.answer("Некоректний номер замовлення.", show_alert=True)
        return

    referral_bonus = 0
    referral_recipient_id = None
    try:
        db.execute("BEGIN IMMEDIATE")
        order = db.execute(
            "SELECT * FROM orders WHERE id=? AND order_type='telegram_premium'",
            (order_id,),
        ).fetchone()
        if not order or order["status"] != "waiting_premium_delivery":
            db.rollback()
            await call.answer(
                "Це замовлення вже оброблено або не очікує активації.",
                show_alert=True,
            )
            return
        months = int(order["quantity"])
        if months not in {1, 3, 6, 12}:
            db.rollback()
            await call.answer("Некоректний термін Telegram Premium.", show_alert=True)
            return
        cursor = db.execute(
            """UPDATE orders SET status='completed'
               WHERE id=? AND order_type='telegram_premium'
                 AND status='waiting_premium_delivery'""",
            (order_id,),
        )
        if cursor.rowcount != 1:
            db.rollback()
            await call.answer("Замовлення вже оброблено.", show_alert=True)
            return
        db.execute(
            """UPDATE users
               SET premium_months=COALESCE(premium_months,0)+?,
                   spent_uah=spent_uah+?,status='Клієнт'
               WHERE id=?""",
            (months, order["amount"], order["user_id"]),
        )

        referral_base_stars = referral_purchase_stars(order)
        buyer = db.execute(
            "SELECT referrer_id FROM users WHERE id=?",
            (order["user_id"],),
        ).fetchone()
        referral_recipient_id = buyer["referrer_id"] if buyer else None
        if (
            referral_base_stars > 0
            and referral_recipient_id
            and referral_recipient_id != order["user_id"]
            and not order["referral_rewarded"]
        ):
            referrer_exists = db.execute(
                "SELECT 1 FROM users WHERE id=?",
                (referral_recipient_id,),
            ).fetchone()
            if referrer_exists:
                referral_bonus = int(
                    referral_base_stars * referral_percent() / 100
                )
                if referral_bonus > 0:
                    db.execute(
                        """UPDATE users
                           SET referral_balance_stars=referral_balance_stars+?,
                               referral_earnings_stars=referral_earnings_stars+?
                           WHERE id=?""",
                        (
                            referral_bonus,
                            referral_bonus,
                            referral_recipient_id,
                        ),
                    )
                db.execute(
                    "UPDATE orders SET referral_rewarded=1 WHERE id=?",
                    (order_id,),
                )
        db.commit()
    except Exception:
        db.rollback()
        raise

    await call.answer("Активацію Telegram Premium підтверджено.")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await call.message.answer(
        f"✅ Telegram Premium за замовленням #{order_id} на "
        f"{premium_months_uk(months)} видано."
    )
    language = user_language(order["user_id"])
    delivery_message = {
        "uk": (
            f"✅ <b>Telegram Premium на {premium_months_uk(months)} активовано!</b>\n\n"
            "Дякуємо за замовлення."
        ),
        "ru": (
            f"✅ <b>Telegram Premium на {premium_duration_label(months, 'ru')} активирован!</b>\n\n"
            "Спасибо за заказ."
        ),
        "en": (
            f"✅ <b>Telegram Premium for {premium_duration_label(months, 'en')} is active!</b>\n\n"
            "Thank you for your order."
        ),
    }[language]
    try:
        await bot.send_message(
            order["user_id"],
            delivery_message,
            reply_markup=menu_button_kb(order["user_id"]),
        )
    except Exception as exc:
        print(
            f"Unable to notify buyer {order['user_id']} about Premium delivery: {exc}",
            flush=True,
        )
    if referral_bonus and referral_recipient_id:
        try:
            language = user_language(referral_recipient_id)
            reward_message = {
                "uk": (
                    "🎉 <b>Нова реферальна винагорода!</b>\n\n"
                    "Ваш запрошений користувач активував Telegram Premium.\n"
                    f"💰 На баланс зараховано: <b>{referral_bonus} Stars</b>\n"
                    "💳 Доступно для виводу: "
                    f"<b>{referral_available_stars(referral_recipient_id)} Stars</b>"
                ),
                "ru": (
                    "🎉 <b>Новая реферальная награда!</b>\n\n"
                    "Ваш приглашённый пользователь активировал Telegram Premium.\n"
                    f"💰 На баланс начислено: <b>{referral_bonus} Stars</b>\n"
                    "💳 Доступно для вывода: "
                    f"<b>{referral_available_stars(referral_recipient_id)} Stars</b>"
                ),
                "en": (
                    "🎉 <b>New referral reward!</b>\n\n"
                    "Someone you invited activated Telegram Premium.\n"
                    f"💰 Added to your balance: <b>{referral_bonus} Stars</b>\n"
                    "💳 Available to withdraw: "
                    f"<b>{referral_available_stars(referral_recipient_id)} Stars</b>"
                ),
            }[language]
            await bot.send_message(
                referral_recipient_id,
                reward_message,
                reply_markup=menu_button_kb(referral_recipient_id),
            )
        except Exception as exc:
            print(
                f"Unable to notify referrer {referral_recipient_id} "
                f"about Premium order {order_id}: {exc}",
                flush=True,
            )
    await send_review_request(order)


@dp.callback_query(F.data.startswith("refwd:approve:"))
async def referral_withdrawal_approve(call: CallbackQuery):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    request_id = int(call.data.rsplit(":", 1)[1])
    try:
        db.execute("BEGIN IMMEDIATE")
        request = db.execute(
            "SELECT * FROM referral_withdrawals WHERE id=?", (request_id,)
        ).fetchone()
        if not request or request["status"] != "pending":
            db.rollback()
            await call.answer("Заявку вже оброблено.", show_alert=True)
            return
        balance = db.execute(
            "SELECT referral_balance_stars FROM users WHERE id=?",
            (request["user_id"],),
        ).fetchone()
        if not balance or int(balance["referral_balance_stars"] or 0) < int(request["amount_stars"]):
            db.rollback()
            await call.answer(
                "Недостатньо реферального балансу для підтвердження.",
                show_alert=True,
            )
            return
        db.execute(
            """UPDATE users
               SET referral_balance_stars=MAX(referral_balance_stars-?,0)
               WHERE id=?""",
            (request["amount_stars"], request["user_id"]),
        )
        db.execute(
            """UPDATE referral_withdrawals
               SET status='paid',admin_id=?,processed_at=?
               WHERE id=? AND status='pending'""",
            (call.from_user.id, now(), request_id),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    await call.answer("Заявку підтверджено як виплачену.")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await user_send(
        request["user_id"],
        f"✅ <b>Реферальний вивід #{request_id} підтверджено!</b>\n\n"
        f"💰 Сума: <b>{request['amount_stars']} Stars</b>\n"
        f"🪙 Gram-адреса: <code>{esc(request['ton_wallet'])}</code>\n\n"
        "Адміністратор позначив виплату виконаною.",
        reply_markup=menu_button_kb(request["user_id"]),
    )


@dp.callback_query(F.data.startswith("refwd:reject:"))
async def referral_withdrawal_reject(call: CallbackQuery):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    request_id = int(call.data.rsplit(":", 1)[1])
    cur = db.execute(
        """UPDATE referral_withdrawals
           SET status='rejected',admin_id=?,admin_note=?,processed_at=?
           WHERE id=? AND status='pending'""",
        (call.from_user.id, "Отклонено администратором", now(), request_id),
    )
    changed = cur.rowcount
    db.commit()
    if not changed:
        await call.answer("Заявку вже оброблено.", show_alert=True)
        return
    request = db.execute(
        "SELECT * FROM referral_withdrawals WHERE id=?", (request_id,)
    ).fetchone()
    await call.answer("Заявку відхилено.")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await user_send(
        request["user_id"],
        f"❌ <b>Реферальний вивід #{request_id} відхилено.</b>\n\n"
        "Реферальний баланс не списано. Перевірте Gram-адресу та створіть нову заявку.",
        reply_markup=menu_button_kb(request["user_id"]),
    )


@dp.callback_query(F.data.startswith("admin_no:"))
async def admin_no(call: CallbackQuery, state: FSMContext):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    oid = int(call.data.split(":")[1])
    order = db.execute(
        "SELECT claimed_by,status FROM orders WHERE id=?", (oid,)
    ).fetchone()
    if (
        not order
        or order["claimed_by"] != call.from_user.id
        or order["status"] != "waiting_review"
    ):
        await call.answer("Спочатку натисніть «Взяти квитанцію».", show_alert=True)
        return
    await call.answer()
    await state.update_data(reject_order=oid)
    await state.set_state(Form.reject_reason)
    await call.message.answer(
        f"🔴 Вкажіть причину відхилення замовлення #{oid}:",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.reject_reason)
async def reject_reason(message: Message, state: FSMContext):
    if not is_staff(message.from_user.id):
        return
    data = await state.get_data()
    oid = data.get("reject_order")
    reason = (message.text or message.caption or "").strip() or "Без причини"
    reason_html = message_html(message).strip() or esc(reason)
    try:
        db.execute("BEGIN IMMEDIATE")
        order = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        if (
            not order
            or order["claimed_by"] != message.from_user.id
            or order["status"] != "waiting_review"
        ):
            db.rollback()
            await state.clear()
            await message.answer("❌ Заявку вже оброблено або ви не взяли її в роботу.")
            return
        cursor = db.execute(
            """UPDATE orders
               SET status='rejected',admin_note=?,admin_note_html=?,
                   withdrawal_reserved=0
               WHERE id=? AND claimed_by=? AND status='waiting_review'""",
            (reason, reason_html, oid, message.from_user.id),
        )
        if cursor.rowcount != 1:
            db.rollback()
            await state.clear()
            await message.answer("❌ Заявку вже оброблено.")
            return
        if (
            order["order_type"] == "withdraw_stars"
            and order["withdrawal_source"] != "referral"
            and order["withdrawal_reserved"]
        ):
            db.execute(
                "UPDATE users SET balance_stars=balance_stars+? WHERE id=?",
                (int(order["quantity"]), order["user_id"]),
            )
        db.commit()
    except Exception:
        db.rollback()
        raise
    await state.clear()
    await message.answer(
        f"🔴 Замовлення #{oid} відхилено.",
        reply_markup=menu_button_kb(message.from_user.id),
    )
    if order["order_type"] == "withdraw_stars" and order["withdrawal_source"] == "referral":
        language = user_language(order["user_id"])
        rejection = {
            "uk": (
                f"🔴 <b>Вашу заявку на вивід реферальних Stars #{oid} відхилено.</b>\n\n"
                f"Реферальний баланс не списано.\nПричина: {reason_html}"
            ),
            "ru": (
                f"🔴 <b>Ваша заявка на вывод реферальных Stars #{oid} отклонена.</b>\n\n"
                f"Реферальный баланс не списан.\nПричина: {reason_html}"
            ),
            "en": (
                f"🔴 <b>Your referral Stars withdrawal request #{oid} was rejected.</b>\n\n"
                f"Your referral balance was not deducted.\nReason: {reason_html}"
            ),
        }[language]
    else:
        rejection = (
            f"🔴 <b>Ваше замовлення #{oid} відхилено.</b>\n\nПричина: {reason_html}"
        )
    await user_send(order["user_id"], rejection)


# ============================================================================
#  NEW FEATURES: inline menu dispatch, Gram sale, "for me / for a friend",
#  catalogs (NFT, Telegram accounts/numbers, coder services), number delivery.
# ============================================================================

def as_user_message(call: CallbackQuery):
    """Menu handlers only need the sender; give them a message-like object."""
    return SimpleNamespace(from_user=call.from_user, chat=call.message.chat if call.message else None)


def get_order(order_id):
    return db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()


def float_setting(key, default=0.0):
    try:
        value = float(setting(key))
        return value if math.isfinite(value) else default
    except (TypeError, ValueError):
        return default


def support_url(prefill=None):
    value = (setting("support") or "").strip()
    if value.lower().startswith("http"):
        url = value
    else:
        name = value.lstrip("@")
        url = f"https://t.me/{name}" if name else "https://t.me/"
    if prefill and "t.me/" in url and "?" not in url:
        url += "?text=" + quote(prefill)
    return url


def contact_kb(text="Написати менеджеру", back="back_main", prefill=None):
    b = InlineKeyboardBuilder()
    b.row(kb_button(text, emoji_id=MAIN_EMOJI["support"], url=support_url(prefill)))
    b.row(back_inline(back))
    return b.as_markup()


MENU_GO_KEYS = {
    "stars": "buy_stars",
    "ton": "buy_ton",
    "premium": "premium",
    "withdraw": "withdraw",
    "nft": "nft",
    "tgacc": "tg_accounts",
    "coder": "coder",
    "reviews": "reviews",
    "profile": "profile",
}


def go_key_from_start(text):
    parts = (text or "").split(maxsplit=1)
    if len(parts) != 2:
        return None
    match = re.fullmatch(r"go_([a-z]+)", parts[1].strip())
    return MENU_GO_KEYS.get(match.group(1)) if match else None


async def run_menu_action(key, message, state):
    if key in {"buy_stars", "buy_ton", "nft", "premium", "tg_accounts"}:
        await show_review_app_purchase_prompt(message)
        return
    handlers = {
        "withdraw": withdraw,
        "coder": coder_menu,
        "profile": profile,
        "referrals": referrals,
        "calculator": calculator,
        "reviews": reviews,
        "support": support,
    }
    handler = handlers.get(key)
    if not handler:
        return
    if key in {"buy_ton", "nft", "withdraw", "calculator", "support", "tg_accounts"}:
        await handler(message, state)
    else:
        await handler(message)


@dp.callback_query(F.data.startswith("menu:"))
async def menu_callback(call: CallbackQuery, state: FSMContext):
    key = call.data.split(":", 1)[1]
    await call.answer()
    await state.clear()
    ensure_user(call.from_user)
    await run_menu_action(key, as_user_message(call), state)


@dp.callback_query(F.data == "cancel_action")
async def cancel_action(call: CallbackQuery, state: FSMContext):
    await call.answer()
    await state.clear()
    if call.from_user.id in ADMIN_IDS:
        delete_setting(f"pending_bank:{call.from_user.id}")
    await replace_screen(
        call.from_user.id,
        "✅ Дію скасовано.\n\nОберіть потрібний розділ нижче 👇",
        image="welcome",
        reply_markup=main_menu(call.from_user.id),
    )


# ---------------------------------------------------------------- Gram menu

async def ton_menu(message, state: FSMContext):
    await state.clear()
    sell_rate = float_setting("ton_rate")
    buy_rate = float_setting("ton_buy_rate")
    buy_line = (
        f"💱 Продати Gram: <b>{buy_rate:g} грн / 1 Gram</b>"
        if buy_rate > 0
        else "💱 Продати Gram: <i>курс уточнюйте у менеджера</i>"
    )
    b = InlineKeyboardBuilder()
    b.row(
        kb_button("Купити Gram", emoji_id=MAIN_EMOJI["buy_gram"], style="danger", callback_data="ton:buy"),
        kb_button("Продати Gram", emoji_id=MAIN_EMOJI["buy_gram"], style="success", callback_data="ton:sell"),
    )
    b.row(back_inline())
    await replace_screen(
        message.from_user.id,
        f"{pe(MAIN_EMOJI['buy_gram'], '💎')} <b>Gram</b>\n\n"
        f"💱 Купити Gram: <b>{sell_rate:g} грн / 1 Gram</b>\n"
        f"{buy_line}\n\n"
        "Оберіть дію 👇",
        image="ton",
        reply_markup=b.as_markup(),
    )


@dp.callback_query(F.data == "ton:buy")
async def ton_buy_callback(call: CallbackQuery, state: FSMContext):
    await call.answer()
    await buy_ton(as_user_message(call), state)


@dp.callback_query(F.data == "ton:sell")
async def ton_sell_start(call: CallbackQuery, state: FSMContext):
    await call.answer()
    rate = float_setting("ton_buy_rate")
    if rate <= 0:
        await state.clear()
        await replace_screen(
            call.from_user.id,
            "💎 Курс викупу Gram ще не встановлено.\n\n"
            "Напишіть менеджеру — він розрахує пропозицію.",
            image="ton",
            reply_markup=contact_kb(back="menu:buy_ton"),
        )
        return
    await state.set_state(Form.ton_sell_amount)
    await replace_screen(
        call.from_user.id,
        f"{pe(MAIN_EMOJI['buy_gram'], '💎')} <b>Продаж Gram</b>\n\n"
        f"💱 Наш курс викупу: <b>{rate:g} грн / 1 Gram</b>\n\n"
        "Вкажіть кількість Gram, яку хочете продати.",
        image="ton",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.ton_sell_amount)
async def ton_sell_amount_entered(message: Message, state: FSMContext):
    rate = float_setting("ton_buy_rate")
    try:
        amount = float((message.text or "").replace(",", "."))
        if not math.isfinite(amount) or amount <= 0:
            raise ValueError
    except ValueError:
        await replace_screen(
            message.from_user.id,
            "❌ Введіть коректну кількість Gram.",
            image="ton",
            reply_markup=cancel_kb(),
        )
        return
    if rate <= 0:
        await state.clear()
        return
    total = round(amount * rate, 2)
    await state.update_data(ton_sell_amount=amount, ton_sell_rate=rate)
    await state.set_state(Form.ton_sell_details)
    await replace_screen(
        message.from_user.id,
        f"{pe(MAIN_EMOJI['buy_gram'], '💎')} <b>Продаж Gram</b>\n\n"
        f"💎 Кількість: <b>{amount:g} Gram</b>\n"
        f"💰 Орієнтовна виплата: <b>{total:.2f} грн</b>\n\n"
        "Вкажіть картку або банківські реквізити, на які надіслати виплату.",
        image="ton",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.ton_sell_details)
async def ton_sell_details_entered(message: Message, state: FSMContext):
    details = re.sub(r"\s+", " ", (message.text or "")).strip()[:200]
    if len(details) < 5:
        await replace_screen(message.from_user.id, "❌ Вкажіть коректні реквізити для виплати.", image="ton", reply_markup=cancel_kb())
        return
    data = await state.get_data()
    try:
        amount = float(data.get("ton_sell_amount") or 0)
        rate = float(data.get("ton_sell_rate") or 0)
    except (TypeError, ValueError):
        await state.clear()
        return
    if amount <= 0 or rate <= 0:
        await state.clear()
        return
    total = round(amount * rate, 2)
    uid = message.from_user.id
    ensure_user(message.from_user)
    usr = user_row(uid)
    ticket = db.execute(
        "INSERT INTO support_tickets(user_id,source_message_id,status,created_at) VALUES(?,NULL,'open',?)",
        (uid, now()),
    )
    ticket_id = ticket.lastrowid
    request_text = f"Продаж {amount:g} Gram · орієнтовно {total:.2f} грн (курс {rate:g})\nРеквізити виплати: {details}"
    db.execute("INSERT INTO mini_requests(user_id,kind,text,ticket_id,created_at) VALUES(?,?,?,?,?)",
               (uid, "ton_sell", request_text, ticket_id, now()))
    db.execute(
        """INSERT INTO ton_sell_requests(ticket_id,user_id,amount,rate,total_uah,payout_details,status,created_at,updated_at)
           VALUES(?,?,?,?,?,?,'new',?,?)""",
        (ticket_id, uid, amount, rate, total, details, now(), now()),
    )
    db.commit()
    await state.clear()
    await replace_screen(
        uid,
        f"✅ <b>Заявку на продаж Gram #{ticket_id} прийнято</b>\n\n"
        f"💎 {amount:g} Gram · 💰 {total:.2f} грн\n"
        "Очікуйте повідомлення з адресою гаманця для переказу.",
        image="ton",
        reply_markup=contact_kb(back="menu:buy_ton"),
    )
    admin_text = (
        f"📤 <b>Заявка на продаж Gram · #{ticket_id}</b>\n"
        f"👤 @{esc(usr['username'] or 'без_username')} · <code>{uid}</code>\n"
        f"💎 {amount:g} Gram\n💱 Курс: {rate:g} грн\n"
        f"💰 До виплати: <b>{total:.2f} грн</b>\n"
        f"💳 Реквізити клієнта: {esc(details)}"
    )
    await notify_admins(admin_text, ton_sell_admin_kb(ticket_id))



# --------------------------------------------- "for me" / "for a friend"

def order_screen_image(order):
    return {
        "buy_stars": "stars",
        "telegram_premium": "premium",
        "nft": "nft",
        "tg_number": "tg_accounts",
        "coder": "coder",
        "buy_ton": "ton",
    }.get(order["order_type"], "stars")


def recipient_line(order):
    return f"🎯 Отримувач: <b>{esc(order['recipient'])}</b>\n" if order["recipient"] else ""


def order_summary_text(order, with_recipient=True):
    kind = order["order_type"]
    quantity = order["quantity"]
    extra = ""
    if kind == "buy_stars":
        line = f"⭐ <b>Кількість:</b> {esc(quantity)} Stars"
    elif kind == "telegram_premium":
        line = f"⭐ <b>Telegram Premium:</b> {esc(premium_months_uk(quantity))}"
    elif kind == "nft" and order["delivery_data"] == "market":
        listing = get_listing(order["item_id"]) if order["item_id"] else None
        line = f"🎁 <b>NFT Маркет:</b> #{order['item_id']}"
        if listing:
            fee = max(0.0, float(order["amount"]) - float(listing["price_uah"]))
            line += f"\n🔗 {esc(listing['nft_link'])}"
            extra = (
                f"\n💸 <b>Комісія за передачу NFT:</b> {fee:g} грн "
                "(вже включена в суму до оплати)"
            )
    elif kind == "telegram_gift":
        line = f"🎁 <b>Telegram Подарунок:</b> {esc(quantity)}"
        try:
            gift_data = json.loads(order["delivery_data"] or "{}")
        except Exception:
            gift_data = {}
        if gift_data.get("caption"):
            extra = f"\\n📝 <b>Підпис:</b> {esc(gift_data['caption'])}"
    elif kind == "nft":
        line = f"🎁 <b>NFT:</b> {esc(quantity)}"
    elif kind == "nft_return":
        line = f"↩️ <b>{esc(quantity)}</b> (вартість передачі)"
    elif kind == "tg_number":
        line = f"📱 <b>ТГ акаунт:</b> {esc(quantity)}"
    elif kind == "coder":
        line = f"💻 <b>Послуга:</b> {esc(quantity)}"
    else:
        line = f"📦 {esc(quantity)}"
    text = f"💳 <b>До оплати:</b> {order['amount']:.2f} грн\n{line}{extra}"
    if with_recipient and order["recipient"]:
        text += f"\n🎯 <b>Отримувач:</b> {esc(order['recipient'])}"
    return text


def recipient_choice_kb(order_id):
    b = InlineKeyboardBuilder()
    b.row(kb_button("Купити собі", emoji_id=EMOJI_POOL[0], style="success", callback_data=f"rcpt:self:{order_id}"))
    b.row(kb_button("Купити другу", emoji_id=EMOJI_POOL[16], style="primary", callback_data=f"rcpt:friend:{order_id}"))
    b.row(kb_button("Скасувати замовлення", emoji_id=EMOJI_POOL[3], style="danger", callback_data=f"cancel_order:{order_id}"))
    return b.as_markup()


async def show_recipient_choice(user_id, order_id, image=None):
    order = get_order(order_id)
    await replace_screen(
        user_id,
        order_summary_text(order, with_recipient=False)
        + "\n\n🎁 <b>Для кого ви купуєте?</b>",
        image=image or order_screen_image(order),
        reply_markup=recipient_choice_kb(order_id),
    )


async def show_payment_screen(user_id, order_id, image=None):
    order = get_order(order_id)
    await replace_screen(
        user_id,
        order_summary_text(order) + "\n\n💳 Оберіть спосіб оплати:",
        image=image or order_screen_image(order),
        reply_markup=payment_kb(order_id),
    )


@dp.callback_query(F.data.startswith("rcpt:"))
async def recipient_chosen(call: CallbackQuery, state: FSMContext):
    try:
        _, mode, order_id_text = call.data.split(":")
        order_id = int(order_id_text)
    except ValueError:
        await call.answer()
        return
    order = get_order(order_id)
    if not order or order["user_id"] != call.from_user.id or order["status"] != "waiting_payment":
        await call.answer("Це замовлення вже недоступне.", show_alert=True)
        return
    await call.answer()
    image = order_screen_image(order)
    is_stars = order["order_type"] == "buy_stars"
    if mode == "self":
        if is_stars and call.from_user.username:
            db.execute(
                "UPDATE orders SET recipient=?,recipient_id=NULL WHERE id=?",
                (f"@{call.from_user.username}", order_id),
            )
            db.commit()
            await state.clear()
            await show_payment_screen(call.from_user.id, order_id, image)
            return
        if not is_stars:
            db.execute("UPDATE orders SET recipient=NULL,recipient_id=NULL WHERE id=?", (order_id,))
            db.commit()
            await state.clear()
            await show_payment_screen(call.from_user.id, order_id, image)
            return
        await state.set_state(Form.friend_username)
        await state.update_data(friend_order=order_id, friend_self=True)
        await replace_screen(
            call.from_user.id,
            "👤 <b>У вас не вказано @username в Telegram.</b>\n\n"
            "Надішліть @username, на який потрібно відправити Stars.",
            image=image,
            reply_markup=cancel_kb(),
        )
        return
    await state.set_state(Form.friend_username)
    await state.update_data(friend_order=order_id, friend_self=False)
    hint = (
        "Ми відправимо Stars на цей @username."
        if is_stars
        else "Замовлення буде оформлено для цього акаунта."
    )
    await replace_screen(
        call.from_user.id,
        f"👥 <b>Надішліть @username друга</b>\n\n{hint}",
        image=image,
        reply_markup=cancel_kb(),
    )


@dp.message(Form.friend_username)
async def friend_username_entered(message: Message, state: FSMContext):
    data = await state.get_data()
    order_id = data.get("friend_order")
    order = get_order(order_id) if order_id else None
    if not order or order["user_id"] != message.from_user.id or order["status"] != "waiting_payment":
        await state.clear()
        return
    image = order_screen_image(order)
    raw = (message.text or "").strip()
    match = re.fullmatch(r"(?:https?://t\.me/|@)?([A-Za-z][A-Za-z0-9_]{4,31})", raw)
    if not match:
        await replace_screen(
            message.from_user.id,
            "❌ Надішліть коректний @username.",
            image=image,
            reply_markup=cancel_kb(),
        )
        return
    username = match.group(1)
    friend = find_user_by_identifier(username)
    if not data.get("friend_self") and friend and friend["id"] == message.from_user.id:
        await replace_screen(
            message.from_user.id,
            "❌ Це ваш акаунт. Поверніться назад і натисніть «Купити собі».",
            image=image,
            reply_markup=cancel_kb(),
        )
        return
    db.execute(
        "UPDATE orders SET recipient=?,recipient_id=? WHERE id=?",
        (f"@{username}", friend["id"] if friend else None, order_id),
    )
    db.commit()
    await state.clear()
    await show_payment_screen(message.from_user.id, order_id, image)


# ------------------------------------------------------- customer catalogs

ITEM_KINDS = {
    "nft": {"title": "NFT", "icon": "🎁", "back": "mk:nft:open", "image": "nft"},
    "tg_number": {"title": "ТГ акаунти", "icon": "📱", "back": "mk:tg_number:open", "image": "tg_accounts"},
    "coder": {"title": "Послуги кодера", "icon": "💻", "back": "menu:coder", "image": "coder"},
}


def catalog_items(kind, only_active=True):
    return db.execute(
        f"SELECT * FROM catalog_items WHERE kind=?{' AND active=1' if only_active else ''} ORDER BY id",
        (kind,),
    ).fetchall()


def items_kb(kind, back="back_main", extra_rows=None):
    b = InlineKeyboardBuilder()
    for item in available_items(kind):
        default_icon = {"nft": EMOJI_POOL[11], "tg_number": EMOJI_POOL[3], "coder": EMOJI_POOL[27]}[kind]
        b.row(kb_button(
            f"{item['title']} — {item['price']:g} грн",
            emoji_id=item["emoji_id"] or (None if kind == "tg_number" else default_icon),
            style="primary",
            callback_data=f"item:view:{item['id']}",
        ))
    for row in extra_rows or []:
        b.row(row)
    b.row(back_inline(back))
    return b.as_markup()


# ------------------------------------------------------------ NFT market

NFT_LISTING_STATUS = {
    "awaiting_transfer": "⏳ Очікує передачі NFT",
    "transfer_claimed": "🔎 Перевіряємо передачу",
    "active": "🟢 На маркеті",
    "return_requested": "↩️ Повертаємо вам",
    "sold": "✅ Продано",
    "returned": "↩️ Повернено",
}


def nft_fee():
    return float_setting("nft_fee", 30.0)


def nft_return_fee():
    return float_setting("nft_return_fee", 30.0)


def get_listing(listing_id):
    return db.execute("SELECT * FROM nft_listings WHERE id=?", (listing_id,)).fetchone()


def support_handle():
    value = (setting("support") or "").strip()
    if value.lower().startswith("http"):
        return value
    return "@" + value.lstrip("@") if value.lstrip("@") else "підтримки"


def listing_prices_text(listing):
    return (
        f"💰 <b>{listing['price_uah']:g} грн</b> · "
        f"⭐ <b>{listing['price_stars']:g} Stars</b> · "
        f"💎 <b>{listing['price_ton']:g} Gram</b>"
    )


def parse_positive_number(text):
    try:
        value = float((text or "").strip().replace(",", "."))
    except ValueError:
        return None
    return value if math.isfinite(value) and value > 0 else None


async def nft_menu(message, state: FSMContext):
    await state.clear()
    b = InlineKeyboardBuilder()
    b.row(
        kb_button("Купити NFT", emoji_id=EMOJI_POOL[11], style="danger", callback_data="nft:buy"),
        kb_button("Продати NFT", emoji_id=EMOJI_POOL[11], style="success", callback_data="nft:sell"),
    )
    b.row(kb_button("Мої NFT на маркеті", emoji_id=EMOJI_POOL[27], style="primary", callback_data="nft:mine"))
    b.row(back_inline())
    await replace_screen(
        message.from_user.id,
        f"{pe(EMOJI_POOL[11], '🎁')} <b>NFT Маркет</b>\n\n"
        "🛒 <b>Купити NFT</b> — оберіть лот із каталогу.\n"
        "💸 <b>Продати NFT</b> — виставте свій NFT на наш маркет.\n\n"
        "Оберіть дію 👇",
        image="nft",
        reply_markup=b.as_markup(),
    )


# ------------------------------------- catalog browsing: search / price / sort

MARKET_PAGE_SIZE = 8
MARKET_SORTS = (("new", "Нові"), ("cheap", "Дешеві"), ("exp", "Дорогі"))
MARKET_PRICE_PRESETS = {
    "nft": ((0, 500), (500, 2000), (2000, 10000), (10000, None)),
    "tg_number": ((0, 100), (100, 300), (300, 1000), (1000, None)),
}
MARKET_META = {
    "nft": {
        "title": "Каталог NFT", "icon": "🎁", "emoji": EMOJI_POOL[11], "image": "nft",
        "back": "menu:nft", "search_hint": "назвою NFT, наприклад: Plush Pepe",
        "empty": "Наразі немає NFT у продажу. Зазирніть пізніше.",
    },
    "tg_number": {
        "title": "ТГ акаунти", "icon": "📱", "emoji": None, "image": "tg_accounts",
        "back": "back_main", "search_hint": "країною або кодом, наприклад: США або +1",
        "empty": "Наразі немає номерів у наявності. Зазирніть пізніше.",
    },
}


def available_items(kind):
    items = catalog_items(kind)
    if kind == "tg_number":
        items = [i for i in items if i["stock"] is None or i["stock"] > 0]
    return items


def nft_display_name(link):
    """Build a collectible title from its Telegram NFT link, with optional number."""
    match = re.search(r"(?:https?://)?t\.me/nft/([A-Za-z0-9_-]+)", (link or "").strip(), re.IGNORECASE)
    if not match:
        return None
    slug = match.group(1).strip("-_")
    number_match = re.search(r"-(\d+)$", slug)
    if number_match:
        number = number_match.group(1)
        slug = slug[:-(len(number) + 1)]
    else:
        number = None
    name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", slug)
    name = re.sub(r"[_-]+", " ", name).strip()
    if not name:
        return None
    return f"{name} #{number}" if number else name


def listing_title(listing):
    return nft_display_name(listing["nft_link"]) or f"NFT #{listing['id']}"


def market_entries(kind):
    meta = MARKET_META[kind]
    entries = []
    for item in available_items(kind):
        entries.append({
            "label": item["title"], "price": float(item["price"]),
            "cb": f"item:view:{item['id']}",
            "emoji": item["emoji_id"] or meta["emoji"],
            "ts": item["created_at"] or "",
            "search": item["title"].lower(),
            "stock": item["stock"] if kind == "tg_number" else None,
        })
    if kind == "nft":
        rows = db.execute("SELECT * FROM nft_listings WHERE status='active' ORDER BY id DESC").fetchall()
        for listing in rows:
            title = listing_title(listing)
            entries.append({
                "label": title, "price": float(listing["price_uah"]),
                "cb": f"nftl:view:{listing['id']}", "emoji": meta["emoji"],
                "ts": listing["listed_at"] or listing["created_at"] or "",
                "search": f"{title} {listing['nft_link']} #{listing['id']}".lower(),
                "stock": None,
            })
    return entries


def default_market_filter():
    return {"sort": "new", "min": None, "max": None, "q": "", "page": 0}


async def market_filter(state, kind):
    data = await state.get_data()
    result = default_market_filter()
    result.update((data.get("mf") or {}).get(kind) or {})
    return result


async def save_market_filter(state, kind, value):
    data = await state.get_data()
    stored = dict(data.get("mf") or {})
    stored[kind] = value
    await state.update_data(mf=stored)


def market_filter_active(f):
    return bool(f["q"]) or f["min"] is not None or f["max"] is not None


def apply_market_filter(entries, f):
    query = (f["q"] or "").strip().lower()
    result = [
        e for e in entries
        if (not query or query in e["search"])
        and (f["min"] is None or e["price"] >= f["min"])
        and (f["max"] is None or e["price"] <= f["max"])
    ]
    if f["sort"] == "cheap":
        result.sort(key=lambda e: e["price"])
    elif f["sort"] == "exp":
        result.sort(key=lambda e: -e["price"])
    else:
        result.sort(key=lambda e: e["ts"], reverse=True)
    return result


def price_range_text(low, high):
    if low is None and high is None:
        return ""
    if not low:
        return f"до {high:g} грн"
    if high is None:
        return f"від {low:g} грн"
    return f"{low:g}–{high:g} грн"


async def show_market(user_id, state, kind):
    meta = MARKET_META[kind]
    f = await market_filter(state, kind)
    entries = apply_market_filter(market_entries(kind), f)
    total = len(entries)
    pages = max(1, -(-total // MARKET_PAGE_SIZE))
    page = min(max(int(f["page"]), 0), pages - 1)
    f["page"] = page
    await save_market_filter(state, kind, f)

    b = InlineKeyboardBuilder()
    for entry in entries[page * MARKET_PAGE_SIZE:(page + 1) * MARKET_PAGE_SIZE]:
        label = f"{entry['label']} · {entry['price']:g} грн"
        if entry.get("stock") is not None:
            label += f" · {entry['stock']} шт."
        b.row(kb_button(label, emoji_id=entry["emoji"], callback_data=entry["cb"]))
    b.row(*[
        kb_button(("• " if f["sort"] == key else "") + title, callback_data=f"mk:{kind}:sort:{key}")
        for key, title in MARKET_SORTS
    ])
    b.row(
        kb_button("🔎 Пошук", callback_data=f"mk:{kind}:search"),
        kb_button("💰 Ціна", callback_data=f"mk:{kind}:pmenu"),
    )
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(kb_button("‹ Назад", callback_data=f"mk:{kind}:page:{page - 1}"))
        nav.append(kb_button(f"{page + 1}/{pages}", callback_data=f"mk:{kind}:noop"))
        if page < pages - 1:
            nav.append(kb_button("Далі ›", callback_data=f"mk:{kind}:page:{page + 1}"))
        b.row(*nav)
    if market_filter_active(f):
        b.row(kb_button("♻️ Скинути фільтри", callback_data=f"mk:{kind}:reset"))
    b.row(back_inline(meta["back"]))

    lines = [f"{pe(meta['emoji'], meta['icon']) if meta['emoji'] else meta['icon']} <b>{meta['title']}</b>", ""]
    filters = []
    if f["q"]:
        filters.append(f"🔎 «{esc(f['q'])}»")
    rng = price_range_text(f["min"], f["max"])
    if rng:
        filters.append(f"💰 {rng}")
    if filters:
        lines.append("Фільтри: " + " · ".join(filters))
    if total:
        lines.append(f"Знайдено: <b>{total}</b> · сторінка {page + 1}/{pages}")
        lines.append("\nОберіть варіант 👇")
    else:
        lines.append(
            "За вашим запитом нічого не знайдено. Спробуйте змінити фільтри."
            if market_filter_active(f)
            else meta["empty"]
        )
    await replace_screen(user_id, "\n".join(lines), image=meta["image"], reply_markup=b.as_markup())


@dp.callback_query(F.data == "nft:buy")
async def nft_buy_open(call: CallbackQuery, state: FSMContext):
    await call.answer()
    await save_market_filter(state, "nft", default_market_filter())
    await show_market(call.from_user.id, state, "nft")


async def tg_accounts_menu(message, state: FSMContext):
    await save_market_filter(state, "tg_number", default_market_filter())
    await show_market(message.from_user.id, state, "tg_number")


@dp.callback_query(F.data.startswith("mk:"))
async def market_callback(call: CallbackQuery, state: FSMContext):
    parts = call.data.split(":")
    if len(parts) < 3 or parts[1] not in MARKET_META:
        await call.answer()
        return
    kind, action = parts[1], parts[2]
    arg = parts[3] if len(parts) > 3 else None
    await call.answer()
    if action == "noop":
        return
    f = await market_filter(state, kind)
    meta = MARKET_META[kind]
    if action == "sort" and arg in dict(MARKET_SORTS):
        f["sort"], f["page"] = arg, 0
    elif action == "page" and arg and arg.isdigit():
        f["page"] = int(arg)
    elif action == "reset":
        f = default_market_filter()
    elif action == "price" and arg is not None:
        presets = MARKET_PRICE_PRESETS[kind]
        if arg.isdigit() and int(arg) < len(presets):
            f["min"], f["max"] = presets[int(arg)]
            if f["min"] == 0:
                f["min"] = None
        else:
            f["min"] = f["max"] = None
        f["page"] = 0
    elif action == "pmenu":
        b = InlineKeyboardBuilder()
        presets = MARKET_PRICE_PRESETS[kind]
        for index in range(0, len(presets), 2):
            b.row(*[
                kb_button(price_range_text(low or None, high), callback_data=f"mk:{kind}:price:{index + offset}")
                for offset, (low, high) in enumerate(presets[index:index + 2])
            ])
        b.row(kb_button("✏️ Свій діапазон", callback_data=f"mk:{kind}:pcustom"))
        b.row(kb_button("Будь-яка ціна", callback_data=f"mk:{kind}:price:any"))
        b.row(back_inline(f"mk:{kind}:open"))
        await replace_screen(
            call.from_user.id,
            f"💰 <b>Фільтр за ціною</b>\n\n{meta['title']}\nОберіть діапазон 👇",
            image=meta["image"],
            reply_markup=b.as_markup(),
        )
        return
    elif action == "pcustom":
        await state.set_state(Form.market_price)
        await state.update_data(market_kind=kind)
        await replace_screen(
            call.from_user.id,
            "✏️ <b>Свій діапазон цін</b>\n\nНадішліть два числа через пробіл: <b>від до</b>\n"
            "Наприклад: <code>100 500</code>\nОдне число — це «до».",
            image=meta["image"],
            reply_markup=cancel_kb(),
        )
        return
    elif action == "search":
        await state.set_state(Form.market_search)
        await state.update_data(market_kind=kind)
        await replace_screen(
            call.from_user.id,
            f"🔎 <b>Пошук</b>\n\nНапишіть частину назви. Можна шукати {meta['search_hint']}.\n"
            "Щоб очистити пошук, надішліть «-».",
            image=meta["image"],
            reply_markup=cancel_kb(),
        )
        return
    await save_market_filter(state, kind, f)
    await show_market(call.from_user.id, state, kind)


@dp.message(Form.market_search)
async def market_search_entered(message: Message, state: FSMContext):
    data = await state.get_data()
    kind = data.get("market_kind")
    if kind not in MARKET_META:
        await state.clear()
        return
    query = (message.text or "").strip()[:60]
    f = await market_filter(state, kind)
    f["q"] = "" if query == "-" else query
    f["page"] = 0
    await save_market_filter(state, kind, f)
    await state.set_state(None)
    await show_market(message.from_user.id, state, kind)


@dp.message(Form.market_price)
async def market_price_entered(message: Message, state: FSMContext):
    data = await state.get_data()
    kind = data.get("market_kind")
    if kind not in MARKET_META:
        await state.clear()
        return
    numbers = re.findall(r"\d+(?:[.,]\d+)?", message.text or "")
    values = [float(n.replace(",", ".")) for n in numbers[:2]]
    if not values:
        await replace_screen(
            message.from_user.id,
            "❌ Надішліть число або два числа через пробіл, наприклад: 100 500",
            image=MARKET_META[kind]["image"],
            reply_markup=cancel_kb(),
        )
        return
    low, high = (None, values[0]) if len(values) == 1 else (min(values), max(values))
    f = await market_filter(state, kind)
    f["min"], f["max"], f["page"] = low or None, high, 0
    await save_market_filter(state, kind, f)
    await state.set_state(None)
    await show_market(message.from_user.id, state, kind)


@dp.callback_query(F.data.startswith("nftl:view:"))
async def nft_listing_view(call: CallbackQuery):
    listing = get_listing(int(call.data.rsplit(":", 1)[1]))
    if not listing or listing["status"] != "active":
        await call.answer("Цей NFT вже недоступний.", show_alert=True)
        return
    await call.answer()
    fee = nft_fee()
    price = float(listing["price_uah"])
    listed = str(listing["listed_at"] or listing["created_at"] or "")[:10]
    b = InlineKeyboardBuilder()
    b.row(kb_button(
        f"Купити за {price + fee:g} грн",
        emoji_id=EMOJI_POOL[0], callback_data=f"nftl:buy:{listing['id']}",
    ))
    b.row(back_inline("mk:nft:open"))
    await replace_screen(
        call.from_user.id,
        f"{pe(EMOJI_POOL[11], '🎁')} <b>{esc(listing_title(listing))}</b>\n\n"
        f"🔗 {esc(listing['nft_link'])}\n"
        f"📝 Опис: {esc(listing['description'] or 'Не вказано')}\n\n"
        f"💰 Ціна: <b>{price:g} грн</b>\n"
        f"⭐ <b>{listing['price_stars']:g} Stars</b> · 💎 <b>{listing['price_ton']:g} Gram</b> — для орієнтиру\n"
        f"💸 Комісія за передачу NFT: <b>{fee:g} грн</b>\n"
        "━━━━━━━━━━━━━━\n"
        f"💳 Разом до оплати: <b>{price + fee:g} грн</b>\n\n"
        "✅ Цей NFT вже перевірено й зберігається в нас — угода безпечна.\n"
        f"📅 На маркеті з {esc(listed)}",
        image="nft",
        preview_url=listing["nft_link"],
        reply_markup=b.as_markup(),
    )


@dp.callback_query(F.data.startswith("nftl:buy:"))
async def nft_listing_buy(call: CallbackQuery):
    listing = get_listing(int(call.data.rsplit(":", 1)[1]))
    if not listing or listing["status"] != "active":
        await call.answer("Цей NFT вже недоступний.", show_alert=True)
        return
    if listing["seller_id"] == call.from_user.id:
        await call.answer("Це ваш власний лот.", show_alert=True)
        return
    await call.answer()
    ensure_user(call.from_user)
    amount = round(float(listing["price_uah"]) + nft_fee(), 2)
    order_id = create_order(call.from_user.id, "nft", f"NFT #{listing['id']}", amount)
    db.execute(
        "UPDATE orders SET item_id=?,delivery_data='market' WHERE id=?",
        (listing["id"], order_id),
    )
    db.commit()
    await show_recipient_choice(call.from_user.id, order_id, "nft")


# ---- selling: link -> UAH -> Stars -> Gram -> card -> Stars @username -> Gram wallet

NFT_SELL_STEPS = (
    ("nftsell_link", "🔗 <b>Продаж NFT</b>\n\nНадішліть посилання на ваш NFT."),
    ("nftsell_description", "📝 Додайте опис NFT (від 3 до 500 символів)."),
    ("nftsell_uah", "💰 Вкажіть ціну в <b>гривнях</b>."),
    ("nftsell_stars", "⭐ Вкажіть ціну в <b>Stars</b>."),
    ("nftsell_ton", "💎 Вкажіть ціну в <b>Gram</b>."),
    ("nftsell_card", "💳 Тепер реквізити для виплати.\n\nСпочатку надішліть <b>номер картки</b>."),
    ("nftsell_user", "👤 Надішліть <b>@username</b>, на який відправляти Stars."),
    ("nftsell_wallet", "🪙 Надішліть адресу вашого <b>Gram-гаманця</b>."),
)


async def nftsell_ask(user_id, step_index):
    await replace_screen(
        user_id,
        NFT_SELL_STEPS[step_index][1],
        image="nft",
        reply_markup=cancel_kb(),
    )


@dp.callback_query(F.data == "nft:sell")
async def nft_sell_start(call: CallbackQuery, state: FSMContext):
    await call.answer()
    await state.clear()
    await state.set_state(Form.nftsell_link)
    await nftsell_ask(call.from_user.id, 0)


@dp.message(Form.nftsell_link)
async def nftsell_link_entered(message: Message, state: FSMContext):
    link = (message.text or "").strip()
    if len(link) > 300 or not re.match(r"(?i)^(https?://|t\.me/)\S+$", link):
        await replace_screen(message.from_user.id, "❌ Надішліть коректне посилання на NFT.", image="nft", reply_markup=cancel_kb())
        return
    await state.update_data(nft_link=link)
    await state.set_state(Form.nftsell_description)
    await nftsell_ask(message.from_user.id, 1)


@dp.message(Form.nftsell_description)
async def nftsell_description_entered(message: Message, state: FSMContext):
    description = re.sub(r"\s+", " ", (message.text or "")).strip()
    if len(description) < 3 or len(description) > 500:
        await replace_screen(message.from_user.id, "❌ Опис має містити від 3 до 500 символів.", image="nft", reply_markup=cancel_kb())
        return
    await state.update_data(description=description)
    await state.set_state(Form.nftsell_uah)
    await nftsell_ask(message.from_user.id, 2)


@dp.message(Form.nftsell_uah)
async def nftsell_uah_entered(message: Message, state: FSMContext):
    value = parse_positive_number(message.text)
    if value is None:
        await replace_screen(message.from_user.id, "❌ Введіть ціну числом.", image="nft", reply_markup=cancel_kb())
        return
    await state.update_data(price_uah=value)
    await state.set_state(Form.nftsell_stars)
    await nftsell_ask(message.from_user.id, 3)


@dp.message(Form.nftsell_stars)
async def nftsell_stars_entered(message: Message, state: FSMContext):
    value = parse_positive_number(message.text)
    if value is None:
        await replace_screen(message.from_user.id, "❌ Введіть ціну числом.", image="nft", reply_markup=cancel_kb())
        return
    await state.update_data(price_stars=value)
    await state.set_state(Form.nftsell_ton)
    await nftsell_ask(message.from_user.id, 4)


@dp.message(Form.nftsell_ton)
async def nftsell_ton_entered(message: Message, state: FSMContext):
    value = parse_positive_number(message.text)
    if value is None:
        await replace_screen(message.from_user.id, "❌ Введіть ціну числом.", image="nft", reply_markup=cancel_kb())
        return
    await state.update_data(price_ton=value)
    await state.set_state(Form.nftsell_card)
    await nftsell_ask(message.from_user.id, 5)


@dp.message(Form.nftsell_card)
async def nftsell_card_entered(message: Message, state: FSMContext):
    card = re.sub(r"[ \-]", "", (message.text or "").strip())
    if not re.fullmatch(r"\d{12,19}", card):
        await replace_screen(message.from_user.id, "❌ Надішліть коректний номер картки (12–19 цифр).", image="nft", reply_markup=cancel_kb())
        return
    await state.update_data(seller_card=card)
    await state.set_state(Form.nftsell_user)
    await nftsell_ask(message.from_user.id, 6)


@dp.message(Form.nftsell_user)
async def nftsell_user_entered(message: Message, state: FSMContext):
    match = re.fullmatch(r"@?([A-Za-z][A-Za-z0-9_]{4,31})", (message.text or "").strip())
    if not match:
        await replace_screen(message.from_user.id, "❌ Надішліть коректний @username.", image="nft", reply_markup=cancel_kb())
        return
    await state.update_data(seller_stars_user="@" + match.group(1))
    await state.set_state(Form.nftsell_wallet)
    await nftsell_ask(message.from_user.id, 7)


def mask_card(card):
    return "•••• " + str(card)[-4:]


def listing_action_kb(listing):
    b = InlineKeyboardBuilder()
    if listing["status"] == "awaiting_transfer":
        b.row(kb_button("Я передав NFT", emoji_id=EMOJI_POOL[0], callback_data=f"nftl:sent:{listing['id']}"))
        b.row(kb_button(
            "Написати в підтримку", emoji_id=MAIN_EMOJI["support"],
            url=support_url(f"Привіт! Передаю NFT за лотом #{listing['id']}: {listing['nft_link']}"),
        ))
    if listing["status"] == "active":
        b.row(kb_button("Змінити ціну", emoji_id=EMOJI_POOL[27], callback_data=f"nftl:price:{listing['id']}"))
        b.row(kb_button("Зняти з продажу", emoji_id=EMOJI_POOL[3], callback_data=f"nftl:remove:{listing['id']}"))
    b.row(kb_button("Мої NFT на маркеті", emoji_id=EMOJI_POOL[27], callback_data="nft:mine"))
    b.row(back_inline("menu:nft"))
    return b.as_markup()


@dp.message(Form.nftsell_wallet)
async def nftsell_wallet_entered(message: Message, state: FSMContext):
    wallet = (message.text or "").strip()
    if not is_valid_ton_wallet(wallet):
        await replace_screen(message.from_user.id, "❌ Надішліть коректну адресу Gram-гаманця.", image="nft", reply_markup=cancel_kb())
        return
    await state.update_data(seller_wallet=wallet)
    await state.set_state(Form.nftsell_confirm)
    data = await state.get_data()
    name = nft_display_name(data["nft_link"]) or "NFT"
    b = InlineKeyboardBuilder()
    b.row(kb_button("Опублікувати лот", emoji_id=EMOJI_POOL[0], callback_data="nft:sellok"))
    b.row(kb_button("Скасувати", emoji_id=EMOJI_POOL[3], callback_data="cancel_action"))
    await replace_screen(
        message.from_user.id,
        "📝 <b>Перевірте дані лоту</b>\n\n"
        f"🎁 <b>{esc(name)}</b>\n🔗 {esc(data['nft_link'])}\n"
        f"📝 {esc(data.get('description') or '')}\n\n"
        f"💰 <b>{data['price_uah']:g} грн</b> · ⭐ <b>{data['price_stars']:g} Stars</b> · 💎 <b>{data['price_ton']:g} Gram</b>\n\n"
        "<b>Виплата:</b>\n"
        f"💳 Картка: <code>{mask_card(data['seller_card'])}</code>\n"
        f"⭐ Stars на: {esc(data['seller_stars_user'])}\n"
        f"🪙 Gram: <code>{esc(wallet)}</code>\n\n"
        f"ℹ️ Комісію за передачу ({nft_fee():g} грн) сплачує покупець окремо.\n"
        f"↩️ Зняти лот можна будь-коли — повернення коштує {nft_return_fee():g} грн.",
        image="nft",
        preview_url=data["nft_link"],
        reply_markup=b.as_markup(),
    )


@dp.callback_query(F.data == "nft:sellok")
async def nft_sell_publish(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    needed = ("nft_link", "description", "price_uah", "price_stars", "price_ton", "seller_card", "seller_stars_user", "seller_wallet")
    if await state.get_state() != Form.nftsell_confirm.state or any(k not in data for k in needed):
        await call.answer("Сесія застаріла. Почніть спочатку.", show_alert=True)
        return
    await call.answer()
    await state.clear()
    ensure_user(call.from_user)
    cursor = db.execute(
        """INSERT INTO nft_listings(seller_id,nft_link,description,price_uah,price_stars,price_ton,
               seller_card,seller_stars_user,seller_ton_wallet,status,created_at)
           VALUES(?,?,?,?,?,?,?,?,?,'awaiting_transfer',?)""",
        (
            call.from_user.id, data["nft_link"], data.get("description", ""), data["price_uah"], data["price_stars"],
            data["price_ton"], data["seller_card"], data["seller_stars_user"], data["seller_wallet"], now(),
        ),
    )
    db.commit()
    listing = get_listing(cursor.lastrowid)
    await replace_screen(
        call.from_user.id,
        f"{pe(EMOJI_POOL[5], '✅')} <b>Лот #{listing['id']} створено!</b>\n\n"
        f"🎁 <b>{esc(listing_title(listing))}</b>\n{listing_prices_text(listing)}\n\n"
        f"📦 <b>Крок 1.</b> Передайте NFT на {esc(support_handle())}\n"
        "✅ <b>Крок 2.</b> Натисніть «Я передав NFT»\n"
        "🟢 <b>Крок 3.</b> Адміністратор підтвердить — і NFT з’явиться на маркеті.",
        image="nft",
        reply_markup=listing_action_kb(listing),
    )


@dp.callback_query(F.data.startswith("nftl:price:"))
async def nft_listing_price_start(call: CallbackQuery, state: FSMContext):
    listing = get_listing(int(call.data.rsplit(":", 1)[1]))
    if not listing or listing["seller_id"] != call.from_user.id or listing["status"] != "active":
        await call.answer("Лот недоступний.", show_alert=True)
        return
    await call.answer()
    await state.set_state(Form.nftprice)
    await state.update_data(price_listing=listing["id"])
    await replace_screen(
        call.from_user.id,
        f"✏️ <b>Нова ціна для лоту #{listing['id']}</b>\n\n"
        f"Зараз: {listing_prices_text(listing)}\n\n"
        "Надішліть три числа через пробіл: <b>грн  Stars  Gram</b>\n"
        "Наприклад: <code>300 450 5.5</code>",
        image="nft",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.nftprice)
async def nft_listing_price_entered(message: Message, state: FSMContext):
    data = await state.get_data()
    listing = get_listing(data.get("price_listing") or 0)
    if not listing or listing["seller_id"] != message.from_user.id or listing["status"] != "active":
        await state.clear()
        return
    parts = [p for p in re.split(r"[\s/;]+", (message.text or "").strip()) if p]
    values = [parse_positive_number(p) for p in parts]
    if len(values) != 3 or any(v is None for v in values):
        await replace_screen(
            message.from_user.id,
            "❌ Надішліть три додатні числа через пробіл: грн Stars Gram",
            image="nft", reply_markup=cancel_kb(),
        )
        return
    db.execute(
        "UPDATE nft_listings SET price_uah=?,price_stars=?,price_ton=? WHERE id=? AND status='active'",
        (values[0], values[1], values[2], listing["id"]),
    )
    db.commit()
    await state.clear()
    listing = get_listing(listing["id"])
    await replace_screen(
        message.from_user.id,
        f"{pe(EMOJI_POOL[5], '✅')} <b>Ціну оновлено!</b>\n\n"
        f"🎁 Лот #{listing['id']}\n{listing_prices_text(listing)}",
        image="nft",
        reply_markup=listing_action_kb(listing),
    )


def listing_staff_text(listing, title):
    seller = user_row(listing["seller_id"])
    username = seller["username"] if seller else None
    return (
        f"{title}\n\n"
        f"🎁 Лот: <b>#{listing['id']}</b>\n"
        f"🔗 {esc(listing['nft_link'])}\n"
        f"📝 Опис: {esc(listing['description'] or 'Не вказано')}\n"
        f"{listing_prices_text(listing)}\n\n"
        f"👤 Продавець: @{esc(username or 'без_username')} · <code>{listing['seller_id']}</code>\n"
        f"💳 Картка: <code>{esc(listing['seller_card'])}</code>\n"
        f"⭐ Stars на: {esc(listing['seller_stars_user'])}\n"
        f"🪙 Gram: <code>{esc(listing['seller_ton_wallet'])}</code>"
    )


@dp.callback_query(F.data.startswith("nftl:sent:"))
async def nft_listing_sent(call: CallbackQuery):
    listing = get_listing(int(call.data.rsplit(":", 1)[1]))
    if not listing or listing["seller_id"] != call.from_user.id or listing["status"] != "awaiting_transfer":
        await call.answer("Лот недоступний.", show_alert=True)
        return
    db.execute("UPDATE nft_listings SET status='transfer_claimed' WHERE id=?", (listing["id"],))
    db.commit()
    await call.answer("Дякуємо!")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await bot.send_message(
        call.from_user.id,
        f"⏳ <b>Лот #{listing['id']}:</b> очікуйте підтвердження адміністратора. Ми повідомимо, щойно NFT з’явиться на маркеті.",
    )
    await notify_admins(
        listing_staff_text(listing, "📥 <b>Продавець передав NFT — перевірте та підтвердіть</b>"),
        mini_listing_admin_kb(listing["id"]),
    )


@dp.callback_query(F.data.startswith("nftl:confirm:"))
async def nft_listing_confirm(call: CallbackQuery):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    listing_id = int(call.data.rsplit(":", 1)[1])
    cursor = db.execute(
        "UPDATE nft_listings SET status='active',listed_at=? WHERE id=? AND status IN ('transfer_claimed','awaiting_transfer')",
        (now(), listing_id),
    )
    db.commit()
    if cursor.rowcount != 1:
        await call.answer("Лот вже оброблено.", show_alert=True)
        return
    await call.answer("Лот активовано.")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await call.message.answer(f"✅ Лот #{listing_id} виставлено на маркет.")
    listing = get_listing(listing_id)
    try:
        await user_send(
            listing["seller_id"],
            f"{pe(EMOJI_POOL[5], '✅')} <b>Ваш NFT на маркеті!</b>\n\n"
            f"🎁 Лот #{listing_id}\n"
            f"📝 {esc(listing['description'] or 'Опис не додано')}\n"
            f"{listing_prices_text(listing)}\n\n"
            "Ми повідомимо, коли його куплять. Зняти з продажу можна в будь-який момент.",
            reply_markup=listing_action_kb(listing),
        )
    except Exception as exc:
        print(f"Unable to notify seller {listing['seller_id']}: {exc}", flush=True)


@dp.callback_query(F.data == "nft:mine")
async def nft_mine(call: CallbackQuery):
    await call.answer()
    rows = db.execute(
        """SELECT * FROM nft_listings WHERE seller_id=? AND status!='returned'
           ORDER BY id DESC LIMIT 20""",
        (call.from_user.id,),
    ).fetchall()
    b = InlineKeyboardBuilder()
    for listing in rows:
        b.row(kb_button(
            f"#{listing['id']} · {NFT_LISTING_STATUS.get(listing['status'], listing['status'])}",
            emoji_id=EMOJI_POOL[11], style="primary", callback_data=f"nftl:mine:{listing['id']}",
        ))
    b.row(back_inline("menu:nft"))
    await replace_screen(
        call.from_user.id,
        f"{pe(EMOJI_POOL[11], '🎁')} <b>Мої NFT на маркеті</b>\n\n"
        + ("Оберіть лот 👇" if rows else "У вас поки немає лотів. Натисніть «Продати NFT»."),
        image="nft",
        reply_markup=b.as_markup(),
    )


@dp.callback_query(F.data.startswith("nftl:mine:"))
async def nft_mine_card(call: CallbackQuery):
    listing = get_listing(int(call.data.rsplit(":", 1)[1]))
    if not listing or listing["seller_id"] != call.from_user.id:
        await call.answer("Лот недоступний.", show_alert=True)
        return
    await call.answer()
    await replace_screen(
        call.from_user.id,
        f"{pe(EMOJI_POOL[11], '🎁')} <b>Лот #{listing['id']}</b>\n\n"
        f"🔗 {esc(listing['nft_link'])}\n"
        f"📝 {esc(listing['description'] or 'Опис не додано')}\n"
        f"{listing_prices_text(listing)}\n\n"
        f"Статус: <b>{NFT_LISTING_STATUS.get(listing['status'], listing['status'])}</b>",
        image="nft",
        reply_markup=listing_action_kb(listing),
    )


@dp.callback_query(F.data.startswith("nftl:remove:"))
async def nft_listing_remove(call: CallbackQuery):
    listing = get_listing(int(call.data.rsplit(":", 1)[1]))
    if not listing or listing["seller_id"] != call.from_user.id or listing["status"] != "active":
        await call.answer("Лот недоступний.", show_alert=True)
        return
    await call.answer()
    b = InlineKeyboardBuilder()
    b.row(kb_button("Так, зняти з продажу", emoji_id=EMOJI_POOL[3], style="danger", callback_data=f"nftl:removeok:{listing['id']}"))
    b.row(back_inline(f"nftl:mine:{listing['id']}"))
    await replace_screen(
        call.from_user.id,
        f"↩️ <b>Зняти лот #{listing['id']} з продажу?</b>\n\n"
        f"Ми повернемо вам NFT, але вартість передачі — <b>{nft_return_fee():g} грн</b> — "
        "потрібно сплатити на картку.",
        image="nft",
        reply_markup=b.as_markup(),
    )


@dp.callback_query(F.data.startswith("nftl:removeok:"))
async def nft_listing_remove_ok(call: CallbackQuery):
    listing = get_listing(int(call.data.rsplit(":", 1)[1]))
    if not listing or listing["seller_id"] != call.from_user.id or listing["status"] != "active":
        await call.answer("Лот недоступний.", show_alert=True)
        return
    await call.answer()
    order_id = create_order(call.from_user.id, "nft_return", f"Повернення NFT #{listing['id']}", nft_return_fee())
    db.execute("UPDATE orders SET item_id=? WHERE id=?", (listing["id"], order_id))
    db.commit()
    await show_payment_screen(call.from_user.id, order_id, "nft")


async def coder_menu(message):
    has_items = bool(available_items("coder"))
    contact = kb_button("Написати кодеру", emoji_id=MAIN_EMOJI["support"], style="success", url=support_url())
    await replace_screen(
        message.from_user.id,
        f"{pe(EMOJI_POOL[27], '💻')} <b>Послуги кодера</b>\n\n"
        + (
            "Оберіть послугу 👇\nНестандартне завдання — напишіть кодеру напряму."
            if has_items
            else "Бота, сайти, скрипти та автоматизація. Напишіть кодеру, щоб обговорити завдання 👇"
        ),
        image="coder",
        reply_markup=items_kb("coder", extra_rows=[contact]),
    )


@dp.callback_query(F.data.startswith("item:view:"))
async def item_view(call: CallbackQuery):
    item = db.execute(
        "SELECT * FROM catalog_items WHERE id=? AND active=1",
        (int(call.data.rsplit(":", 1)[1]),),
    ).fetchone()
    sold_out = (
        item is not None
        and item["kind"] == "tg_number"
        and item["stock"] is not None
        and item["stock"] <= 0
    )
    if not item or sold_out:
        await call.answer("Цей товар більше недоступний.", show_alert=True)
        return
    await call.answer()
    meta = ITEM_KINDS[item["kind"]]
    icon = pe(item["emoji_id"], meta["icon"]) if item["emoji_id"] else meta["icon"]
    lines = [f"{icon} <b>{esc(item['title'])}</b>"]
    if item["description"]:
        lines.append(f"\n{esc(item['description'])}")
    lines.append(f"\n💰 Ціна: <b>{item['price']:g} грн</b>")
    if item["kind"] == "tg_number":
        if item["stock"] is not None:
            lines.append(f"📦 В наявності: <b>{item['stock']} шт.</b>")
        lines.append(
            "\nℹ️ <b>Як це працює</b>\n"
            "1️⃣ Оплачуєте замовлення\n"
            "2️⃣ Адміністратор підтверджує оплату\n"
            "3️⃣ Пишете в підтримку — і отримуєте номер"
        )
    elif item["kind"] == "nft":
        lines.append("\n🎁 Після оплати адміністратор передасть NFT на ваш акаунт.")
    b = InlineKeyboardBuilder()
    b.row(kb_button("Придбати", emoji_id=EMOJI_POOL[0], callback_data=f"item:buy:{item['id']}"))
    b.row(back_inline(meta["back"]))
    await replace_screen(
        call.from_user.id,
        "\n".join(lines),
        image=meta["image"],
        reply_markup=b.as_markup(),
    )


@dp.callback_query(F.data.startswith("item:buy:"))
async def item_buy(call: CallbackQuery):
    item = db.execute(
        "SELECT * FROM catalog_items WHERE id=? AND active=1",
        (int(call.data.rsplit(":", 1)[1]),),
    ).fetchone()
    if not item or (
        item["kind"] == "tg_number" and item["stock"] is not None and item["stock"] <= 0
    ):
        await call.answer("Цей товар більше недоступний.", show_alert=True)
        return
    await call.answer()
    ensure_user(call.from_user)
    order_id = create_order(call.from_user.id, item["kind"], item["title"], item["price"])
    db.execute("UPDATE orders SET item_id=? WHERE id=?", (item["id"], order_id))
    db.commit()
    if item["kind"] == "nft":
        await show_recipient_choice(call.from_user.id, order_id)
    else:
        await show_payment_screen(call.from_user.id, order_id)


# ----------------------------------------- staff helpers for manual delivery

async def notify_order_staff(order, text, markup=None):
    """Prefer the staff member who took the order; fall back to everyone."""
    claimed = order["claimed_by"]
    delivered = 0
    if claimed:
        delivered = await notify_admins(text, markup, recipient_ids=[claimed])
    if not delivered:
        delivered = await notify_admins(text, markup)
    return delivered


def complete_item_order(order_id, allowed_statuses):
    """Mark a manually delivered order completed and prepare referral credit."""
    bonus = 0
    referrer = None
    db.execute("BEGIN IMMEDIATE")
    try:
        order = get_order(order_id)
        if not order or order["status"] not in allowed_statuses:
            db.rollback()
            return None
        db.execute("UPDATE orders SET status='completed' WHERE id=?", (order_id,))
        db.execute(
            "UPDATE users SET spent_uah=spent_uah+?,status='Клієнт' WHERE id=?",
            (order["amount"], order["user_id"]),
        )
        if order["order_type"] == "buy_stars":
            db.execute(
                "UPDATE users SET bought_stars=bought_stars+? WHERE id=?",
                (int(order["quantity"]), order["user_id"]),
            )
        base = referral_purchase_stars(order)
        buyer = db.execute("SELECT referrer_id FROM users WHERE id=?", (order["user_id"],)).fetchone()
        referrer = buyer["referrer_id"] if buyer else None
        if base > 0 and referrer and referrer != order["user_id"] and not order["referral_rewarded"]:
            exists = db.execute("SELECT 1 FROM users WHERE id=?", (referrer,)).fetchone()
            bonus = int(base * referral_percent() / 100) if exists else 0
            if bonus > 0:
                db.execute(
                    """UPDATE users SET referral_balance_stars=referral_balance_stars+?,
                       referral_earnings_stars=referral_earnings_stars+? WHERE id=?""",
                    (bonus, bonus, referrer),
                )
            db.execute("UPDATE orders SET referral_rewarded=1 WHERE id=?", (order_id,))
        db.commit()
    except Exception:
        db.rollback()
        raise
    return order, bonus, referrer


async def notify_referral_bonus(referrer_id, bonus):
    if not (referrer_id and bonus):
        return
    try:
        await user_send(
            referrer_id,
            "🎉 <b>Нова реферальна винагорода!</b>\n\n"
            "Ваш запрошений користувач здійснив покупку.\n"
            f"💰 На реферальний баланс зараховано: <b>{bonus} Stars</b>\n"
            f"💳 Доступно для виводу: <b>{referral_available_stars(referrer_id)} Stars</b>",
            reply_markup=menu_button_kb(referrer_id),
        )
    except Exception as exc:
        print(f"Unable to notify referrer {referrer_id}: {exc}", flush=True)


STAFF_DELIVERY_LABELS = {
    "buy_stars": "✅ Stars відправлено",
    "nft": "✅ NFT відправлено",
    "nft_return": "✅ NFT повернуто продавцю",
    "tg_number": "✅ Номер видано",
    "coder": "✅ Послугу виконано",
}


def staff_item_delivery_kb(order_id, kind):
    b = InlineKeyboardBuilder()
    callback = f"admin_item_sent:{order_id}"
    label = STAFF_DELIVERY_LABELS.get(kind, "✅ Виконано")
    if kind == "coder":
        order = get_order(order_id)
        try:
            details = json.loads(order["delivery_data"] or "{}") if order else {}
        except (TypeError, ValueError):
            details = {}
        if details.get("type") == "spanix_design":
            callback = f"admin_design_deliver:{order_id}"
            label = "📎 Надіслати готовий результат"
    b.row(kb_button(label, emoji_id=EMOJI_POOL[0], style="success", callback_data=callback))
    return b.as_markup()


def staff_delivery_text(order):
    kind = order["order_type"]
    buyer = user_row(order["user_id"])
    buyer_line = f"👤 Клієнт: @{esc((buyer['username'] if buyer else None) or 'без_username')} · <code>{order['user_id']}</code>"
    lines = [f"✅ <b>Оплату #{order['id']} підтверджено.</b>", buyer_line, ""]
    if kind == "buy_stars":
        lines += [
            f"⭐ Stars: <b>{esc(order['quantity'])}</b>",
            f"🎯 Відправте на: <b>{esc(order['recipient'])}</b>",
        ]
    elif kind == "nft" and order["delivery_data"] == "market":
        listing = get_listing(order["item_id"]) if order["item_id"] else None
        lines.append(f"🎁 NFT Маркет #{order['item_id']}")
        if listing:
            lines += [
                f"🔗 {esc(listing['nft_link'])}",
                listing_prices_text(listing),
                "",
                "💸 <b>Виплата продавцю:</b>",
                f"💳 Картка: <code>{esc(listing['seller_card'])}</code>",
                f"⭐ Stars на: {esc(listing['seller_stars_user'])}",
                f"🪙 Gram: <code>{esc(listing['seller_ton_wallet'])}</code>",
                "",
            ]
        lines.append(f"🎯 Передати NFT: <b>{esc(order['recipient'] or 'клієнту (цей чат)')}</b>")
    elif kind == "nft_return":
        listing = get_listing(order["item_id"]) if order["item_id"] else None
        lines.append(f"↩️ Повернути NFT продавцю (лот #{order['item_id']})")
        if listing:
            lines.append(f"🔗 {esc(listing['nft_link'])}")
    else:
        lines.append(f"📦 {esc(order_type_title(order))}: <b>{esc(order['quantity'])}</b>")
        if order["recipient"]:
            lines.append(f"🎯 Отримувач: <b>{esc(order['recipient'])}</b>")
        if kind == "tg_number" and order["item_id"]:
            row = db.execute("SELECT stock FROM catalog_items WHERE id=?", (order["item_id"],)).fetchone()
            if row and row["stock"] is not None:
                lines.append(
                    f"📦 Залишок: <b>{row['stock']} шт.</b>"
                    + (" — ⚠️ це був останній" if row["stock"] == 0 else "")
                )
    if kind == "coder":
        try:
            details = json.loads(order["delivery_data"] or "{}")
            if details.get("type") == "standoff_boost":
                lines += [f"🎯 Послуга: <b>Буст Standoff 2</b>", f"🏅 Звання: <b>{esc(details.get('start_rank') or '—')} → {esc(details.get('target_rank') or '—')}</b>", f"🎮 Формат: <b>{'У паті (+30%)' if details.get('party') else 'Звичайний буст'}</b>"]
            elif details.get("type") == "spanix_design":
                lines += [
                    f"🎨 Послуга: <b>{esc(details.get('title') or order['quantity'])}</b>",
                    f"📝 Завдання: {esc(details.get('brief') or '—')}",
                    f"🔗 Матеріали: {esc(details.get('material') or 'не додано')}",
                ]
        except (TypeError, ValueError):
            pass
    lines.append("")
    lines.append("Після виконання натисніть кнопку нижче.")
    return "\n".join(lines)


@dp.callback_query(F.data.startswith("admin_item_sent:"))
async def admin_item_sent(call: CallbackQuery):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    order_id = int(call.data.rsplit(":", 1)[1])
    result = complete_item_order(order_id, ("waiting_item_delivery",))
    if not result:
        await call.answer("Це замовлення вже оброблено.", show_alert=True)
        return
    order, bonus, referrer = result
    await call.answer("Готово.")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await call.message.answer(f"✅ Замовлення #{order_id} виконано.")
    kind = order["order_type"]
    market = kind == "nft" and order["delivery_data"] == "market"
    listing = get_listing(order["item_id"]) if (market or kind == "nft_return") and order["item_id"] else None
    markup = menu_button_kb(order["user_id"])
    if kind == "buy_stars":
        user_text = (
            f"{pe(EMOJI_POOL[5], '✅')} <b>Stars за замовленням #{order_id} відправлено!</b>\n\n"
            f"⭐ {esc(order['quantity'])} Stars → <b>{esc(order['recipient'])}</b>"
        )
    elif kind == "nft":
        user_text = (
            f"{pe(EMOJI_POOL[5], '✅')} <b>NFT за замовленням #{order_id} відправлено!</b>\n\n"
            f"🎁 {esc(order['quantity'])}"
            + (f"\n🎯 Отримувач: {esc(order['recipient'])}" if order["recipient"] else "")
        )
    elif kind == "nft_return":
        user_text = (
            f"{pe(EMOJI_POOL[5], '✅')} <b>Ваш NFT повернено!</b>\n\n"
            f"↩️ Лот #{order['item_id']} знято з продажу."
        )
    elif kind == "tg_number":
        user_text = (
            f"{pe(EMOJI_POOL[5], '✅')} <b>Номер за замовленням #{order_id} видано!</b>\n\n"
            f"📱 {esc(order['quantity'])}"
        )
    else:
        user_text = (
            f"{pe(EMOJI_POOL[5], '✅')} <b>Послугу за замовленням #{order_id} виконано!</b>\n\n"
            f"💻 {esc(order['quantity'])}\n\nЯкщо є питання — напишіть кодеру."
        )
        markup = contact_kb("Написати кодеру", back="back_main")
    try:
        await bot.send_message(order["user_id"], user_text, reply_markup=markup)
    except Exception as exc:
        print(f"Unable to notify buyer {order['user_id']}: {exc}", flush=True)
    if kind == "nft_return" and listing:
        db.execute("UPDATE nft_listings SET status='returned' WHERE id=?", (listing["id"],))
        db.commit()
    if market and listing:
        try:
            await bot.send_message(
                listing["seller_id"],
                f"🎉 <b>Ваш NFT #{listing['id']} продано!</b>\n\n"
                f"{listing_prices_text(listing)}\n\n"
                "Виплату буде надіслано на ваші реквізити.",
            )
        except Exception as exc:
            print(f"Unable to notify seller {listing['seller_id']}: {exc}", flush=True)
    await notify_referral_bonus(referrer, bonus)
    await send_review_request(order)


@dp.callback_query(F.data.startswith("admin_design_deliver:"))
async def admin_design_deliver(call: CallbackQuery, state: FSMContext):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    try:
        order_id = int(call.data.rsplit(":", 1)[1])
    except ValueError:
        await call.answer("Некоректне замовлення.", show_alert=True)
        return
    order = get_order(order_id)
    if not order or order["order_type"] != "coder" or order["status"] != "waiting_item_delivery":
        await call.answer("Замовлення вже оброблено або не знайдено.", show_alert=True)
        return
    try:
        details = json.loads(order["delivery_data"] or "{}")
    except (TypeError, ValueError):
        details = {}
    if details.get("type") != "spanix_design":
        await call.answer("Це не замовлення дизайну.", show_alert=True)
        return
    await state.set_state(Form.design_delivery)
    await state.update_data(design_order_id=order_id)
    await call.answer()
    await call.message.answer(
        f"📎 <b>Видача результату · замовлення #{order_id}</b>\n\n"
        f"Послуга: <b>{esc(details.get('title') or order['quantity'])}</b>\n"
        "Надішліть наступним повідомленням готовий файл, фото або відео. "
        "Я передам його покупцю в особистий чат."
    )


@dp.message(Form.design_delivery)
async def admin_design_delivery_file(message: Message, state: FSMContext):
    if not is_staff(message.from_user.id):
        await state.clear()
        return
    if not (message.photo or message.document or message.video or message.animation or message.audio):
        await message.answer("Надішліть готовий результат як фото, відео або документ.")
        return
    data = await state.get_data()
    try:
        order_id = int(data.get("design_order_id") or 0)
    except (TypeError, ValueError):
        order_id = 0
    order = get_order(order_id) if order_id else None
    if not order or order["order_type"] != "coder" or order["status"] != "waiting_item_delivery":
        await state.clear()
        await message.answer("Замовлення вже оброблено або не знайдено.")
        return
    try:
        await bot.copy_message(
            chat_id=order["user_id"],
            from_chat_id=message.chat.id,
            message_id=message.message_id,
        )
    except Exception as exc:
        print(f"Design result delivery failed for order {order_id}: {exc}", flush=True)
        await message.answer("Не вдалося надіслати файл покупцю. Спробуйте ще раз.")
        return
    result = complete_item_order(order_id, ("waiting_item_delivery",))
    if not result:
        await state.clear()
        await message.answer("Файл надіслано, але статус замовлення вже змінився. Перевірте його в адмінпанелі.")
        return
    delivered_order, bonus, referrer = result
    await bot.send_message(
        delivered_order["user_id"],
        f"✅ <b>Ваше замовлення #{order_id} виконано!</b>\n\n"
        "Готовий результат прикріплено до попереднього повідомлення. Дякуємо за замовлення!",
        reply_markup=menu_button_kb(delivered_order["user_id"]),
    )
    await notify_referral_bonus(referrer, bonus)
    await send_review_request(delivered_order)
    await state.clear()
    await message.answer(f"✅ Готовий результат надіслано покупцю. Замовлення #{order_id} завершено.")


# ------------------------------------------- Telegram account (number) flow

_code_request_at: dict[int, float] = {}


def number_request_kb(order_id):
    b = InlineKeyboardBuilder()
    b.row(kb_button("Запросити номер", emoji_id=EMOJI_POOL[3], style="primary", callback_data=f"num:req:{order_id}"))
    return b.as_markup()


def number_code_kb(order_id, requested):
    b = InlineKeyboardBuilder()
    if not requested:
        b.row(kb_button("Запросити код", emoji_id=EMOJI_POOL[5], style="primary", callback_data=f"num:code:{order_id}"))
    else:
        b.row(kb_button("Запросити код повторно", emoji_id=EMOJI_POOL[27], style="primary", callback_data=f"num:code:{order_id}"))
        b.row(kb_button("Все готово — я увійшов", emoji_id=EMOJI_POOL[0], style="success", callback_data=f"num:done:{order_id}"))
    return b.as_markup()


def staff_number_kb(order_id):
    b = InlineKeyboardBuilder()
    b.row(kb_button("📱 Видати номер", emoji_id=EMOJI_POOL[3], style="success", callback_data=f"num:give:{order_id}"))
    return b.as_markup()


def staff_code_kb(order_id):
    b = InlineKeyboardBuilder()
    b.row(kb_button("🔑 Надіслати код", emoji_id=EMOJI_POOL[5], style="success", callback_data=f"num:codegive:{order_id}"))
    return b.as_markup()


def own_number_order(call: CallbackQuery, order_id, statuses):
    order = get_order(order_id)
    if not order or order["order_type"] != "tg_number" or order["user_id"] != call.from_user.id:
        return None
    return order if order["status"] in statuses else None


@dp.callback_query(F.data.startswith("num:req:"))
async def number_request(call: CallbackQuery):
    order_id = int(call.data.rsplit(":", 1)[1])
    order = own_number_order(call, order_id, ("waiting_number_request",))
    if not order:
        await call.answer("Запит уже надіслано або замовлення недоступне.", show_alert=True)
        return
    cursor = db.execute(
        "UPDATE orders SET status='number_requested' WHERE id=? AND status='waiting_number_request'",
        (order_id,),
    )
    db.commit()
    if cursor.rowcount != 1:
        await call.answer("Запит уже надіслано.", show_alert=True)
        return
    await call.answer("Запит надіслано.")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await bot.send_message(
        call.from_user.id,
        f"⏳ <b>Запит на номер за замовленням #{order_id} надіслано.</b>\n\nОчікуйте — номер прийде в цей чат.",
    )
    u = user_row(call.from_user.id)
    await notify_order_staff(
        get_order(order_id),
        f"📱 <b>Клієнт запросив номер</b>\n\n"
        f"Замовлення: <b>#{order_id}</b>\n"
        f"🌍 {esc(order['quantity'])}\n"
        f"👤 @{esc(u['username'] or 'без_username')} · <code>{u['id']}</code>",
        staff_number_kb(order_id),
    )


@dp.callback_query(F.data.startswith("num:give:"))
async def number_give_start(call: CallbackQuery, state: FSMContext):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    order_id = int(call.data.rsplit(":", 1)[1])
    order = get_order(order_id)
    if not order or order["order_type"] != "tg_number" or order["status"] not in ("number_requested", "number_issued"):
        await call.answer("Це замовлення не очікує видачі номера.", show_alert=True)
        return
    await call.answer()
    await state.set_state(Form.number_give)
    await state.update_data(number_order=order_id)
    await call.message.answer(
        f"📱 Надішліть номер для замовлення <b>#{order_id}</b> ({esc(order['quantity'])}) одним повідомленням.",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.number_give)
async def number_give_save(message: Message, state: FSMContext):
    if not is_staff(message.from_user.id):
        return
    data = await state.get_data()
    order_id = data.get("number_order")
    number = (message.text or "").strip()
    if not number or len(number) > 64:
        await message.answer("❌ Надішліть номер текстом (до 64 символів).")
        return
    cursor = db.execute(
        """UPDATE orders SET delivery_data=?,status='number_issued',code_requests=0
           WHERE id=? AND order_type='tg_number'
             AND status IN ('number_requested','number_issued')""",
        (number, order_id),
    )
    db.commit()
    await state.clear()
    if cursor.rowcount != 1:
        await message.answer("❌ Замовлення вже оброблено.")
        return
    order = get_order(order_id)
    try:
        await bot.send_message(
            order["user_id"],
            f"📱 <b>Ваш номер за замовленням #{order_id}:</b>\n\n<code>{esc(number)}</code>\n\n"
            "Введіть його в Telegram для входу, а потім натисніть «Запросити код».",
            reply_markup=number_code_kb(order_id, requested=False),
        )
        await message.answer(f"✅ Номер для замовлення #{order_id} надіслано клієнту.")
    except Exception as exc:
        await message.answer(f"⚠️ Номер збережено, але не доставлено клієнту: {esc(str(exc))}")


@dp.callback_query(F.data.startswith("num:code:"))
async def number_code_request(call: CallbackQuery):
    order_id = int(call.data.rsplit(":", 1)[1])
    order = own_number_order(call, order_id, ("number_issued",))
    if not order:
        await call.answer("Замовлення недоступне.", show_alert=True)
        return
    wait = 40 - (time.monotonic() - _code_request_at.get(order_id, -1000.0))
    if wait > 0:
        await call.answer(
            f"Повторно запросити код можна через {int(wait) + 1} с.",
            show_alert=True,
        )
        return
    _code_request_at[order_id] = time.monotonic()
    attempts = int(order["code_requests"] or 0) + 1
    db.execute("UPDATE orders SET code_requests=? WHERE id=?", (attempts, order_id))
    db.commit()
    await call.answer("Запит на код надіслано.")
    try:
        await bot.edit_message_reply_markup(
            chat_id=call.from_user.id,
            message_id=call.message.message_id,
            reply_markup=number_code_kb(order_id, requested=True),
        )
    except Exception:
        pass
    await bot.send_message(
        call.from_user.id,
        "⏳ Запит на код надіслано. Код прийде в цей чат.",
    )
    await notify_order_staff(
        order,
        f"🔑 <b>Клієнт запросив код</b> (запит №{attempts})\n\n"
        f"Замовлення: <b>#{order_id}</b>\n"
        f"📱 <code>{esc(order['delivery_data'])}</code>",
        staff_code_kb(order_id),
    )


@dp.callback_query(F.data.startswith("num:codegive:"))
async def code_give_start(call: CallbackQuery, state: FSMContext):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    order_id = int(call.data.rsplit(":", 1)[1])
    order = get_order(order_id)
    if not order or order["order_type"] != "tg_number" or order["status"] != "number_issued":
        await call.answer("Це замовлення не очікує коду.", show_alert=True)
        return
    await call.answer()
    await state.set_state(Form.code_give)
    await state.update_data(code_order=order_id)
    await call.message.answer(
        f"🔑 Надішліть код для замовлення <b>#{order_id}</b> одним повідомленням.",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.code_give)
async def code_give_save(message: Message, state: FSMContext):
    if not is_staff(message.from_user.id):
        return
    data = await state.get_data()
    order_id = data.get("code_order")
    code = (message.text or "").strip()
    order = get_order(order_id) if order_id else None
    if not code or len(code) > 64:
        await message.answer("❌ Надішліть код текстом (до 64 символів).")
        return
    await state.clear()
    if not order or order["status"] != "number_issued":
        await message.answer("❌ Замовлення вже оброблено.")
        return
    try:
        await bot.send_message(
            order["user_id"],
            f"🔑 <b>Код для входу (замовлення #{order_id}):</b>\n\n<code>{esc(code)}</code>\n\n"
            "Якщо код не підійшов — запросіть його повторно.",
            reply_markup=number_code_kb(order_id, requested=True),
        )
        await message.answer(f"✅ Код для замовлення #{order_id} надіслано клієнту.")
    except Exception as exc:
        await message.answer(f"⚠️ Код не доставлено клієнту: {esc(str(exc))}")


@dp.callback_query(F.data.startswith("num:done:"))
async def number_done(call: CallbackQuery):
    order_id = int(call.data.rsplit(":", 1)[1])
    order = own_number_order(call, order_id, ("number_issued",))
    if not order:
        await call.answer("Замовлення вже завершено.", show_alert=True)
        return
    result = complete_item_order(order_id, ("number_issued",))
    if not result:
        await call.answer("Замовлення вже завершено.", show_alert=True)
        return
    order, bonus, referrer = result
    await call.answer("Дякуємо!")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await bot.send_message(
        call.from_user.id,
        f"✅ <b>Замовлення #{order_id} завершено!</b>\n\nДякуємо за покупку.",
        reply_markup=menu_button_kb(call.from_user.id),
    )
    await notify_admins(f"✅ Клієнт підтвердив вхід за замовленням #{order_id}. Замовлення завершено.")
    await notify_referral_bonus(referrer, bonus)
    await send_review_request(order)


# ---------------------------------------------------- admin: sections menu

ADMIN_SECTION_TITLES = {
    "prices": "💰 <b>Курси та ціни</b>\n\nТут усі курси й тарифи. У кнопках видно поточні значення.",
    "goods": "🛍 <b>Товари та послуги</b>\n\nДодавайте та редагуйте те, що бачать клієнти в боті.",
    "orders": "📦 <b>Замовлення та квитанції</b>\n\nПідтвердження оплат, видача товарів, виводи й звернення.",
    "users": "👥 <b>Користувачі та акції</b>\n\nКлієнти, баланси, розіграші та розсилки.",
    "pay": "💳 <b>Оплата</b>\n\nРеквізити карток і платіжні сервіси.",
    "reviews": "⭐ <b>Відгуки</b>\n\nНалаштування каналу й модерація відгуків.",
    "content": "🎨 <b>Оформлення та контент</b>\n\nБаннери, кнопки, контакт підтримки, обов’язкові підписки.",
}


def admin_section_kb(section):
    def count(kind):
        return db.execute(
            "SELECT COUNT(*) c FROM catalog_items WHERE kind=?", (kind,)
        ).fetchone()["c"]

    sections = {
        "prices": [
            (f"Курс Stars · {float_setting('stars_rate'):g} грн", EMOJI_POOL[0], "success", "adm:stars_rate"),
            (f"Gram — курс продажу · {float_setting('ton_rate'):g} грн", EMOJI_POOL[2], "success", "adm:ton_rate"),
            (f"Gram — курс купівлі · {float_setting('ton_buy_rate'):g} грн", EMOJI_POOL[2], "success", "adm:ton_buy_rate"),
            (f"Курс Gram для оплати · {float_setting('ton_payment_rate'):g} грн", EMOJI_POOL[2], "primary", "adm:ton_payment_rate"),
            (f"Курс USDT · {float_setting('usdt_rate'):g} грн", EMOJI_POOL[2], "primary", "adm:usdt_rate"),
            ("Ціни Telegram Premium", MAIN_EMOJI["premium"], "primary", "adm:premium"),
            (f"Реферальна ставка · {referral_percent():g}%", EMOJI_POOL[16], "primary", "adm:referral_percent"),
            (f"Комісія передачі NFT · {nft_fee():g} грн", EMOJI_POOL[11], "primary", "adm:setnum:nft_fee"),
            (f"Повернення NFT продавцю · {nft_return_fee():g} грн", EMOJI_POOL[11], "primary", "adm:setnum:nft_return_fee"),
        ],
        "goods": [
            ("Лоти NFT маркету", EMOJI_POOL[11], "success", "adm:listings"),
            (f"NFT від адміна · {count('nft')} шт.", EMOJI_POOL[11], "success", "adm:items:nft"),
            (f"ТГ акаунти (номери) · {count('tg_number')} шт.", EMOJI_POOL[3], "success", "adm:items:tg_number"),
            (f"Послуги кодера · {count('coder')} шт.", EMOJI_POOL[27], "success", "adm:items:coder"),
            (
                "ТГ акаунти: " + ("видача через підтримку" if setting("tg_account_mode") != "bot" else "номер і код у боті"),
                EMOJI_POOL[3], "primary", "adm:tgmode",
            ),
            ("Telegram Premium — ціни", MAIN_EMOJI["premium"], "primary", "adm:premium"),
        ],
        "orders": [
            ("Підтвердження оплат", EMOJI_POOL[16], "primary", "adm:orders"),
            ("Квитанції", EMOJI_POOL[5], "primary", "adm:receipts"),
            ("Заявки на реферальний вивід", MAIN_EMOJI["withdraw_stars"], "primary", "adm:referral_withdrawals"),
            ("Звернення в підтримку", MAIN_EMOJI["support"], "primary", "adm:support_queue"),
        ],
        "users": [
            ("Користувачі", EMOJI_POOL[3], "primary", "adm:users"),
            ("Баланс Stars", MAIN_EMOJI["buy_stars"], "primary", "adm:balance"),
            ("Розіграш", EMOJI_POOL[16], "success", "adm:raffle"),
            ("Розсилка", EMOJI_POOL[16], "primary", "adm:broadcast"),
        ],
        "pay": [
            ("Реквізити карток", EMOJI_POOL[3], "success", "adm:bank_details"),
            ("Платіжні сервіси", EMOJI_POOL[2], "success", "adm:payment_settings"),
        ],
        "reviews": [
            ("Налаштування відгуків", MAIN_EMOJI["reviews"], "primary", "adm:reviews"),
            ("Модерація відгуків", MAIN_EMOJI["reviews"], "success", "adm:reviews:queue"),
        ],
        "content": [
            ("Оформлення бота", EMOJI_POOL[27], "primary", "adm:ui"),
            (f"Контакт підтримки · {setting('support')}", MAIN_EMOJI["support"], "success", "adm:support"),
            ("Обов’язкові підписки", EMOJI_POOL[16], "primary", "adm:required_channels"),
        ],
    }
    b = InlineKeyboardBuilder()
    for text, emoji, style, data in sections[section]:
        b.row(kb_button(text, emoji_id=emoji, style=style, callback_data=data))
    b.row(back_inline("admin:back"))
    return b.as_markup()


@dp.callback_query(F.data.startswith("adm:sec:"))
async def adm_section(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    section = call.data.rsplit(":", 1)[1]
    if section not in ADMIN_SECTION_TITLES:
        await call.answer()
        return
    await call.answer()
    await state.clear()
    try:
        await call.message.edit_text(ADMIN_SECTION_TITLES[section], reply_markup=admin_section_kb(section))
    except Exception:
        await call.message.answer(ADMIN_SECTION_TITLES[section], reply_markup=admin_section_kb(section))


# ----------------------------------------------------- admin: Gram buy rate

@dp.callback_query(F.data == "adm:ton_buy_rate")
async def adm_ton_buy_rate(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Form.ton_buy_rate)
    await call.message.answer(
        f"💎 Поточний курс <b>купівлі</b> Gram у клієнтів: <b>{float_setting('ton_buy_rate'):g} грн</b>\n"
        "За цим курсом клієнт <b>продає</b> вам Gram.\nВведіть новий курс:",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.ton_buy_rate)
async def set_ton_buy_rate(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    try:
        value = float((message.text or "").replace(",", "."))
        if not math.isfinite(value) or value <= 0:
            raise ValueError
    except ValueError:
        await message.answer("❌ Введіть коректне додатне число.")
        return
    set_setting("ton_buy_rate", value)
    await state.clear()
    await message.answer(
        f"{pe(EMOJI_POOL[5], '✅')} Курс купівлі Gram оновлено: <b>{value:g} грн</b>",
        reply_markup=admin_section_kb("prices"),
    )


# --------------------------------------------- admin: catalog item editing

ITEM_ADD_PROMPTS = {
    "nft": (
        "🎁 <b>Новий NFT</b>\n\nНадішліть одним повідомленням <b>преміум-емодзі + назву</b> NFT.\n"
        "Наприклад: 🎩 Plush Pepe"
    ),
    "tg_number": (
        "📱 <b>Новий ТГ акаунт</b>\n\nНадішліть прапор, код і країну.\n"
        "Наприклад: 🇺🇸 +1 США\nДалі бот спитає ціну, кількість і опис."
    ),
    "coder": "💻 <b>Нова послуга кодера</b>\n\nНадішліть назву послуги.",
}


def strip_custom_emoji_entities(text, entities):
    """Remove premium-emoji characters from text (entity offsets are UTF-16)."""
    raw = (text or "").encode("utf-16-le")
    spans = sorted(
        (e.offset * 2, (e.offset + e.length) * 2)
        for e in (entities or [])
        if e.type == "custom_emoji"
    )
    out = bytearray()
    position = 0
    for start, end in spans:
        out += raw[position:start]
        position = end
    out += raw[position:]
    return out.decode("utf-16-le").strip()


def admin_items_kb(kind):
    b = InlineKeyboardBuilder()
    b.row(kb_button("➕ Додати", callback_data=f"item:add:{kind}"))
    for item in catalog_items(kind, only_active=False):
        mark = "✅" if item["active"] else "⏸"
        stock = f" · {item['stock']} шт." if kind == "tg_number" and item["stock"] is not None else ""
        b.row(kb_button(
            f"{mark} {item['title']} — {item['price']:g} грн{stock}",
            emoji_id=item["emoji_id"] or None,
            callback_data=f"item:edit:{item['id']}",
        ))
    b.row(back_inline("adm:sec:goods"))
    return b.as_markup()


def admin_item_kb(item):
    b = InlineKeyboardBuilder()
    b.row(kb_button("✏️ Змінити ціну", callback_data=f"item:price:{item['id']}"))
    if item["kind"] == "tg_number":
        b.row(kb_button("📦 Змінити кількість", callback_data=f"item:stock:{item['id']}"))
    b.row(kb_button(
        "⏸ Сховати з каталогу" if item["active"] else "▶️ Показувати в каталозі",
        callback_data=f"item:toggle:{item['id']}",
    ))
    b.row(kb_button("🗑 Видалити", callback_data=f"item:del:{item['id']}"))
    b.row(back_inline(f"adm:items:{item['kind']}"))
    return b.as_markup()


async def show_admin_items(call_or_message, kind, edit=False):
    meta = ITEM_KINDS[kind]
    text = (
        f"{meta['icon']} <b>{meta['title']}</b>\n\n"
        "Натисніть позицію, щоб змінити ціну, сховати чи видалити її."
    )
    target = call_or_message.message if hasattr(call_or_message, "message") else call_or_message
    if edit:
        try:
            await target.edit_text(text, reply_markup=admin_items_kb(kind))
            return
        except Exception:
            pass
    await target.answer(text, reply_markup=admin_items_kb(kind))


@dp.callback_query(F.data.startswith("adm:items:"))
async def adm_items(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    kind = call.data.rsplit(":", 1)[1]
    if kind not in ITEM_KINDS:
        await call.answer()
        return
    await call.answer()
    await state.clear()
    await show_admin_items(call, kind, edit=True)


@dp.callback_query(F.data.startswith("item:add:"))
async def item_add_start(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    kind = call.data.rsplit(":", 1)[1]
    if kind not in ITEM_KINDS:
        await call.answer()
        return
    await call.answer()
    await state.set_state(Form.item_title)
    await state.update_data(item_kind=kind)
    await call.message.answer(ITEM_ADD_PROMPTS[kind], reply_markup=cancel_kb())


@dp.message(Form.item_title)
async def item_title_entered(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    data = await state.get_data()
    kind = data.get("item_kind")
    if kind not in ITEM_KINDS or not message.text:
        await message.answer("❌ Надішліть текстове повідомлення.")
        return
    emoji_id = custom_emoji_id_from_message(message) if kind == "nft" else None
    title = strip_custom_emoji_entities(message.text, message.entities) if emoji_id else message.text.strip()
    if not title or len(title) > 60:
        await message.answer("❌ Назва має містити від 1 до 60 символів.")
        return
    await state.update_data(item_title=title, item_emoji=emoji_id or "")
    await state.set_state(Form.item_price)
    await message.answer(
        f"✅ Назва: <b>{esc(title)}</b>\n\n💰 Тепер надішліть ціну в гривнях (наприклад 250 або 99.50).",
        reply_markup=cancel_kb(),
    )


def save_catalog_item(data, description=""):
    cursor = db.execute(
        """INSERT INTO catalog_items(kind,title,description,price,emoji_id,active,created_at,stock)
           VALUES(?,?,?,?,?,1,?,?)""",
        (
            data["item_kind"], data["item_title"], description, float(data["item_price"]),
            data.get("item_emoji", ""), now(), data.get("item_stock"),
        ),
    )
    db.commit()
    return cursor.lastrowid


@dp.message(Form.item_price)
async def item_price_entered(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    price = parse_positive_number(message.text)
    if price is None:
        await message.answer("❌ Ціна має бути додатним числом.")
        return
    await state.update_data(item_price=price)
    data = await state.get_data()
    if data["item_kind"] == "tg_number":
        await state.set_state(Form.item_stock)
        await message.answer(
            "📦 Скільки таких акаунтів у наявності? Надішліть число.\n"
            "Щоб не обмежувати кількість, надішліть «-».",
            reply_markup=cancel_kb(),
        )
        return
    if data["item_kind"] == "coder":
        await state.set_state(Form.item_desc)
        await message.answer(
            "📝 Надішліть короткий опис послуги або «-», щоб пропустити.",
            reply_markup=cancel_kb(),
        )
        return
    save_catalog_item(data)
    await state.clear()
    await message.answer(
        f"✅ Додано: <b>{esc(data['item_title'])}</b> — {price:g} грн",
        reply_markup=admin_items_kb(data["item_kind"]),
    )


@dp.message(Form.item_stock)
async def item_stock_entered(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    text = (message.text or "").strip()
    if text == "-":
        stock = None
    elif text.isdigit():
        stock = int(text)
    else:
        await message.answer("❌ Надішліть ціле число або «-».")
        return
    await state.update_data(item_stock=stock)
    await state.set_state(Form.item_desc)
    await message.answer(
        "📝 Надішліть опис (що входить в акаунт: 2FA, сесія тощо) або «-», щоб пропустити.",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.item_desc)
async def item_desc_entered(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    text = (message.text or "").strip()
    description = "" if text == "-" else text[:500]
    data = await state.get_data()
    save_catalog_item(data, description)
    await state.clear()
    await message.answer(
        f"✅ Додано: <b>{esc(data['item_title'])}</b> — {float(data['item_price']):g} грн",
        reply_markup=admin_items_kb(data["item_kind"]),
    )


@dp.callback_query(F.data.startswith("item:stock:"))
async def item_stock_start(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    item = catalog_item_or_none(call)
    if not item:
        await call.answer("Позицію не знайдено.", show_alert=True)
        return
    await call.answer()
    await state.set_state(Form.item_new_stock)
    await state.update_data(stock_item=item["id"])
    current = "без ліміту" if item["stock"] is None else f"{item['stock']} шт."
    await call.message.answer(
        f"📦 <b>{esc(item['title'])}</b>\nЗараз у наявності: <b>{current}</b>\n\n"
        "Надішліть нову кількість або «-» для необмеженої.",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.item_new_stock)
async def item_new_stock_entered(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    text = (message.text or "").strip()
    if text == "-":
        stock = None
    elif text.isdigit():
        stock = int(text)
    else:
        await message.answer("❌ Надішліть ціле число або «-».")
        return
    data = await state.get_data()
    db.execute("UPDATE catalog_items SET stock=? WHERE id=?", (stock, data.get("stock_item")))
    db.commit()
    await state.clear()
    item = db.execute("SELECT * FROM catalog_items WHERE id=?", (data.get("stock_item"),)).fetchone()
    await message.answer(
        "✅ Кількість оновлено.",
        reply_markup=admin_item_kb(item) if item else None,
    )


def catalog_item_or_none(call: CallbackQuery):
    return db.execute(
        "SELECT * FROM catalog_items WHERE id=?",
        (int(call.data.rsplit(":", 1)[1]),),
    ).fetchone()


@dp.callback_query(F.data.startswith("item:edit:"))
async def item_edit(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    item = catalog_item_or_none(call)
    if not item:
        await call.answer("Позицію не знайдено.", show_alert=True)
        return
    await call.answer()
    await state.clear()
    meta = ITEM_KINDS[item["kind"]]
    description = f"\n📝 {esc(item['description'])}" if item["description"] else ""
    text = (
        f"{meta['icon']} <b>{esc(item['title'])}</b>{description}\n"
        f"💰 Ціна: <b>{item['price']:g} грн</b>\n"
        + (
            f"📦 Наявність: <b>{'без ліміту' if item['stock'] is None else str(item['stock']) + ' шт.'}</b>\n"
            if item["kind"] == "tg_number" else ""
        )
        + f"👁 Статус: {'показується' if item['active'] else 'схована'}"
    )
    try:
        await call.message.edit_text(text, reply_markup=admin_item_kb(item))
    except Exception:
        await call.message.answer(text, reply_markup=admin_item_kb(item))


@dp.callback_query(F.data.startswith("item:toggle:"))
async def item_toggle(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    item = catalog_item_or_none(call)
    if not item:
        await call.answer("Позицію не знайдено.", show_alert=True)
        return
    db.execute("UPDATE catalog_items SET active=? WHERE id=?", (0 if item["active"] else 1, item["id"]))
    db.commit()
    await call.answer("Збережено.")
    item = db.execute("SELECT * FROM catalog_items WHERE id=?", (item["id"],)).fetchone()
    try:
        await call.message.edit_reply_markup(reply_markup=admin_item_kb(item))
    except Exception:
        pass


@dp.callback_query(F.data.startswith("item:price:"))
async def item_price_start(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    item = catalog_item_or_none(call)
    if not item:
        await call.answer("Позицію не знайдено.", show_alert=True)
        return
    await call.answer()
    await state.set_state(Form.item_new_price)
    await state.update_data(price_item=item["id"])
    await call.message.answer(
        f"💰 <b>{esc(item['title'])}</b>\nПоточна ціна: <b>{item['price']:g} грн</b>\n\nНадішліть нову ціну:",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.item_new_price)
async def item_new_price_entered(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    try:
        price = float((message.text or "").strip().replace(",", "."))
        if not math.isfinite(price) or price <= 0:
            raise ValueError
    except ValueError:
        await message.answer("❌ Ціна має бути додатним числом.")
        return
    data = await state.get_data()
    db.execute("UPDATE catalog_items SET price=? WHERE id=?", (price, data.get("price_item")))
    db.commit()
    await state.clear()
    item = db.execute("SELECT * FROM catalog_items WHERE id=?", (data.get("price_item"),)).fetchone()
    await message.answer(
        f"✅ Ціну оновлено: <b>{price:g} грн</b>",
        reply_markup=admin_item_kb(item) if item else None,
    )


@dp.callback_query(F.data.startswith("item:del:"))
async def item_delete_confirm(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    item = catalog_item_or_none(call)
    if not item:
        await call.answer("Позицію не знайдено.", show_alert=True)
        return
    await call.answer()
    b = InlineKeyboardBuilder()
    b.row(kb_button("Так, видалити", emoji_id=EMOJI_POOL[3], style="danger", callback_data=f"item:delok:{item['id']}"))
    b.row(back_inline(f"item:edit:{item['id']}"))
    await call.message.answer(
        f"🗑 Видалити <b>{esc(item['title'])}</b>? Минулі замовлення збережуться.",
        reply_markup=b.as_markup(),
    )


@dp.callback_query(F.data.startswith("item:delok:"))
async def item_delete(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    item = catalog_item_or_none(call)
    if not item:
        await call.answer("Вже видалено.", show_alert=True)
        return
    db.execute("DELETE FROM catalog_items WHERE id=?", (item["id"],))
    db.commit()
    await call.answer("Видалено.")
    await call.message.answer(
        f"🗑 Видалено: <b>{esc(item['title'])}</b>",
        reply_markup=admin_items_kb(item["kind"]),
    )




# ----------------------------------------- admin: fees, listings, TG mode

SETNUM_TITLES = {
    "nft_fee": "Комісія за передачу NFT (додається покупцю маркету)",
    "nft_return_fee": "Вартість повернення NFT продавцю при знятті з продажу",
}


@dp.callback_query(F.data.startswith("adm:setnum:"))
async def adm_setnum(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    key = call.data.rsplit(":", 1)[1]
    if key not in SETNUM_TITLES:
        await call.answer()
        return
    await call.answer()
    await state.set_state(Form.setting_number)
    await state.update_data(setnum_key=key)
    await call.message.answer(
        f"💸 <b>{SETNUM_TITLES[key]}</b>\nПоточне значення: <b>{float_setting(key):g} грн</b>\n\nВведіть нове значення:",
        reply_markup=cancel_kb(),
    )


@dp.message(Form.setting_number)
async def adm_setnum_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    data = await state.get_data()
    key = data.get("setnum_key")
    try:
        value = float((message.text or "").strip().replace(",", "."))
        if not math.isfinite(value) or value < 0:
            raise ValueError
    except ValueError:
        await message.answer("❌ Введіть число (0 або більше).")
        return
    if key not in SETNUM_TITLES:
        await state.clear()
        return
    set_setting(key, value)
    await state.clear()
    await message.answer(f"✅ Збережено: <b>{value:g} грн</b>", reply_markup=admin_section_kb("prices"))


@dp.callback_query(F.data == "adm:tgmode")
async def adm_tgmode(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    new_mode = "bot" if setting("tg_account_mode") != "bot" else "support"
    set_setting("tg_account_mode", new_mode)
    await call.answer(
        "Тепер номер і код видаються в боті." if new_mode == "bot" else "Тепер клієнт пише в підтримку.",
        show_alert=True,
    )
    try:
        await call.message.edit_reply_markup(reply_markup=admin_section_kb("goods"))
    except Exception:
        pass


def admin_listing_kb(listing):
    b = InlineKeyboardBuilder()
    if listing["status"] in ("awaiting_transfer", "transfer_claimed"):
        b.row(kb_button("Підтвердити отримання", callback_data=f"nftl:confirm:{listing['id']}"))
        b.row(kb_button("Відхилити: NFT не отримано", callback_data=f"nftl:reject:{listing['id']}"))
    elif listing["status"] == "active":
        b.row(kb_button("Зняти з маркету", callback_data=f"nftl:admdel:{listing['id']}"))
    elif listing["status"] == "return_requested":
        b.row(kb_button("NFT повернуто продавцю", callback_data=f"nftl:returned:{listing['id']}"))
    b.row(back_inline("adm:listings"))
    return b.as_markup()


@dp.callback_query(F.data == "adm:listings")
async def adm_listings(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    await call.answer()
    rows = db.execute(
        """SELECT * FROM nft_listings
           ORDER BY CASE status WHEN 'transfer_claimed' THEN 0 WHEN 'awaiting_transfer' THEN 1
                    WHEN 'return_requested' THEN 2 WHEN 'active' THEN 3 ELSE 4 END, id DESC
           LIMIT 30"""
    ).fetchall()
    b = InlineKeyboardBuilder()
    for listing in rows:
        b.row(kb_button(
            f"#{listing['id']} · {NFT_LISTING_STATUS.get(listing['status'], listing['status'])} · {listing['price_uah']:g} грн",
            callback_data=f"nftl:adm:{listing['id']}",
        ))
    b.row(back_inline("adm:sec:goods"))
    await call.message.answer(
        "🎁 <b>Лоти NFT маркету</b>\n\nНатисніть лот, щоб побачити деталі та дії."
        + ("" if rows else "\n\nЛотів поки немає."),
        reply_markup=b.as_markup(),
    )


@dp.callback_query(F.data.startswith("nftl:adm:"))
async def adm_listing_detail(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    listing = get_listing(int(call.data.rsplit(":", 1)[1]))
    if not listing:
        await call.answer("Лот не знайдено.", show_alert=True)
        return
    await call.answer()
    await call.message.answer(
        listing_staff_text(listing, f"🎁 <b>Лот #{listing['id']}</b> · {NFT_LISTING_STATUS.get(listing['status'], listing['status'])}"),
        reply_markup=admin_listing_kb(listing),
    )


@dp.callback_query(F.data.startswith("nftl:reject:"))
async def nft_listing_reject(call: CallbackQuery):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    listing_id = int(call.data.rsplit(":", 1)[1])
    cursor = db.execute(
        "UPDATE nft_listings SET status='awaiting_transfer' WHERE id=? AND status IN ('transfer_claimed','awaiting_transfer')",
        (listing_id,),
    )
    db.commit()
    if cursor.rowcount != 1:
        await call.answer("Лот вже оброблено.", show_alert=True)
        return
    await call.answer("Відхилено.")
    listing = get_listing(listing_id)
    await call.message.answer(f"❌ Лот #{listing_id}: передачу не підтверджено, продавця повідомлено.")
    try:
        await user_send(
            listing["seller_id"],
            f"❌ <b>Лот #{listing_id}:</b> ми не знайшли ваш NFT.\n\n"
            f"Передайте його на {esc(support_handle())} і натисніть «Я передав NFT» ще раз.",
            reply_markup=listing_action_kb(listing),
        )
    except Exception as exc:
        print(f"Unable to notify seller {listing['seller_id']}: {exc}", flush=True)


@dp.callback_query(F.data.startswith("nftl:admdel:"))
async def nft_listing_admin_delist(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    listing_id = int(call.data.rsplit(":", 1)[1])
    cursor = db.execute(
        "UPDATE nft_listings SET status='return_requested' WHERE id=? AND status='active'",
        (listing_id,),
    )
    db.commit()
    if cursor.rowcount != 1:
        await call.answer("Лот вже не активний.", show_alert=True)
        return
    await call.answer("Знято з маркету.")
    listing = get_listing(listing_id)
    await call.message.answer(
        f"🚫 Лот #{listing_id} знято з маркету. Поверніть NFT продавцю й натисніть кнопку нижче.",
        reply_markup=admin_listing_kb(listing),
    )
    try:
        await user_send(
            listing["seller_id"],
            f"↩️ <b>Лот #{listing_id}</b> знято з маркету адміністратором. NFT буде повернено вам.",
            reply_markup=menu_button_kb(),
        )
    except Exception as exc:
        print(f"Unable to notify seller {listing['seller_id']}: {exc}", flush=True)


@dp.callback_query(F.data.startswith("nftl:returned:"))
async def nft_listing_returned(call: CallbackQuery):
    if not is_staff(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    listing_id = int(call.data.rsplit(":", 1)[1])
    cursor = db.execute(
        "UPDATE nft_listings SET status='returned' WHERE id=? AND status='return_requested'",
        (listing_id,),
    )
    db.commit()
    if cursor.rowcount != 1:
        await call.answer("Лот вже закрито.", show_alert=True)
        return
    await call.answer("Готово.")
    listing = get_listing(listing_id)
    await call.message.answer(f"✅ Лот #{listing_id} закрито: NFT повернуто.")
    try:
        await user_send(
            listing["seller_id"],
            f"✅ <b>Ваш NFT повернено!</b>\n\n🎁 Лот #{listing_id} закрито.",
            reply_markup=menu_button_kb(),
        )
    except Exception as exc:
        print(f"Unable to notify seller {listing['seller_id']}: {exc}", flush=True)


async def collect_review_message(message: Message):
    review = db.execute(
        """SELECT * FROM customer_reviews
           WHERE user_id=? AND status IN ('waiting_rating','waiting_comment')
           ORDER BY created_at,order_id LIMIT 1""",
        (message.from_user.id,),
    ).fetchone()
    if not review:
        return

    image_file_id = None
    screenshot_type = None
    if message.photo:
        image_file_id = message.photo[-1].file_id
        screenshot_type = "photo"
    elif (
        message.document
        and (message.document.mime_type or "").lower().startswith("image/")
    ):
        image_file_id = message.document.file_id
        screenshot_type = "document"

    comment = (message.text or message.caption or "").strip()
    if image_file_id and not comment:
        await bot.send_message(
            message.from_user.id,
            review_text(
                message.from_user.id,
                "Додайте коментар у підпис до фото й надішліть усе одним повідомленням.",
                "Добавьте комментарий в подпись к фото и отправьте всё одним сообщением.",
                "Add your comment as the photo caption and send everything as one message.",
            ),
        )
        if review["status"] == "waiting_rating":
            await bot.send_message(
                message.from_user.id,
                review_rating_prompt(message.from_user.id),
                reply_markup=review_rating_kb(
                    review["order_id"],
                    message.from_user.id,
                ),
            )
        else:
            await bot.send_message(
                message.from_user.id,
                review_comment_prompt(message.from_user.id),
            )
        return
    if not comment and not image_file_id:
        await bot.send_message(
            message.from_user.id,
            (
                review_rating_prompt(message.from_user.id)
                if review["status"] == "waiting_rating"
                else review_comment_prompt(message.from_user.id)
            ),
            reply_markup=(
                review_rating_kb(review["order_id"], message.from_user.id)
                if review["status"] == "waiting_rating" else None
            ),
        )
        return
    if not image_file_id and not review["screenshot_file_id"]:
        await bot.send_message(
            message.from_user.id,
            review_text(
                message.from_user.id,
                "📸 Фото обов’язкове! Надішліть фото або скриншот покупки з коментарем у підписі одним повідомленням.",
                "📸 Фото обязательно! Отправьте фото или скриншот покупки с комментарием в подписи одним сообщением.",
                "📸 A photo is required! Send a photo or screenshot of your purchase with the comment in the caption, in one message.",
            ),
        )
        return
    if len(comment) > 500:
        await bot.send_message(
            message.from_user.id,
            review_text(
                message.from_user.id,
                "Скоротіть коментар до 500 символів.",
                "Сократите комментарий до 500 символов.",
                "Please shorten the comment to 500 characters.",
            ),
        )
        return
    next_status = (
        "pending_moderation" if review["rating"] is not None else "waiting_rating"
    )
    cursor = db.execute(
        """UPDATE customer_reviews
           SET screenshot_file_id=COALESCE(?,screenshot_file_id),
               screenshot_type=COALESCE(?,screenshot_type),
               comment=?,comment_html=?,status=?
           WHERE order_id=? AND user_id=?
             AND status IN ('waiting_rating','waiting_comment')""",
        (
            image_file_id,
            screenshot_type,
            comment,
            message_html(message).strip() or esc(comment),
            next_status,
            review["order_id"],
            message.from_user.id,
        ),
    )
    db.commit()
    if cursor.rowcount == 1:
        if next_status == "pending_moderation":
            await send_review_moderation_notice(review["order_id"])
            await notify_review_submitted(message.from_user.id)
            await send_pending_review_prompt(message.from_user.id)
        else:
            await bot.send_message(
                message.from_user.id,
                review_rating_prompt(message.from_user.id),
                reply_markup=review_rating_kb(
                    review["order_id"],
                    message.from_user.id,
                ),
            )


@dp.message()
async def fallback(message: Message, state: FSMContext):
    ensure_user(message.from_user)
    # Handler filters for the built-in labels are created at startup. This
    # fallback keeps newly edited button labels live immediately, without
    # requiring a restart after an administrator changes a label.
    dynamic_key = menu_key_from_text(message.text, user_language(message.from_user.id))
    if dynamic_key:
        handlers = {
            "buy_stars": buy_stars,
            "buy_ton": ton_menu,
            "premium": premium_menu,
            "withdraw": withdraw,
            "sell": sell_stars,
            "profile": profile,
            "referrals": referrals,
            "calculator": calculator,
            "reviews": reviews,
            "support": support,
        }
        handler = handlers.get(dynamic_key)
        if handler:
            if dynamic_key in {"buy_ton", "withdraw", "calculator", "support"}:
                await handler(message, state)
            else:
                await handler(message)
            return
    if message.from_user.id in ADMIN_IDS:
        pending_key = f"pending_bank:{message.from_user.id}"
        method = setting(pending_key)
        if method and message.text:
            value = message.text.strip()
            if len(value) < 3:
                await message.answer("❌ Вкажіть коректні реквізити одним повідомленням.")
                return
            set_setting(f"bank_{method}", value)
            delete_setting(pending_key)
            await state.clear()
            await message.answer(
                "✅ Реквізити збережено. Вони вже використовуються в нових замовленнях.",
                reply_markup=admin_menu_kb(),
            )
            return
    await message.answer(
        "🤔 Не вдалося розпізнати команду. Оберіть потрібний розділ у меню.",
        reply_markup=menu_button_kb(message.from_user.id),
    )



# ------------------------------------------------ Spanix Bonus: referral verification, free dice spins and shop rewards

# Each verified group of 10 real referrals earns one free spin and a fixed loyalty reward.
# The die result is cosmetic only; it never changes the value of the reward.
DICE_REWARD_POINTS = 10
BONUS_POINTS_PER_UAH = 100  # Internal loyalty points; never cashable or withdrawable.


def spanix_bonus_balance(uid):
    row = db.execute("SELECT balance FROM spanix_bonus_balances WHERE user_id=?", (int(uid),)).fetchone()
    return int(row["balance"] or 0) if row else 0


def spanix_referrals(uid):
    return db.execute(
        "SELECT id,username,first_name,registered_at FROM users WHERE referrer_id=? ORDER BY registered_at,id",
        (int(uid),),
    ).fetchall()


def spanix_dice_state(uid):
    refs = spanix_referrals(uid)
    reserved = db.execute(
        "SELECT COALESCE(SUM(referrals_count),0) n FROM spanix_dice_claims WHERE user_id=? AND status IN ('pending','approved')",
        (int(uid),),
    ).fetchone()["n"]
    pending = db.execute(
        "SELECT id FROM spanix_dice_claims WHERE user_id=? AND status='pending' ORDER BY id DESC LIMIT 1",
        (int(uid),),
    ).fetchone()
    spins = db.execute(
        "SELECT COUNT(*) n FROM spanix_dice_spins WHERE user_id=? AND status='available'",
        (int(uid),),
    ).fetchone()["n"]
    history = db.execute(
        "SELECT result,reward,created_at FROM spanix_dice_spins WHERE user_id=? AND status='used' ORDER BY id DESC LIMIT 8",
        (int(uid),),
    ).fetchall()
    return {
        "invited": len(refs),
        "eligible": max(0, len(refs) - int(reserved or 0)),
        "pending": bool(pending),
        "pending_id": int(pending["id"]) if pending else None,
        "spins": int(spins or 0),
        "unlimited_spins": is_admin(uid),
        "balance": spanix_bonus_balance(uid),
        "history": [{"result": int(x["result"] or 0), "reward": int(x["reward"] or 0), "date": str(x["created_at"] or "")[:16]} for x in history],
        "test_points": int((db.execute("SELECT points FROM spanix_dice_test_balances WHERE user_id=?", (int(uid),)).fetchone() or {"points": 0})["points"]) if is_admin(uid) else 0,
        "test_stars": int((db.execute("SELECT test_stars FROM spanix_dice_test_balances WHERE user_id=?", (int(uid),)).fetchone() or {"test_stars": 0})["test_stars"]) if is_admin(uid) else 0,
        "test_history": [{"face": int(x["face"]), "points": int(x["points_added"]), "date": str(x["created_at"] or "")[:16]} for x in db.execute("SELECT face,points_added,created_at FROM spanix_dice_test_history WHERE user_id=? ORDER BY id DESC LIMIT 8", (int(uid),)).fetchall()] if is_admin(uid) else [],
        "points_per_uah": BONUS_POINTS_PER_UAH,
    }


async def _mini_h_dice_state(request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    u = mini_check_init(body.get("init_data"))
    if not u:
        return _mini_err("Відкрийте застосунок через Telegram", 401)
    uid = int(u["id"])
    ensure_user(SimpleNamespace(id=uid, username=u.get("username"), first_name=u.get("first_name") or ""))
    if not _mini_bot_username["v"]:
        try:
            _mini_bot_username["v"] = (await bot.get_me()).username or ""
        except Exception:
            pass
    uname = mini_get("bot_user") or _mini_bot_username["v"]
    state = spanix_dice_state(uid)
    state["link"] = f"https://t.me/{uname}?start=ref_{uid}" if uname else ""
    items = db.execute(
        "SELECT id,kind,title,description,price,stock FROM catalog_items WHERE active=1 AND kind='bonus_stars' ORDER BY id"
    ).fetchall()
    state["shop"] = [{
        "id": int(x["id"]), "kind": x["kind"], "title": x["title"],
        "description": x["description"] or "",
        "stars": BONUS_STARS_PACKAGES.get(x["title"], {}).get("stars", 0),
        "points": BONUS_STARS_PACKAGES.get(x["title"], {}).get("points", 0),
        "stock": x["stock"],
    } for x in items if x["title"] in BONUS_STARS_PACKAGES and (x["stock"] is None or int(x["stock"] or 0) > 0)]
    return _web.json_response(state, headers={"Cache-Control": "no-store"})


async def _mini_h_dice_claim(request):
    try:
        body = await request.json()
    except Exception:
        return _mini_err("Некоректний запит")
    u = mini_check_init(body.get("init_data"))
    if not u:
        return _mini_err("Відкрийте застосунок через Telegram", 401)
    uid = int(u["id"])
    ensure_user(SimpleNamespace(id=uid, username=u.get("username"), first_name=u.get("first_name") or ""))
    refs = spanix_referrals(uid)
    state = spanix_dice_state(uid)
    if state["pending"]:
        return _mini_err("Твоя заявка вже очікує перевірки.")
    if state["eligible"] < 10:
        return _mini_err(f"Потрібно ще {10 - state['eligible']} запрошених друзів.")
    used_ids = set()
    for claim_row in db.execute(
        "SELECT referral_ids FROM spanix_dice_claims WHERE user_id=? AND status IN ('pending','approved')",
        (uid,),
    ).fetchall():
        try:
            used_ids.update(int(x) for x in json.loads(claim_row["referral_ids"] or "[]"))
        except Exception:
            pass
    snapshot = [x for x in refs if int(x["id"]) not in used_ids][:10]
    if len(snapshot) < 10:
        return _mini_err("Потрібно ще запрошених друзів, які ще не були використані в заявці.")
    ref_ids = [int(x["id"]) for x in snapshot]
    cursor = db.execute(
        "INSERT INTO spanix_dice_claims(user_id,referrals_count,referral_ids,status,created_at) VALUES(?,10,?,'pending',?)",
        (uid, json.dumps(ref_ids), now()),
    )
    claim_id = cursor.lastrowid
    db.commit()
    usr = user_row(uid)
    details = []
    for x in snapshot:
        details.append(f"• {esc(x['first_name'] or 'Користувач')} · @{esc(x['username'] or 'без_username')} · <code>{x['id']}</code> · {esc(x['registered_at'] or '')}")
    kb = InlineKeyboardBuilder()
    kb.row(kb_button("✅ Підтвердити 1 прокрутку", callback_data=f"sdice:approve:{claim_id}"))
    kb.row(kb_button("❌ Відхилити заявку", callback_data=f"sdice:reject:{claim_id}"))
    await notify_admins(
        f"🎲 <b>Перевірка запрошень · заявка #{claim_id}</b>\n"
        f"Запрошувач: @{esc(usr['username'] or 'без_username')} · <code>{uid}</code>\n"
        f"Перевір 10 нових акаунтів перед підтвердженням:\n" + "\n".join(details),
        reply_markup=kb.as_markup(),
    )
    return _web.json_response({"ok": True, "pending": True, "claim_id": claim_id})


async def _mini_h_dice_spin(request):
    try:
        body = await request.json()
    except Exception:
        return _mini_err("Некоректний запит")
    u = mini_check_init(body.get("init_data"))
    if not u:
        return _mini_err("Відкрийте застосунок через Telegram", 401)
    uid = int(u["id"])
    # Admin-only sandbox: random face + fixed test points; never changes real balances.
    if is_admin(uid):
        face = secrets.randbelow(6) + 1
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute("INSERT INTO spanix_dice_test_balances(user_id,points,test_stars,updated_at) VALUES(?,10,0,?) ON CONFLICT(user_id) DO UPDATE SET points=points+10,updated_at=excluded.updated_at", (uid, now()))
            db.execute("INSERT INTO spanix_dice_test_history(user_id,face,points_added,created_at) VALUES(?,?,10,?)", (uid, face, now()))
            db.commit()
        except Exception:
            db.rollback()
            raise
        row = db.execute("SELECT points,test_stars FROM spanix_dice_test_balances WHERE user_id=?", (uid,)).fetchone()
        return _web.json_response({"ok": True, "result": face, "reward": 10, "test_points": int(row["points"]), "test_stars": int(row["test_stars"]), "test_spin": True})
    if is_admin(uid):
        return _web.json_response({"ok": True, "result": 0, "reward": 0, "balance": spanix_bonus_balance(uid), "test_spin": True})
    db.execute("BEGIN IMMEDIATE")
    try:
        spin = db.execute(
            "SELECT id FROM spanix_dice_spins WHERE user_id=? AND status='available' ORDER BY id LIMIT 1",
            (uid,),
        ).fetchone()
        if not spin:
            db.rollback()
            return _mini_err("Немає доступних прокруток. Запроси 10 друзів і надішли заявку на перевірку.")
        result = 0  # Fixed loyalty reward; the die face never changes its value.
        reward = DICE_REWARD_POINTS
        cur = db.execute(
            "UPDATE spanix_dice_spins SET status='used',result=?,reward=?,used_at=? WHERE id=? AND status='available'",
            (result, reward, now(), spin["id"]),
        )
        if cur.rowcount != 1:
            db.rollback()
            return _mini_err("Прокрутка вже використана. Онови сторінку.")
        db.execute(
            "INSERT INTO spanix_bonus_balances(user_id,balance,updated_at) VALUES(?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET balance=balance+excluded.balance,updated_at=excluded.updated_at",
            (uid, reward, now()),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return _web.json_response({"ok": True, "result": result, "reward": reward, "balance": spanix_bonus_balance(uid)})


async def _mini_h_dice_test_redeem(request):
    try:
        body = await request.json()
        u = mini_check_init(body.get("init_data"))
        if not u: return _mini_err("Відкрийте застосунок через Telegram", 401)
        uid = int(u["id"])
        if not is_admin(uid): return _mini_err("Тестовий обмін доступний лише адміну.", 403)
        packs = {"15": (50, 15), "50": (100, 50), "100": (200, 100)}
        pack = str(body.get("pack") or "")
        if pack not in packs: return _mini_err("Невідомий тестовий пакет.")
        cost, stars = packs[pack]
        db.execute("BEGIN IMMEDIATE")
        try:
            row = db.execute("SELECT points FROM spanix_dice_test_balances WHERE user_id=?", (uid,)).fetchone()
            balance = int(row["points"]) if row else 0
            if balance < cost:
                db.rollback()
                return _mini_err(f"Потрібно {cost} тестових балів, у тебе {balance}.")
            db.execute("UPDATE spanix_dice_test_balances SET points=points-?,test_stars=test_stars+?,updated_at=? WHERE user_id=? AND points>=?", (cost, stars, now(), uid, cost))
            db.commit()
        except Exception:
            db.rollback()
            raise
        row = db.execute("SELECT points,test_stars FROM spanix_dice_test_balances WHERE user_id=?", (uid,)).fetchone()
        return _web.json_response({"ok": True, "test_points": int(row["points"]), "test_stars": int(row["test_stars"])})
    except Exception:
        return _mini_err("Не вдалося виконати тестовий обмін.")


async def _mini_h_bonus_redeem(request):
    try:
        body = await request.json()
    except Exception:
        return _mini_err("Некоректний запит")
    u = mini_check_init(body.get("init_data"))
    if not u:
        return _mini_err("Відкрийте застосунок через Telegram", 401)
    uid = int(u["id"])
    try:
        item_id = int(body.get("item_id") or 0)
    except (TypeError, ValueError):
        return _mini_err("Некоректний товар")
    db.execute("BEGIN IMMEDIATE")
    try:
        item = db.execute(
            "SELECT * FROM catalog_items WHERE id=? AND active=1", (item_id,)
        ).fetchone()
        if not item or item["kind"] != "bonus_stars" or item["title"] not in BONUS_STARS_PACKAGES:
            db.rollback()
            return _mini_err("Пакет Stars більше недоступний.")
        if item["stock"] is not None and int(item["stock"] or 0) <= 0:
            db.rollback()
            return _mini_err("Товару немає в наявності.")
        points = BONUS_STARS_PACKAGES[item["title"]]["points"]
        balance = spanix_bonus_balance(uid)
        if balance < points:
            db.rollback()
            return _mini_err(f"Недостатньо бонусів. Потрібно {points}, у тебе {balance}.")
        db.execute(
            "UPDATE spanix_bonus_balances SET balance=balance-?,updated_at=? WHERE user_id=? AND balance>=?",
            (points, now(), uid, points),
        )
        if item["stock"] is not None:
            db.execute("UPDATE catalog_items SET stock=stock-1 WHERE id=? AND stock>0", (item_id,))
        cur = db.execute(
            "INSERT INTO spanix_bonus_redemptions(user_id,item_id,item_title,points,status,created_at) VALUES(?,?,?,?, 'pending',?)",
            (uid, item_id, item["title"], points, now()),
        )
        redemption_id = cur.lastrowid
        db.commit()
    except Exception:
        db.rollback()
        raise
    done_kb = InlineKeyboardBuilder()
    done_kb.row(kb_button("✅ Позначити як видане", style="success", callback_data=f"sbonus:done:{redemption_id}"))
    done_kb.row(kb_button("↩️ Скасувати й повернути бонуси", style="danger", callback_data=f"sbonus:refund:{redemption_id}"))
    await notify_admins(
        f"⭐ <b>Обмін бонусів на Telegram Stars · замовлення #{redemption_id}</b>\n"
        f"Пакет: <b>{esc(item['title'])}</b>\nКористувач: <code>{uid}</code>\n"
        f"Списано: <b>{points} бонусів</b>\nПотрібно нарахувати Stars вручну.",
        reply_markup=done_kb.as_markup(),
    )
    await user_send(uid, f"⭐ Запит на обмін бонусів на {BONUS_STARS_PACKAGES[item['title']]['stars']} Telegram Stars прийнято. Адміністратор перевірить і нарахує Stars.")
    return _web.json_response({"ok": True, "redemption_id": redemption_id, "balance": spanix_bonus_balance(uid)})


@dp.callback_query(F.data.startswith("sdice:"))
async def spanix_dice_admin_review(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    parts = call.data.split(":")
    if len(parts) != 3 or parts[1] not in {"approve", "reject"}:
        await call.answer("Некоректна дія.", show_alert=True)
        return
    try:
        claim_id = int(parts[2])
    except ValueError:
        await call.answer("Некоректна заявка.", show_alert=True)
        return
    db.execute("BEGIN IMMEDIATE")
    try:
        claim = db.execute("SELECT * FROM spanix_dice_claims WHERE id=?", (claim_id,)).fetchone()
        if not claim or claim["status"] != "pending":
            db.rollback()
            await call.answer("Заявку вже оброблено.", show_alert=True)
            return
        if parts[1] == "approve":
            cur = db.execute(
                "UPDATE spanix_dice_claims SET status='approved',reviewed_at=?,reviewed_by=? WHERE id=? AND status='pending'",
                (now(), call.from_user.id, claim_id),
            )
            if cur.rowcount != 1:
                db.rollback()
                await call.answer("Заявку вже оброблено.", show_alert=True)
                return
            db.execute("INSERT INTO spanix_dice_spins(user_id,status,created_at) VALUES(?,'available',?)",
                       (claim["user_id"], now()))
            message = "✅ Перевірку пройдено. Тобі нараховано 1 прокрутку кубика!"
            result = "Підтверджено"
        else:
            cur = db.execute(
                "UPDATE spanix_dice_claims SET status='rejected',reviewed_at=?,reviewed_by=? WHERE id=? AND status='pending'",
                (now(), call.from_user.id, claim_id),
            )
            if cur.rowcount != 1:
                db.rollback()
                await call.answer("Заявку вже оброблено.", show_alert=True)
                return
            message = "❌ Заявку на прокрутку відхилено після перевірки запрошень."
            result = "Відхилено"
        db.commit()
    except Exception:
        db.rollback()
        raise
    await call.answer(result)
    await user_send(claim["user_id"], message)
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await call.message.answer(f"Заявка #{claim_id}: {result.lower()}.")


@dp.callback_query(F.data.startswith("sbonus:done:"))
async def spanix_bonus_redemption_done(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    try:
        rid = int(call.data.rsplit(":", 1)[1])
    except ValueError:
        await call.answer("Некоректне замовлення.", show_alert=True)
        return
    row = db.execute("SELECT * FROM spanix_bonus_redemptions WHERE id=?", (rid,)).fetchone()
    if not row or row["status"] != "pending":
        await call.answer("Замовлення вже оброблено.", show_alert=True)
        return
    db.execute("UPDATE spanix_bonus_redemptions SET status='completed',processed_at=?,processed_by=? WHERE id=? AND status='pending'",
               (now(), call.from_user.id, rid))
    db.commit()
    await call.answer("Відмічено як видане.")
    await user_send(row["user_id"], f"✅ Telegram Stars за обмін бонусів нараховано: «{esc(row['item_title'])}». Замовлення #{rid} завершено.")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass



@dp.callback_query(F.data.startswith("sbonus:refund:"))
async def spanix_bonus_redemption_refund(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Немає доступу.", show_alert=True)
        return
    try:
        rid = int(call.data.rsplit(":", 1)[1])
    except ValueError:
        await call.answer("Некоректне замовлення.", show_alert=True)
        return
    db.execute("BEGIN IMMEDIATE")
    try:
        row = db.execute("SELECT * FROM spanix_bonus_redemptions WHERE id=?", (rid,)).fetchone()
        if not row or row["status"] != "pending":
            db.rollback()
            await call.answer("Замовлення вже оброблено.", show_alert=True)
            return
        cur = db.execute(
            "UPDATE spanix_bonus_redemptions SET status='refunded',processed_at=?,processed_by=? WHERE id=? AND status='pending'",
            (now(), call.from_user.id, rid),
        )
        if cur.rowcount != 1:
            db.rollback()
            await call.answer("Замовлення вже оброблено.", show_alert=True)
            return
        db.execute(
            "INSERT INTO spanix_bonus_balances(user_id,balance,updated_at) VALUES(?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET balance=balance+excluded.balance,updated_at=excluded.updated_at",
            (row["user_id"], int(row["points"]), now()),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    await call.answer("Бонуси повернено.")
    await user_send(row["user_id"], f"↩️ Замовлення #{rid} скасовано. {row['points']} бонусів повернено на твій баланс.")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await call.message.answer(f"Замовлення за бонуси #{rid}: скасовано, бонуси повернено.")



# ------------------------------------------------ Казино (краш, міни, плінко, кейси) — логіка в casino_core.py
import casino_core as casino
from aiogram.types import LabeledPrice, PreCheckoutQuery

casino.init_db(db)


async def _casino_h(request):
    try:
        body = await request.json()
    except Exception:
        return _mini_err("Некоректний запит")
    u = mini_check_init(body.get("init_data"))
    if not u:
        return _mini_err("Відкрийте застосунок через Telegram", 401)
    uid = int(u["id"])
    ensure_user(SimpleNamespace(id=uid, username=u.get("username"), first_name=u.get("first_name") or ""))
    action = request.match_info.get("action", "")
    try:
        if action == "admin":
            if not is_owner(uid):
                return _mini_err("Лише для власника.", 403)
            return _web.json_response(await _casino_admin(body, uid), headers={"Cache-Control": "no-store"})
        if action == "state":
            res = casino.public_state(db, uid)
        elif action == "crash_start":
            res = casino.crash_start(db, uid, body.get("bet"), body.get("auto"))
        elif action in ("crash_round", "crash_status"):
            res = casino.crash_round(db, uid)
        elif action == "crash_cashout":
            res = casino.crash_cashout(db, uid)
        elif action == "mines_start":
            res = casino.mines_start(db, uid, body.get("bet"), body.get("mines"))
        elif action == "mines_pick":
            res = casino.mines_pick(db, uid, body.get("idx"))
        elif action == "mines_cashout":
            res = casino.mines_cashout(db, uid)
        elif action == "plinko_drop":
            res = casino.plinko_drop(db, uid, body.get("bet"), body.get("rows"), str(body.get("risk") or ""))
        elif action == "case_open":
            res = casino.case_open(db, uid, body.get("case"))
        elif action in ("to_main", "from_main", "deposit"):
            return _mini_err("Поповнення і вивід — через розділи магазину (баланс єдиний)")
        elif action == "deposit_old":
            cfg = casino.get_cfg(db)
            if not cfg["enabled"]:
                return _mini_err("Казино тимчасово вимкнено")
            try:
                amount = int(body.get("amount"))
            except (TypeError, ValueError):
                return _mini_err("Введіть ціле число")
            if amount < cfg["min_deposit"] or amount > cfg["max_deposit"]:
                return _mini_err(f"Поповнення від {cfg['min_deposit']} до {cfg['max_deposit']} ⭐")
            link = await bot.create_invoice_link(
                title="Поповнення гри",
                description=f"Поповнення ігрового балансу на {amount} ⭐",
                payload=f"casino:{uid}:{secrets.token_hex(4)}",
                currency="XTR",
                prices=[LabeledPrice(label=f"{amount} ⭐", amount=amount)],
            )
            res = {"link": link}
        else:
            return _mini_err("Невідома дія", 404)
    except casino.CasinoError as exc:
        return _mini_err(str(exc))
    return _web.json_response(res, headers={"Cache-Control": "no-store"})


CASINO_SKIN_WAIT = {}   # uid власника -> до якого часу приймаємо стікери як скіни ракети
CASINO_SKIN_DIR = (Path(db_file).parent if DB_PATH != ":memory:" else PROJECT_DIR) / "casino_skins"


async def _casino_skin_file(sid):
    """Шлях до файлу скіна на диску (качає з Telegram, якщо ще немає). tgs -> lottie JSON."""
    import gzip
    row = casino.skin_get(db, sid)
    if not row:
        return None, None
    ext = {"tgs": "json", "webm": "webm", "webp": "webp"}[row["kind"]]
    CASINO_SKIN_DIR.mkdir(parents=True, exist_ok=True)
    path = CASINO_SKIN_DIR / f"{row['id']}.{ext}"
    if not path.exists():
        tmp = CASINO_SKIN_DIR / f"{row['id']}.tmp"
        await bot.download(row["file_id"], destination=str(tmp))
        data = tmp.read_bytes()
        tmp.unlink(missing_ok=True)
        if row["kind"] == "tgs":
            data = gzip.decompress(data)
        path.write_bytes(data)
    ctype = {"json": "application/json", "webm": "video/webm", "webp": "image/webp"}[ext]
    return path, ctype


async def _casino_skin_h(request):
    try:
        sid = int(request.match_info.get("sid", "0"))
        path, ctype = await _casino_skin_file(sid)
    except Exception:
        return _web.Response(status=404)
    if not path:
        return _web.Response(status=404)
    return _web.Response(body=path.read_bytes(), content_type=ctype,
                         headers={"Cache-Control": "public, max-age=86400"})


def _casino_skin_filter(message: Message):
    import time as _t
    return bool(message.sticker and message.from_user and message.chat.type == "private"
                and CASINO_SKIN_WAIT.get(message.from_user.id, 0) > _t.time())


async def casino_skin_sticker(message: Message):
    import time as _t
    st = message.sticker
    kind = "tgs" if st.is_animated else ("webm" if st.is_video else "webp")
    try:
        sid = casino.skin_add(db, st.file_id, st.file_unique_id, kind)
        await _casino_skin_file(sid)
    except casino.CasinoError as exc:
        await message.answer(f"⚠️ {exc}")
        return
    except Exception as exc:
        await message.answer(f"⚠️ Не вдалося завантажити стікер: {exc}")
        return
    CASINO_SKIN_WAIT[message.from_user.id] = _t.time() + 600
    n = len(casino.skins_list(db))
    note = "" if kind == "tgs" else "\n⚠️ Найкраще працюють анімовані стікери (.tgs); відео/статичні можуть бути без прозорості."
    await message.answer(f"✅ Скін ракети #{sid} додано ({kind}). Усього своїх: {n}. Можеш надсилати ще (10 хв).{note}")


async def _casino_admin(body, uid=0):
    act = str(body.get("op") or "get")
    if act == "get":
        return casino.admin_overview(db)
    if act == "skin_wait":
        import time as _t
        CASINO_SKIN_WAIT[uid] = _t.time() + 600
        return {"ok": True}
    if act == "skin_del":
        casino.skin_delete(db, body.get("id"))
        for f in CASINO_SKIN_DIR.glob(f"{int(body.get('id') or 0)}.*"):
            f.unlink(missing_ok=True)
        return casino.admin_overview(db)
    if act == "skins_clear":
        casino.skins_clear(db)
        for f in CASINO_SKIN_DIR.glob("*"):
            f.unlink(missing_ok=True)
        return casino.admin_overview(db)
    if act == "skin_rot":
        casino.skin_set_rot(db, body.get("id"), body.get("rot"))
        return casino.admin_overview(db)
    if act == "skin_builtin":
        casino.skins_set_builtin(db, bool(body.get("on")))
        return casino.admin_overview(db)
    if act == "save":
        casino.set_cfg(db, body.get("cfg"))
        return casino.admin_overview(db)
    if act == "user":
        return casino.admin_user(db, body.get("user_id"))
    if act == "adjust":
        try:
            casino.admin_adjust(db, body.get("user_id"), body.get("delta"), body.get("note") or "")
        except casino.CasinoError as exc:
            return {"error": str(exc)}
        return casino.admin_user(db, body.get("user_id"))
    return {"error": "Невідома операція"}


async def casino_pre_checkout(query: PreCheckoutQuery):
    ok = (query.invoice_payload or "").startswith("casino:") and query.currency == "XTR"
    await query.answer(ok=ok, error_message=None if ok else "Невідомий платіж")


async def casino_paid(message: Message):
    pay = message.successful_payment
    if not pay or not (pay.invoice_payload or "").startswith("casino:"):
        return
    uid = message.from_user.id
    new_bal = casino.deposit_credit(db, uid, pay.total_amount, pay.telegram_payment_charge_id)
    if new_bal is None:
        return
    try:
        await message.answer(f"✅ Баланс гри поповнено на <b>{pay.total_amount}</b> ⭐. Зараз: <b>{new_bal}</b> ⭐")
    except Exception:
        pass
    try:
        rb = casino.ref_bonus(db, uid, pay.total_amount)
        if rb:
            await user_send(rb[0], f"👥 Друг поповнив гру: <b>+{rb[1]}</b> ⭐ тобі на баланс гри.")
    except Exception as exc:
        print(f"casino ref bonus failed: {exc}", flush=True)
    try:
        await notify_admins(f"🎰 <b>Поповнення казино</b>\n🆔 <code>{uid}</code> · @{esc(message.from_user.username or 'без_username')}\n⭐ {pay.total_amount}")
    except Exception:
        pass


dp.pre_checkout_query.register(casino_pre_checkout)
dp.message.register(casino_paid, F.successful_payment)
# fallback-обробник (@dp.message()) зареєстрований раніше — ставимо платіж на перше місце
dp.message.handlers.insert(0, dp.message.handlers.pop())
dp.message.register(casino_skin_sticker, _casino_skin_filter)
dp.message.handlers.insert(0, dp.message.handlers.pop())


async def main():
    if not BOT_TOKEN:
        raise RuntimeError("Не задано BOT_TOKEN у змінних середовища.")
    print(f"SQLite database: {DB_PATH}")
    if not ADMIN_IDS:
        print("ADMIN_IDS не задано: надішліть боту /id, додайте ID в ADMIN_IDS і перезапустіть бота.")
    await configure_bot_commands()
    mini_runner = await start_miniapp_server()
    try:
        await dp.start_polling(bot)
    finally:
        if mini_runner:
            await mini_runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
