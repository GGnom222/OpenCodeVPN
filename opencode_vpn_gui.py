from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, ttk

import vpn_extras as vx


APP_NAME = "OpenCode VPN"
APP_VERSION = "2.2.4"
ROUTER_URL = os.environ.get("OPENCODE_ROUTER_URL", "http://127.0.0.1:3000").rstrip("/")
LOCAL_APPDATA = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
APP_DIR = LOCAL_APPDATA / "OpenCodeVPN"
LOG_PATH = APP_DIR / "opencode-vpn.log"
SETTINGS_PATH = APP_DIR / "settings.json"
ROTATE_STATE_PATH = APP_DIR / "rotate-state.json"
ROTATE_LOG_PATH = APP_DIR / "rotate.log"
SUBSCRIPTION_ACTIVE_PATH = APP_DIR / "subscription-active.json"
BAD_NODES_PATH = APP_DIR / "bad-nodes.json"
PLUGIN_PATH = Path.home() / ".config" / "opencode" / "plugins" / "vpn-rotate.ts"
AUTOSTART_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_NAME = "OpenCodeVPN"
WINDOW_TITLE = "OpenCode VPN — панель управления"
SINGLE_INSTANCE_MUTEX = "Local\\OpenCodeVPN_Gui_SingleInstance"
SINGLE_INSTANCE_HANDLE: int | None = None
def resolve_router_dir() -> Path:
    override = os.environ.get("OPENCODE_ROUTER_DIR")
    if override:
        return Path(override)
    legacy = LOCAL_APPDATA / "Temp" / "opencode" / "OpenCode-Router"
    if legacy.exists():
        return legacy
    if getattr(sys, "frozen", False):
        # The installer ships Node.js, OpenCode Router and Xray inside runtime/.
        bundled = Path(sys.executable).resolve().parent / "runtime" / "OpenCode-Router"
        if bundled.exists():
            return bundled
    return legacy


ROUTER_DIR = resolve_router_dir()
DB_PATH = ROUTER_DIR / "data" / "opencode-vpn.db"
PROXY_HTTP_PORT = 10809
PROXY_SOCKS_PORT = 10808
FREE_MODEL = "opencode/deepseek-v4.1-flash-free"
OPENCODE_LOG_PATH = Path.home() / ".local" / "share" / "opencode" / "log" / "opencode.log"
UPDATE_MANIFEST_URL = os.environ.get("OPENCODE_VPN_UPDATE_URL", "")
LOG_MAX_BYTES = 2 * 1024 * 1024
LOG_BACKUP_COUNT = 5
WATCHDOG_INTERVAL = 30.0
WATCHDOG_CONFIRM_FAILURES = 2
WATCHDOG_RECONNECT_COOLDOWN = 120.0
WATCHDOG_NOTIFY_COOLDOWN = 600.0
SUB_RETRY_BASE_SECONDS = 900
SUB_RETRY_MAX_SECONDS = 3600
BAD_NODE_TTL_SECONDS = 1800
RESUME_GAP_SECONDS = 15.0
WATCHDOG_FAST_INTERVAL = 5.0
WATCHDOG_FAST_WINDOW = 30.0
ROUTER_RESTART_FAILURES = 3
ROUTER_RESTART_COOLDOWN = 60.0

DEFAULT_SUBSCRIPTION_ID = "primary"
DEFAULT_SUBSCRIPTION_NAME = "Основная подписка"
DEFAULT_SUBSCRIPTION_URL = os.environ.get("OPENCODE_VPN_SUBSCRIPTION_URL", "").strip()
SUBSCRIPTION_HWID = "opencode-router-windows"

FREE_LIMIT_RE = re.compile(
    r"FreeUsageLimitError|free usage limit reached|free models work in opencode|"
    r"HTTP\s*429|Too Many Requests|quota exceeded",
    re.IGNORECASE,
)
DAILY_LIMIT_RE = re.compile(r"daily free limit", re.IGNORECASE)

# Dark dashboard palette. Everything visual lives here so the widgets stay consistent.
UI_BG = "#0B1018"
UI_SIDEBAR = "#090D15"
UI_SURFACE = "#121A27"
UI_SURFACE_2 = "#1A2436"
UI_SURFACE_3 = "#223049"
UI_BORDER = "#1B2639"
UI_INPUT = "#0E1522"
UI_NAV_ACTIVE = "#131C2C"
UI_NAV_HOVER = "#0D131E"
UI_DIVIDER = "#141C2A"
UI_TEXT = "#E8EEF9"
UI_MUTED = "#8391A8"
UI_ACCENT = "#5B8CFF"
UI_ACCENT_HOVER = "#7AA2FF"
UI_ACCENT_DARK = "#3E6BE0"
UI_ACCENT_SOFT = "#182742"
UI_SUCCESS = "#34D399"
UI_SUCCESS_SOFT = "#123125"
UI_DANGER = "#F87171"
UI_DANGER_SOFT = "#3B1A20"
UI_WARNING = "#FBBF24"
UI_FONT = "Segoe UI"
UI_FONT_SEMIBOLD = ("Segoe UI Semibold", 10)

LINK_PREFIXES = ("vless://", "vmess://", "trojan://", "ss://")

PAGE_TITLES = {
    "overview": ("Обзор", "Состояние подключения, авто-ротация и история смены IP"),
    "nodes": ("Узлы", "Ручное подключение и проверка узлов активной подписки"),
    "subs": ("Подписки", "Любая подписка VLESS / VMess / Trojan / Shadowsocks с переводом названий"),
    "diag": ("Диагностика", "Проверка роутера, Xray, плагина, интернета, подписки и текущего IP"),
    "log": ("Журнал", "События приложения, ротаций и фоновых процессов"),
}

DIAG_TITLES = {
    "router": "OpenCode Router",
    "xray": "Xray (локальный прокси)",
    "plugin": "Плагин OpenCode",
    "internet": "Интернет",
    "subscription": "Подписка",
    "ip": "Текущий IP через VPN",
}

STATUS_RU = {
    "untested": "не проверен",
    "success": "работает",
    "working": "работает",
    "failed": "недоступен",
    "error": "ошибка",
    "active": "активен",
}

# --- Russian translation for subscription node names -------------------------

_TRANSLATION_PAIRS: list[tuple[str, str]] = [
    ("United Arab Emirates", "ОАЭ"), ("United Kingdom", "Великобритания"),
    ("Great Britain", "Великобритания"), ("United States", "США"),
    ("South Korea", "Южная Корея"), ("North Korea", "КНДР"),
    ("Saudi Arabia", "Саудовская Аравия"), ("New Zealand", "Новая Зеландия"),
    ("South Africa", "ЮАР"), ("Czech Republic", "Чехия"), ("Czechia", "Чехия"),
    ("Netherlands", "Нидерланды"), ("Holland", "Нидерланды"), ("Hong Kong", "Гонконг"),
    ("Singapore", "Сингапур"), ("Taiwan", "Тайвань"), ("Japan", "Япония"),
    ("Tokyo", "Токио"), ("Osaka", "Осака"), ("Germany", "Германия"),
    ("Frankfurt", "Франкфурт"), ("Berlin", "Берлин"), ("Munich", "Мюнхен"),
    ("France", "Франция"), ("Paris", "Париж"), ("Finland", "Финляндия"),
    ("Helsinki", "Хельсинки"), ("Sweden", "Швеция"), ("Stockholm", "Стокгольм"),
    ("Norway", "Норвегия"), ("Oslo", "Осло"), ("Denmark", "Дания"),
    ("Copenhagen", "Копенгаген"), ("Switzerland", "Швейцария"), ("Zurich", "Цюрих"),
    ("Geneva", "Женева"), ("Austria", "Австрия"), ("Vienna", "Вена"),
    ("Belgium", "Бельгия"), ("Brussels", "Брюссель"), ("Ireland", "Ирландия"),
    ("Dublin", "Дублин"), ("Poland", "Польша"), ("Warsaw", "Варшава"),
    ("Portugal", "Португалия"), ("Lisbon", "Лиссабон"), ("Spain", "Испания"),
    ("Madrid", "Мадрид"), ("Barcelona", "Барселона"), ("Italy", "Италия"),
    ("Milan", "Милан"), ("Rome", "Рим"), ("Greece", "Греция"), ("Athens", "Афины"),
    ("Turkey", "Турция"), ("Turkiye", "Турция"), ("Istanbul", "Стамбул"),
    ("Ukraine", "Украина"), ("Kyiv", "Киев"), ("Kiev", "Киев"), ("Russia", "Россия"),
    ("Moscow", "Москва"), ("Saint Petersburg", "Санкт-Петербург"), ("Kazakhstan", "Казахстан"),
    ("Almaty", "Алматы"), ("Uzbekistan", "Узбекистан"), ("Tashkent", "Ташкент"),
    ("Kyrgyzstan", "Кыргызстан"), ("Tajikistan", "Таджикистан"), ("Turkmenistan", "Туркменистан"),
    ("Belarus", "Беларусь"), ("Minsk", "Минск"), ("Moldova", "Молдова"),
    ("Romania", "Румыния"), ("Bucharest", "Бухарест"), ("Bulgaria", "Болгария"),
    ("Sofia", "София"), ("Hungary", "Венгрия"), ("Budapest", "Будапешт"),
    ("Serbia", "Сербия"), ("Belgrade", "Белград"), ("Croatia", "Хорватия"),
    ("Zagreb", "Загреб"), ("Slovenia", "Словения"), ("Slovakia", "Словакия"),
    ("Bratislava", "Братислава"), ("Estonia", "Эстония"), ("Tallinn", "Таллин"),
    ("Latvia", "Латвия"), ("Riga", "Рига"), ("Lithuania", "Литва"), ("Vilnius", "Вильнюс"),
    ("Georgia", "Грузия"), ("Tbilisi", "Тбилиси"), ("Armenia", "Армения"),
    ("Yerevan", "Ереван"), ("Azerbaijan", "Азербайджан"), ("Baku", "Баку"),
    ("Israel", "Израиль"), ("Tel Aviv", "Тель-Авив"), ("Dubai", "Дубай"),
    ("Emirates", "ОАЭ"), ("Qatar", "Катар"), ("Kuwait", "Кувейт"), ("Bahrain", "Бахрейн"),
    ("Oman", "Оман"), ("Jordan", "Иордания"), ("Lebanon", "Ливан"), ("Iraq", "Ирак"),
    ("Iran", "Иран"), ("Egypt", "Египет"), ("Morocco", "Марокко"), ("Algeria", "Алжир"),
    ("Tunisia", "Тунис"), ("Nigeria", "Нигерия"), ("Kenya", "Кения"),
    ("Australia", "Австралия"), ("Sydney", "Сидней"), ("Melbourne", "Мельбурн"),
    ("India", "Индия"), ("Mumbai", "Мумбаи"), ("Delhi", "Дели"),
    ("Pakistan", "Пакистан"), ("Bangladesh", "Бангладеш"), ("Sri Lanka", "Шри-Ланка"),
    ("Nepal", "Непал"), ("Vietnam", "Вьетнам"), ("Viet Nam", "Вьетнам"),
    ("Thailand", "Таиланд"), ("Bangkok", "Бангкок"), ("Malaysia", "Малайзия"),
    ("Kuala Lumpur", "Куала-Лумпур"), ("Indonesia", "Индонезия"), ("Jakarta", "Джакарта"),
    ("Philippines", "Филиппины"), ("Manila", "Манила"), ("Cambodia", "Камбоджа"),
    ("Laos", "Лаос"), ("Myanmar", "Мьянма"), ("Brunei", "Бруней"), ("Mongolia", "Монголия"),
    ("Canada", "Канада"), ("Toronto", "Торонто"), ("Vancouver", "Ванкувер"),
    ("Montreal", "Монреаль"), ("Mexico", "Мексика"), ("Brazil", "Бразилия"),
    ("Sao Paulo", "Сан-Паулу"), ("Argentina", "Аргентина"), ("Buenos Aires", "Буэнос-Айрес"),
    ("Chile", "Чили"), ("Colombia", "Колумбия"), ("Peru", "Перу"), ("Venezuela", "Венесуэла"),
    ("Panama", "Панама"), ("Costa Rica", "Коста-Рика"), ("Puerto Rico", "Пуэрто-Рико"),
    ("Iceland", "Исландия"), ("Luxembourg", "Люксембург"), ("Malta", "Мальта"),
    ("Cyprus", "Кипр"), ("Albania", "Албания"), ("Macedonia", "Северная Македония"),
    ("Montenegro", "Черногория"), ("Bosnia", "Босния"), ("America", "Америка"),
    ("American", "Американский"), ("London", "Лондон"), ("England", "Англия"),
    ("Scotland", "Шотландия"), ("Manchester", "Манчестер"), ("British", "Британский"),
    ("German", "Германский"), ("Dutch", "Нидерландский"), ("French", "Французский"),
    ("Japanese", "Японский"), ("Korean", "Корейский"), ("Chinese", "Китайский"),
    ("Russian", "Российский"), ("Turkish", "Турецкий"), ("Polish", "Польский"),
    ("Swedish", "Шведский"), ("Finnish", "Финский"), ("Norwegian", "Норвежский"),
    ("Danish", "Датский"), ("Swiss", "Швейцарский"), ("Austrian", "Австрийский"),
    ("Italian", "Итальянский"), ("Spanish", "Испанский"), ("Portuguese", "Португальский"),
    ("Indian", "Индийский"), ("Brazilian", "Бразильский"), ("Canadian", "Канадский"),
    ("Australian", "Австралийский"), ("Singaporean", "Сингапурский"), ("Israel", "Израиль"),
    # common words in node names
    ("Premium", "Премиум"), ("Direct", "Прямой"), ("Route", "Маршрут"),
    ("Routing", "Маршрутизация"), ("Auto", "Авто"), ("Automatic", "Авто"),
    ("Optimized", "Оптимизированный"), ("Optimize", "Оптимизация"), ("Gaming", "Игровой"),
    ("Game", "Игры"), ("Streaming", "Стриминг"), ("Stream", "Стрим"),
    ("Business", "Бизнес"), ("Mobile", "Мобильный"), ("Selection", "Подборка"),
    ("Best", "Лучший"), ("Test", "Тест"), ("Trial", "Пробный"), ("New", "Новый"),
    ("Unlimited", "Безлимитный"), ("White List", "Белый список"),
    ("Whitelist", "Белый список"), ("Blacklist", "Чёрный список"),
    ("Block Ads", "Блокировка рекламы"), ("Ads", "Реклама"), ("Backup", "Резервный"),
    ("Reserve", "Резерв"), ("Main", "Основной"), ("Standard", "Стандарт"),
    ("Basic", "Базовый"), ("Economy", "Эконом"), ("Reliable", "Надёжный"),
    ("Residential", "Резидентный"), ("Location", "Локация"), ("Server", "Сервер"),
    ("Node", "Узел"), ("Tunnel", "Туннель"), ("Load Balance", "Балансировка"),
    ("Free", "Бесплатный"), ("Fast", "Быстрый"), ("VIP", "VIP"), ("LTE", "LTE"),
    ("Pro", "Про"), ("Special", "Специальный"), ("Exclusive", "Эксклюзивный"),
    ("Private", "Приватный"), ("Public", "Публичный"), ("Stable", "Стабильный"),
    ("Super", "Супер"), ("Ultra", "Ультра"), ("Low Latency", "Низкая задержка"),
    ("No Ads", "Без рекламы"), ("Unblock", "Разблокировка"), ("Media", "Медиа"),
    ("Global", "Глобальный"), ("World", "Мир"), ("Europe", "Европа"),
    ("Asia", "Азия"), ("Africa", "Африка"), ("Oceania", "Океания"),
    ("Europe Only", "Только Европа"), ("Other", "Другое"), ("Others", "Другие"),
    # Chinese names (common in free subscriptions)
    ("英国", "Великобритания"), ("美国", "США"), ("香港", "Гонконг"), ("台湾", "Тайвань"),
    ("日本", "Япония"), ("新加坡", "Сингапур"), ("韩国", "Южная Корея"), ("德国", "Германия"),
    ("法国", "Франция"), ("荷兰", "Нидерланды"), ("加拿大", "Канада"), ("俄罗斯", "Россия"),
    ("澳大利亚", "Австралия"), ("印度", "Индия"), ("土耳其", "Турция"), ("巴西", "Бразилия"),
    ("芬兰", "Финляндия"), ("瑞典", "Швеция"), ("波兰", "Польша"), ("意大利", "Италия"),
    ("西班牙", "Испания"), ("瑞士", "Швейцария"), ("奥地利", "Австрия"), ("爱尔兰", "Ирландия"),
    ("比利时", "Бельгия"), ("中国", "Китай"), ("澳门", "Макао"), ("越南", "Вьетнам"),
    ("泰国", "Таиланд"), ("马来西亚", "Малайзия"), ("印度尼西亚", "Индонезия"),
    ("菲律宾", "Филиппины"), ("阿根廷", "Аргентина"), ("智利", "Чили"), ("墨西哥", "Мексика"),
    ("乌克兰", "Украина"), ("哈萨克斯坦", "Казахстан"), ("以色列", "Израиль"),
    ("阿联酋", "ОАЭ"), ("沙特", "Саудовская Аравия"), ("埃及", "Египет"), ("南非", "ЮАР"),
    ("罗马尼亚", "Румыния"), ("捷克", "Чехия"), ("匈牙利", "Венгрия"), ("希腊", "Греция"),
    ("葡萄牙", "Португалия"), ("挪威", "Норвегия"), ("丹麦", "Дания"), ("冰岛", "Исландия"),
    ("新西兰", "Новая Зеландия"), ("亚美尼亚", "Армения"), ("格鲁吉亚", "Грузия"),
    ("蒙古", "Монголия"), ("尼日利亚", "Нигерия"), ("肯尼亚", "Кения"), ("伊朗", "Иран"),
    ("伊拉克", "Ирак"), ("巴基斯坦", "Пакистан"), ("孟加拉", "Бангладеш"),
    ("斯里兰卡", "Шри-Ланка"), ("缅甸", "Мьянма"), ("柬埔寨", "Камбоджа"), ("老挝", "Лаос"),
    ("尼泊尔", "Непал"), ("文莱", "Бруней"), ("卡塔尔", "Катар"), ("科威特", "Кувейт"),
    ("巴林", "Бахрейн"), ("阿曼", "Оман"), ("约旦", "Иордания"), ("黎巴嫩", "Ливан"),
    ("塞浦路斯", "Кипр"), ("马耳他", "Мальта"), ("卢森堡", "Люксембург"),
    ("斯洛伐克", "Словакия"), ("斯洛文尼亚", "Словения"), ("克罗地亚", "Хорватия"),
    ("塞尔维亚", "Сербия"), ("保加利亚", "Болгария"), ("立陶宛", "Литва"),
    ("拉脱维亚", "Латвия"), ("爱沙尼亚", "Эстония"), ("白俄罗斯", "Беларусь"),
    ("摩尔多瓦", "Молдова"), ("哥伦比亚", "Колумбия"), ("秘鲁", "Перу"),
    ("委内瑞拉", "Венесуэла"), ("巴拿马", "Панама"), ("哥斯达黎加", "Коста-Рика"),
    ("波多黎各", "Пуэрто-Рико"), ("阿尔巴尼亚", "Албания"), ("黑山", "Черногория"),
    ("上海", "Шанхай"), ("北京", "Пекин"), ("广州", "Гуанчжоу"), ("深圳", "Шэньчжэнь"),
    ("东京", "Токио"), ("大阪", "Осака"), ("首尔", "Сеул"), ("台北", "Тайбэй"),
    ("洛杉矶", "Лос-Анджелес"), ("纽约", "Нью-Йорк"), ("西雅图", "Сиэтл"),
    ("芝加哥", "Чикаго"), ("达拉斯", "Даллас"), ("硅谷", "Кремниевая долина"),
    ("法兰克福", "Франкфурт"), ("伦敦", "Лондон"), ("巴黎", "Париж"),
    ("阿姆斯特丹", "Амстердам"), ("莫斯科", "Москва"), ("免费", "Бесплатный"),
    ("节点", "Узел"), ("专线", "Выдельная линия"), ("中转", "Транзит"),
    ("高速", "Быстрый"), ("稳定", "Стабильный"), ("测试", "Тест"), ("剩余", "Остаток"),
    ("流量", "Трафик"), ("官网", "Сайт"), ("解锁", "Разблокировка"), ("流媒体", "Стриминг"),
    ("游戏", "Игры"), ("香港+", "Гонконг+"), ("台湾+", "Тайвань+"), ("日本+", "Япония+"),
    ("美国+", "США+"), ("韩国+", "Южная Корея+"), ("新加坡+", "Сингапур+"),
]

