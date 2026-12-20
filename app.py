import csv
import gzip
import io
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone

import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request
from metar import Metar
from pymetdecoder import synop as synop_decoder

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))

app = Flask(__name__)

METAR_URL = "https://aviationweather.gov/data/cache/metars.cache.csv.gz"
METAR_STATIONS_FILE = os.path.join(BASE_DIR, "stations.cache.json")
SYNOP_STATIONS_FILE = os.path.join(BASE_DIR, "station.csv")
WW_ICON_BASE_URL = "https://raw.githubusercontent.com/roe-dl/weathericons/master/ww-colored"

ICAO_COUNTRY_OVERRIDE = {
    "UMKK": "RU",  # Калининград (Храброво) — РФ, хотя префикс UM общий с Беларусью
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"
}

# Словарь общей облачности по шкале октантов WMO (0–8 + 9)
CLOUD_COVER_OKTAS = {
    0: "Ясно (0/8)",
    1: "Малооблачно (1/8)",
    2: "Малооблачно (2/8)",
    3: "Переменная облачность (3/8)",
    4: "Переменная облачность (4/8)",
    5: "Облачно с прояснениями (5/8)",
    6: "Облачно (6/8)",
    7: "Почти пасмурно (7/8)",
    8: "Пасмурно (8/8)",
    9: "Небо не видно (туман / метель)",
}

# Полный словарь текущей погоды WMO (таблица 4677, коды 00-99 + автостанции 100-199)
WMO_WEATHER_CODES = {
    0: "Ясно / без развития облачности",
    1: "Облачность уменьшается",
    2: "Состояние неба без изменений",
    3: "Облачность развивается",
    4: "Ухудшение видимости дымом",
    5: "Мгла",
    6: "Пыль в воздухе (без ветра)",
    7: "Пыль или песок, поднятые ветром",
    8: "Пыльные или песчаные вихри",
    9: "Пыльная или песчаная буря вдали",
    10: "Дымка",
    11: "Поземный туман (клочьями)",
    12: "Сплошной поземный туман",
    13: "Зарница (молния без грома)",
    14: "Осадки в поле зрения, не достигающие земли",
    15: "Осадки вдали (> 5 км)",
    16: "Осадки вблизи (< 5 км), но не на станции",
    17: "Гроза без осадков на станции",
    18: "Шквалы",
    19: "Смерч / воронкообразное облако",
    20: "Морось или снежные зерна (в последний час)",
    21: "Дождь не замерзающий (в последний час)",
    22: "Снег (в последний час)",
    23: "Дождь со снегом или ледяной дождь (в последний час)",
    24: "Замерзающая морось или дождь (в последний час)",
    25: "Ливневый дождь (в последний час)",
    26: "Ливневый снег или дождь со снегом (в последний час)",
    27: "Град или ледяная крупа (в последний час)",
    28: "Туман или ледяной туман (в последний час)",
    29: "Гроза (в последний час)",
    30: "Слабая или умеренная пыльная/песчаная буря (ослабела)",
    31: "Слабая или умеренная пыльная/песчаная буря (без изменений)",
    32: "Слабая или умеренная пыльная/песчаная буря (усилилась)",
    33: "Сильная пыльная/песчаная буря (ослабела)",
    34: "Сильная пыльная/песчаная буря (без изменений)",
    35: "Сильная пыльная/песчаная буря (усилилась)",
    36: "Слабый или умеренный поземок",
    37: "Сильный поземок",
    38: "Слабая или умеренная низовая метель",
    39: "Сильная низовая метель",
    40: "Туман на расстоянии (не на станции)",
    41: "Туман клочьями",
    42: "Туман с просветами неба (ослабел)",
    43: "Туман с невидимым небом (ослабел)",
    44: "Туман с просветами неба (без изменений)",
    45: "Туман с невидимым небом (без изменений)",
    46: "Туман с просветами неба (усилился)",
    47: "Туман с невидимым небом (усилился)",
    48: "Туман с отложением изморози (небо просматривается)",
    49: "Туман с отложением изморози (небо не просматривается)",
    50: "Слабая морось с перерывами",
    51: "Слабая непрерывная морось",
    52: "Умеренная морось с перерывами",
    53: "Умеренная непрерывная морось",
    54: "Сильная морось с перерывами",
    55: "Сильная непрерывная морось",
    56: "Слабая замерзающая морось (гололед)",
    57: "Умеренная или сильная замерзающая морось",
    58: "Слабая морось с дождем",
    59: "Умеренная или сильная морось с дождем",
    60: "Слабый дождь с перерывами",
    61: "Слабый непрерывный дождь",
    62: "Умеренный дождь с перерывами",
    63: "Умеренный непрерывный дождь",
    64: "Сильный дождь с перерывами",
    65: "Сильный непрерывный дождь",
    66: "Слабый замерзающий дождь (гололед)",
    67: "Умеренный или сильный замерзающий дождь",
    68: "Слабый дождь со снегом",
    69: "Умеренный или сильный дождь со снегом",
    70: "Слабый снег с перерывами",
    71: "Слабый непрерывный снег",
    72: "Умеренный снег с перерывами",
    73: "Умеренный непрерывный снег",
    74: "Сильный снег с перерывами",
    75: "Сильный непрерывный снег",
    76: "Алмазная пыль (ледяные иглы)",
    77: "Снежные зерна",
    78: "Отдельные снежные кристаллы",
    79: "Ледяной дождь (ледяная крупа)",
    80: "Слабый ливневый дождь",
    81: "Умеренный или сильный ливневый дождь",
    82: "Очень сильный ливневый дождь",
    83: "Слабый ливневый дождь со снегом",
    84: "Умеренный или сильный ливневый дождь со снегом",
    85: "Слабый ливневый снег",
    86: "Умеренный или сильный ливневый снег",
    87: "Слабая снежная или ледяная крупа",
    88: "Умеренная или сильная снежная/ледяная крупа",
    89: "Слабый град без грома",
    90: "Умеренный или сильный град без грома",
    91: "Слабый дождь (гроза была в последний час)",
    92: "Умеренный или сильный дождь (гроза была в последний час)",
    93: "Слабый снег, дождь со снегом или град (гроза в последний час)",
    94: "Умеренный/сильный снег или град (гроза в последний час)",
    95: "Слабая или умеренная гроза с дождем или снегом",
    96: "Слабая или умеренная гроза с градом",
    97: "Сильная гроза с дождем или снегом",
    98: "Гроза с пыльной или песчаной бурей",
    99: "Сильная гроза с градом",
    100: "Ясно / без значимых явлений",
    104: "Мгла / ухудшение видимости",
    110: "Дымка",
    118: "Шквалы",
    120: "Туман (в последний час)",
    121: "Осадки (в последний час)",
    122: "Морось (в последний час)",
    123: "Дождь (в последний час)",
    124: "Снег (в последний час)",
    125: "Замерзающий дождь (в последний час)",
    126: "Гроза (в последний час)",
    130: "Туман",
    131: "Туман клочьями",
    132: "Туман (ослабел)",
    133: "Туман (без изменений)",
    134: "Туман (усилился)",
    135: "Туман с отложением изморози",
    140: "Осадки",
    141: "Слабые или умеренные осадки",
    142: "Сильные осадки",
    143: "Слабые или умеренные жидкие осадки",
    144: "Сильные жидкие осадки",
    145: "Слабые или умеренные твердые осадки",
    146: "Сильные твердые осадки",
    147: "Слабые или умеренные замерзающие осадки",
    148: "Сильные замерзающие осадки",
    150: "Морось",
    151: "Слабая морось",
    152: "Умеренная морось",
    153: "Сильная морось",
    154: "Слабая замерзающая морось",
    155: "Умеренная замерзающая морось",
    156: "Сильная замерзающая морось",
    157: "Слабая морось с дождем",
    158: "Умеренная или сильная морось с дождем",
    160: "Дождь",
    161: "Слабый дождь",
    162: "Умеренный дождь",
    163: "Сильный дождь",
    164: "Слабый замерзающий дождь",
    165: "Умеренный замерзающий дождь",
    166: "Сильный замерзающий дождь",
    167: "Слабый дождь со снегом",
    168: "Умеренный или сильный дождь со снегом",
    170: "Снег",
    171: "Слабый снег",
    172: "Умеренный снег",
    173: "Сильный снег",
    174: "Слабая ледяная крупа",
    175: "Умеренная ледяная крупа",
    176: "Сильная ледяная крупа",
    177: "Снежные зерна",
    178: "Ледяные кристаллы",
    180: "Ливневый дождь",
    181: "Слабый ливневый дождь",
    182: "Умеренный ливневый дождь",
    183: "Сильный ливневый дождь",
    184: "Очень сильный ливневый дождь",
    185: "Слабый ливневый снег",
    186: "Умеренный ливневый снег",
    187: "Сильный ливневый снег",
    189: "Град",
    190: "Гроза",
    191: "Слабая или умеренная гроза без осадков",
    192: "Слабая или умеренная гроза с дождем/снегом",
    193: "Слабая или умеренная гроза с градом",
    194: "Сильная гроза без осадков",
    195: "Сильная гроза с дождем/снегом",
    196: "Сильная гроза с градом",
    199: "Смерч / торнадо",
}