_COUNTRY_CODES = {
    "US": "США", "UK": "Великобритания", "GB": "Великобритания", "NL": "Нидерланды",
    "DE": "Германия", "FR": "Франция", "FI": "Финляндия", "SE": "Швеция",
    "NO": "Норвегия", "DK": "Дания", "CH": "Швейцария", "AT": "Австрия",
    "BE": "Бельгия", "IE": "Ирландия", "PL": "Польша", "CZ": "Чехия",
    "SK": "Словакия", "HU": "Венгрия", "RO": "Румыния", "BG": "Болгария",
    "RS": "Сербия", "HR": "Хорватия", "SI": "Словения", "EE": "Эстония",
    "LV": "Латвия", "LT": "Литва", "MD": "Молдова", "BY": "Беларусь",
    "UA": "Украина", "RU": "Россия", "TR": "Турция", "GR": "Греция",
    "IT": "Италия", "ES": "Испания", "PT": "Португалия", "IS": "Исландия",
    "LU": "Люксембург", "MT": "Мальта", "CY": "Кипр", "AL": "Албания",
    "MK": "Северная Македония", "ME": "Черногория", "BA": "Босния",
    "KZ": "Казахстан", "UZ": "Узбекистан", "KG": "Кыргызстан", "TJ": "Таджикистан",
    "TM": "Туркменистан", "GE": "Грузия", "AM": "Армения", "AZ": "Азербайджан",
    "IL": "Израиль", "AE": "ОАЭ", "SA": "Саудовская Аравия", "QA": "Катар",
    "KW": "Кувейт", "BH": "Бахрейн", "OM": "Оман", "JO": "Иордания",
    "LB": "Ливан", "IQ": "Ирак", "IR": "Иран", "EG": "Египет",
    "MA": "Марокко", "DZ": "Алжир", "TN": "Тунис", "NG": "Нигерия",
    "KE": "Кения", "ZA": "ЮАР", "IN": "Индия", "PK": "Пакистан",
    "BD": "Бангладеш", "LK": "Шри-Ланка", "NP": "Непал", "VN": "Вьетнам",
    "TH": "Таиланд", "MY": "Малайзия", "ID": "Индонезия", "PH": "Филиппины",
    "KH": "Камбоджа", "LA": "Лаос", "MM": "Мьянма", "BN": "Бруней",
    "MN": "Монголия", "HK": "Гонконг", "TW": "Тайвань", "JP": "Япония",
    "KR": "Южная Корея", "CN": "Китай", "MO": "Макао", "SG": "Сингапур",
    "CA": "Канада", "MX": "Мексика", "BR": "Бразилия", "AR": "Аргентина",
    "CL": "Чили", "CO": "Колумбия", "PE": "Перу", "VE": "Венесуэла",
    "PA": "Панама", "CR": "Коста-Рика", "PR": "Пуэрто-Рико", "AU": "Австралия",
    "NZ": "Новая Зеландия",
}


def _compile_translations():
    words: list[tuple[str, str]] = []
    cjk: list[tuple[str, str]] = []
    for source, target in _TRANSLATION_PAIRS:
        if re.search(r"[A-Za-z]", source):
            words.append((source, target))
        else:
            cjk.append((source, target))
    words.sort(key=lambda item: len(item[0]), reverse=True)
    cjk.sort(key=lambda item: len(item[0]), reverse=True)
    word_map = {source.lower(): target for source, target in words}
    word_re = re.compile(
        r"(?<![A-Za-z0-9])(" + "|".join(re.escape(source) for source, _ in words) + r")(?![A-Za-z0-9])",
        re.IGNORECASE,
    )
    cjk_map = dict(cjk)
    cjk_re = re.compile("|".join(re.escape(source) for source, _ in cjk)) if cjk else None
    codes = sorted(_COUNTRY_CODES.items(), key=lambda item: len(item[0]), reverse=True)
    code_map = dict(codes)
    code_re = re.compile(
        r"(?<![A-Za-z0-9])(" + "|".join(re.escape(code) for code, _ in codes) + r")(?![A-Za-z0-9])"
    )
    return word_map, word_re, cjk_map, cjk_re, code_map, code_re


_WORD_MAP, _WORD_RE, _CJK_MAP, _CJK_RE, _CODE_MAP, _CODE_RE = _compile_translations()


def translate_remark(text: str) -> str:
    """Translate country/city/service words in a node name to Russian, keep flags and layout."""
    if not text:
        return text
    result = _WORD_RE.sub(lambda m: _WORD_MAP.get(m.group(1).lower(), m.group(1)), text)
    result = _CODE_RE.sub(lambda m: _CODE_MAP.get(m.group(1), m.group(1)), result)
    if _CJK_RE is not None:
        result = _CJK_RE.sub(lambda m: _CJK_MAP.get(m.group(0), m.group(0)), result)
    result = re.sub(r"\s+", " ", result).strip()
    return result[:70]


# --- Subscription fetching, decoding, translation, import --------------------

def current_timestamp() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def url_host(url: str) -> str:
    try:
        return urllib.parse.urlsplit(url).hostname or ""
    except ValueError:
        return ""


def _decode_base64_text(value: str) -> str | None:
    compact = re.sub(r"\s+", "", value)
    if not compact:
        return None
    padded = compact + "=" * (-len(compact) % 4)
    normalized = padded.replace("-", "+").replace("_", "/")
    try:
        return base64.b64decode(normalized).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None


def decode_subscription_body(raw: str) -> str:
    text = raw.lstrip("\ufeff").strip()
    if "://" in text:
        return text
    if len(text) > 30:
        decoded = _decode_base64_text(text)
        if decoded and "://" in decoded:
            return decoded
    return text


def clean_link_lines(content: str) -> list[str]:
    lines: list[str] = []
    seen: set[str] = set()
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line.startswith(LINK_PREFIXES):
            continue
        if "0.0.0.0:1" in line or "00000000-0000-0000-0000-000000000000" in line:
            continue
        if line in seen:
            continue
        seen.add(line)
        lines.append(line)
    return lines


def extract_remark(line: str) -> str:
    try:
        if line.startswith("vmess://"):
            payload = _decode_base64_text(line[8:])
            if not payload:
                return ""
            data = json.loads(payload)
            return str(data.get("ps") or data.get("add") or "")
        if "#" in line:
            return urllib.parse.unquote(line.split("#", 1)[1])
    except (ValueError, TypeError, UnicodeDecodeError):
        pass
    return ""


def rewrite_remark(line: str, remark: str) -> str:
    if not remark:
        return line
    if line.startswith("vmess://"):
        payload = _decode_base64_text(line[8:])
        if not payload:
            return line
        try:
            data = json.loads(payload)
        except ValueError:
            return line
        if not isinstance(data, dict):
            return line
        data["ps"] = remark
        encoded = base64.b64encode(
            json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).decode("ascii")
        return "vmess://" + encoded
    base = line.split("#", 1)[0]
    return base + "#" + urllib.parse.quote(remark, safe="")


def parse_link_meta(line: str) -> dict[str, Any] | None:
    try:
        if line.startswith("vless://") or line.startswith("trojan://"):
            parts = urllib.parse.urlsplit(line)
            host = parts.hostname
            port = parts.port
            auth = urllib.parse.unquote(parts.username or "")
            if not host or not port or not auth:
                return None
            return {"protocol": parts.scheme.lower(), "address": host, "port": int(port), "auth": auth}
        if line.startswith("vmess://"):
            payload = _decode_base64_text(line[8:])
            if not payload:
                return None
            data = json.loads(payload)
            host = str(data.get("add") or "").strip()
            port = int(data.get("port") or 0)
            auth = str(data.get("id") or "").strip()
            if not host or port <= 0 or not auth:
                return None
            return {"protocol": "vmess", "address": host, "port": port, "auth": auth}
        if line.startswith("ss://"):
            body = line[5:]
            if "#" in body:
                body = body.split("#", 1)[0]
            if "?" in body:
                body = body.split("?", 1)[0]
            if "@" in body:
                userinfo, server = body.rsplit("@", 1)
                decoded_user = _decode_base64_text(userinfo)
                if decoded_user and ":" in decoded_user:
                    userinfo = decoded_user
                if ":" not in userinfo:
                    return None
                method, password = userinfo.split(":", 1)
            else:
                decoded = _decode_base64_text(body)
                if not decoded or "@" not in decoded:
                    return None
                userinfo, server = decoded.rsplit("@", 1)
                if ":" not in userinfo:
                    return None
                method, password = userinfo.split(":", 1)
            if server.startswith("["):
                end = server.find("]")
                host = server[1:end]
                port = int(server[end + 2:])
            else:
                host, port_text = server.rsplit(":", 1)
                port = int(port_text)
            if not host or port <= 0 or not method or not password:
                return None
            return {"protocol": "ss", "address": host, "port": port, "auth": password}
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        return None
    return None


def config_hash(meta: dict[str, Any]) -> str:
    data = f"{meta['protocol']}:{str(meta['address']).lower()}:{meta['port']}:{meta['auth']}"
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _open_no_proxy(request: urllib.request.Request, timeout: float):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return opener.open(request, timeout=timeout)


def extract_subscription_links(raw: str) -> list[str]:
    """URI list (plain/base64), Clash YAML or Xray JSON from a subscription body."""
    structured = vx.parse_structured_links(raw)
    if structured:
        return clean_link_lines("\n".join(structured))
    return clean_link_lines(decode_subscription_body(raw))


def fetch_subscription(url: str, timeout: float = 25.0) -> tuple[list[str], dict[str, int]]:
    """Fetch a subscription URL. Different providers hand out real nodes for different clients."""
    attempts = (
        ("v2raytun/android", {"X-HWID": SUBSCRIPTION_HWID, "Accept": "text/plain, */*"}),
        ("v2rayNG/1.8.5", {"Accept": "text/plain, */*"}),
        (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            {"Accept": "text/plain, */*, application/json"},
        ),
    )
    last_error: Exception | None = None
    for agent, extra_headers in attempts:
        headers = {"User-Agent": agent, **extra_headers}
        try:
            request = urllib.request.Request(url, headers=headers)
            with _open_no_proxy(request, timeout) as response:
                raw = response.read().decode("utf-8", errors="replace")
                userinfo = vx.parse_userinfo_header(
                    response.headers.get("Subscription-Userinfo")
                    or response.headers.get("subscription-userinfo")
                )
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            last_error = error
            continue
        lines = extract_subscription_links(raw)
        if lines:
            return lines, userinfo
        last_error = RuntimeError("подписка не вернула рабочих ссылок (пусто или заглушки)")
    raise RuntimeError(f"не удалось загрузить подписку: {last_error or 'неизвестная ошибка'}")


def fetch_subscription_lines(url: str, timeout: float = 25.0) -> list[str]:
    return fetch_subscription(url, timeout)[0]


def translate_subscription_lines(lines: list[str]) -> list[str]:
    result: list[str] = []
    for line in lines:
        remark = extract_remark(line)
        if not remark:
            result.append(line)
            continue
        translated = translate_remark(remark)
        result.append(rewrite_remark(line, translated) if translated and translated != remark else line)
    return result


def _clamp_int(value: Any, minimum: int, maximum: int, fallback: int) -> int:
    try:
        return max(minimum, min(maximum, int(value)))
    except (TypeError, ValueError):
        return fallback


def normalize_settings(saved: dict[str, Any] | None) -> dict[str, Any]:
    defaults: dict[str, Any] = {
        "logging": True,
        "auto_rotate": True,
        "watch_opencode_log": True,
        "min_interval_seconds": 30,
        "max_nodes_to_try": 8,
        "max_attempts": 2,
        "cooldown_seconds": 30,
        "sub_refresh_hours": 6,
        "minimize_to_tray": True,
        "autostart": False,
        "auto_failover": True,
        "update_url": "",
        "subscriptions": [],
        "active_subscription_id": "",
        "want_connected": False,
    }
    if isinstance(saved, dict):
        defaults.update(saved)
    for key in (
        "logging", "auto_rotate", "watch_opencode_log",
        "minimize_to_tray", "autostart", "auto_failover",
        "want_connected",
    ):
        defaults[key] = bool(defaults[key])
    defaults["update_url"] = str(defaults.get("update_url") or "").strip()
    defaults["min_interval_seconds"] = _clamp_int(defaults["min_interval_seconds"], 0, 3600, 30)
    defaults["max_nodes_to_try"] = _clamp_int(defaults["max_nodes_to_try"], 1, 40, 8)
    defaults["max_attempts"] = _clamp_int(defaults["max_attempts"], 1, 5, 2)
    defaults["cooldown_seconds"] = _clamp_int(defaults["cooldown_seconds"], 0, 3600, 30)
    defaults["sub_refresh_hours"] = _clamp_int(defaults["sub_refresh_hours"], 0, 168, 6)
    subscriptions: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_urls: set[str] = set()
    raw_subscriptions = defaults.get("subscriptions")
    if isinstance(raw_subscriptions, list):
        for item in raw_subscriptions:
            if not isinstance(item, dict):
                continue
            encrypted = str(item.get("url_enc") or "")
            url = (vx.secret_unprotect(encrypted) if encrypted else "") or str(item.get("url") or "").strip()
            if not url or url in seen_urls:
                continue
            sub_id = str(item.get("id") or "").strip() or (
                "sub-" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]
            )
            if sub_id in seen_ids:
                continue
            config_ids: list[int] = []
            for value in item.get("config_ids") or []:
                try:
                    config_ids.append(int(value))
                except (TypeError, ValueError):
                    continue
            raw_info = item.get("userinfo") if isinstance(item.get("userinfo"), dict) else {}
            userinfo = vx.parse_userinfo_header(
                "; ".join(f"{key}={value}" for key, value in raw_info.items())
            )
            try:
                last_refresh_ts = float(item.get("last_refresh_ts") or 0)
            except (TypeError, ValueError):
                last_refresh_ts = 0.0
            seen_ids.add(sub_id)
            seen_urls.add(url)
            subscriptions.append(
                {
                    "id": sub_id,
                    "name": str(item.get("name") or "").strip() or url_host(url) or "Подписка",
                    "url": url,
                    "config_ids": config_ids,
                    "updated_at": str(item.get("updated_at") or ""),
                    "userinfo": userinfo,
                    "last_error": str(item.get("last_error") or ""),
                    "last_refresh_ts": last_refresh_ts,
                }
            )
    defaults["subscriptions"] = subscriptions
    active_id = str(defaults.get("active_subscription_id") or "")
    if not any(sub["id"] == active_id for sub in subscriptions):
        active_id = subscriptions[0]["id"] if subscriptions else ""
    defaults["active_subscription_id"] = active_id
    return defaults


def load_settings() -> dict[str, Any]:
    saved: dict[str, Any] | None = None
    try:
        with SETTINGS_PATH.open("r", encoding="utf-8-sig") as handle:
            loaded = json.load(handle)
        if isinstance(loaded, dict):
            saved = loaded
    except (OSError, ValueError, TypeError):
        pass
    return normalize_settings(saved)


def settings_persisted(settings: dict[str, Any], include_urls: bool = False) -> dict[str, Any]:
    """Copy of settings safe to write: subscription URLs are DPAPI-encrypted."""
    payload = dict(settings)
    subscriptions: list[dict[str, Any]] = []
    for sub in settings.get("subscriptions") or []:
        if not isinstance(sub, dict):
            continue
        item = {key: value for key, value in sub.items() if key != "url"}
        url = str(sub.get("url") or "")
        item["url_enc"] = url if include_urls else vx.secret_protect(url)
        subscriptions.append(item)
    payload["subscriptions"] = subscriptions
    return payload


def save_settings(settings: dict[str, Any]) -> None:
    try:
        APP_DIR.mkdir(parents=True, exist_ok=True)
        temporary = SETTINGS_PATH.with_suffix(".tmp")
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(settings_persisted(settings), handle, ensure_ascii=False, indent=2)
        temporary.replace(SETTINGS_PATH)
    except OSError:
        # A read-only profile should not prevent the GUI from working.
        pass


def write_active_subscription_file(subscription: dict[str, Any] | None) -> None:
    """State file read by vpn-rotate.ps1 (and the OpenCode plugin path)."""
    try:
        APP_DIR.mkdir(parents=True, exist_ok=True)
        if subscription is None:
            SUBSCRIPTION_ACTIVE_PATH.unlink(missing_ok=True)
            return
        payload = {
            "id": subscription.get("id"),
            "name": subscription.get("name"),
            "url": subscription.get("url"),
            "configIds": list(subscription.get("config_ids") or []),
            "updatedAt": current_timestamp(),
        }
        temporary = SUBSCRIPTION_ACTIVE_PATH.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(SUBSCRIPTION_ACTIVE_PATH)
    except OSError:
        pass