BUILTIN_BY_SYNOP = {
    "26554": {"id": "26554", "name": "Верхнедвинск", "lat": 55.783, "lon": 27.950},
    "26643": {"id": "26643", "name": "Полоцк", "lat": 55.483, "lon": 28.767},
    "26653": {"id": "26653", "name": "Шарковщина", "lat": 55.367, "lon": 27.467},
    "26659": {"id": "26659", "name": "Езерище", "lat": 55.833, "lon": 30.000},
    "26666": {"id": "26666", "name": "Витебск", "lat": 55.167, "lon": 30.217},
    "26730": {"id": "26730", "name": "Лынтупы", "lat": 55.050, "lon": 26.317},
    "26748": {"id": "26748", "name": "Докшицы", "lat": 54.883, "lon": 27.767},
    "26759": {"id": "26759", "name": "Лепель", "lat": 54.883, "lon": 28.700},
    "26763": {"id": "26763", "name": "Сенно", "lat": 54.817, "lon": 29.700},
    "26774": {"id": "26774", "name": "Орша", "lat": 54.500, "lon": 30.433},
    "26825": {"id": "26825", "name": "Гродно", "lat": 53.600, "lon": 24.050},
    "26832": {"id": "26832", "name": "Лида", "lat": 53.883, "lon": 25.300},
    "26845": {"id": "26845", "name": "Воложин", "lat": 54.083, "lon": 26.517},
    "26850": {"id": "26850", "name": "Минск", "lat": 53.933, "lon": 27.633},
    "26853": {"id": "26853", "name": "Березино", "lat": 53.833, "lon": 28.983},
    "26855": {"id": "26855", "name": "Борисов", "lat": 54.233, "lon": 28.500},
    "26863": {"id": "26863", "name": "Могилев", "lat": 53.900, "lon": 30.317},
    "26864": {"id": "26864", "name": "Горки", "lat": 54.283, "lon": 30.983},
    "26878": {"id": "26878", "name": "Мстиславль", "lat": 54.017, "lon": 31.717},
    "26925": {"id": "26925", "name": "Волковыск", "lat": 53.167, "lon": 24.467},
    "26934": {"id": "26934", "name": "Новогрудок", "lat": 53.600, "lon": 25.817},
    "26941": {"id": "26941", "name": "Барановичи", "lat": 53.117, "lon": 26.000},
    "26947": {"id": "26947", "name": "Столбцы", "lat": 53.483, "lon": 26.733},
    "26951": {"id": "26951", "name": "Слуцк", "lat": 53.033, "lon": 27.550},
    "26955": {"id": "26955", "name": "Марьина Горка", "lat": 53.517, "lon": 28.150},
    "26961": {"id": "26961", "name": "Бобруйск", "lat": 53.150, "lon": 29.217},
    "26966": {"id": "26966", "name": "Кличев", "lat": 53.483, "lon": 29.333},
    "26974": {"id": "26974", "name": "Славгород", "lat": 53.450, "lon": 31.000},
    "26976": {"id": "26976", "name": "Костюковичи", "lat": 53.350, "lon": 32.050},
    "33008": {"id": "33008", "name": "Брест", "lat": 52.117, "lon": 23.683},
    "33019": {"id": "33019", "name": "Пинск", "lat": 52.117, "lon": 26.133},
    "33027": {"id": "33027", "name": "Ивацевичи", "lat": 52.717, "lon": 25.333},
    "33036": {"id": "33036", "name": "Мозырь", "lat": 52.050, "lon": 29.267},
    "33038": {"id": "33038", "name": "Василевичи", "lat": 52.250, "lon": 29.833},
    "33041": {"id": "33041", "name": "Гомель", "lat": 52.450, "lon": 30.950},
    "33049": {"id": "33049", "name": "Жлобин", "lat": 52.900, "lon": 30.033},
    "33058": {"id": "33058", "name": "Брагин", "lat": 51.783, "lon": 30.267},
    "33124": {"id": "33124", "name": "Житковичи", "lat": 52.217, "lon": 27.867},
    "33135": {"id": "33135", "name": "Лельчицы", "lat": 51.783, "lon": 28.333},
}

# Кэш по ключу выбранных стран (TTL = 300 сек)
CACHE = {}
CACHE_TTL = 300


def _extract_val(field):
    if field is None:
        return None
    if isinstance(field, dict):
        return field.get("value")
    return field


def _safe_float(val):
    try:
        if val is None or str(val).strip() == "":
            return None
        return float(val)
    except (ValueError, TypeError):
        return None


def extract_wmo_code(wx_obj):
    """Извлекает числовой код present_weather (0–99) из результата pymetdecoder."""
    code = None
    if isinstance(wx_obj, dict):
        val = wx_obj.get("value")
        if isinstance(val, (int, float)):
            code = int(val)
        elif isinstance(val, str) and val.strip().isdigit():
            code = int(val.strip())
    elif isinstance(wx_obj, (int, float)):
        code = int(wx_obj)
    elif isinstance(wx_obj, str):
        s = wx_obj.strip()
        if s.isdigit():
            code = int(s)

    if code is None:
        return None
    # Приводим расширенные коды автостанций (100–199) к базовому диапазону 00–99
    if 100 <= code <= 199:
        code -= 100
    if 0 <= code <= 99:
        return code
    return None


def get_ww_icon_url(code):
    """Возвращает URL иконки из roe-dl/weathericons/ww-colored для кода WMO 00–99."""
    if code is None:
        return ""
    return f"{WW_ICON_BASE_URL}/wmo4677_ww{code:02d}.svg"


def extract_synop_cloud_text(decoded, raw_msg):
    """Извлекает силу облачности (1–8 октантов) из декодированного SYNOP или группы Nddff."""
    oktas = None

    cc_val = _extract_val(decoded.get("cloud_cover"))
    if cc_val is not None:
        try:
            oktas = int(cc_val)
        except (ValueError, TypeError):
            pass

    if oktas is None and raw_msg:
        tokens = raw_msg.rstrip("=").split()
        if len(tokens) >= 5 and tokens[0] == "AAXX":
            nddff = tokens[4]
            if len(nddff) == 5 and nddff[0].isdigit():
                oktas = int(nddff[0])

    if oktas is not None and oktas in CLOUD_COVER_OKTAS:
        return CLOUD_COVER_OKTAS[oktas]
    return ""


def format_wmo_weather(wx_obj, decoded=None, raw_msg=""):
    """Возвращает описание погоды WMO, а при отсутствии явлений — силу облачности (0–8)."""
    code = None
    fallback_desc = ""

    if isinstance(wx_obj, dict):
        val = wx_obj.get("value")
        fallback_desc = str(wx_obj.get("description") or "").strip()
        if isinstance(val, (int, float)):
            code = int(val)
        elif isinstance(val, str) and val.strip().isdigit():
            code = int(val.strip())
    elif isinstance(wx_obj, (int, float)):
        code = int(wx_obj)
    elif isinstance(wx_obj, str):
        s = wx_obj.strip()
        if s.isdigit():
            code = int(s)
        else:
            fallback_desc = s

    if code is None or code in (0, 1, 2, 3, 100):
        cloud_text = extract_synop_cloud_text(decoded or {}, raw_msg)
        if cloud_text:
            return cloud_text
        if code is not None and code in WMO_WEATHER_CODES:
            return WMO_WEATHER_CODES[code]
        return fallback_desc

    if code in WMO_WEATHER_CODES:
        return WMO_WEATHER_CODES[code]

    return fallback_desc if fallback_desc else f"Код WMO {code}"


def translate_metar_sky(obs):
    """Переводит состояние облачности METAR на русский, если явлений погоды нет."""
    if not obs.sky:
        return "Ясно"
    rank = {"SKC": 0, "CLR": 0, "NSC": 0, "NCD": 0, "FEW": 1, "SCT": 2, "BKN": 3, "OVC": 4, "VV": 5}
    names = {
        "SKC": "Ясно",
        "CLR": "Ясно",
        "NSC": "Без существенной облачности",
        "NCD": "Облачность не обнаружена",
        "FEW": "Малооблачно (1–2/8)",
        "SCT": "Переменная облачность (3–4/8)",
        "BKN": "Значительная облачность (5–7/8)",
        "OVC": "Пасмурно (8/8)",
        "VV": "Вертикальная видимость (небо скрыто)",
    }
    best_code = None
    best_rank = -1
    for layer in obs.sky:
        cover = (layer[0] or "").upper()
        r = rank.get(cover, -1)
        if r > best_rank:
            best_rank = r
            best_code = cover
    return names.get(best_code, obs.sky_conditions() or "")


def translate_metar_weather(raw_weather):
    """Переводит основные коды явлений METAR на русский."""
    if not raw_weather:
        return ""
    replacements = [
        ("freezing rain", "замерзающий дождь"),
        ("freezing drizzle", "замерзающая морось"),
        ("thunderstorm", "гроза"),
        ("light rain", "слабый дождь"),
        ("heavy rain", "сильный дождь"),
        ("rain", "дождь"),
        ("light snow", "слабый снег"),
        ("heavy snow", "сильный снег"),
        ("snow grains", "снежные зерна"),
        ("snow", "снег"),
        ("drizzle", "морось"),
        ("mist", "дымка"),
        ("freezing fog", "замерзающий туман"),
        ("fog", "туман"),
        ("haze", "мгла"),
        ("smoke", "дым"),
        ("showers", "ливневые осадки"),
        ("hail", "град"),
    ]
    res = raw_weather.lower()
    for eng, rus in replacements:
        res = res.replace(eng, rus)
    return res.capitalize()