def read_json_file(path: Path) -> dict[str, Any] | None:
    try:
        # PowerShell 5.1 writes UTF-8 with a BOM; utf-8-sig accepts both forms.
        with path.open("r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError, TypeError):
        return None


def load_bad_nodes(now: float | None = None) -> dict[int, float]:
    now = time.time() if now is None else now
    data = read_json_file(BAD_NODES_PATH) or {}
    raw = data.get("nodes") if isinstance(data.get("nodes"), dict) else {}
    nodes: dict[int, float] = {}
    for key, value in raw.items():
        try:
            node_id = int(key)
            expires = float(value)
        except (TypeError, ValueError):
            continue
        if expires > now:
            nodes[node_id] = expires
    return nodes


def save_bad_nodes(nodes: dict[int, float]) -> None:
    try:
        APP_DIR.mkdir(parents=True, exist_ok=True)
        if not nodes:
            BAD_NODES_PATH.unlink(missing_ok=True)
            return
        temporary = BAD_NODES_PATH.with_suffix(".tmp")
        temporary.write_text(
            json.dumps({"nodes": {str(key): value for key, value in nodes.items()}}, indent=2),
            encoding="utf-8",
        )
        temporary.replace(BAD_NODES_PATH)
    except OSError:
        pass


def mark_node_bad(node_id: int, now: float | None = None) -> None:
    now = time.time() if now is None else now
    nodes = load_bad_nodes(now)
    nodes[int(node_id)] = now + BAD_NODE_TTL_SECONDS
    save_bad_nodes(nodes)


def clear_node_bad(node_id: int) -> None:
    nodes = load_bad_nodes()
    if int(node_id) in nodes:
        del nodes[int(node_id)]
        save_bad_nodes(nodes)


def local_ip_address() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(0.5)
            sock.connect(("1.1.1.1", 80))
            return sock.getsockname()[0]
    except OSError:
        return None


def detect_wake_or_network_change(
    monotonic_gap: float, last_local_ip: str | None, current_local_ip: str | None
) -> str | None:
    if monotonic_gap > RESUME_GAP_SECONDS:
        return "resume"
    if current_local_ip != last_local_ip:
        return "network"
    return None


def read_new_lines(path: Path, offset: int) -> tuple[list[str], int]:
    try:
        size = path.stat().st_size
    except OSError:
        return [], offset
    if size < offset:
        offset = 0  # the file was rotated or truncated
    if size == offset:
        return [], offset
    try:
        with path.open("rb") as handle:
            handle.seek(offset)
            data = handle.read()
    except OSError:
        return [], offset
    text = data.decode("utf-8-sig", errors="replace")
    lines = [line for line in text.splitlines() if line.strip()]
    return lines, offset + len(data)


def rotate_log_if_needed(path: Path | None = None) -> None:
    target = path or LOG_PATH
    try:
        if not target.exists() or target.stat().st_size < LOG_MAX_BYTES:
            return
        for index in range(LOG_BACKUP_COUNT - 1, 0, -1):
            source = target.with_name(f"{target.name}.{index}")
            if source.exists():
                source.replace(target.with_name(f"{target.name}.{index + 1}"))
        target.replace(target.with_name(f"{target.name}.1"))
    except OSError:
        pass


def remove_log_backups(path: Path | None = None) -> None:
    target = path or LOG_PATH
    for index in range(1, LOG_BACKUP_COUNT + 1):
        try:
            target.with_name(f"{target.name}.{index}").unlink(missing_ok=True)
        except OSError:
            pass


def subscription_alerts(sub: dict[str, Any], now: float | None = None) -> list[tuple[str, str]]:
    now = time.time() if now is None else now
    info = sub.get("userinfo") if isinstance(sub.get("userinfo"), dict) else {}
    name = str(sub.get("name") or "Подписка")
    alerts: list[tuple[str, str]] = []
    expire = int(info.get("expire") or 0)
    if expire:
        left = expire - now
        if left <= 0:
            alerts.append((f"expire:{expire}", f"Подписка «{name}»: срок действия истёк"))
        elif left <= 3 * 86400:
            days = max(1, int((left + 86399) // 86400))
            alerts.append((f"expire:{expire}", f"Подписка «{name}» истекает через {days} дн."))
    total = int(info.get("total") or 0)
    used = int(info.get("upload") or 0) + int(info.get("download") or 0)
    if total > 0:
        percent = used * 100 / total
        base = f"traffic:{expire}:{total}"
        if percent >= 95:
            alerts.append((f"{base}:95", f"Подписка «{name}»: израсходовано {percent:.0f}% трафика"))
        elif percent >= 80:
            alerts.append((f"{base}:80", f"Подписка «{name}»: израсходовано {percent:.0f}% трафика"))
    return alerts


class EventLogger:
    def __init__(self, enabled: bool, callback: Callable[[str], None]):
        self.enabled = enabled
        self.callback = callback
        self._lock = threading.Lock()

    def log(self, message: str) -> None:
        line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {vx.redact_urls(str(message))}"
        if self.enabled:
            with self._lock:
                try:
                    APP_DIR.mkdir(parents=True, exist_ok=True)
                    if LOG_PATH.exists() and LOG_PATH.stat().st_size >= LOG_MAX_BYTES:
                        rotate_log_if_needed()
                    with LOG_PATH.open("a", encoding="utf-8") as handle:
                        handle.write(line + "\n")
                except OSError:
                    # The on-screen log remains available even if the file
                    # cannot be created (for example, on a read-only profile).
                    pass
        self.callback(line)

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled


# --- single instance, autostart, update check and helpers ---------------------

def acquire_single_instance() -> bool:
    """Hold a Windows named mutex for the lifetime of the process."""
    global SINGLE_INSTANCE_HANDLE
    if os.name != "nt":
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel32.CreateMutexW(None, False, SINGLE_INSTANCE_MUTEX)
        if not handle:
            return True
        if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(handle)
            return False
        SINGLE_INSTANCE_HANDLE = int(handle)
        return True
    except Exception:
        return True


def autostart_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    return f'"{sys.executable}" "{Path(__file__).resolve()}"'


def set_autostart(enabled: bool) -> bool:
    if os.name != "nt":
        return False
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enabled:
                winreg.SetValueEx(key, AUTOSTART_NAME, 0, winreg.REG_SZ, autostart_command())
            else:
                try:
                    winreg.DeleteValue(key, AUTOSTART_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False


def parse_version(value: str) -> tuple[int, ...]:
    numbers = re.findall(r"\d+", value or "")
    return tuple(int(number) for number in numbers[:4]) or (0,)


def fetch_update_manifest(url: str, timeout: float = 12.0) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": f"OpenCodeVPN/{APP_VERSION}", "Accept": "application/json"},
    )
    with _open_no_proxy(request, timeout) as response:
        raw = response.read().decode("utf-8", errors="replace")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("манифест обновлений должен быть JSON-объектом")
    latest = str(data.get("version") or data.get("tag_name") or data.get("name") or "").strip()
    if not latest:
        raise ValueError("в манифесте нет поля version/tag_name")
    download_url = str(data.get("url") or data.get("html_url") or "")
    if not download_url:
        assets = data.get("assets")
        if isinstance(assets, list) and assets and isinstance(assets[0], dict):
            download_url = str(assets[0].get("browser_download_url") or "")
    return {
        "current": APP_VERSION,
        "latest": latest.lstrip("vV"),
        "url": download_url,
        "notes": str(data.get("notes") or data.get("body") or "").strip(),
        "available": parse_version(latest) > parse_version(APP_VERSION),
    }


def rank_servers_by_ping(
    servers: list[dict[str, Any]], timeout: float = 1.5
) -> list[tuple[float, dict[str, Any]]]:
    results: list[tuple[float, dict[str, Any]]] = []
    if not servers:
        return results
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = {executor.submit(tcp_ping, server, timeout): server for server in servers}
        for future in as_completed(futures):
            try:
                results.append((float(future.result()), futures[future]))
            except Exception:
                continue
    results.sort(key=lambda item: item[0])
    return results


def direct_ip(timeout: float = 5.0) -> str | None:
    for url in ("https://api.ipify.org", "https://icanhazip.com"):
        try:
            request = urllib.request.Request(
                url, headers={"User-Agent": f"OpenCodeVPN/{APP_VERSION}"}
            )
            with _open_no_proxy(request, timeout) as response:
                value = response.read().decode("ascii", errors="ignore").strip()
            if value and (value[0].isdigit() or value[0] in "abcdefABCDEF:"):
                return value
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            continue
    return None


def run_diagnostics(settings: dict[str, Any] | None = None) -> list[dict[str, str]]:
    """Check the full chain and return rows: key, title, level, detail, fix, fix_label."""
    checks: list[dict[str, str]] = []

    def add(key: str, title: str, level: str, detail: str, fix: str = "", fix_label: str = "") -> None:
        checks.append({
            "key": key, "title": title, "level": level,
            "detail": vx.redact_urls(detail), "fix": fix, "fix_label": fix_label,
        })

    status: dict[str, Any] | None = None
    try:
        status = api_request("GET", "/api/status", timeout=5)
        active = status.get("activeConnection") if isinstance(status, dict) else None
        add("router", "OpenCode Router", "ok",
            "API отвечает на 127.0.0.1:3000" + (" · VPN активен" if active else " · VPN не подключён"))
    except Exception as error:
        add("router", "OpenCode Router", "danger", f"API не отвечает: {error}",
            "start_router", "Запустить роутер")

    xray_ready = port_open(PROXY_SOCKS_PORT) and port_open(PROXY_HTTP_PORT)
    if xray_ready:
        add("xray", "Xray (локальный прокси)", "ok", "Порты 10808 (SOCKS) и 10809 (HTTP) открыты")
    elif status is None:
        add("xray", "Xray (локальный прокси)", "danger",
            "Порты 10808/10809 закрыты — роутер не запущен", "start_router", "Запустить роутер")
    else:
        add("xray", "Xray (локальный прокси)", "danger",
            "Порты 10808/10809 закрыты — Xray не запущен или узел не активирован",
            "reconnect", "Подключить лучший узел")

    if PLUGIN_PATH.exists():
        add("plugin", "Плагин OpenCode", "ok", f"Установлен: {PLUGIN_PATH}")
    else:
        add("plugin", "Плагин OpenCode", "danger",
            f"Не найден: {PLUGIN_PATH} — авто-ротация по 429 в OpenCode не сработает",
            "install_plugin", "Установить плагин")

    ip_direct = direct_ip()
    internet_tcp = False
    if not ip_direct:
        try:
            with socket.create_connection(("1.1.1.1", 443), timeout=4):
                internet_tcp = True
        except OSError:
            pass
    if ip_direct:
        add("internet", "Интернет", "ok", f"Прямой доступ есть · IP без VPN: {ip_direct}")
    elif internet_tcp:
        add("internet", "Интернет", "ok",
            "TCP-доступ в интернет есть (1.1.1.1:443), но сервис определения IP недоступен")
    else:
        add("internet", "Интернет", "danger",
            "Нет прямого доступа в интернет — проверьте сетевое подключение")

    sub = None
    settings = settings if settings is not None else load_settings()
    active_id = settings.get("active_subscription_id")
    for item in settings.get("subscriptions") or []:
        if item.get("id") == active_id:
            sub = item
            break
    if sub is None:
        add("subscription", "Подписка", "warning", "Активная подписка не выбрана",
            "refresh_subscription", "Обновить подписку")
    else:
        state = vx.subscription_state(sub)
        level = {"ok": "ok", "warning": "warning", "danger": "danger"}.get(state["level"], "warning")
        fix = "" if level == "ok" else "refresh_subscription"
        add("subscription", "Подписка", level,
            f"«{sub['name']}»: {state['full']}", fix, "Обновить подписку" if fix else "")

    active = status.get("activeConnection") if isinstance(status, dict) else None
    ip_vpn = proxy_ip() if xray_ready else None
    if ip_vpn:
        add("ip", "Текущий IP через VPN", "ok", f"IP через VPN: {ip_vpn}")
    elif active:
        add("ip", "Текущий IP через VPN", "danger",
            "VPN подключён, но IP через прокси не определяется — узел не работает",
            "reconnect", "Подключить лучший узел")
    else:
        add("ip", "Текущий IP через VPN", "warning",
            "VPN не подключён — IP через VPN не определяется",
            "reconnect", "Подключить лучший узел")
    return checks


def api_request(
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    timeout: float = 15,
) -> Any:
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        ROUTER_URL + path,
        data=data,
        headers=headers,
        method=method,
    )
    # Never let a user/system proxy intercept the local router API.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as error:
        try:
            detail = error.read().decode("utf-8", errors="replace")
        except OSError:
            detail = ""
        raise RuntimeError(f"API HTTP {error.code}: {detail or error.reason}") from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise RuntimeError(f"OpenCode Router недоступен: {error}") from error
    except json.JSONDecodeError as error:
        raise RuntimeError("OpenCode Router вернул некорректный JSON") from error


def port_open(port: int, timeout: float = 0.35) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def proxy_ip(timeout: float = 5.0) -> str | None:
    proxy = f"http://127.0.0.1:{PROXY_HTTP_PORT}"
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy, "https": proxy})
    )
    try:
        with opener.open("https://api.ipify.org", timeout=timeout) as response:
            value = response.read().decode("ascii", errors="ignore").strip()
        if value and (value[0].isdigit() or value[0] in "abcdefABCDEF:"):
            return value
    except (urllib.error.URLError, TimeoutError, OSError):
        pass
    return None


def tcp_ping(server: dict[str, Any], timeout: float = 2.0) -> float:
    address = str(server["address"]).strip()
    if address.startswith("[") and address.endswith("]"):
        address = address[1:-1]
    started = time.perf_counter()
    with socket.create_connection((address, int(server["port"])), timeout=timeout):
        pass
    return (time.perf_counter() - started) * 1000.0


def normalize_server(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    row = dict(row)
    return {
        "id": int(row["id"]),
        "protocol": str(row.get("protocol") or ""),
        "address": str(row["address"]),
        "port": int(row["port"]),
        "remark": translate_remark(str(row.get("remark") or row["address"])),
        "is_active": int(row.get("is_active") or 0),
        "last_status": str(row.get("last_status") or "untested"),
        "last_latency_ms": row.get("last_latency_ms"),
    }


def load_servers_from_db(config_ids: list[int]) -> list[dict[str, Any]]:
    ids = [int(value) for value in config_ids]
    if not ids or not DB_PATH.exists():
        return []
    uri = f"file:{DB_PATH.as_posix()}?mode=ro"
    connection = sqlite3.connect(uri, uri=True, timeout=5)
    try:
        connection.row_factory = sqlite3.Row
        servers: list[dict[str, Any]] = []
        chunk_size = 500
        for start in range(0, len(ids), chunk_size):
            chunk = ids[start:start + chunk_size]
            placeholders = ",".join("?" for _ in chunk)
            rows = connection.execute(
                f"""
                SELECT id, protocol, address, port, remark, is_active,
                       last_status, last_latency_ms
                FROM configs
                WHERE id IN ({placeholders}) AND address != '127.0.0.1'
                ORDER BY id
                """,
                chunk,
            ).fetchall()
            servers.extend(normalize_server(row) for row in rows)
        return servers
    finally:
        connection.close()


def load_servers_from_api(config_ids: list[int]) -> list[dict[str, Any]]:
    wanted = set(int(value) for value in config_ids)
    if not wanted:
        return []
    servers: list[dict[str, Any]] = []
    page = 1
    while True:
        result = api_request("GET", f"/api/configs?limit=100&page={page}", timeout=10)
        for item in result.get("items", []):
            if int(item.get("id", 0)) in wanted and item.get("address") != "127.0.0.1":
                servers.append(normalize_server(item))
                wanted.discard(int(item["id"]))
        pagination = result.get("pagination", {})
        total_pages = int(pagination.get("totalPages") or page)
        if page >= total_pages or not wanted:
            break
        page += 1
    return sorted(servers, key=lambda item: item["id"])


def map_lines_to_ids(lines: list[str]) -> list[int]:
    if not lines:
        return []
    if not DB_PATH.exists():
        raise RuntimeError(f"База роутера не найдена: {DB_PATH}")
    connection = sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True, timeout=5)
    try:
        connection.row_factory = sqlite3.Row
        ids: list[int] = []
        seen: set[int] = set()
        for line in lines:
            row = connection.execute("SELECT id FROM configs WHERE raw_url = ?", (line,)).fetchone()
            if row is None:
                meta = parse_link_meta(line)
                if meta is not None:
                    row = connection.execute(
                        "SELECT id FROM configs WHERE config_hash = ?", (config_hash(meta),)
                    ).fetchone()
            if row is not None:
                ident = int(row["id"])
                if ident not in seen:
                    seen.add(ident)
                    ids.append(ident)
        return ids
    finally:
        connection.close()


def import_subscription_nodes(name: str, lines: list[str]) -> tuple[dict[str, Any], list[int]]:
    result = api_request(
        "POST",
        "/api/configs/import",
        {"rawText": "\n".join(lines), "name": name},
        timeout=30,
    )
    if not isinstance(result, dict):
        result = {}
    ids = map_lines_to_ids(lines)
    return result, ids