def load_all_metar_stations():
    """Загружает все станции METAR из stations.cache.json с их countryId."""
    stations = {}
    if not os.path.exists(METAR_STATIONS_FILE):
        return stations

    with open(METAR_STATIONS_FILE, "r", encoding="utf-8") as f:
        raw_list = json.load(f)

    for item in raw_list:
        icao = (item.get("icaoId") or item.get("id") or "").strip().upper()
        lat = item.get("lat")
        lon = item.get("lon")
        country = (item.get("country") or item.get("countryId") or "").strip().upper()

        if not icao or lat is None or lon is None or lat <= -90 or lon <= -180:
            continue

        if icao in ICAO_COUNTRY_OVERRIDE:
            country = ICAO_COUNTRY_OVERRIDE[icao]
        elif not country:
            continue

        stations[icao] = {
            "id": icao,
            "name": item.get("site") or icao,
            "lat": float(lat),
            "lon": float(lon),
            "country": country,
        }
    return stations


def load_synop_stations():
    stations = dict(BUILTIN_BY_SYNOP)
    if not os.path.exists(SYNOP_STATIONS_FILE):
        return stations

    content = None
    for enc in ("utf-8-sig", "cp1251", "latin-1"):
        try:
            with open(SYNOP_STATIONS_FILE, "r", encoding=enc) as f:
                content = f.read()
            break
        except UnicodeDecodeError:
            continue

    if not content:
        return stations

    lines = [ln for ln in content.splitlines() if ln.strip()]
    if not lines:
        return stations

    first_line = lines[0]
    delimiter = ";" if first_line.count(";") >= first_line.count(",") else ","
    if "\t" in first_line and first_line.count("\t") > max(first_line.count(";"), first_line.count(",")):
        delimiter = "\t"

    rows = list(csv.reader(lines, delimiter=delimiter))
    if not rows:
        return stations

    header = [c.strip().lower() for c in rows[0]]
    has_header = any(any(k in col for k in ("wmo", "id", "index", "lat", "lon", "name", "station")) for col in header)

    if has_header:
        id_idx = next((i for i, c in enumerate(header) if any(k in c for k in ("wmo", "index", "id", "code"))), 0)
        name_idx = next((i for i, c in enumerate(header) if any(k in c for k in ("name", "station", "city", "site"))), None)
        lat_idx = next((i for i, c in enumerate(header) if "lat" in c), None)
        lon_idx = next((i for i, c in enumerate(header) if "lon" in c or "lng" in c), None)
        data_rows = rows[1:]
    else:
        id_idx, name_idx, lat_idx, lon_idx = 0, 1, 2, 3
        data_rows = rows

    for row in data_rows:
        if len(row) < 3:
            continue
        wmo_id = None
        if id_idx is not None and id_idx < len(row):
            m = re.search(r"\b(\d{5})\b", row[id_idx])
            if m:
                wmo_id = m.group(1)
        if not wmo_id:
            for cell in row:
                m = re.search(r"\b((?:26|33)\d{3})\b", cell)
                if m:
                    wmo_id = m.group(1)
                    break
        if not wmo_id:
            continue

        try:
            if lat_idx is not None and lon_idx is not None and max(lat_idx, lon_idx) < len(row):
                lat = float(row[lat_idx].strip().replace(",", "."))
                lon = float(row[lon_idx].strip().replace(",", "."))
            else:
                floats = []
                for cell in row:
                    try:
                        val = float(cell.strip().replace(",", "."))
                        if 20.0 <= val <= 60.0:
                            floats.append(val)
                    except ValueError:
                        pass
                if len(floats) < 2:
                    continue
                lat, lon = floats[0], floats[1]
        except (ValueError, IndexError):
            continue

        name = row[name_idx].strip() if (name_idx is not None and name_idx < len(row) and row[name_idx].strip()) else stations.get(wmo_id, {}).get("name", f"WMO {wmo_id}")
        stations[wmo_id] = {
            "id": wmo_id,
            "name": name,
            "lat": lat,
            "lon": lon,
        }

    return stations


def fetch_and_parse_metar(stations_meta, selected_countries):
    """Скачивает metars.cache.csv.gz, фильтрует по countryId и парсит через python-metar с fallback на CSV."""
    results = []
    allowed_stations = {
        icao: meta
        for icao, meta in stations_meta.items()
        if meta.get("country") in selected_countries
    }
    if not allowed_stations:
        return results

    try:
        resp = requests.get(METAR_URL, headers=HEADERS, timeout=20)
        resp.raise_for_status()

        with gzip.GzipFile(fileobj=io.BytesIO(resp.content)) as gz:
            text_data = gz.read().decode("utf-8", errors="replace")

        lines = text_data.splitlines()
        header_idx = 0
        for i, line in enumerate(lines[:15]):
            if "raw_text" in line and "station_id" in line:
                header_idx = i
                break

        reader = csv.DictReader(lines[header_idx:])
        seen_stations = set()

        for row in reader:
            station_id = (row.get("station_id") or "").strip().upper()
            raw_text = (row.get("raw_text") or "").strip()

            if not station_id or not raw_text:
                continue
            if station_id not in allowed_stations:
                continue
            if station_id in seen_stations:
                continue
            seen_stations.add(station_id)

            meta = allowed_stations[station_id]
            lat = meta.get("lat")
            lon = meta.get("lon")
            if lat is None or lon is None:
                continue

            temp = None
            dewpt = None
            pressure = None
            wind_dir = None
            wind_speed = None
            wind_gust = None
            vis = None
            weather = ""
            sky = ""
            obs_time = row.get("observation_time", "")

            try:
                obs = Metar.Metar(raw_text)
            except Exception as e:
                print(f"[METAR INIT ERROR] {station_id}: {e} -> берем данные из CSV")

                temp = _safe_float(row.get("temp_c"))
                dewpt = _safe_float(row.get("dewpoint_c"))

                pressure = _safe_float(row.get("sea_level_pressure_mb"))
                if pressure is None:
                    altim_in_hg = _safe_float(row.get("altim_in_hg"))
                    if altim_in_hg is not None:
                        pressure = round(altim_in_hg * 33.8639, 1)

                wd = _safe_float(row.get("wind_dir_degrees"))
                wind_dir = int(wd) if wd is not None else None

                ws_kt = _safe_float(row.get("wind_speed_kt"))
                wind_speed = round(ws_kt * 0.514444, 1) if ws_kt is not None else None

                wg_kt = _safe_float(row.get("wind_gust_kt"))
                wind_gust = round(wg_kt * 0.514444, 1) if wg_kt is not None else None

                vis_mi = _safe_float(row.get("visibility_statute_mi"))
                if vis_mi is not None:
                    vis_m = int(round(vis_mi * 1609.34))
                    vis = "10 км и более" if vis_m >= 9990 else f"{vis_m} м"

                wx_str = (row.get("wx_string") or "").strip()
                sky_cover = (row.get("sky_cover") or "").strip().upper()
                sky_map = {
                    "SKC": "Ясно",
                    "CLR": "Ясно",
                    "CAVOK": "Ясно (CAVOK)",
                    "NSC": "Без существенной облачности",
                    "FEW": "Малооблачно (1–2/8)",
                    "SCT": "Переменная облачность (3–4/8)",
                    "BKN": "Значительная облачность (5–7/8)",
                    "OVC": "Пасмурно (8/8)",
                }
                weather = wx_str if wx_str else sky_map.get(sky_cover, "")
                sky = f"{sky_cover} {row.get('cloud_base_ft_agl', '')}".strip()

                results.append({
                    "type": "METAR",
                    "id": station_id,
                    "country": meta.get("country", ""),
                    "name": meta.get("name", station_id),
                    "lat": lat,
                    "lon": lon,
                    "time": obs_time,
                    "temp": round(temp, 1) if temp is not None else None,
                    "dewpoint": round(dewpt, 1) if dewpt is not None else None,
                    "pressure_hpa": round(pressure, 1) if pressure is not None else None,
                    "wind_dir": wind_dir,
                    "wind_speed_ms": wind_speed,
                    "wind_gust_ms": wind_gust,
                    "visibility": vis,
                    "weather": weather,
                    "clouds": sky,
                    "raw": raw_text,
                })
                continue

            try:
                if obs.temp:
                    temp = round(obs.temp.value("C"), 1)
            except Exception as e:
                print(f"[METAR temp] {station_id}: {e}")

            try:
                if obs.dewpt:
                    dewpt = round(obs.dewpt.value("C"), 1)
            except Exception as e:
                print(f"[METAR dewpt] {station_id}: {e}")

            try:
                if obs.press:
                    pressure = round(obs.press.value("HPA"), 1)
            except Exception as e:
                print(f"[METAR press] {station_id}: {e}")

            try:
                if obs.wind_dir:
                    wind_dir = int(obs.wind_dir.value())
            except Exception as e:
                print(f"[METAR wind_dir] {station_id}: {e}")

            try:
                if obs.wind_speed:
                    wind_speed = round(obs.wind_speed.value("MPS"), 1)
            except Exception as e:
                print(f"[METAR wind_speed] {station_id}: {e}")

            try:
                if obs.wind_gust:
                    wind_gust = round(obs.wind_gust.value("MPS"), 1)
            except Exception as e:
                print(f"[METAR wind_gust] {station_id}: {e}")

            try:
                if obs.vis:
                    vis_m = int(round(obs.vis.value("M")))
                    vis = "10 км и более" if vis_m >= 9990 else f"{vis_m} м"
            except Exception as e:
                print(f"[METAR vis] {station_id}: {e}")

            try:
                raw_wx = obs.present_weather() or ""
                weather = translate_metar_weather(raw_wx)
            except Exception as e:
                print(f"[METAR weather] {station_id}: {e}")

            try:
                if not weather:
                    weather = translate_metar_sky(obs)
            except Exception as e:
                print(f"[METAR sky->weather] {station_id}: {e}")

            try:
                sky = obs.sky_conditions() or ""
            except Exception as e:
                print(f"[METAR sky] {station_id}: {e}")

            try:
                if obs.time:
                    obs_time = obs.time.strftime("%Y-%m-%d %H:%M UTC")
            except Exception as e:
                print(f"[METAR time] {station_id}: {e}")

            results.append({
                "type": "METAR",
                "id": station_id,
                "country": meta.get("country", ""),
                "name": meta.get("name", station_id),
                "lat": lat,
                "lon": lon,
                "time": obs_time,
                "temp": temp,
                "dewpoint": dewpt,
                "pressure_hpa": pressure,
                "wind_dir": wind_dir,
                "wind_speed_ms": wind_speed,
                "wind_gust_ms": wind_gust,
                "visibility": vis,
                "weather": weather,
                "clouds": sky,
                "raw": raw_text,
            })
    except Exception as e:
        print(f"[METAR ERROR] {e}")

    return results