def kill_stale_router_xray() -> None:
    if os.name != "nt":
        return
    # Only Xray belonging to this router copy is eligible. Do not touch other
    # VPN/Xray processes or zapret2-gui.
    command = """
$processes = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
  Where-Object {
    $_.Name -like 'xray*' -and
    [string]$_.ExecutablePath -like '*OpenCode-Router*xray.exe' -and
    [string]$_.CommandLine -like '*OpenCode-Router*active-xray-config.json*'
  };
foreach ($process in $processes) {
  & taskkill.exe /PID $process.ProcessId /T /F 2>$null | Out-Null
}
"""
    try:
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def wait_for_proxy_ports(timeout: float = 6.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if port_open(PROXY_SOCKS_PORT) and port_open(PROXY_HTTP_PORT):
            return True
        time.sleep(0.15)
    return False


def find_opencode_script() -> Path:
    candidates = [
        resource_path("opencode-vpn-auto.ps1"),
        Path(__file__).resolve().parent / "opencode-vpn-auto.ps1",
        Path.home() / "opencode-vpn-auto.ps1",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    raise FileNotFoundError("Не найден opencode-vpn-auto.ps1")


def find_rotate_script() -> Path:
    candidates = [
        Path.home() / "OpenCodeVPN" / "vpn-rotate.ps1",
        Path(__file__).resolve().parent / "vpn-rotate.ps1",
        resource_path("vpn-rotate.ps1"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    raise FileNotFoundError("Не найден vpn-rotate.ps1")


def ensure_plugin_installed() -> bool:
    if PLUGIN_PATH.exists():
        return True
    for candidate in (
        Path(__file__).resolve().parent / "vpn-rotate.ts",
        resource_path("vpn-rotate.ts"),
    ):
        if candidate.exists():
            try:
                PLUGIN_PATH.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(candidate, PLUGIN_PATH)
                return True
            except OSError:
                pass
    return False


def run_rotation_script(reason: str, manual: bool, max_nodes: int) -> dict[str, Any]:
    script = find_rotate_script()
    command = [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script),
        "-Reason",
        reason,
        "-MaxNodesToTry",
        str(max_nodes),
        "-MinIntervalMs",
        "0" if manual else "1000",
    ]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=240,
        creationflags=flags,
        check=False,
    )
    text = (completed.stdout or "").strip()
    if not text:
        detail = (completed.stderr or "").strip()
        raise RuntimeError(
            detail or f"vpn-rotate.ps1 завершился с кодом {completed.returncode} без вывода"
        )
    line = [item for item in text.splitlines() if item.strip()][-1]
    try:
        result = json.loads(line)
    except json.JSONDecodeError as error:
        raise RuntimeError(f"Некорректный ответ vpn-rotate.ps1: {line[:300]}") from error
    if not isinstance(result, dict):
        raise RuntimeError("vpn-rotate.ps1 вернул не объект")
    return result


def opencode_environment() -> dict[str, str]:
    env = os.environ.copy()
    home = Path.home()
    values = {
        "OPENCODE_CONFIG_DIR": home / ".config" / "opencode",
        "XDG_CONFIG_HOME": home / ".config",
        "XDG_DATA_HOME": home / ".local" / "share",
        "XDG_STATE_HOME": home / ".local" / "state",
        "XDG_CACHE_HOME": home / ".cache",
        "OPENCODE_DB": home / ".local" / "share" / "opencode" / "opencode.db",
    }
    for key, value in values.items():
        if value.exists():
            env[key] = str(value)
    return env


def resource_path(name: str) -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS")) / name
    return Path(__file__).resolve().parent / name


def format_timestamp(value: str) -> str:
    if not value:
        return "—"
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone()
        return moment.strftime("%d.%m.%Y %H:%M")
    except ValueError:
        return value[:19]


def translate_reason(reason: str) -> str:
    value = (reason or "").lower()
    if value == "gui-manual":
        return "вручную"
    if "gui-watch" in value:
        return "лимит 429 (лог)"
    if value.startswith("http-429"):
        return "лимит 429 (плагин)"
    if value.startswith("retry-"):
        return "лимит 429 (повтор)"
    if value.startswith("auto-continue"):
        return "авто-продолжение"
    return reason or "—"


def rounded_polygon(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float, r: float, **kwargs: Any):
    r = max(0.0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    points = [
        x1 + r, y1, x1 + r, y1, x2 - r, y1, x2 - r, y1, x2, y1,
        x2, y1 + r, x2, y1 + r, x2, y2 - r, x2, y2 - r, x2, y2,
        x2 - r, y2, x2 - r, y2, x1 + r, y2, x1 + r, y2, x1, y2,
        x1, y2 - r, x1, y2 - r, x1, y1 + r, x1, y1 + r, x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, splinesteps=32, **kwargs)


def widget_bg(widget: tk.Misc, fallback: str = UI_BG) -> str:
    try:
        return str(widget.cget("bg"))
    except Exception:
        return fallback


class ToggleSwitch(tk.Canvas):
    """Small canvas switch bound to a BooleanVar."""

    def __init__(self, parent: tk.Misc, variable: tk.BooleanVar, command: Callable[[], None] | None = None):
        super().__init__(parent, width=46, height=24, bg=UI_SURFACE, highlightthickness=0, bd=0, cursor="hand2")
        self.variable = variable
        self.command = command
        self.bind("<Button-1>", self._on_click)
        self.variable.trace_add("write", lambda *_args: self._draw())
        self._draw()

    def _on_click(self, _event: tk.Event) -> None:
        self.variable.set(not bool(self.variable.get()))
        if self.command is not None:
            self.command()

    def _draw(self) -> None:
        self.delete("all")
        enabled = bool(self.variable.get())
        track = UI_ACCENT if enabled else "#2A3750"
        radius = 11.0
        self.create_oval(1, 1, 1 + 2 * radius, 1 + 2 * radius, fill=track, outline=track)
        self.create_oval(45 - 2 * radius, 1, 45, 1 + 2 * radius, fill=track, outline=track)
        self.create_rectangle(1 + radius, 1, 45 - radius, 23, fill=track, outline=track)
        center_x = 45 - 1 - radius if enabled else 1 + radius
        knob = 8.0
        self.create_oval(center_x - knob, 12 - knob, center_x + knob, 12 + knob, fill="#FFFFFF", outline="#FFFFFF")


class Card(tk.Frame):
    """Frame with a rounded painted backdrop, matching the installer cards."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        fill: str = UI_SURFACE,
        outline: str = UI_BORDER,
        radius: int = 12,
        **kwargs: Any,
    ):
        super().__init__(parent, bg=widget_bg(parent), highlightthickness=0, bd=0, **kwargs)
        self._fill = fill
        self._outline = outline
        self._radius = radius
        self._backdrop = tk.Canvas(self, bg=widget_bg(parent), highlightthickness=0, bd=0)
        self._backdrop.place(x=0, y=0, relwidth=1, relheight=1)
        self.bind("<Configure>", self._paint_backdrop)

    def _paint_backdrop(self, _event: tk.Event | None = None) -> None:
        width, height = self.winfo_width(), self.winfo_height()
        if width < 8 or height < 8:
            return
        canvas = self._backdrop
        canvas.delete("all")
        rounded_polygon(
            canvas, 1, 1, width - 1, height - 1, self._radius, fill=self._outline, outline=""
        )
        rounded_polygon(
            canvas, 2, 2, width - 2, height - 2, self._radius - 1, fill=self._fill, outline=""
        )


def make_card(parent: tk.Misc, **kwargs: Any) -> Card:
    return Card(parent, **kwargs)


class PillButton(tk.Canvas):
    """Rounded canvas button with hover, pressed, focus and disabled states."""

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        command: Callable[[], Any] | None = None,
        *,
        kind: str = "secondary",
        width: int | None = None,
        height: int = 38,
        padx: int = 15,
        font: tuple[Any, ...] = UI_FONT_SEMIBOLD,
    ):
        self._parent_bg = widget_bg(parent)
        self._fixed_width = width
        self._padx = padx
        self._bh = height
        self._text = text
        self.command = command
        self.kind = kind
        self._font = font
        self._font_obj = tkfont.Font(root=parent, font=font)
        self._hover = False
        self._pressed = False
        self._focused = False
        self._enabled = True
        self._bw = self._measure(text)
        super().__init__(
            parent, width=self._bw, height=height, bg=self._parent_bg,
            highlightthickness=0, bd=0, takefocus=1, cursor="hand2",
        )
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        self.bind("<Return>", self._on_key)
        self.bind("<KeyPress-space>", self._on_key)
        self._draw()

    def _measure(self, text: str) -> int:
        if self._fixed_width:
            return self._fixed_width
        return max(48, self._font_obj.measure(text) + 2 * self._padx)

    def _palette(self) -> tuple[str, str, str]:
        if self.kind == "primary":
            if not self._enabled:
                return "#243453", "#31466C", "#71809A"
            if self._pressed:
                return UI_ACCENT_DARK, UI_ACCENT_DARK, "#FFFFFF"
            if self._hover:
                return UI_ACCENT_HOVER, UI_ACCENT_HOVER, "#FFFFFF"
            return UI_ACCENT, UI_ACCENT, "#FFFFFF"
        if self.kind == "danger":
            if not self._enabled:
                return self._parent_bg, self._parent_bg, "#6B5B62"
            if self._pressed:
                return "#3A252E", "#3A252E", "#FFD5D5"
            if self._hover:
                return "#2E2028", "#2E2028", "#FFC2C2"
            return "#251A21", "#251A21", "#F0A3A3"
        if self.kind == "ghost":
            if not self._enabled:
                return self._parent_bg, self._parent_bg, "#54627A"
            if self._pressed:
                return "#1D283C", "#1D283C", UI_TEXT
            if self._hover:
                return "#161F2F", "#161F2F", UI_TEXT
            return self._parent_bg, self._parent_bg, "#9DB0D2"
        if not self._enabled:
            return self._parent_bg, self._parent_bg, "#54627A"
        if self._pressed:
            return "#25344C", "#25344C", UI_TEXT
        if self._hover:
            return "#1E2A3D", "#1E2A3D", UI_TEXT
        return "#17202F", "#17202F", "#D3DCEC"

    def _draw(self) -> None:
        self.delete("all")
        fill, outline, fg = self._palette()
        radius = 11
        inset = 3 if (self._focused and self._enabled) else 1
        if inset > 1:
            rounded_polygon(self, 0, 0, self._bw, self._bh, radius + 2, fill=UI_ACCENT_SOFT, outline="")
        rounded_polygon(
            self, inset, inset, self._bw - inset, self._bh - inset, radius, fill=outline, outline=""
        )
        rounded_polygon(
            self, inset + 1, inset + 1, self._bw - inset - 1, self._bh - inset - 1,
            radius - 1, fill=fill, outline="",
        )
        self.create_text(self._bw / 2, self._bh / 2 - 0.5, text=self._text, fill=fg, font=self._font)

    def invoke(self) -> None:
        if self._enabled and self.command is not None:
            self.command()

    def configure(self, cnf: Any = None, **kw: Any) -> Any:
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
            cnf = None
        state = kw.pop("state", None)
        text = kw.pop("text", None)
        redraw = False
        if text is not None:
            self._text = str(text)
            self._bw = self._measure(self._text)
            super().configure(width=self._bw)
            redraw = True
        if state is not None:
            self._enabled = str(state).lower() != "disabled"
            self._pressed = False
            super().configure(cursor="hand2" if self._enabled else "arrow")
            redraw = True
        if kw:
            super().configure(**kw)
        if redraw:
            self._draw()
        return None

    config = configure

    def cget(self, key: str) -> Any:
        if key == "text":
            return self._text
        if key == "state":
            return "normal" if self._enabled else "disabled"
        return super().cget(key)

    def _on_enter(self, _event: tk.Event | None = None) -> None:
        self._hover = True
        self._draw()

    def _on_leave(self, _event: tk.Event | None = None) -> None:
        self._hover = False
        self._pressed = False
        self._draw()

    def _on_press(self, _event: tk.Event | None = None) -> None:
        if self._enabled:
            self._pressed = True
            self.focus_set()
            self._draw()

    def _inside(self) -> bool:
        x, y = self.winfo_pointerxy()
        return (
            0 <= x - self.winfo_rootx() < self._bw
            and 0 <= y - self.winfo_rooty() < self._bh
        )

    def _on_release(self, _event: tk.Event | None = None) -> None:
        was_pressed = self._pressed
        self._pressed = False
        self._draw()
        if was_pressed and self._enabled and self._inside():
            self.invoke()

    def _on_key(self, _event: tk.Event | None = None) -> str:
        if self._enabled:
            self.invoke()
        return "break"

    def _on_focus_in(self, _event: tk.Event | None = None) -> None:
        self._focused = True
        self._draw()

    def _on_focus_out(self, _event: tk.Event | None = None) -> None:
        self._focused = False
        self._draw()


def make_button(
    parent: tk.Misc,
    text: str,
    command: Callable[[], Any] | None,
    style: str = "TButton",
    **kwargs: Any,
) -> PillButton:
    kinds = {
        "Accent.TButton": "primary",
        "BigAccent.TButton": "primary",
        "Danger.TButton": "danger",
        "Ghost.TButton": "ghost",
    }
    kind = kinds.get(style, "secondary")
    if style == "BigAccent.TButton":
        kwargs.setdefault("height", 44)
        kwargs.setdefault("padx", 22)
        kwargs.setdefault("font", ("Segoe UI Semibold", 11))
    return PillButton(parent, text, command, kind=kind, **kwargs)


class RoundEntry(tk.Canvas):
    """Rounded input; key bindings are forwarded to the inner Entry."""

    def __init__(
        self,
        parent: tk.Misc,
        textvariable: tk.StringVar | None = None,
        width: int = 220,
        height: int = 38,
    ):
        self._bw = width
        self._bh = height
        self._focused = False
        super().__init__(
            parent, width=width, height=height, bg=widget_bg(parent),
            highlightthickness=0, bd=0,
        )
        self._entry = tk.Entry(
            self, textvariable=textvariable, bg=UI_INPUT, fg=UI_TEXT,
            insertbackground=UI_TEXT, selectbackground=UI_ACCENT_SOFT,
            selectforeground=UI_TEXT, relief="flat", bd=0, highlightthickness=0,
            font=(UI_FONT, 10),
        )
        self._window = self.create_window(
            12, height / 2, anchor="w", window=self._entry, height=height - 14
        )
        self._entry.bind("<FocusIn>", self._on_focus_in, add="+")
        self._entry.bind("<FocusOut>", self._on_focus_out, add="+")
        tk.Canvas.bind(self, "<Configure>", self._on_configure)
        tk.Canvas.bind(self, "<Button-1>", lambda _event: self._entry.focus_set())
        self._draw()

    def bind(self, sequence: str | None = None, func: Any = None, add: Any = None) -> Any:
        return self._entry.bind(sequence, func, add=add)

    def _on_configure(self, event: tk.Event) -> None:
        self._bw, self._bh = event.width, event.height
        self.coords(self._window, 12, event.height / 2)
        self.itemconfigure(self._window, width=max(10, event.width - 24), height=max(10, event.height - 14))
        self._draw()

    def _on_focus_in(self, _event: tk.Event) -> None:
        self._focused = True
        self._draw()

    def _on_focus_out(self, _event: tk.Event) -> None:
        self._focused = False
        self._draw()

    def focus_set(self) -> None:
        self._entry.focus_set()

    def _draw(self) -> None:
        self.delete("bg")
        outline = UI_ACCENT if self._focused else UI_BORDER
        id_border = rounded_polygon(
            self, 1, 1, self._bw - 1, self._bh - 1, 11, fill=outline, outline="", tags="bg"
        )
        id_fill = rounded_polygon(
            self, 2, 2, self._bw - 2, self._bh - 2, 10, fill=UI_INPUT, outline="", tags="bg"
        )
        self.tag_lower(id_border)
        self.tag_lower(id_fill)
        self.tag_lower(self._window)


class NavButton(tk.Canvas):
    """Sidebar navigation pill with hover and active states."""

    def __init__(self, parent: tk.Misc, icon: str, label: str, command: Callable[[], Any]):
        self._icon = icon
        self._label = label
        self.command = command
        self._active = False
        self._hover = False
        super().__init__(
            parent, height=40, bg=widget_bg(parent, UI_SIDEBAR),
            highlightthickness=0, bd=0, cursor="hand2",
        )
        self.bind("<Configure>", lambda _event: self._draw())
        self.bind("<Button-1>", lambda _event: self.command())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Return>", lambda _event: self.command())

    def set_active(self, active: bool) -> None:
        if self._active != active:
            self._active = active
            self._draw()

    def _on_enter(self, _event: tk.Event | None = None) -> None:
        self._hover = True
        self._draw()

    def _on_leave(self, _event: tk.Event | None = None) -> None:
        self._hover = False
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        width = max(self.winfo_width(), 20)
        height = max(self.winfo_height(), 20)
        if self._active:
            rounded_polygon(self, 1, 1, width - 1, height - 1, 10, fill=UI_NAV_ACTIVE, outline="")
        elif self._hover:
            rounded_polygon(self, 1, 1, width - 1, height - 1, 10, fill=UI_NAV_HOVER, outline="")
        icon_color = "#C6D2E6" if self._active else ("#9BA9C0" if self._hover else "#6F7F99")
        text_color = UI_TEXT if (self._active or self._hover) else UI_MUTED
        self.create_text(
            22, height / 2, text=self._icon, fill=icon_color,
            font=("Segoe UI Symbol", 10, "bold" if self._active else "normal"),
        )
        self.create_text(
            44, height / 2 - 0.5, text=self._label, fill=text_color, anchor="w",
            font=("Segoe UI Semibold", 10) if self._active else (UI_FONT, 10),
        )


class OpenCodeVpnGui:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.closed = False
        self.servers: list[dict[str, Any]] = []
        self.server_by_id: dict[int, dict[str, Any]] = {}
        self.ping_results: dict[int, str] = {}
        self.row_by_id: dict[int, str] = {}
        self.active_id: int | None = None
        self.router_process: subprocess.Popen[bytes] | None = None
        self.router_online = False
        self.current_page = "overview"
        self.settings = load_settings()
        APP_DIR.mkdir(parents=True, exist_ok=True)
        self.logger = EventLogger(self.settings["logging"], self.append_log)
        self.rotating = False
        self.last_auto_trigger = 0.0
        self.last_history_signature: str | None = None
        self.watcher_thread: threading.Thread | None = None
        self.sub_loading: set[str] = set()
        self.log_buffer: list[str] = []
        self.tray: vx.TrayIcon | None = None
        self._exiting = False
        self._tray_hint_shown = False
        self._diag_running = False
        self.last_diag: list[dict[str, str]] = []
        self._watchdog_running = False
        self._want_connected = bool(self.settings.get("want_connected", False))
        self._watchdog_fast_until = 0.0
        self._watchdog_failures = 0
        self._watchdog_last_reconnect = 0.0
        self._watchdog_last_notify = 0.0
        self._last_watchdog_check = 0.0
        self._router_failures = 0
        self._last_router_restart = 0.0
        self._sub_retry: dict[str, dict[str, Any]] = {}
        self._sub_alerts: set[str] = set()
        self.seed_default_subscription()

        self.title_var = tk.StringVar(value=PAGE_TITLES["overview"][0])
        self.subtitle_var = tk.StringVar(value=PAGE_TITLES["overview"][1])
        self.status_var = tk.StringVar(value="Роутер: проверка…")
        self.hero_state_var = tk.StringVar(value="ПРОВЕРКА СОСТОЯНИЯ")
        self.hero_sub_var = tk.StringVar(value="Узел не выбран")
        self.ip_var = tk.StringVar(value="—")
        self.stat_sub_var = tk.StringVar(value=self.current_subscription_name())
        self.stat_nodes_var = tk.StringVar(value="0")
        self.rotation_var = tk.StringVar(value="—")
        self.auto_state_var = tk.StringVar(
            value="Включена" if self.settings["auto_rotate"] else "Выключена"
        )
        self.plugin_var = tk.StringVar(value="Плагин OpenCode: проверка…")
        self.nodes_sub_var = tk.StringVar(value="Подписка не выбрана")
        self.search_var = tk.StringVar()
        self.sub_name_var = tk.StringVar()
        self.sub_url_var = tk.StringVar()
        self.sub_status_var = tk.StringVar(value="Состояние подписки: —")
        self.log_filter_var = tk.StringVar()
        self.logging_var = tk.BooleanVar(value=self.settings["logging"])
        self.auto_rotate_var = tk.BooleanVar(value=self.settings["auto_rotate"])
        self.watch_log_var = tk.BooleanVar(value=self.settings["watch_opencode_log"])
        self.failover_var = tk.BooleanVar(value=self.settings["auto_failover"])
        self.tray_var = tk.BooleanVar(value=self.settings["minimize_to_tray"])
        self.autostart_var = tk.BooleanVar(value=self.settings["autostart"])
        self.attempts_var = tk.IntVar(value=self.settings["max_attempts"])
        self.cooldown_var = tk.IntVar(value=self.settings["cooldown_seconds"])
        self.interval_var = tk.IntVar(value=self.settings["min_interval_seconds"])
        self.sub_refresh_var = tk.IntVar(value=self.settings["sub_refresh_hours"])
        self.diag_summary_var = tk.StringVar(value="Проверка ещё не выполнялась")
        self.diag_rows: dict[str, dict[str, Any]] = {}

        self.build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(150, self.startup)

    # --- subscriptions registry -------------------------------------------------

    def subscriptions(self) -> list[dict[str, Any]]:
        return self.settings.setdefault("subscriptions", [])

    def seed_default_subscription(self) -> None:
        if self.subscriptions():
            active_id = self.settings.get("active_subscription_id")
            if not any(sub["id"] == active_id for sub in self.subscriptions()):
                self.settings["active_subscription_id"] = self.subscriptions()[0]["id"]
            # Re-save on startup so legacy plaintext subscription URLs are encrypted at rest.
            save_settings(self.settings)
            return
        if not DEFAULT_SUBSCRIPTION_URL:
            return
        sub = {
            "id": DEFAULT_SUBSCRIPTION_ID,
            "name": DEFAULT_SUBSCRIPTION_NAME,
            "url": DEFAULT_SUBSCRIPTION_URL,
            "config_ids": [],
            "updated_at": "",
        }
        self.settings["subscriptions"] = [sub]
        self.settings["active_subscription_id"] = sub["id"]
        save_settings(self.settings)
        write_active_subscription_file(sub)

    def current_subscription(self) -> dict[str, Any] | None:
        active_id = self.settings.get("active_subscription_id")
        for sub in self.subscriptions():
            if sub["id"] == active_id:
                return sub
        return None

    def find_subscription(self, sub_id: str) -> dict[str, Any] | None:
        for sub in self.subscriptions():
            if sub["id"] == sub_id:
                return sub
        return None

    def current_subscription_name(self) -> str:
        sub = self.current_subscription()
        return sub["name"] if sub else "Нет подписки"

    def sync_active_subscription_file(self) -> None:
        write_active_subscription_file(self.current_subscription())

    # --- styling ---------------------------------------------------------------

    def configure_style(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            try:
                style.theme_use("vista")
            except tk.TclError:
                pass

        self.root.configure(bg=UI_BG)
        base_font = ("Segoe UI", 10)
        style.configure(".", background=UI_BG, foreground=UI_TEXT, font=base_font, troughcolor=UI_SURFACE_2)
        style.configure("TFrame", background=UI_BG)
        style.configure("TLabel", background=UI_BG, foreground=UI_TEXT, font=base_font)

        style.configure(
            "Modern.TSpinbox", fieldbackground=UI_INPUT, foreground=UI_TEXT,
            insertcolor=UI_TEXT, bordercolor=UI_BORDER, lightcolor=UI_INPUT,
            darkcolor=UI_INPUT, arrowcolor=UI_MUTED, arrowsize=12, padding=(8, 6),
        )
        style.map(
            "Modern.TSpinbox",
            bordercolor=[("focus", UI_ACCENT)],
            lightcolor=[("focus", UI_ACCENT)],
            darkcolor=[("focus", UI_ACCENT)],
            arrowcolor=[("active", UI_TEXT)],
        )

        style.configure(
            "Modern.Treeview", background=UI_SURFACE, fieldbackground=UI_SURFACE,
            foreground=UI_TEXT, rowheight=36, bordercolor=UI_SURFACE, borderwidth=0,
            relief="flat", lightcolor=UI_SURFACE, darkcolor=UI_SURFACE,
            font=(UI_FONT, 10),
        )
        style.configure(
            "Modern.Treeview.Heading", background=UI_SURFACE, foreground=UI_MUTED,
            font=("Segoe UI Semibold", 9), padding=(10, 6), relief="flat",
            bordercolor=UI_SURFACE, lightcolor=UI_SURFACE, darkcolor=UI_SURFACE,
        )
        style.map(
            "Modern.Treeview.Heading",
            background=[("active", UI_SURFACE)],
            foreground=[("active", UI_TEXT)],
        )
        style.map(
            "Modern.Treeview",
            background=[("selected", "#1C2A42")],
            foreground=[("selected", "#FFFFFF")],
        )
        style.configure(
            "Vertical.TScrollbar", background="#24324B", troughcolor=UI_SURFACE,
            bordercolor=UI_SURFACE, arrowcolor=UI_MUTED, lightcolor="#24324B",
            darkcolor="#24324B", arrowsize=11, relief="flat", gripcount=0, borderwidth=0,
        )
        style.map(
            "Vertical.TScrollbar",
            background=[("active", "#31466C"), ("pressed", UI_ACCENT)],
        )

    def apply_dark_titlebar(self) -> None:
        if os.name != "nt":
            return
        try:
            self.root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            enabled = ctypes.c_int(1)
            for attribute in (20, 19):
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attribute, ctypes.byref(enabled), ctypes.sizeof(enabled)
                )
            corner = ctypes.c_int(2)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, 33, ctypes.byref(corner), ctypes.sizeof(corner)
            )
        except Exception:
            pass

    # --- layout ----------------------------------------------------------------

    def build_ui(self) -> None:
        self.root.title(WINDOW_TITLE)
        self.root.geometry("1360x880")
        self.root.minsize(1280, 720)
        icon_path = resource_path("assets/app.ico")
        if icon_path.exists():
            try:
                self.root.iconbitmap(default=str(icon_path))
            except tk.TclError:
                pass
        self.configure_style()
        self.apply_dark_titlebar()

        self.sidebar = tk.Frame(self.root, bg=UI_SIDEBAR, width=240)
        self.sidebar.pack(side=tk.LEFT, fill=tk.Y)
        self.sidebar.pack_propagate(False)
        self.build_sidebar()

        self.main = tk.Frame(self.root, bg=UI_BG)
        self.main.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        topbar = tk.Frame(self.main, bg=UI_BG)
        topbar.pack(fill=tk.X, padx=26, pady=(20, 14))
        heading = tk.Frame(topbar, bg=UI_BG)
        heading.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(
            heading, textvariable=self.title_var, bg=UI_BG, fg=UI_TEXT,
            font=("Segoe UI Semibold", 23),
        ).pack(anchor="w")
        tk.Label(
            heading, textvariable=self.subtitle_var, bg=UI_BG, fg=UI_MUTED,
            font=(UI_FONT, 10),
        ).pack(anchor="w", pady=(2, 0))

        self.page_host = tk.Frame(self.main, bg=UI_BG)
        self.page_host.pack(fill=tk.BOTH, expand=True, padx=26, pady=(0, 22))

        self.pages: dict[str, tk.Frame] = {}
        self.pages["overview"] = tk.Frame(self.page_host, bg=UI_BG)
        self.pages["nodes"] = tk.Frame(self.page_host, bg=UI_BG)
        self.pages["subs"] = tk.Frame(self.page_host, bg=UI_BG)
        self.pages["diag"] = tk.Frame(self.page_host, bg=UI_BG)
        self.pages["log"] = tk.Frame(self.page_host, bg=UI_BG)
        for page in self.pages.values():
            page.place(relx=0, rely=0, relwidth=1, relheight=1)

        self.build_overview_tab(self.pages["overview"])
        self.build_nodes_tab(self.pages["nodes"])
        self.build_subs_tab(self.pages["subs"])
        self.build_diag_tab(self.pages["diag"])
        self.build_log_tab(self.pages["log"])
        self.render_subscriptions()
        self.show_page("overview")

        if self.logger.enabled and LOG_PATH.exists():
            try:
                lines = LOG_PATH.read_text(encoding="utf-8", errors="replace").splitlines()[-150:]
                for line in lines:
                    # Do not append old file contents to the file again.
                    self.append_log(line)
            except OSError:
                pass

    def build_sidebar(self) -> None:
        brand = tk.Frame(self.sidebar, bg=UI_SIDEBAR)
        brand.pack(fill=tk.X, padx=16, pady=(24, 18))
        logo_path = resource_path("assets/logo-64.png")
        self._brand_logo: tk.PhotoImage | None = None
        if logo_path.exists():
            try:
                self._brand_logo = tk.PhotoImage(file=str(logo_path))
                tk.Label(brand, image=self._brand_logo, bg=UI_SIDEBAR, bd=0).pack(side=tk.LEFT)
            except tk.TclError:
                self._brand_logo = None
        if self._brand_logo is None:
            logo = tk.Canvas(brand, width=48, height=48, bg=UI_SIDEBAR, highlightthickness=0)
            logo.pack(side=tk.LEFT)
            rounded_polygon(logo, 1, 1, 47, 47, 13, fill=UI_ACCENT, outline="")
            logo.create_text(24, 24, text="OC", fill="#FFFFFF", font=("Segoe UI Semibold", 12))
        names = tk.Frame(brand, bg=UI_SIDEBAR)
        names.pack(side=tk.LEFT, padx=(8, 0))
        tk.Label(
            names, text="OpenCode VPN", bg=UI_SIDEBAR, fg=UI_TEXT,
            font=("Segoe UI Semibold", 13),
        ).pack(anchor="w")
        tk.Label(
            names, text="панель управления", bg=UI_SIDEBAR, fg=UI_MUTED, font=(UI_FONT, 9),
        ).pack(anchor="w")

        tk.Frame(self.sidebar, bg=UI_DIVIDER, height=1).pack(fill=tk.X, padx=18, pady=(0, 14))

        self.nav_items: dict[str, NavButton] = {}
        nav_buttons = (
            ("overview", "◉", "Обзор"),
            ("nodes", "▦", "Узлы"),
            ("subs", "◎", "Подписки"),
            ("diag", "✚", "Диагностика"),
            ("log", "≡", "Журнал"),
        )
        for key, icon, label in nav_buttons:
            item = NavButton(
                self.sidebar, icon, label, lambda page_key=key: self.show_page(page_key)
            )
            item.pack(fill=tk.X, padx=12, pady=3)
            self.nav_items[key] = item

        footer = tk.Frame(self.sidebar, bg=UI_SIDEBAR)
        footer.pack(side=tk.BOTTOM, fill=tk.X, padx=18, pady=18)
        tk.Frame(footer, bg=UI_DIVIDER, height=1).pack(fill=tk.X, pady=(0, 14))
        router_row = tk.Frame(footer, bg=UI_SIDEBAR)
        router_row.pack(fill=tk.X)
        self.router_dot = tk.Canvas(router_row, width=10, height=10, bg=UI_SIDEBAR, highlightthickness=0)
        self.router_dot.pack(side=tk.LEFT, padx=(0, 8))
        self.router_dot_id = self.router_dot.create_oval(1, 1, 9, 9, fill=UI_MUTED, outline="")
        tk.Label(
            router_row, textvariable=self.status_var, bg=UI_SIDEBAR, fg=UI_MUTED,
            font=(UI_FONT, 9),
        ).pack(side=tk.LEFT)
        tk.Label(
            footer, text=f"v{APP_VERSION}", bg=UI_SIDEBAR, fg="#41506A",
            font=(UI_FONT, 9),
        ).pack(anchor="w", pady=(12, 0))

    def show_page(self, page_key: str) -> None:
        if page_key not in self.pages:
            return
        self.current_page = page_key
        for key, item in self.nav_items.items():
            item.set_active(key == page_key)
        title, subtitle = PAGE_TITLES[page_key]
        self.title_var.set(title)
        self.subtitle_var.set(subtitle)
        self.pages[page_key].tkraise()
        if page_key == "diag" and not self._diag_running and not self.last_diag:
            self.root.after(60, self.run_diagnostics)

    # --- overview page ----------------------------------------------------------

    def _stat_card(self, parent: tk.Misc, caption: str, variable: tk.StringVar) -> tk.Frame:
        card = make_card(parent)
        tk.Label(
            card, text=caption.upper(), bg=UI_SURFACE, fg=UI_MUTED,
            font=("Segoe UI Semibold", 8),
        ).pack(anchor="w", padx=18, pady=(14, 0))
        value_label = tk.Label(
            card, textvariable=variable, bg=UI_SURFACE, fg=UI_TEXT,
            font=("Segoe UI Semibold", 12), anchor="w", justify="left", wraplength=200,
        )
        value_label.pack(anchor="w", padx=18, pady=(4, 15))
        card.bind(
            "<Configure>",
            lambda event, label=value_label: label.configure(wraplength=max(90, event.width - 36)),
            add="+",
        )
        return card

    def build_overview_tab(self, parent: tk.Frame) -> None:
        hero = make_card(parent)
        hero.pack(fill=tk.X)

        left = tk.Frame(hero, bg=UI_SURFACE)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=24, pady=20)
        state_row = tk.Frame(left, bg=UI_SURFACE)
        state_row.pack(anchor="w")
        self.hero_dot = tk.Canvas(state_row, width=10, height=10, bg=UI_SURFACE, highlightthickness=0)
        self.hero_dot.pack(side=tk.LEFT, padx=(0, 8))
        self.hero_dot_id = self.hero_dot.create_oval(1, 1, 9, 9, fill=UI_MUTED, outline="")
        self.hero_state_label = tk.Label(
            state_row, textvariable=self.hero_state_var, bg=UI_SURFACE, fg=UI_TEXT,
            font=("Segoe UI Semibold", 10),
        )
        self.hero_state_label.pack(side=tk.LEFT)
        tk.Label(
            left, textvariable=self.hero_sub_var, bg=UI_SURFACE, fg=UI_MUTED, font=(UI_FONT, 10),
        ).pack(anchor="w", pady=(8, 0))
        tk.Label(
            left, text="IP ЧЕРЕЗ VPN", bg=UI_SURFACE, fg=UI_MUTED, font=("Segoe UI Semibold", 8),
        ).pack(anchor="w", pady=(14, 0))
        tk.Label(
            left, textvariable=self.ip_var, bg=UI_SURFACE, fg=UI_TEXT,
            font=("Consolas", 26, "bold"),
        ).pack(anchor="w", pady=(2, 0))

        right = tk.Frame(hero, bg=UI_SURFACE)
        right.pack(side=tk.RIGHT, padx=24, pady=20)
        buttons = tk.Frame(right, bg=UI_SURFACE)
        buttons.pack(anchor="e")
        self.rotate_button = make_button(
            buttons, "Сменить IP", self.rotate_now, "BigAccent.TButton", width=160, height=44,
        )
        self.rotate_button.pack(side=tk.LEFT, padx=(0, 10))
        self.disconnect_button = make_button(
            buttons, "Отключить VPN", self.disconnect_vpn, "Danger.TButton", width=150, height=44,
        )
        self.disconnect_button.pack(side=tk.LEFT)
        buttons2 = tk.Frame(right, bg=UI_SURFACE)
        buttons2.pack(anchor="e", pady=(10, 0))
        make_button(
            buttons2, "Обновить статус", lambda: self.refresh_status(), "Ghost.TButton",
            height=36, padx=14,
        ).pack(side=tk.LEFT, padx=(0, 8))
        make_button(
            buttons2, "Запустить роутер", self.start_router_from_gui, "Ghost.TButton",
            height=36, padx=14,
        ).pack(side=tk.LEFT)

        stats = tk.Frame(parent, bg=UI_BG)
        stats.pack(fill=tk.X, pady=(12, 0))
        for column in range(4):
            stats.columnconfigure(column, weight=1, uniform="stat")
        stat_cards = (
            ("Авто-ротация", self.auto_state_var),
            ("Активная подписка", self.stat_sub_var),
            ("Узлов в подписке", self.stat_nodes_var),
            ("Последняя ротация", self.rotation_var),
        )
        for column, (caption, variable) in enumerate(stat_cards):
            card = self._stat_card(stats, caption, variable)
            card.grid(row=0, column=column, sticky="nsew", padx=(0, 12) if column < 3 else 0)

        bottom = tk.Frame(parent, bg=UI_BG)
        bottom.pack(fill=tk.BOTH, expand=True, pady=(12, 0))
        bottom.columnconfigure(0, weight=3)
        bottom.columnconfigure(1, weight=2)
        bottom.rowconfigure(0, weight=1)

        history_card = make_card(bottom)
        history_card.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        history_card.columnconfigure(0, weight=1)
        history_card.rowconfigure(1, weight=1)
        tk.Label(
            history_card, text="История ротаций", bg=UI_SURFACE, fg=UI_TEXT,
            font=("Segoe UI Semibold", 12),
        ).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 0))
        history_columns = ("time", "nodes", "ip", "reason", "result")
        self.history_tree = ttk.Treeview(
            history_card, columns=history_columns, show="headings", selectmode="browse",
            style="Modern.Treeview", height=6,
        )
        history_headings = {
            "time": "Время", "nodes": "Узел", "ip": "IP", "reason": "Причина", "result": "Итог",
        }
        history_widths = {"time": 100, "nodes": 100, "ip": 190, "reason": 140, "result": 55}
        for column in history_columns:
            self.history_tree.heading(column, text=history_headings[column])
            self.history_tree.column(column, width=history_widths[column], anchor="w")
        history_scroll = ttk.Scrollbar(
            history_card, orient=tk.VERTICAL, command=self.history_tree.yview,
        )
        self.history_tree.configure(yscrollcommand=history_scroll.set)
        self.history_tree.grid(row=1, column=0, sticky="nsew", padx=(12, 0), pady=(10, 12))
        history_scroll.grid(row=1, column=1, sticky="ns", padx=(0, 8), pady=(10, 12))

        settings_card = make_card(bottom)
        settings_card.grid(row=0, column=1, sticky="nsew")
        settings_card.columnconfigure(0, weight=1)
        tk.Label(
            settings_card, text="Настройки", bg=UI_SURFACE, fg=UI_TEXT,
            font=("Segoe UI Semibold", 12),
        ).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 4))

        def add_toggle(row: int, text: str, variable: tk.BooleanVar, command: Callable[[], None]) -> None:
            row_frame = tk.Frame(settings_card, bg=UI_SURFACE)
            row_frame.grid(row=row, column=0, sticky="ew", padx=16, pady=4)
            row_frame.columnconfigure(0, weight=1)
            tk.Label(
                row_frame, text=text, bg=UI_SURFACE, fg=UI_TEXT, font=("Segoe UI", 10),
            ).grid(row=0, column=0, sticky="w")
            ToggleSwitch(row_frame, variable, command).grid(row=0, column=1, sticky="e")

        add_toggle(1, "Авто-ротация при 429", self.auto_rotate_var, self.toggle_auto_rotate)
        add_toggle(2, "Следить за логом OpenCode", self.watch_log_var, self.toggle_watch_log)
        add_toggle(3, "Вести лог в файл", self.logging_var, self.toggle_logging)
        add_toggle(4, "Сворачивать в трей при закрытии", self.tray_var, self.toggle_tray)
        add_toggle(5, "Автозапуск с Windows", self.autostart_var, self.toggle_autostart)
        add_toggle(6, "Авто-failover на следующий узел", self.failover_var, self.toggle_failover)

        def add_spin(row: int, text: str, variable: tk.IntVar, upper: int, save: Callable[[], None]) -> None:
            spin_row = tk.Frame(settings_card, bg=UI_SURFACE)
            spin_row.grid(row=row, column=0, sticky="ew", padx=16, pady=(4, 2))
            spin_row.columnconfigure(0, weight=1)
            tk.Label(
                spin_row, text=text, bg=UI_SURFACE, fg=UI_TEXT, font=("Segoe UI", 10),
            ).grid(row=0, column=0, sticky="w")
            spin = ttk.Spinbox(
                spin_row, from_=0, to=upper, width=6, textvariable=variable,
                style="Modern.TSpinbox", command=save,
            )
            spin.grid(row=0, column=1, sticky="e")
            spin.bind("<FocusOut>", lambda _event: save())
            spin.bind("<Return>", lambda _event: save())

        add_spin(7, "Мин. интервал, с", self.interval_var, 3600, self.save_interval)
        add_spin(8, "Автообновление подписки, ч (0 — выкл.)", self.sub_refresh_var, 168, self.save_refresh_hours)

        tk.Label(
            settings_card, textvariable=self.plugin_var, bg=UI_SURFACE, fg=UI_MUTED,
            font=("Segoe UI", 9), justify="left", wraplength=330,
        ).grid(row=9, column=0, sticky="w", padx=16, pady=(8, 12))

    # --- nodes page ---------------------------------------------------------------

    def build_nodes_tab(self, parent: tk.Frame) -> None:
        toolbar = make_card(parent)
        toolbar.pack(fill=tk.X)
        inner = tk.Frame(toolbar, bg=UI_SURFACE)
        inner.pack(fill=tk.X, padx=14, pady=12)
        buttons = (
            ("Обновить список", self.refresh_servers, "TButton"),
            ("Пинг всех (TCP)", self.ping_all, "TButton"),
            ("Пинг выбранного", self.ping_selected, "TButton"),
            ("Подключить лучший узел", self.connect_best_node, "Accent.TButton"),
            ("Подключить выбранный", self.activate_selected, "TButton"),
            ("Запустить OpenCode CLI", self.start_opencode, "TButton"),
        )
        for text, command, button_style in buttons:
            button = make_button(inner, text, command, button_style, height=38, padx=14)
            button.pack(side=tk.LEFT, padx=(0, 8))
            if text == "Подключить выбранный":
                self.connect_button = button
            elif text == "Подключить лучший узел":
                self.connect_best_button = button
            elif text == "Запустить OpenCode CLI":
                self.opencode_button = button

        options = make_card(parent)
        options.pack(fill=tk.X, pady=(10, 0))
        options_inner = tk.Frame(options, bg=UI_SURFACE)
        options_inner.pack(fill=tk.X, padx=14, pady=10)
        tk.Label(
            options_inner, text="CLI: попыток", bg=UI_SURFACE, fg=UI_MUTED, font=("Segoe UI", 9),
        ).pack(side=tk.LEFT)
        attempts_spin = ttk.Spinbox(
            options_inner, from_=1, to=5, width=4, textvariable=self.attempts_var,
            style="Modern.TSpinbox", command=self.save_cli_options,
        )
        attempts_spin.pack(side=tk.LEFT, padx=(6, 14))
        attempts_spin.bind("<FocusOut>", lambda _event: self.save_cli_options())
        tk.Label(
            options_inner, text="Cooldown, с:", bg=UI_SURFACE, fg=UI_MUTED, font=("Segoe UI", 9),
        ).pack(side=tk.LEFT)
        cooldown_spin = ttk.Spinbox(
            options_inner, from_=0, to=3600, width=6, textvariable=self.cooldown_var,
            style="Modern.TSpinbox", command=self.save_cli_options,
        )
        cooldown_spin.pack(side=tk.LEFT, padx=(6, 14))
        cooldown_spin.bind("<FocusOut>", lambda _event: self.save_cli_options())
        tk.Label(
            options_inner, textvariable=self.nodes_sub_var, bg=UI_SURFACE, fg=UI_MUTED,
            font=("Segoe UI", 9),
        ).pack(side=tk.RIGHT)

        search_card = make_card(parent)
        search_card.pack(fill=tk.X, pady=(10, 0))
        search_row = tk.Frame(search_card, bg=UI_SURFACE)
        search_row.pack(fill=tk.X, padx=14, pady=10)
        search_row.columnconfigure(1, weight=1)
        tk.Label(
            search_row, text="Поиск", bg=UI_SURFACE, fg=UI_MUTED, font=("Segoe UI", 9),
        ).grid(row=0, column=0, sticky="w", padx=(0, 8))
        search_entry = RoundEntry(search_row, textvariable=self.search_var, width=240)
        search_entry.grid(row=0, column=1, sticky="ew")
        search_entry.bind("<Return>", lambda _event: self.filter_tree())
        make_button(
            search_row, "Найти", self.filter_tree, "TButton", height=38, padx=18,
        ).grid(row=0, column=2, padx=(10, 0))

        tree_card = make_card(parent)
        tree_card.pack(fill=tk.BOTH, expand=True, pady=(10, 0))
        tree_card.rowconfigure(0, weight=1)
        tree_card.columnconfigure(0, weight=1)
        columns = ("id", "name", "endpoint", "protocol", "ping", "state")
        self.tree = ttk.Treeview(
            tree_card, columns=columns, show="headings", selectmode="browse",
            style="Modern.Treeview",
        )
        headings = {
            "id": "ID", "name": "Сервер", "endpoint": "Адрес:порт",
            "protocol": "Протокол", "ping": "TCP-пинг", "state": "Статус",
        }
        widths = {"id": 60, "name": 340, "endpoint": 290, "protocol": 80, "ping": 100, "state": 120}
        for column in columns:
            self.tree.heading(column, text=headings[column])
            self.tree.column(column, width=widths[column], anchor="w")
        self.tree.tag_configure("active", background=UI_SUCCESS_SOFT, foreground=UI_SUCCESS)
        self.tree.tag_configure("error", foreground=UI_DANGER)
        tree_scroll = ttk.Scrollbar(tree_card, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_scroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew", padx=(10, 0), pady=10)
        tree_scroll.grid(row=0, column=1, sticky="ns", padx=(0, 8), pady=10)
        self.tree.bind("<Double-1>", lambda _event: self.activate_selected())

    # --- subscriptions page -------------------------------------------------------

    def build_subs_tab(self, parent: tk.Frame) -> None:
        add_card = make_card(parent)
        add_card.pack(fill=tk.X)
        tk.Label(
            add_card, text="Добавить подписку", bg=UI_SURFACE, fg=UI_TEXT,
            font=("Segoe UI Semibold", 12),
        ).pack(anchor="w", padx=16, pady=(14, 8))
        form = tk.Frame(add_card, bg=UI_SURFACE)
        form.pack(fill=tk.X, padx=16, pady=(0, 14))
        form.columnconfigure(1, weight=1)
        form.columnconfigure(3, weight=2)
        tk.Label(
            form, text="Название", bg=UI_SURFACE, fg=UI_MUTED, font=("Segoe UI", 9),
        ).grid(row=0, column=0, sticky="w", padx=(0, 8))
        RoundEntry(form, textvariable=self.sub_name_var, width=210).grid(
            row=0, column=1, sticky="ew", padx=(0, 16),
        )
        tk.Label(
            form, text="Ссылка на подписку", bg=UI_SURFACE, fg=UI_MUTED, font=(UI_FONT, 9),
        ).grid(row=0, column=2, sticky="w", padx=(0, 8))
        url_entry = RoundEntry(form, textvariable=self.sub_url_var, width=320)
        url_entry.grid(row=0, column=3, sticky="ew", padx=(0, 12))
        url_entry.bind("<Return>", lambda _event: self.add_subscription())
        make_button(
            form, "Добавить и загрузить", self.add_subscription, "Accent.TButton",
            height=38, padx=16,
        ).grid(row=0, column=4, sticky="e")
        tk.Label(
            add_card,
            text="Поддерживаются ссылки vless://, vmess://, trojan://, ss://, base64-подписки, "
                 "Clash YAML и Xray JSON. Названия узлов переводятся на русский. "
                 "Ссылки хранятся зашифрованными (Windows DPAPI) и скрываются в журнале.",
            bg=UI_SURFACE, fg=UI_MUTED, font=("Segoe UI", 9), justify="left", wraplength=1020,
        ).pack(anchor="w", padx=16, pady=(0, 14))

        list_card = make_card(parent)
        list_card.pack(fill=tk.BOTH, expand=True, pady=(12, 0))
        list_card.rowconfigure(1, weight=1)
        list_card.columnconfigure(0, weight=1)
        header = tk.Frame(list_card, bg=UI_SURFACE)
        header.grid(row=0, column=0, columnspan=2, sticky="ew", padx=16, pady=(12, 0))
        tk.Label(
            header, text="Мои подписки", bg=UI_SURFACE, fg=UI_TEXT,
            font=("Segoe UI Semibold", 12),
        ).pack(side=tk.LEFT)
        columns = ("mark", "name", "nodes", "status", "updated", "url")
        self.subs_tree = ttk.Treeview(
            list_card, columns=columns, show="headings", selectmode="browse",
            style="Modern.Treeview",
        )
        headings = {
            "mark": "", "name": "Название", "nodes": "Узлов", "status": "Состояние",
            "updated": "Обновлена", "url": "Ссылка (скрыта)",
        }
        widths = {"mark": 30, "name": 190, "nodes": 55, "status": 190, "updated": 120, "url": 250}
        for column in columns:
            self.subs_tree.heading(column, text=headings[column])
            self.subs_tree.column(
                column, width=widths[column],
                anchor="center" if column in ("mark", "nodes", "status") else "w",
                stretch=column == "url",
            )
        self.subs_tree.tag_configure("active_sub", background="#16243C", foreground=UI_TEXT)
        self.subs_tree.tag_configure("sub_danger", foreground=UI_DANGER)
        self.subs_tree.tag_configure("sub_warning", foreground=UI_WARNING)
        subs_scroll = ttk.Scrollbar(list_card, orient=tk.VERTICAL, command=self.subs_tree.yview)
        self.subs_tree.configure(yscrollcommand=subs_scroll.set)
        self.subs_tree.grid(row=1, column=0, sticky="nsew", padx=(10, 0), pady=(10, 8))
        subs_scroll.grid(row=1, column=1, sticky="ns", padx=(0, 8), pady=(10, 8))
        self.subs_tree.bind("<Double-1>", lambda _event: self.activate_selected_subscription())
        self.subs_tree.bind("<<TreeviewSelect>>", lambda _event: self.update_subscription_detail())

        tk.Label(
            list_card, textvariable=self.sub_status_var, bg=UI_SURFACE, fg=UI_MUTED,
            font=("Segoe UI", 9), justify="left", wraplength=1080,
        ).grid(row=2, column=0, columnspan=2, sticky="w", padx=16, pady=(0, 8))

        actions = tk.Frame(list_card, bg=UI_SURFACE)
        actions.grid(row=3, column=0, columnspan=2, sticky="ew", padx=16, pady=(0, 14))
        make_button(
            actions, "Сделать активной", self.activate_selected_subscription,
            "Accent.TButton", height=38, padx=15,
        ).pack(side=tk.LEFT, padx=(0, 8))
        make_button(
            actions, "Обновить подписку", self.refresh_selected_subscription,
            "TButton", height=38, padx=15,
        ).pack(side=tk.LEFT, padx=(0, 8))
        make_button(
            actions, "Удалить", self.delete_selected_subscription,
            "Danger.TButton", height=38, padx=15,
        ).pack(side=tk.LEFT)
        tk.Label(
            actions, text="Ротация и узел «Подключить» используют активную подписку",
            bg=UI_SURFACE, fg=UI_MUTED, font=("Segoe UI", 9),
        ).pack(side=tk.RIGHT)

    # --- diagnostics page ---------------------------------------------------------

    def build_diag_tab(self, parent: tk.Frame) -> None:
        toolbar = make_card(parent)
        toolbar.pack(fill=tk.X)
        inner = tk.Frame(toolbar, bg=UI_SURFACE)
        inner.pack(fill=tk.X, padx=16, pady=12)
        for text, command, button_style in (
            ("Проверить всё", self.run_diagnostics, "Accent.TButton"),
            ("Экспорт настроек", self.export_settings_file, "TButton"),
            ("Импорт настроек", self.import_settings_file, "TButton"),
            ("Проверить обновления", self.check_for_updates, "TButton"),
            ("Экспорт диагностики", self.export_diagnostics_file, "TButton"),
        ):
            make_button(
                inner, text, command, button_style, height=38, padx=15,
            ).pack(side=tk.LEFT, padx=(0, 8))

        summary_card = make_card(parent)
        summary_card.pack(fill=tk.X, pady=(12, 0))
        tk.Label(
            summary_card, textvariable=self.diag_summary_var, bg=UI_SURFACE, fg=UI_TEXT,
            font=("Segoe UI Semibold", 11), anchor="w",
        ).pack(fill=tk.X, padx=16, pady=12)

        checks_card = make_card(parent)
        checks_card.pack(fill=tk.BOTH, expand=True, pady=(12, 0))
        checks_card.columnconfigure(0, weight=1)
        for row, key in enumerate(("router", "xray", "plugin", "internet", "subscription", "ip")):
            frame = tk.Frame(checks_card, bg=UI_SURFACE)
            frame.grid(row=row, column=0, sticky="ew", padx=16, pady=8)
            frame.columnconfigure(1, weight=1)
            dot = tk.Canvas(frame, width=12, height=12, bg=UI_SURFACE, highlightthickness=0)
            dot.grid(row=0, column=0, rowspan=2, sticky="n", padx=(0, 10), pady=(3, 0))
            dot_id = dot.create_oval(1, 1, 11, 11, fill=UI_MUTED, outline="")
            title = tk.Label(
                frame, text=DIAG_TITLES[key], bg=UI_SURFACE, fg=UI_TEXT,
                font=("Segoe UI Semibold", 10), anchor="w",
            )
            title.grid(row=0, column=1, sticky="w")
            detail = tk.Label(
                frame, text="—", bg=UI_SURFACE, fg=UI_MUTED, font=("Segoe UI", 9),
                anchor="w", justify="left", wraplength=760,
            )
            detail.grid(row=1, column=1, sticky="w")
            fix_button = make_button(
                frame, "", lambda check_key=key: self.diag_fix(check_key), "Ghost.TButton",
                height=36, padx=14,
            )
            fix_button.configure(state=tk.DISABLED)
            fix_button.grid(row=0, column=2, rowspan=2, sticky="e", padx=(12, 0))
            fix_button.grid_remove()
            self.diag_rows[key] = {
                "dot": dot, "dot_id": dot_id, "title": title, "detail": detail, "button": fix_button,
            }

    # --- log page -----------------------------------------------------------------

    def build_log_tab(self, parent: tk.Frame) -> None:
        toolbar = make_card(parent)
        toolbar.pack(fill=tk.X)
        toolbar_inner = tk.Frame(toolbar, bg=UI_SURFACE)
        toolbar_inner.pack(fill=tk.X, padx=16, pady=12)
        tk.Label(
            toolbar_inner, text="Фильтр", bg=UI_SURFACE, fg=UI_MUTED, font=("Segoe UI", 9),
        ).pack(side=tk.LEFT, padx=(0, 8))
        filter_entry = RoundEntry(toolbar_inner, textvariable=self.log_filter_var, width=240)
        filter_entry.pack(side=tk.LEFT, padx=(0, 8))
        filter_entry.bind("<Return>", lambda _event: self.render_log())
        filter_entry.bind("<KeyRelease>", lambda _event: self.render_log())
        make_button(
            toolbar_inner, "Очистить", self.clear_log, "TButton", height=38, padx=15,
        ).pack(side=tk.LEFT, padx=(0, 8))
        make_button(
            toolbar_inner, "Открыть файл лога", self.open_log_file, "TButton", height=38, padx=15,
        ).pack(side=tk.LEFT, padx=(0, 14))
        path_text = str(LOG_PATH)
        if len(path_text) > 52:
            path_text = "…" + path_text[-51:]
        tk.Label(
            toolbar_inner, text=path_text, bg=UI_SURFACE, fg=UI_MUTED, font=("Consolas", 9),
        ).pack(side=tk.LEFT)

        log_card = make_card(parent)
        log_card.pack(fill=tk.BOTH, expand=True, pady=(12, 0))
        log_card.rowconfigure(0, weight=1)
        log_card.columnconfigure(0, weight=1)
        self.log_text = tk.Text(
            log_card, wrap=tk.WORD, font=("Consolas", 10), state=tk.DISABLED,
            background="#0D1320", foreground="#C9D4E8", insertbackground=UI_ACCENT,
            selectbackground=UI_ACCENT_SOFT, selectforeground=UI_TEXT,
            relief=tk.FLAT, highlightthickness=0, padx=14, pady=12,
            spacing1=3, spacing2=2,
        )
        log_scroll = ttk.Scrollbar(log_card, orient=tk.VERTICAL, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_scroll.set)
        self.log_text.grid(row=0, column=0, sticky="nsew", padx=(10, 0), pady=10)
        log_scroll.grid(row=0, column=1, sticky="ns", padx=(0, 8), pady=10)

    # --- lifecycle and background watcher ---------------------------------------

    def startup(self) -> None:
        if self.closed:
            return
        self.logger.log("GUI запущен. Авто-ротация — основной режим.")
        installed = ensure_plugin_installed()
        if installed:
            self.plugin_var.set(f"Плагин OpenCode: установлен ({PLUGIN_PATH})")
        else:
            self.plugin_var.set(
                f"Плагин OpenCode: НЕ найден ({PLUGIN_PATH}) — 429 в приложении OpenCode не будут ротировать узел"
            )
        self.refresh_servers()
        self.refresh_status(auto_start=True)
        self.start_watcher()
        if self.settings.get("minimize_to_tray", True):
            self.init_tray()
        if int(self.settings.get("sub_refresh_hours", 6)) > 0:
            self.root.after(1200, lambda: self.auto_refresh_subscriptions(startup=True))

    # --- tray, notifications, window lifecycle -----------------------------------

    def init_tray(self) -> None:
        if self.tray is not None:
            return
        tray = vx.TrayIcon(
            on_open=lambda: self.call_ui(self.restore_window),
            on_rotate=lambda: self.call_ui(self.rotate_now),
            on_disconnect=lambda: self.call_ui(self.disconnect_vpn),
            on_exit=lambda: self.call_ui(self.exit_app),
        )
        if tray.start():
            self.tray = tray
        else:
            self.logger.log("Трей-иконка недоступна — приложение работает как обычно")

    def trigger_fast_watchdog(self, reason: str) -> None:
        self._watchdog_fast_until = time.monotonic() + WATCHDOG_FAST_WINDOW
        self._last_watchdog_check = time.monotonic()
        if reason:
            self.logger.log(reason)
        self.call_ui(self.run_watchdog)

    def restore_window(self) -> None:
        if self.closed or self._exiting:
            return
        self.root.deiconify()
        self.root.state("normal")
        self.root.lift()
        self.root.focus_force()

    def notify(self, title: str, message: str) -> None:
        text = vx.redact_urls(str(message))
        if self.tray is not None and self.tray.available:
            self.tray.notify(title, text)

    def run_watchdog(self) -> None:
        if self.closed or not self.router_online or not self._want_connected:
            return
        if self.rotating or getattr(self, "_connecting", False) or self._watchdog_running:
            return
        self._watchdog_running = True

        def task() -> dict[str, Any]:
            ports = port_open(PROXY_SOCKS_PORT) and port_open(PROXY_HTTP_PORT)
            return {"ports": ports, "ip": proxy_ip() if ports else None}

        def done(result: dict[str, Any] | None, error: Exception | None) -> None:
            self._watchdog_running = False
            if self.closed:
                return
            if not self.router_online or not self._want_connected:
                self._watchdog_failures = 0
                return
            healthy = error is None and isinstance(result, dict) and bool(result.get("ip"))
            if healthy:
                self._watchdog_fast_until = 0.0
                if self._watchdog_failures:
                    self.logger.log("Watchdog: соединение через VPN восстановлено")
                self._watchdog_failures = 0
                return
            self._watchdog_failures += 1
            if error is not None:
                reason = vx.redact_urls(str(error))
            elif not (result or {}).get("ports"):
                reason = "порты Xray 10808/10809 закрыты"
            else:
                reason = "IP через прокси не отвечает"
            if self._watchdog_failures < WATCHDOG_CONFIRM_FAILURES:
                self._watchdog_fast_until = max(
                    self._watchdog_fast_until, time.monotonic() + WATCHDOG_FAST_WINDOW
                )
                self.logger.log(f"Watchdog: проверка не прошла ({reason}) — перепроверяю")
                return
            self._watchdog_failures = 0
            now = time.time()
            message = f"Нет связи через VPN: {reason}"
            if not self.settings.get("auto_failover", True):
                if now - self._watchdog_last_notify >= WATCHDOG_NOTIFY_COOLDOWN:
                    self._watchdog_last_notify = now
                    self.logger.log(message + " — авто-failover выключен")
                    self.notify("OpenCode VPN", message + " — авто-failover выключен")
                return
            if now - self._watchdog_last_reconnect < WATCHDOG_RECONNECT_COOLDOWN:
                return
            if self.rotating or getattr(self, "_connecting", False):
                return
            self._watchdog_last_reconnect = now
            self._watchdog_last_notify = now
            self.logger.log(message + " — переподключаю на лучший узел")
            self.notify("OpenCode VPN", message + " — переподключаю на лучший узел")
            self.connect_best_node(auto=True)

        self.run_async(task, done)

    def start_watcher(self) -> None:
        if self.watcher_thread is not None and self.watcher_thread.is_alive():
            return
        self.watcher_thread = threading.Thread(target=self.watcher_loop, daemon=True)
        self.watcher_thread.start()

    def call_ui(self, function: Callable[..., Any], *args: Any) -> None:
        if self.closed:
            return
        try:
            self.root.after(0, lambda: None if self.closed else function(*args))
        except tk.TclError:
            pass

    def watcher_loop(self) -> None:
        rotate_offset = ROTATE_LOG_PATH.stat().st_size if ROTATE_LOG_PATH.exists() else 0
        opencode_offset = (
            OPENCODE_LOG_PATH.stat().st_size if OPENCODE_LOG_PATH.exists() else 0
        )
        last_status_poll = 0.0
        last_loop = time.monotonic()
        last_local_ip = local_ip_address()
        last_network_check = last_loop
        while not self.closed:
            try:
                # 0. Wake from sleep or network change: probe VPN right away.
                mono_now = time.monotonic()
                gap = mono_now - last_loop
                last_loop = mono_now
                event: str | None = None
                if gap > RESUME_GAP_SECONDS:
                    event = "resume"
                    last_network_check = mono_now
                    last_local_ip = local_ip_address()
                elif mono_now - last_network_check >= 2.0:
                    last_network_check = mono_now
                    current_local_ip = local_ip_address()
                    event = detect_wake_or_network_change(gap, last_local_ip, current_local_ip)
                    last_local_ip = current_local_ip
                if event:
                    last_status_poll = 0.0
                    reason = (
                        "Система вышла из сна"
                        if event == "resume"
                        else "Сменилась сеть"
                    )
                    self.trigger_fast_watchdog(f"{reason} — внеочередная проверка VPN")

                # 1. Show lines written by the rotation script and the plugin.
                lines, rotate_offset = read_new_lines(ROTATE_LOG_PATH, rotate_offset)
                for line in lines:
                    self.append_log("[rotate] " + line)

                # 2. Reflect rotations triggered by the plugin or by this GUI.
                state = read_json_file(ROTATE_STATE_PATH)
                if state:
                    self.call_ui(self.apply_rotation_state, state)

                # 3. Keep the router status and egress IP fresh.
                now = time.monotonic()
                if now - last_status_poll >= 5.0:
                    last_status_poll = now
                    self._poll_router_status()

                # 4. Fallback trigger: watch the shared OpenCode log for a
                #    free-tier 429 in case the plugin is not loaded.
                if self.settings.get("watch_opencode_log", True):
                    lines, opencode_offset = read_new_lines(
                        OPENCODE_LOG_PATH, opencode_offset
                    )
                    for line in lines:
                        if FREE_LIMIT_RE.search(line) and not DAILY_LIMIT_RE.search(line):
                            self.on_free_limit_detected()
                            break

                # 5. Periodic subscription auto-refresh.
                now_wall = time.time()
                if now_wall - getattr(self, "_last_refresh_check", 0.0) >= 15.0:
                    self._last_refresh_check = now_wall
                    self.auto_refresh_subscriptions()

                # 6. Connection watchdog: verify Xray and egress IP periodically.
                mono = time.monotonic()
                interval = (
                    WATCHDOG_FAST_INTERVAL
                    if mono < self._watchdog_fast_until
                    else WATCHDOG_INTERVAL
                )
                if mono - self._last_watchdog_check >= interval:
                    self._last_watchdog_check = mono
                    self.call_ui(self.run_watchdog)
            except Exception:
                # The watcher must never take the GUI down.
                pass
            time.sleep(1.0)

    def _poll_router_status(self) -> None:
        try:
            status = api_request("GET", "/api/status", timeout=5)
            ip = proxy_ip() if status.get("activeConnection") else None
        except Exception:
            self.call_ui(self.compact_router_state, False)
            self._router_failures += 1
            now = time.monotonic()
            if (
                self._router_failures >= ROUTER_RESTART_FAILURES
                and now - self._last_router_restart >= ROUTER_RESTART_COOLDOWN
            ):
                self._last_router_restart = now
                self.logger.log("Роутер не отвечает — перезапускаю автоматически")
                try:
                    self.start_router()
                except Exception as error:
                    self.logger.log(
                        "Автоперезапуск роутера не удался: "
                        + vx.redact_urls(str(error))
                    )
            return
        recovered = self._router_failures >= ROUTER_RESTART_FAILURES
        self._router_failures = 0
        self.call_ui(self.apply_status, status, ip)
        if recovered:
            self.logger.log("Роутер снова онлайн")
            self._last_watchdog_check = 0.0

    def on_free_limit_detected(self) -> None:
        if not self.settings.get("auto_rotate", True):
            return
        if self.rotating:
            return
        now = time.monotonic()
        min_interval = int(self.settings.get("min_interval_seconds", 30))
        if now - self.last_auto_trigger < min_interval:
            return
        self.last_auto_trigger = now
        self.logger.log("В логе OpenCode обнаружен free-limit (429) — запускаю авто-ротацию")
        self.trigger_rotation("gui-watch-429", manual=False)

    # --- rotation ---------------------------------------------------------------

    def rotate_now(self) -> None:
        self.trigger_rotation("gui-manual", manual=True)

    def trigger_rotation(self, reason: str, manual: bool) -> None:
        if self.rotating:
            self.logger.log("Ротация уже выполняется — запрос объединён с текущей")
            return
        self.rotating = True
        self.rotate_button.configure(state=tk.DISABLED, text="Ротация...")
        max_nodes = int(self.settings.get("max_nodes_to_try", 8))
        self.logger.log(
            f"Ротация узла: причина={reason}" + (" (вручную)" if manual else " (авто)")
        )

        def task() -> dict[str, Any]:
            return run_rotation_script(reason, manual, max_nodes)

        def done(result: dict[str, Any], error: Exception | None) -> None:
            self.rotating = False
            self.rotate_button.configure(state=tk.NORMAL, text="Сменить IP")
            if error:
                self.logger.log(f"Ошибка ротации: {error}")
                if manual:
                    messagebox.showerror(APP_NAME, f"Не удалось выполнить ротацию:\n{error}")
                else:
                    self.notify("Ошибка ротации", str(error))
                return
            if result.get("ok"):
                shared = " (уже выполнена другим процессом)" if result.get("shared") else ""
                self.logger.log(
                    f"Ротация завершена: #{result.get('fromId')} → #{result.get('toId')} | "
                    f"IP {result.get('fromIp') or '?'} → {result.get('toIp') or '?'} | "
                    f"попыток: {result.get('attempts', '?')} | {result.get('ms', '?')} мс{shared}"
                )
                if not manual:
                    self.notify(
                        "OpenCode VPN",
                        f"Узел сменён: #{result.get('fromId')} → #{result.get('toId')}, "
                        f"IP {result.get('toIp') or '?'}",
                    )
            else:
                message = str(result.get("error") or "неизвестная ошибка")
                self.logger.log(f"Ротация не удалась: {message}")
                if manual:
                    messagebox.showwarning(APP_NAME, f"Ротация не удалась:\n{message}")
                else:
                    self.notify("Ротация не удалась", message)
            self.refresh_status()

        self.run_async(task, done)

    def apply_rotation_state(self, state: dict[str, Any]) -> None:
        last = state.get("lastResult") or {}
        last_at = state.get("lastRotateAt")
        if last.get("ok") and last_at:
            try:
                moment = datetime.fromisoformat(str(last_at).replace("Z", "+00:00")).astimezone()
                self.rotation_var.set(
                    f"{moment.strftime('%H:%M:%S')} · #{last.get('fromId')} → #{last.get('toId')}"
                )
            except ValueError:
                self.rotation_var.set(f"#{last.get('fromId')} → #{last.get('toId')}")
        elif last and not last.get("ok"):
            self.rotation_var.set("ошибка (см. журнал)")

        history = state.get("history") or []
        signature = json.dumps(history, sort_keys=True, ensure_ascii=False)
        if signature == self.last_history_signature:
            return
        self.last_history_signature = signature
        children = self.history_tree.get_children()
        if children:
            self.history_tree.delete(*children)
        for entry in reversed(history):
            at = str(entry.get("at") or "")
            try:
                moment = datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone()
                when = moment.strftime("%d.%m %H:%M:%S")
            except ValueError:
                when = at[:19]
            self.history_tree.insert(
                "", tk.END,
                values=(
                    when,
                    f"#{entry.get('fromId')} → #{entry.get('toId')}",
                    f"{entry.get('fromIp') or '?'} → {entry.get('toIp') or '?'}",
                    translate_reason(str(entry.get("reason") or "")),
                    "OK",
                ),
            )

    # --- settings and logging ---------------------------------------------------

    def toggle_auto_rotate(self) -> None:
        enabled = bool(self.auto_rotate_var.get())
        self.settings["auto_rotate"] = enabled
        save_settings(self.settings)
        self.auto_state_var.set("Включена" if enabled else "Выключена")
        self.logger.log("Авто-ротация включена" if enabled else "Авто-ротация выключена")

    def toggle_watch_log(self) -> None:
        enabled = bool(self.watch_log_var.get())
        self.settings["watch_opencode_log"] = enabled
        save_settings(self.settings)
        self.logger.log(
            "Наблюдение за логом OpenCode включено"
            if enabled
            else "Наблюдение за логом OpenCode выключено"
        )

    def toggle_tray(self) -> None:
        enabled = bool(self.tray_var.get())
        self.settings["minimize_to_tray"] = enabled
        save_settings(self.settings)
        if enabled:
            self.init_tray()

    def toggle_autostart(self) -> None:
        enabled = bool(self.autostart_var.get())
        if set_autostart(enabled):
            self.settings["autostart"] = enabled
            save_settings(self.settings)
            self.logger.log("Автозапуск с Windows включён" if enabled else "Автозапуск с Windows выключен")
        else:
            self.autostart_var.set(not enabled)
            messagebox.showerror(APP_NAME, "Не удалось изменить автозапуск в реестре Windows.")

    def toggle_failover(self) -> None:
        enabled = bool(self.failover_var.get())
        self.settings["auto_failover"] = enabled
        save_settings(self.settings)
        self.logger.log("Авто-failover включён" if enabled else "Авто-failover выключен")

    def save_interval(self) -> None:
        try:
            value = int(self.interval_var.get())
        except (tk.TclError, ValueError):
            value = 30
        value = max(0, min(3600, value))
        self.interval_var.set(value)
        self.settings["min_interval_seconds"] = value
        save_settings(self.settings)

    def save_refresh_hours(self) -> None:
        try:
            value = int(self.sub_refresh_var.get())
        except (tk.TclError, ValueError):
            value = 6
        value = max(0, min(168, value))
        self.sub_refresh_var.set(value)
        self.settings["sub_refresh_hours"] = value
        if value == 0:
            self._sub_retry.clear()
        save_settings(self.settings)

    def save_cli_options(self) -> None:
        try:
            attempts = max(1, min(5, int(self.attempts_var.get())))
        except (tk.TclError, ValueError):
            attempts = 2
        try:
            cooldown = max(0, min(3600, int(self.cooldown_var.get())))
        except (tk.TclError, ValueError):
            cooldown = 30
        self.attempts_var.set(attempts)
        self.cooldown_var.set(cooldown)
        self.settings["max_attempts"] = attempts
        self.settings["cooldown_seconds"] = cooldown
        save_settings(self.settings)

    def run_async(
        self,
        task: Callable[[], Any],
        callback: Callable[[Any, Exception | None], None] | None = None,
    ) -> None:
        def worker() -> None:
            result = None
            error = None
            try:
                result = task()
            except Exception as exc:  # surfaced in the GUI, not a silent thread crash
                error = exc

            def done() -> None:
                if self.closed:
                    return
                if callback is not None:
                    callback(result, error)

            try:
                self.root.after(0, done)
            except tk.TclError:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def append_log(self, message: str) -> None:
        clean = vx.redact_urls(str(message))
        self.log_buffer.append(clean)
        if len(self.log_buffer) > 4000:
            del self.log_buffer[:-4000]
        if self.closed:
            return

        def write() -> None:
            if self.closed or not hasattr(self, "log_text"):
                return
            needle = self.log_filter_var.get().strip().lower()
            if needle and needle not in clean.lower():
                return
            self.log_text.configure(state=tk.NORMAL)
            self.log_text.insert(tk.END, clean + "\n")
            self.log_text.see(tk.END)
            self.log_text.configure(state=tk.DISABLED)

        try:
            self.root.after(0, write)
        except tk.TclError:
            pass

    def render_log(self) -> None:
        if not hasattr(self, "log_text"):
            return
        needle = self.log_filter_var.get().strip().lower()
        lines = [line for line in self.log_buffer if not needle or needle in line.lower()]
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        if lines:
            self.log_text.insert(tk.END, "\n".join(lines) + "\n")
            self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def clear_log(self) -> None:
        self.log_buffer.clear()
        try:
            if LOG_PATH.exists():
                LOG_PATH.write_text("", encoding="utf-8")
        except OSError:
            pass
        remove_log_backups()
        self.render_log()

    def toggle_logging(self) -> None:
        enabled = bool(self.logging_var.get())
        self.logger.set_enabled(enabled)
        self.settings["logging"] = enabled
        save_settings(self.settings)
        if enabled:
            self.logger.log("Логирование в файл включено")
        else:
            self.logger.log("Логирование в файл выключено")

    def open_log_file(self) -> None:
        try:
            APP_DIR.mkdir(parents=True, exist_ok=True)
            LOG_PATH.touch(exist_ok=True)
            os.startfile(str(LOG_PATH))  # type: ignore[attr-defined]
        except OSError as error:
            messagebox.showerror(APP_NAME, f"Не удалось открыть лог: {error}")

    # --- node list --------------------------------------------------------------

    def update_subscription_labels(self) -> None:
        sub = self.current_subscription()
        if sub:
            state = vx.subscription_state(sub)
            self.stat_sub_var.set(f"{sub['name']} · {state['short']}")
            self.stat_nodes_var.set(str(len(sub.get("config_ids") or [])))
            self.nodes_sub_var.set(
                f"Подписка: {sub['name']} · узлов: {len(sub.get('config_ids') or [])}"
            )
            self.sub_status_var.set(f"«{sub['name']}»: {state['full']}")
        else:
            self.stat_sub_var.set("Нет подписки")
            self.stat_nodes_var.set("0")
            self.nodes_sub_var.set("Подписка не выбрана")

    def refresh_servers(self) -> None:
        sub = self.current_subscription()
        if sub is None:
            self.apply_servers([])
            return
        config_ids = list(sub.get("config_ids") or [])
        if not config_ids:
            self.apply_servers([])
            self.logger.log(f"Подписка «{sub['name']}» ещё не загружена — нажмите «Обновить подписку»")
            return
        try:
            servers = load_servers_from_db(config_ids)
            if not servers:
                raise RuntimeError("в базе роутера не найдено узлов активной подписки")
            self.apply_servers(servers)
        except Exception as database_error:
            self.logger.log(f"SQLite недоступен ({database_error}); пробую API роутера...")

            def task() -> list[dict[str, Any]]:
                return load_servers_from_api(config_ids)

            def done(result: list[dict[str, Any]], error: Exception | None) -> None:
                if error:
                    messagebox.showerror(APP_NAME, f"Не удалось загрузить серверы:\n{error}")
                    self.logger.log(f"Ошибка загрузки серверов: {error}")
                    self.apply_servers([])
                else:
                    if not result:
                        self.logger.log("Роутер не вернул узлы активной подписки")
                    self.apply_servers(result)

            self.run_async(task, done)

    def apply_servers(self, servers: list[dict[str, Any]]) -> None:
        self.servers = servers
        self.server_by_id = {int(server["id"]): server for server in servers}
        for server in servers:
            server_id = int(server["id"])
            if server_id not in self.ping_results:
                latency = server.get("last_latency_ms")
                self.ping_results[server_id] = f"{latency} мс" if latency else "—"
        self.filter_tree()
        self.update_subscription_labels()
        if servers:
            self.logger.log(f"Загружено узлов: {len(servers)}")

    def filter_tree(self) -> None:
        if not hasattr(self, "tree"):
            return
        query = self.search_var.get().strip().lower()
        children = self.tree.get_children()
        if children:
            self.tree.delete(*children)
        self.row_by_id = {}
        bad_nodes = load_bad_nodes()
        for server in self.servers:
            server_id = int(server["id"])
            remark = translate_remark(str(server.get("remark") or server.get("address") or ""))
            searchable = f"{remark} {server['address']} {server_id}".lower()
            if query and query not in searchable:
                continue
            if server.get("is_active"):
                state = "активен"
            elif server_id in bad_nodes:
                state = "не отвечает"
            else:
                raw_status = str(server.get("last_status") or "untested")
                state = STATUS_RU.get(raw_status, raw_status)
            values = (
                server_id,
                remark,
                f"{server['address']}:{server['port']}",
                str(server.get("protocol") or "").upper(),
                self.ping_results.get(server_id, "—"),
                state,
            )
            if server.get("is_active"):
                tags = ("active",)
            elif server_id in bad_nodes:
                tags = ("error",)
            else:
                tags = ()
            row = self.tree.insert("", tk.END, values=values, tags=tags)
            self.row_by_id[server_id] = row

    def selected_server(self) -> dict[str, Any] | None:
        selection = self.tree.selection()
        if not selection:
            messagebox.showinfo(APP_NAME, "Выберите сервер в списке.")
            return None
        values = self.tree.item(selection[0], "values")
        if not values:
            return None
        server_id = int(values[0])
        return self.server_by_id.get(server_id)

    def apply_ping_result(self, server_id: int, value: str) -> None:
        self.ping_results[server_id] = value
        row = self.row_by_id.get(server_id)
        if row and self.tree.exists(row):
            values = list(self.tree.item(row, "values"))
            if len(values) >= 5:
                values[4] = value
                self.tree.item(row, values=values)

    def ping_all(self) -> None:
        if not self.servers:
            self.refresh_servers()
            return
        self.logger.log(f"TCP-пинг всех узлов: {len(self.servers)}...")

        def task() -> None:
            with ThreadPoolExecutor(max_workers=8) as executor:
                futures = {executor.submit(tcp_ping, server): server for server in self.servers}
                for future in as_completed(futures):
                    if self.closed:
                        return
                    server = futures[future]
                    server_id = int(server["id"])
                    try:
                        value = f"{future.result():.0f} мс"
                    except Exception:
                        value = "нет связи"
                    self.call_ui(self.apply_ping_result, server_id, value)

        self.run_async(task, lambda _result, error: self.logger.log(
            "Пинг всех завершён" if error is None else f"Ошибка пинга: {error}"
        ))

    def ping_selected(self) -> None:
        server = self.selected_server()
        if server is None:
            return
        server_id = int(server["id"])

        def task() -> str:
            return f"{tcp_ping(server):.0f} мс"

        def done(result: str, error: Exception | None) -> None:
            value = result if error is None else "нет связи"
            self.apply_ping_result(server_id, value)
            self.logger.log(f"Пинг #{server_id}: {value}" + (f" ({error})" if error else ""))

        self.run_async(task, done)

    # --- router, status and activation ------------------------------------------

    def compact_router_state(self, online: bool) -> None:
        self.status_var.set("Роутер: онлайн" if online else "Роутер: офлайн")
        if hasattr(self, "router_dot_id"):
            self.router_dot.itemconfigure(
                self.router_dot_id, fill=UI_SUCCESS if online else UI_DANGER
            )
        self.router_online = online
        if not online:
            self.active_id = None
            self.hero_state_var.set("НЕ ПОДКЛЮЧЕНО")
            self.hero_sub_var.set("Роутер не отвечает — нажмите «Запустить роутер»")
            self.hero_dot.itemconfigure(self.hero_dot_id, fill=UI_MUTED)
            self.ip_var.set("—")

    def set_router_status(self, online: bool, detail: str | None = None) -> None:
        self.router_online = online
        self.status_var.set("Роутер: онлайн" if online else "Роутер: офлайн")
        if hasattr(self, "router_dot_id"):
            self.router_dot.itemconfigure(
                self.router_dot_id, fill=UI_SUCCESS if online else UI_DANGER
            )
        if detail:
            self.logger.log(detail)

    def set_want_connected(self, value: bool) -> None:
        value = bool(value)
        self._want_connected = value
        if bool(self.settings.get("want_connected", False)) != value:
            self.settings["want_connected"] = value
            save_settings(self.settings)

    def apply_status(self, status: dict[str, Any], ip: str | None = None) -> None:
        if self.closed:
            return
        active = status.get("activeConnection") or {}
        previous_active = self.active_id
        self.active_id = int(active["id"]) if active.get("id") is not None else None
        if active:
            self.set_want_connected(True)
            remark = translate_remark(str(active.get("remark") or active.get("address") or ""))
            address = str(active.get("address") or "")
            self.hero_state_var.set("ПОДКЛЮЧЕНО")
            self.hero_sub_var.set(f"#{active.get('id')} · {remark} · {address}")
            self.hero_dot.itemconfigure(self.hero_dot_id, fill=UI_SUCCESS)
        else:
            self.hero_state_var.set("НЕ ПОДКЛЮЧЕНО")
            self.hero_sub_var.set("VPN выключен — выберите узел и подключите")
            self.hero_dot.itemconfigure(self.hero_dot_id, fill=UI_MUTED)
        self.ip_var.set(ip or "—")
        self.router_online = True
        self.status_var.set("Роутер: онлайн")
        if hasattr(self, "router_dot_id"):
            self.router_dot.itemconfigure(self.router_dot_id, fill=UI_SUCCESS)
        if previous_active != self.active_id:
            for server in self.servers:
                server["is_active"] = 1 if self.active_id == int(server["id"]) else 0
            self.filter_tree()

    def refresh_status(self, auto_start: bool = False) -> None:
        def task() -> tuple[dict[str, Any], str | None]:
            try:
                status = api_request("GET", "/api/status", timeout=8)
            except Exception:
                if not auto_start:
                    raise
                self.start_router()
                status = api_request("GET", "/api/status", timeout=8)
            ip = proxy_ip() if status.get("activeConnection") else None
            return status, ip

        def done(result: tuple[dict[str, Any], str | None], error: Exception | None) -> None:
            if error:
                self.set_router_status(False, f"Роутер не отвечает: {error}")
                self.compact_router_state(False)
                return
            status, ip = result
            self.apply_status(status, ip)
            if ip:
                self.logger.log(f"IP через выбранный узел: {ip}")

        self.run_async(task, done)

    def start_router(self) -> None:
        try:
            api_request("GET", "/api/configs?limit=1", timeout=2)
            return
        except Exception:
            pass
        if not ROUTER_DIR.exists():
            raise RuntimeError(f"Папка роутера не найдена: {ROUTER_DIR}")
        if port_open(3000):
            raise RuntimeError("Порт 3000 занят, но API роутера не отвечает")

        node = ROUTER_DIR.parent / "node-v22.14.0-win-x64" / "node.exe"
        if not node.exists():
            node_path = shutil.which("node")
            node = Path(node_path) if node_path else Path("")
        tsx = ROUTER_DIR / "node_modules" / "tsx" / "dist" / "cli.mjs"
        if not node.exists() or not tsx.exists():
            raise RuntimeError("Не найдены Node.js/tsx для запуска роутера")

        self.logger.log(f"Запускаю OpenCode Router из {ROUTER_DIR}...")
        env = os.environ.copy()
        env["PORT"] = "3000"
        env["PATH"] = str(node.parent) + os.pathsep + env.get("PATH", "")
        router_log = ROUTER_DIR / "data" / "gui-router.log"
        router_log.parent.mkdir(parents=True, exist_ok=True)
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(
            subprocess, "CREATE_NO_WINDOW", 0
        )
        with router_log.open("ab") as output:
            self.router_process = subprocess.Popen(
                [str(node), str(tsx), "src/backend/server.ts"],
                cwd=str(ROUTER_DIR),
                env=env,
                stdout=output,
                stderr=subprocess.STDOUT,
                creationflags=flags,
                close_fds=True,
            )
        for _ in range(40):
            try:
                api_request("GET", "/api/configs?limit=1", timeout=2)
                self.logger.log("OpenCode Router запущен")
                return
            except Exception:
                if self.router_process.poll() is not None:
                    raise RuntimeError(
                        f"Роутер завершился с кодом {self.router_process.returncode}; см. {router_log}"
                    )
                time.sleep(0.5)
        raise RuntimeError(f"Роутер не ответил за 20 секунд; см. {router_log}")

    def start_router_from_gui(self) -> None:
        def task() -> None:
            self.start_router()

        def done(_result: None, error: Exception | None) -> None:
            if error:
                self.set_router_status(False, str(error))
                messagebox.showerror(APP_NAME, str(error))
            else:
                self.refresh_status()

        self.run_async(task, done)

    def activate_server(self, server: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
        server_id = int(server["id"])
        self.logger.log(f"Подключение к узлу #{server_id}: {server['remark']}")
        try:
            api_request("POST", "/api/vpn/disconnect", {}, timeout=10)
        except Exception:
            # The explicit Xray cleanup below also covers a stale router state.
            pass
        kill_stale_router_xray()
        result = api_request("POST", f"/api/configs/{server_id}/activate", {}, timeout=35)
        if not result.get("success"):
            raise RuntimeError(result.get("error") or "Роутер не подтвердил активацию")
        if not wait_for_proxy_ports():
            raise RuntimeError("Узел активирован, но порты локального Xray не открылись")
        return result, proxy_ip()

    def activate_selected(self) -> None:
        server = self.selected_server()
        if server is None:
            return
        self.connect_button.configure(state=tk.DISABLED)

        def done(result: tuple[dict[str, Any], str | None], error: Exception | None) -> None:
            self.connect_button.configure(state=tk.NORMAL)
            if error:
                self.logger.log(f"Ошибка подключения: {error}")
                messagebox.showerror(APP_NAME, f"Не удалось подключить узел:\n{error}")
                return
            _response, ip = result
            self.logger.log(
                f"Узел #{server['id']} подключён" + (f"; IP: {ip}" if ip else "")
            )
            self.refresh_status()

        self.run_async(lambda: self.activate_server(server), done)

    def _set_connecting(self, busy: bool) -> None:
        self._connecting = busy
        for name in ("connect_button", "connect_best_button"):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.configure(state=tk.DISABLED if busy else tk.NORMAL)

    def connect_best_node(self, auto: bool = False) -> None:
        """Ping all nodes and connect to the fastest working one, failing over on errors."""
        if getattr(self, "_connecting", False):
            self.logger.log("Подключение уже выполняется — дождитесь завершения")
            return
        if self.rotating:
            self.logger.log("Идёт ротация узла — подключение пропущено")
            return
        if not self.servers:
            self.refresh_servers()
        if not self.servers:
            message = "Нет узлов активной подписки — сначала обновите подписку"
            self.logger.log(message)
            if auto:
                self.notify("OpenCode VPN", message)
            else:
                messagebox.showwarning(APP_NAME, message)
            return
        servers = list(self.servers)
        max_try = max(1, min(int(self.settings.get("max_nodes_to_try", 8)), 12))
        self._set_connecting(True)
        self.logger.log(f"Поиск лучшего узла: TCP-пинг {len(servers)} узлов…")

        def task() -> dict[str, Any]:
            ranked = rank_servers_by_ping(servers)
            if not ranked:
                raise RuntimeError("Ни один узел подписки не ответил на TCP-пинг")
            for latency, candidate in ranked:
                self.call_ui(
                    self.apply_ping_result, int(candidate["id"]), f"{latency:.0f} мс"
                )
            top = ", ".join(f"#{server['id']} {latency:.0f} мс" for latency, server in ranked[:5])
            self.logger.log(f"Лучшие по пингу: {top}")
            bad = load_bad_nodes()
            if bad:
                good = [item for item in ranked if int(item[1]["id"]) not in bad]
                skipped = [item for item in ranked if int(item[1]["id"]) in bad]
                if good:
                    self.logger.log(
                        f"Нерабочие узлы временно в конце очереди ({len(skipped)}): "
                        + ", ".join(f"#{int(server['id'])}" for _, server in skipped[:5])
                    )
                ranked = good + skipped
            errors: list[str] = []
            for index, (latency, candidate) in enumerate(ranked[:max_try], start=1):
                if self.closed:
                    raise RuntimeError("приложение закрыто")
                try:
                    _result, ip = self.activate_server(candidate)
                    if not ip:
                        mark_node_bad(int(candidate["id"]))
                        self.call_ui(self.filter_tree)
                        raise RuntimeError("порты Xray открыты, но IP через прокси не отвечает")
                    clear_node_bad(int(candidate["id"]))
                    return {
                        "server": candidate, "latency": latency, "ip": ip,
                        "attempts": index, "errors": errors,
                    }
                except Exception as exc:
                    message = vx.redact_urls(str(exc))
                    errors.append(f"#{candidate['id']}: {message}")
                    self.logger.log(
                        f"Узел #{candidate['id']} не подошёл ({message}) — пробую следующий"
                    )
            raise RuntimeError(
                "Не удалось подключить ни один из проверенных узлов: " + "; ".join(errors[-3:])
            )

        def done(result: dict[str, Any], error: Exception | None) -> None:
            self._set_connecting(False)
            self.filter_tree()
            if error:
                message = vx.redact_urls(str(error))
                self.logger.log(f"Не удалось подключить лучший узел: {message}")
                if auto:
                    self.notify("Ошибка подключения", message)
                else:
                    messagebox.showerror(APP_NAME, f"Не удалось подключить лучший узел:\n{message}")
                return
            server = result["server"]
            server_id = int(server["id"])
            self.apply_ping_result(server_id, f"{result['latency']:.0f} мс")
            ip_note = f", IP {result['ip']}" if result.get("ip") else ""
            tried = f" (попытка {result['attempts']})" if result.get("attempts", 1) > 1 else ""
            self.logger.log(
                f"Лучший узел подключён{tried}: #{server_id} {server['remark']} · "
                f"{result['latency']:.0f} мс{ip_note}"
            )
            self.refresh_status()

        self.run_async(task, done)

    def disconnect_vpn(self) -> None:
        self.set_want_connected(False)
        self._watchdog_failures = 0

        def task() -> None:
            api_request("POST", "/api/vpn/disconnect", {}, timeout=15)
            kill_stale_router_xray()

        def done(_result: None, error: Exception | None) -> None:
            if error:
                messagebox.showerror(APP_NAME, f"Не удалось отключить VPN:\n{error}")
            else:
                self.logger.log("VPN отключён")
                self.refresh_status()

        self.run_async(task, done)

    def start_opencode(self) -> None:
        server = self.selected_server()
        if server is None:
            return
        self.opencode_button.configure(state=tk.DISABLED)
        self.save_cli_options()
        attempts = max(1, int(self.attempts_var.get()))
        cooldown = max(0, int(self.cooldown_var.get()))
        self.logger.log(f"Запуск OpenCode через узел #{server['id']}...")

        def task() -> tuple[int, str]:
            script = find_opencode_script()
            command = [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
                "-ConfigIds",
                str(server["id"]),
                "-MaxAttempts",
                str(attempts),
                "-CooldownSeconds",
                str(cooldown),
                "-RequestTimeoutSeconds",
                "90",
                "-Model",
                FREE_MODEL,
            ]
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=opencode_environment(),
                creationflags=flags,
            )
            output, _ = process.communicate()
            return process.returncode, output or ""

        def done(result: tuple[int, str], error: Exception | None) -> None:
            self.opencode_button.configure(state=tk.NORMAL)
            if error:
                self.logger.log(f"Не удалось запустить OpenCode: {error}")
                messagebox.showerror(APP_NAME, f"Не удалось запустить OpenCode:\n{error}")
                return
            return_code, output = result
            self.logger.log(f"OpenCode завершён с кодом {return_code}\n{output}")
            if return_code == 0:
                messagebox.showinfo(APP_NAME, "OpenCode успешно завершил запрос.")
            else:
                messagebox.showwarning(
                    APP_NAME,
                    f"OpenCode завершился с кодом {return_code}.\n"
                    "Подробности — в журнале и файле лога.",
                )
            self.refresh_status()

        self.run_async(task, done)

    # --- subscriptions ----------------------------------------------------------

    def render_subscriptions(self) -> None:
        if not hasattr(self, "subs_tree"):
            return
        selected = self.subs_tree.selection()
        children = self.subs_tree.get_children()
        if children:
            self.subs_tree.delete(*children)
        active_id = self.settings.get("active_subscription_id")
        for sub in self.subscriptions():
            is_active = sub["id"] == active_id
            state = vx.subscription_state(sub)
            tags = ["active_sub"] if is_active else []
            if state["level"] == "danger":
                tags.append("sub_danger")
            elif state["level"] == "warning":
                tags.append("sub_warning")
            self.subs_tree.insert(
                "", tk.END,
                iid=sub["id"],
                values=(
                    "●" if is_active else "",
                    sub["name"],
                    len(sub.get("config_ids") or []),
                    state["short"],
                    format_timestamp(str(sub.get("updated_at") or "")),
                    vx.mask_url(sub["url"]),
                ),
                tags=tuple(tags),
            )
        if selected and self.subs_tree.exists(selected[0]):
            self.subs_tree.selection_set(selected[0])
        self.update_subscription_labels()
        self.update_subscription_detail()

    def update_subscription_detail(self) -> None:
        if not hasattr(self, "subs_tree"):
            return
        selection = self.subs_tree.selection()
        sub = self.find_subscription(selection[0]) if selection else None
        if sub is None:
            sub = self.current_subscription()
        if sub is None:
            self.sub_status_var.set("Подписка не выбрана")
            return
        state = vx.subscription_state(sub)
        self.sub_status_var.set(f"«{sub['name']}»: {state['full']}")

    def selected_subscription(self, required: bool = True) -> dict[str, Any] | None:
        selection = self.subs_tree.selection()
        if selection:
            sub = self.find_subscription(selection[0])
            if sub is not None:
                return sub
        if required:
            messagebox.showinfo(APP_NAME, "Выберите подписку в списке.")
        return None

    def begin_subscription_load(
        self,
        sub: dict[str, Any],
        activate_after: bool,
        is_new: bool = False,
        auto: bool = False,
    ) -> None:
        if sub["id"] in self.sub_loading:
            self.logger.log(f"Подписка «{sub['name']}» уже загружается")
            return
        self.sub_loading.add(sub["id"])
        url = sub["url"]
        name = sub["name"]
        sub_id = sub["id"]
        sub["last_refresh_ts"] = time.time()
        self.logger.log(
            f"Загрузка подписки «{name}» ({'авто' if auto else 'вручную'}): {vx.mask_url(url)}"
        )

        def task() -> dict[str, Any]:
            lines, userinfo = fetch_subscription(url)
            translated = translate_subscription_lines(lines)
            imported, ids = import_subscription_nodes(f"{name} · подписка", translated)
            if not ids:
                raise RuntimeError("импортированные узлы подписки не найдены в базе роутера")
            return {"ids": ids, "imported": imported, "lines": len(lines), "userinfo": userinfo}

        def done(result: dict[str, Any], error: Exception | None) -> None:
            self.sub_loading.discard(sub_id)
            if error:
                message = vx.redact_urls(str(error))
                if is_new:
                    self.settings["subscriptions"] = [
                        item for item in self.subscriptions() if item["id"] != sub_id
                    ]
                    save_settings(self.settings)
                else:
                    sub["last_error"] = message
                    sub["last_refresh_ts"] = time.time()
                    if auto:
                        attempt = int((self._sub_retry.get(sub_id) or {}).get("attempt", 0)) + 1
                        delay = min(
                            SUB_RETRY_MAX_SECONDS,
                            SUB_RETRY_BASE_SECONDS * (2 ** (attempt - 1)),
                        )
                        self._sub_retry[sub_id] = {
                            "attempt": attempt,
                            "next_ts": time.time() + delay,
                        }
                        self.logger.log(
                            f"Повтор автообновления подписки «{name}» через "
                            f"{delay // 60} мин (попытка {attempt})"
                        )
                    save_settings(self.settings)
                self.logger.log(f"Ошибка загрузки подписки «{name}»: {message}")
                self.render_subscriptions()
                if auto:
                    self.notify("Ошибка обновления подписки", f"«{name}»: {message}")
                else:
                    messagebox.showerror(APP_NAME, f"Не удалось загрузить подписку:\n{message}")
                return
            self._sub_retry.pop(sub_id, None)
            sub["config_ids"] = result["ids"]
            sub["updated_at"] = current_timestamp()
            sub["userinfo"] = dict(result.get("userinfo") or {})
            sub["last_error"] = ""
            sub["last_refresh_ts"] = time.time()
            if activate_after:
                self.settings["active_subscription_id"] = sub["id"]
                write_active_subscription_file(sub)
            save_settings(self.settings)
            imported = result.get("imported") or {}
            state = vx.subscription_state(sub)
            self.logger.log(
                f"Подписка «{sub['name']}» загружена: узлов {len(sub['config_ids'])} "
                f"(новых {imported.get('imported', 0)}, дублей {imported.get('duplicates', 0)}) · "
                f"{state['full']}"
            )
            if activate_after:
                self.sub_name_var.set("")
                self.sub_url_var.set("")
            self.render_subscriptions()
            self.refresh_servers()
            if self.settings.get("active_subscription_id") == sub_id:
                self.check_subscription_alerts(sub)
                self.handle_subscription_mismatch(sub, manual=not auto)

        self.run_async(task, done)

    def auto_refresh_subscriptions(self, startup: bool = False) -> None:
        hours = _clamp_int(self.settings.get("sub_refresh_hours", 6), 0, 168, 6)
        if hours <= 0:
            return
        sub = self.current_subscription()
        if sub is None or not sub.get("url"):
            return
        if sub["id"] in self.sub_loading:
            return
        if not self.router_online:
            if startup and not self.closed:
                self.root.after(5000, lambda: self.auto_refresh_subscriptions(startup=True))
            return
        now = time.time()
        retry = self._sub_retry.get(sub["id"])
        if retry and now >= float(retry.get("next_ts") or 0):
            self.begin_subscription_load(sub, activate_after=False, auto=True)
            return
        last = float(sub.get("last_refresh_ts") or 0)
        if not startup and now - last < hours * 3600:
            return
        if startup:
            self.settings["sub_refresh_hours"] = hours
        self.begin_subscription_load(sub, activate_after=False, auto=True)

    def check_subscription_alerts(self, sub: dict[str, Any]) -> None:
        for key, message in subscription_alerts(sub):
            marker = f"{sub['id']}:{key}"
            if marker in self._sub_alerts:
                continue
            self._sub_alerts.add(marker)
            self.logger.log(message)
            self.notify("OpenCode VPN", message)

    def handle_subscription_mismatch(self, sub: dict[str, Any], manual: bool = True) -> bool:
        """Warn and switch to the best node when the active router node is not in this subscription."""
        if self.settings.get("active_subscription_id") != sub["id"]:
            return False
        ids = {int(value) for value in sub.get("config_ids") or []}
        if self.active_id is None or self.active_id in ids:
            return False
        message = f"Активный узел #{self.active_id} не входит в подписку «{sub['name']}»"
        if self.settings.get("auto_failover", True):
            self.logger.log(message + " — автоматически переключаю на лучший узел")
            self.notify("OpenCode VPN", message + " — переключаю на лучший узел")
            self.root.after(150, lambda: self.connect_best_node(auto=True))
        else:
            self.logger.log(message)
            self.notify("OpenCode VPN", message)
            if manual:
                messagebox.showwarning(
                    APP_NAME,
                    message + ".\nВключите авто-failover или выберите узел вручную на вкладке «Узлы».",
                )
        return True

    def add_subscription(self) -> None:
        name = self.sub_name_var.get().strip()
        url = self.sub_url_var.get().strip()
        if not re.match(r"^https?://", url, re.IGNORECASE):
            messagebox.showwarning(
                APP_NAME, "Укажите ссылку на подписку, начинающуюся с http:// или https://"
            )
            return
        existing = next((sub for sub in self.subscriptions() if sub["url"] == url), None)
        if existing is not None:
            if name:
                existing["name"] = name
            save_settings(self.settings)
            self.render_subscriptions()
            self.begin_subscription_load(existing, activate_after=True)
            return
        sub = {
            "id": "sub-" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:10],
            "name": name or url_host(url) or "Подписка",
            "url": url,
            "config_ids": [],
            "updated_at": "",
        }
        self.subscriptions().append(sub)
        save_settings(self.settings)
        self.render_subscriptions()
        self.begin_subscription_load(sub, activate_after=True, is_new=True)

    def refresh_selected_subscription(self) -> None:
        sub = self.selected_subscription(required=True)
        if sub is None:
            return
        self.begin_subscription_load(sub, activate_after=sub["id"] == self.settings.get("active_subscription_id"))

    def activate_selected_subscription(self) -> None:
        sub = self.selected_subscription(required=True)
        if sub is None:
            return
        self.settings["active_subscription_id"] = sub["id"]
        save_settings(self.settings)
        write_active_subscription_file(sub)
        self.render_subscriptions()
        self.logger.log(f"Активная подписка: «{sub['name']}»")
        self.refresh_servers()
        self.handle_subscription_mismatch(sub, manual=True)

    def delete_selected_subscription(self) -> None:
        sub = self.selected_subscription(required=True)
        if sub is None:
            return
        if not messagebox.askyesno(
            APP_NAME,
            f"Удалить подписку «{sub['name']}» из списка?\n"
            "Узлы останутся в базе роутера, но пропадут из приложения.",
        ):
            return
        was_active = self.settings.get("active_subscription_id") == sub["id"]
        self.settings["subscriptions"] = [
            item for item in self.subscriptions() if item["id"] != sub["id"]
        ]
        self._sub_retry.pop(sub["id"], None)
        self._sub_alerts = {
            marker for marker in self._sub_alerts if not marker.startswith(sub["id"] + ":")
        }
        if was_active:
            remaining = self.subscriptions()
            self.settings["active_subscription_id"] = remaining[0]["id"] if remaining else ""
        save_settings(self.settings)
        write_active_subscription_file(self.current_subscription())
        self.render_subscriptions()
        self.logger.log(f"Подписка «{sub['name']}» удалена")
        if was_active:
            self.refresh_servers()

    # --- diagnostics page actions -----------------------------------------------

    def run_diagnostics(self) -> None:
        if self._diag_running:
            return
        self._diag_running = True
        self.diag_summary_var.set("Выполняется проверка…")

        def task() -> list[dict[str, str]]:
            return run_diagnostics(dict(self.settings))

        def done(result: list[dict[str, str]], error: Exception | None) -> None:
            self._diag_running = False
            if error:
                message = vx.redact_urls(str(error))
                self.diag_summary_var.set(f"Ошибка диагностики: {message}")
                self.logger.log(f"Ошибка диагностики: {message}")
                return
            self.apply_diagnostics(result)

        self.run_async(task, done)

    def apply_diagnostics(self, checks: list[dict[str, str]]) -> None:
        self.last_diag = list(checks or [])
        colors = {"ok": UI_SUCCESS, "warning": UI_WARNING, "danger": UI_DANGER}
        problems = 0
        warnings = 0
        for check in self.last_diag:
            row = self.diag_rows.get(str(check.get("key") or ""))
            if not row:
                continue
            level = str(check.get("level") or "warning")
            if level == "danger":
                problems += 1
            elif level == "warning":
                warnings += 1
            row["title"].configure(text=str(check.get("title") or row["title"].cget("text")))
            row["dot"].itemconfigure(row["dot_id"], fill=colors.get(level, UI_MUTED))
            row["detail"].configure(text=str(check.get("detail") or "—"))
            fix = str(check.get("fix") or "")
            row["button"].configure(
                text=str(check.get("fix_label") or ("Исправить" if fix else "")),
                state=tk.NORMAL if fix else tk.DISABLED,
            )
            if fix:
                row["button"].grid()
            else:
                row["button"].grid_remove()
        if problems:
            summary = f"Обнаружено проблем: {problems}"
            if warnings:
                summary += f", предупреждений: {warnings}"
            summary += " — нажмите кнопку исправления справа"
        elif warnings:
            summary = f"Серьёзных проблем нет, предупреждений: {warnings}"
        else:
            summary = "Все проверки пройдены — VPN и подписка работают"
        self.diag_summary_var.set(summary)
        self.logger.log(
            "Диагностика: " + ", ".join(
                f"{check.get('title')}={check.get('level')}" for check in self.last_diag
            )
        )

    def diag_fix(self, key: str) -> None:
        check = next((item for item in self.last_diag if item.get("key") == key), None)
        action = str((check or {}).get("fix") or "")
        if action == "start_router":
            self.start_router_from_gui()
        elif action == "reconnect":
            self.connect_best_node(auto=False)
        elif action == "install_plugin":
            if ensure_plugin_installed():
                self.plugin_var.set(f"Плагин OpenCode: установлен ({PLUGIN_PATH})")
                self.logger.log("Плагин OpenCode установлен")
            else:
                self.logger.log("Не удалось установить плагин OpenCode")
            self.run_diagnostics()
        elif action == "refresh_subscription":
            sub = self.current_subscription()
            if sub is None:
                messagebox.showinfo(APP_NAME, "Сначала добавьте подписку на вкладке «Подписки».")
            else:
                self.begin_subscription_load(sub, activate_after=False, auto=False)
        else:
            self.run_diagnostics()

    # --- export/import, diagnostics archive and update check --------------------

    def export_settings(self, path: str) -> Path:
        payload = {
            "app": APP_NAME,
            "version": APP_VERSION,
            "exported_at": current_timestamp(),
            "settings": {
                **{key: value for key, value in self.settings.items() if key != "subscriptions"},
                "subscriptions": [dict(sub) for sub in self.subscriptions()],
            },
        }
        target = Path(path)
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return target

    def export_settings_file(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Экспорт настроек и подписок",
            defaultextension=".json", initialfile="opencode-vpn-settings.json",
            filetypes=[("JSON", "*.json"), ("Все файлы", "*.*")],
        )
        if not path:
            return
        if not messagebox.askyesno(
            APP_NAME,
            "Файл экспорта содержит ссылки подписок в открытом виде.\n"
            "Храните его в надёжном месте. Продолжить?",
        ):
            return
        try:
            self.export_settings(path)
        except OSError as error:
            messagebox.showerror(APP_NAME, f"Не удалось экспортировать настройки:\n{error}")
            return
        self.logger.log(f"Настройки экспортированы: {path}")
        messagebox.showinfo(APP_NAME, f"Настройки и подписки сохранены:\n{path}")

    def import_settings(self, path: str) -> int:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("файл настроек должен содержать JSON-объект")
        raw = data.get("settings") if isinstance(data.get("settings"), dict) else data
        imported = normalize_settings(raw)
        merged: dict[str, Any] = {}
        for key, value in self.settings.items():
            merged[key] = value
        for key, value in imported.items():
            if key in ("subscriptions", "active_subscription_id", "autostart"):
                continue
            merged[key] = value
        existing = list(self.subscriptions())
        by_url = {sub["url"]: sub for sub in existing}
        by_id = {sub["id"]: sub for sub in existing}
        added = 0
        for new_sub in imported["subscriptions"]:
            current = by_url.get(new_sub["url"]) or by_id.get(new_sub["id"])
            if current is not None:
                current["name"] = new_sub["name"] or current["name"]
                if new_sub.get("config_ids"):
                    current["config_ids"] = list(new_sub["config_ids"])
                for key in ("userinfo", "updated_at", "last_error", "last_refresh_ts"):
                    current[key] = new_sub[key]
            else:
                existing.append(new_sub)
                by_url[new_sub["url"]] = new_sub
                by_id[new_sub["id"]] = new_sub
                added += 1
        merged["subscriptions"] = existing
        wanted_active = imported.get("active_subscription_id")
        if wanted_active and any(sub["id"] == wanted_active for sub in existing):
            merged["active_subscription_id"] = wanted_active
        elif not any(sub["id"] == merged.get("active_subscription_id") for sub in existing):
            merged["active_subscription_id"] = existing[0]["id"] if existing else ""
        normalized = normalize_settings(merged)
        self.settings.clear()
        self.settings.update(normalized)
        self._sub_retry.clear()
        self._sub_alerts.clear()
        save_settings(self.settings)
        write_active_subscription_file(self.current_subscription())
        self.logger.set_enabled(bool(self.settings["logging"]))
        for variable, key in (
            (self.logging_var, "logging"),
            (self.auto_rotate_var, "auto_rotate"),
            (self.watch_log_var, "watch_opencode_log"),
            (self.tray_var, "minimize_to_tray"),
            (self.failover_var, "auto_failover"),
        ):
            variable.set(bool(self.settings[key]))
        for variable, key in (
            (self.attempts_var, "max_attempts"),
            (self.cooldown_var, "cooldown_seconds"),
            (self.interval_var, "min_interval_seconds"),
            (self.sub_refresh_var, "sub_refresh_hours"),
        ):
            variable.set(int(self.settings[key]))
        self.auto_state_var.set("Включена" if self.settings["auto_rotate"] else "Выключена")
        self.render_subscriptions()
        self.refresh_servers()
        return added

    def import_settings_file(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.root, title="Импорт настроек и подписок",
            filetypes=[("JSON", "*.json"), ("Все файлы", "*.*")],
        )
        if not path:
            return
        try:
            added = self.import_settings(path)
        except (OSError, ValueError) as error:
            messagebox.showerror(APP_NAME, f"Не удалось импортировать настройки:\n{error}")
            return
        count = len(self.subscriptions())
        message = f"Настройки импортированы. Подписок: {count} (новых: {added})."
        self.logger.log(f"Импорт настроек из {path}: {message}")
        messagebox.showinfo(APP_NAME, message)

    def export_diagnostics(
        self, path: str, checks: list[dict[str, str]] | None = None
    ) -> Path:
        if checks is None:
            checks = self.last_diag or run_diagnostics(dict(self.settings))
        lines = [
            f"{APP_NAME} {APP_VERSION} — диагностический отчёт",
            f"Сформирован: {current_timestamp()}",
            f"Python: {sys.version.split()[0]} · платформа: {sys.platform}",
            f"Исполняемый файл: {sys.executable}",
            f"Папка приложения: {APP_DIR}",
            f"Роутер: {ROUTER_DIR} (API {ROUTER_URL})",
            "",
            "Проверки:",
        ]
        for check in checks:
            lines.append(
                f"[{str(check.get('level') or '').upper()}] {check.get('title')}: {check.get('detail')}"
            )
        lines.extend(["", "Подписки:"])
        for sub in self.subscriptions():
            state = vx.subscription_state(sub)
            lines.append(
                f"- {sub['name']} | {vx.mask_url(sub['url'])} | узлов: "
                f"{len(sub.get('config_ids') or [])} | {state['full']}"
            )
        report = vx.redact_urls("\n".join(lines) + "\n")

        sanitized = settings_persisted(self.settings)
        for original, item in zip(
            self.settings.get("subscriptions") or [], sanitized.get("subscriptions") or []
        ):
            item["url_enc"] = vx.mask_url(str(original.get("url") or ""))
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("report.txt", report)
            archive.writestr(
                "settings.sanitized.json",
                json.dumps(sanitized, ensure_ascii=False, indent=2),
            )
            archive.writestr(
                "system.txt",
                "\n".join(lines[3:6]) + "\n",
            )
            for name, source in (
                ("logs/opencode-vpn.log", LOG_PATH),
                ("logs/rotate.log", ROTATE_LOG_PATH),
            ):
                if source.exists():
                    try:
                        text = source.read_text(encoding="utf-8", errors="replace")[-200_000:]
                    except OSError:
                        continue
                    archive.writestr(name, vx.redact_urls(text))
            state = read_json_file(ROTATE_STATE_PATH)
            if state is not None:
                archive.writestr(
                    "rotate-state.json",
                    vx.redact_urls(json.dumps(state, ensure_ascii=False, indent=2)),
                )
        return target

    def export_diagnostics_file(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Экспорт диагностики",
            defaultextension=".zip", initialfile="opencode-vpn-diagnostics.zip",
            filetypes=[("ZIP-архив", "*.zip"), ("Все файлы", "*.*")],
        )
        if not path:
            return

        def done(_result: Path, error: Exception | None) -> None:
            if error:
                message = vx.redact_urls(str(error))
                self.logger.log(f"Не удалось экспортировать диагностику: {message}")
                messagebox.showerror(APP_NAME, f"Не удалось экспортировать диагностику:\n{message}")
                return
            self.logger.log(f"Диагностический архив сохранён: {path}")
            messagebox.showinfo(APP_NAME, f"Диагностический архив сохранён:\n{path}")

        self.run_async(lambda: self.export_diagnostics(path), done)

    def check_for_updates(self) -> None:
        url = str(self.settings.get("update_url") or UPDATE_MANIFEST_URL or "").strip()
        if not url:
            messagebox.showinfo(
                APP_NAME,
                "URL манифеста обновлений не задан.\n"
                "Укажите update_url в settings.json или переменную окружения "
                "OPENCODE_VPN_UPDATE_URL (JSON с полем version и url).",
            )
            self.logger.log("Проверка обновлений: URL манифеста не задан")
            return
        self.logger.log(f"Проверка обновлений: {vx.mask_url(url)}")

        def task() -> dict[str, Any]:
            return fetch_update_manifest(url)

        def done(result: dict[str, Any], error: Exception | None) -> None:
            if error:
                message = vx.redact_urls(str(error))
                self.logger.log(f"Ошибка проверки обновлений: {message}")
                self.notify("Ошибка проверки обновлений", message)
                messagebox.showerror(APP_NAME, f"Не удалось проверить обновления:\n{message}")
                return
            if result["available"]:
                text = (
                    f"Доступна новая версия: {result['latest']} "
                    f"(установлена {result['current']})."
                )
                if result.get("notes"):
                    text += f"\n\n{result['notes'][:600]}"
                self.logger.log(
                    f"Доступно обновление {result['latest']} (текущая {result['current']})"
                )
                if result.get("url") and messagebox.askyesno(
                    APP_NAME, text + "\n\nОткрыть страницу загрузки?"
                ):
                    webbrowser.open(result["url"])
                elif not result.get("url"):
                    messagebox.showinfo(APP_NAME, text)
            else:
                self.logger.log(
                    f"Обновлений нет: установлена {result['current']} (в манифесте {result['latest']})"
                )
                messagebox.showinfo(
                    APP_NAME, f"Установлена последняя версия: {result['current']}"
                )

        self.run_async(task, done)

    # --- closing, tray and exit ---------------------------------------------------

    def on_close(self) -> None:
        if self._exiting:
            return
        if self.settings.get("minimize_to_tray", True) and self.tray is not None and self.tray.available:
            self.root.withdraw()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                self.notify(
                    "OpenCode VPN",
                    "Приложение свёрнуто в трей и продолжает следить за ротацией.",
                )
            return
        self.exit_app()

    def exit_app(self) -> None:
        if self._exiting:
            return
        self._exiting = True
        self.closed = True
        if self.tray is not None:
            self.tray.stop()
            self.tray = None
        try:
            self.root.destroy()
        except tk.TclError:
            pass


def run_self_test() -> None:
    vx.self_test()
    assert translate_remark("Netherlands-01 | Premium") == "Нидерланды-01 | Премиум"
    assert translate_remark("🇩🇪 Германия | NEW⚡") == "🇩🇪 Германия | Новый⚡"
    sample = "vless://11111111-2222-3333-4444-555555555555@example.com:443?security=tls#Germany%20Fast"
    assert clean_link_lines(sample) == [sample]
    translated = translate_subscription_lines([sample])[0]
    assert "Германия Быстрый" in urllib.parse.unquote(translated.split("#", 1)[1])
    if os.name == "nt":
        protected = vx.secret_protect("https://sub.example.com/secret-token")
        assert protected.startswith("dpapi:")
        assert "secret-token" not in protected
        assert vx.secret_unprotect(protected) == "https://sub.example.com/secret-token"
    info = vx.parse_userinfo_header("upload=1; download=2; total=3; expire=4")
    normalized = normalize_settings({
        "subscriptions": [{
            "id": "demo", "name": "Demo", "url": "https://sub.example.com/token",
            "config_ids": ["1", "bad"], "userinfo": info,
        }],
    })
    assert normalized["subscriptions"][0]["config_ids"] == [1]
    assert normalized["subscriptions"][0]["userinfo"] == info
    assert parse_version("v2.1.0") == (2, 1, 0)
    assert parse_version("2.10") > parse_version("2.9")
    assert extract_subscription_links(sample) == [sample]
    alert_sub = {
        "name": "Demo",
        "userinfo": {
            "expire": int(time.time()) + 86400,
            "total": 100,
            "download": 85,
        },
    }
    alert_keys = [key for key, _message in subscription_alerts(alert_sub)]
    assert any(key.startswith("expire:") for key in alert_keys)
    assert any(key.endswith(":80") for key in alert_keys)
    assert not subscription_alerts({
        "name": "Healthy",
        "userinfo": {"expire": int(time.time()) + 30 * 86400, "total": 100, "download": 10},
    })
    settings = load_settings()
    subscriptions = settings.get("subscriptions") or []
    script = find_rotate_script()
    node_count = sum(len(sub.get("config_ids") or []) for sub in subscriptions)
    print(
        f"self-test: subscriptions={len(subscriptions)} nodes={node_count}; "
        f"rotate script: {script}; version={APP_VERSION}"
    )


def main() -> None:
    if "--self-test" in sys.argv:
        run_self_test()
        return
    if not acquire_single_instance():
        root = tk.Tk()
        root.withdraw()
        messagebox.showinfo(APP_NAME, "OpenCode VPN уже запущен. Окно существующего приложения — в трее.")
        root.destroy()
        return
    root = tk.Tk()
    OpenCodeVpnGui(root)
    root.mainloop()


if __name__ == "__main__":
    main()