def build_ogimet_synop_url():
    now_utc = datetime.now(timezone.utc)
    start_utc = now_utc - timedelta(hours=6)
    return (
        "https://www.ogimet.com/cgi-bin/getsynop?"
        f"begin={start_utc.strftime('%Y%m%d%H00')}"
        f"&end={now_utc.strftime('%Y%m%d%H00')}"
        "&state=Bela"
    )


def parse_ogimet_getsynop(raw_txt):
    messages = []
    for line in raw_txt.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("<"):
            continue

        if "," in line and "AAXX" in line:
            parts = line.split(",")
            wmo_hint = parts[0].strip()
            aaxx_part = parts[-1].strip()
            m = re.search(r"(AAXX\s+\d{5}\s+.*)", aaxx_part)
            if m:
                tele = m.group(1).rstrip("=").strip() + "="
                messages.append((wmo_hint, tele))
                continue

        m = re.search(r"(AAXX\s+\d{5}\s+[^=]+=)", line)
        if m:
            tele = re.sub(r"\s+", " ", m.group(1)).strip()
            tokens = tele.split()
            if len(tokens) >= 4:
                header = f"{tokens[0]} {tokens[1]}"
                curr = []
                for tok in tokens[2:]:
                    if re.match(r"^(26|33)\d{3}$", tok) and curr:
                        wmo_code = curr[0]
                        messages.append((wmo_code, f"{header} {' '.join(curr)}="))
                        curr = [tok]
                    else:
                        curr.append(tok)
                if curr:
                    wmo_code = curr[0]
                    msg = f"{header} {' '.join(curr)}"
                    if not msg.endswith("="):
                        msg += "="
                    messages.append((wmo_code, msg))

    return messages


def fetch_and_parse_synop(stations_meta):
    results = []
    try:
        url = build_ogimet_synop_url()
        resp = requests.get(url, headers=HEADERS, timeout=25)
        resp.raise_for_status()

        raw_text = resp.text
        if "AAXX" not in raw_text:
            fallback_url = "https://www.ogimet.com/ultimos_synops2.php?lang=en&estado=Bela&fmt=txt&Send=Send"
            resp2 = requests.get(fallback_url, headers=HEADERS, timeout=25)
            if "AAXX" in resp2.text:
                raw_text = resp2.text

        messages = parse_ogimet_getsynop(raw_text)
        messages.reverse()

        decoder = synop_decoder.SYNOP()
        seen_wmo = set()

        for wmo_hint, msg in messages:
            clean_msg = msg.rstrip("=").strip()
            try:
                decoded = decoder.decode(clean_msg)
            except Exception:
                continue

            if not decoded or not isinstance(decoded, dict):
                continue

            st_val = _extract_val(decoded.get("station_id"))
            wmo_id = str(st_val or wmo_hint or "").strip()
            m_wmo = re.search(r"(\d{5})", wmo_id)
            if not m_wmo:
                continue
            wmo_id = m_wmo.group(1)

            if wmo_id in seen_wmo:
                continue

            meta = stations_meta.get(wmo_id)
            if not meta:
                continue
            seen_wmo.add(wmo_id)

            temp = _extract_val(decoded.get("air_temperature"))
            dewpt = _extract_val(decoded.get("dewpoint_temperature"))

            pressure = _extract_val(decoded.get("sea_level_pressure"))
            if pressure is None:
                pressure = _extract_val(decoded.get("station_pressure"))

            wind_block = decoded.get("surface_wind") or {}
            wind_speed = _extract_val(wind_block.get("speed"))
            wind_dir = _extract_val(wind_block.get("direction"))

            vis_val = _extract_val(decoded.get("visibility"))
            vis = f"{vis_val} м" if vis_val is not None else None

            wx_raw = decoded.get("present_weather")
            weather_code = extract_wmo_code(wx_raw)
            weather_icon = get_ww_icon_url(weather_code)
            weather = format_wmo_weather(wx_raw, decoded, clean_msg)

            obs_time_obj = decoded.get("obs_time")
            obs_time = ""
            if isinstance(obs_time_obj, dict):
                day = _extract_val(obs_time_obj.get("day"))
                hour = _extract_val(obs_time_obj.get("hour"))
                if day is not None and hour is not None:
                    obs_time = f"День {int(day)}, {int(hour):02d}:00 UTC"

            results.append({
                "type": "SYNOP",
                "id": wmo_id,
                "country": "BY",
                "name": meta["name"],
                "lat": meta["lat"],
                "lon": meta["lon"],
                "time": obs_time,
                "temp": round(float(temp), 1) if isinstance(temp, (int, float)) else None,
                "dewpoint": round(float(dewpt), 1) if isinstance(dewpt, (int, float)) else None,
                "pressure_hpa": round(float(pressure), 1) if isinstance(pressure, (int, float)) else None,
                "wind_dir": int(wind_dir) if isinstance(wind_dir, (int, float)) else None,
                "wind_speed_ms": round(float(wind_speed), 1) if isinstance(wind_speed, (int, float)) else None,
                "visibility": vis,
                "weather": weather,
                "weather_code": weather_code,
                "weather_icon": weather_icon,
                "raw": msg,
            })
    except Exception as e:
        print(f"[SYNOP ERROR] {e}")

    return results


def parse_countries_param(raw_param):
    if not raw_param:
        return {"BY"}
    codes = {c.strip().upper() for c in raw_param.split(",") if c.strip()}
    return codes if codes else {"BY"}


def get_weather_data(selected_countries, force_refresh=False):
    cache_key = ",".join(sorted(selected_countries))
    now = time.time()
    entry = CACHE.get(cache_key)
    if not force_refresh and entry and (now - entry["timestamp"] < CACHE_TTL):
        return entry["data"]

    all_metar_stations = load_all_metar_stations()
    synop_stations = load_synop_stations()

    metar_data = fetch_and_parse_metar(all_metar_stations, selected_countries)
    synop_data = fetch_and_parse_synop(synop_stations)

    payload = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "countries": sorted(selected_countries),
        "counts": {
            "metar": len(metar_data),
            "synop": len(synop_data),
        },
        "stations": metar_data + synop_data,
    }
    CACHE[cache_key] = {"timestamp": now, "data": payload}
    return payload


@app.route("/")
def index():
    mapbox_token = (
        os.environ.get("MAPBOX_TOKEN")
        or os.environ.get("MAPBOX_API_KEY")
        or os.environ.get("NEXT_PUBLIC_MAPBOX_TOKEN")
        or ""
    ).strip()
    return render_template("index.html", mapbox_token=mapbox_token)


@app.route("/api/countries")
def api_countries():
    stations = load_all_metar_stations()
    counts = {}
    for meta in stations.values():
        c = meta.get("country") or ""
        if c:
            counts[c] = counts.get(c, 0) + 1
    result = [
        {"code": code, "count": count}
        for code, count in sorted(counts.items(), key=lambda x: (x[0] != "BY", x[0]))
    ]
    return jsonify(result)


@app.route("/api/weather")
def api_weather():
    selected = parse_countries_param(request.args.get("countries"))
    data = get_weather_data(selected, force_refresh=False)
    return jsonify(data)


@app.route("/api/weather/refresh")
def api_weather_refresh():
    selected = parse_countries_param(request.args.get("countries"))
    data = get_weather_data(selected, force_refresh=True)
    return jsonify(data)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)