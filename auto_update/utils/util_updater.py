"""Fetch Shenzhen weather data from the public data files used by weather.sz.gov.cn."""

import json
import math
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

__all__ = ["fetch_shenzhen_weather"]

DATA_BASE_URL = "https://weather.121.com.cn/data_cache/"
FORECAST_URL = DATA_BASE_URL + "szWeather/sz10day_new.js"
LIVE_URL = DATA_BASE_URL + "szWeather/szOssmo.js"
STATION_URL = "https://www.smca.fun/api/sz_weather_station/"
ALARM_URL = DATA_BASE_URL + "szWeather/alarm/szAlarm.js"
ALARM_ICON_BASE_URL = "https://weather.sz.gov.cn/alarmIcon/"
REQUEST_TIMEOUT = 12
BEIJING = timezone(timedelta(hours=8))
MAX_LIVE_AGE = timedelta(minutes=60)


def _parse_javascript_object(source):
    """Extract the JSON object from the official JavaScript data wrapper."""
    match = re.search(r"=\s*(\{.*\})\s*;?\s*}\s*catch", source, re.DOTALL)
    if not match:
        raise ValueError("Official data file did not contain a JSON object")
    return json.loads(match.group(1))


def _fetch_data(url, parser, *, official=False):
    headers = {"User-Agent": "ShenzhenWeatherBoard/1.0"}
    if official:
        headers["Referer"] = "https://weather.sz.gov.cn/"
        url += f"?random={int(time.time())}"
    request = Request(url, headers=headers)
    for attempt in range(3):
        try:
            with urlopen(request, timeout=REQUEST_TIMEOUT) as response:
                return parser(response.read().decode("utf-8"))
        except (URLError, TimeoutError) as error:
            if attempt == 2 or isinstance(error, HTTPError) and error.code < 500:
                raise
            time.sleep(.5*(attempt+1))


def _fetch_jsonp(url):
    return _fetch_data(url, _parse_javascript_object, official=True)


def _temperature(value):
    try:
        return f"{float(value):g}°C"
    except (TypeError, ValueError):
        return "--"


def _millimetres(value):
    try:
        return f"{float(value):g}mm"
    except (TypeError, ValueError):
        return "--"


def _hectopascals(value):
    try:
        return f"{float(value):g}hPa"
    except (TypeError, ValueError):
        return "--"


def _icon_path(icon):
    # Existing local icons are numbered 01-17; use them when an exact match exists.
    icon = str(icon or "").split("_")[0].replace(".png", "")
    return f"assets/images/weather_icons/{icon}.png" if icon else ""


def _short_weather(report):
    """Keep the compact home card readable; full wording remains on forecast.html."""
    return str(report or "暂无预报").split("；", 1)[0].strip()


def _normalise_forecast(data):
    forecasts = []
    for day in data.get("daynew", [])[:7]:
        raw_date = str(day.get("reportTime") or day.get("reporttime") or "")[:10]
        try:
            date = datetime.strptime(raw_date, "%Y-%m-%d")
            date_label = f"{date.month}月{date.day}日"
            weekday = "周" + "一二三四五六日"[date.weekday()]
        except ValueError:
            date_label, weekday = raw_date or "--", ""

        forecasts.append({
            "date": date_label,
            "valid_date": raw_date,
            "weekday": weekday,
            "weather": day.get("report", "暂无预报"),
            "low": _temperature(day.get("minT")),
            "high": _temperature(day.get("maxT")),
            "humidity": f"{day.get('minU', '--')}%-{day.get('maxU', '--')}%",
            "wind": f"{day.get('wd', '--')}风 {day.get('ws', '--')}级",
            "icon": _icon_path(day.get("icon")),
            "published_at": day.get("pubTime", ""),
        })
    return forecasts


def _normalise_warning(warning):
    alarm_type = str(warning.get("alarmType") or "气象")
    alarm_color = str(warning.get("alarmColor") or "").strip()
    icon = str(warning.get("icon") or "")
    return {
        "title": f"深圳市{alarm_type}{alarm_color}预警",
        "type": alarm_type,
        "color": alarm_color,
        "message": warning.get("str") or "",
        "published_at": warning.get("date") or "",
        "area": warning.get("alarmArea") or "深圳市",
        "icon": f"{ALARM_ICON_BASE_URL}{icon}.png" if icon else "",
    }


def _forecast_payload(data):
    today = data.get("today")
    forecasts = _normalise_forecast(data)
    if not today or not forecasts:
        raise ValueError("预报资料缺少当天或一周预报")
    humidity_low = today.get("minU", today.get("humidity", "--"))
    humidity_high = today.get("maxU", today.get("maxhumidity", "--"))
    return {
        "MANUAL_CONFIG": {
            "low": _temperature(today.get("minT")),
            "high": _temperature(today.get("maxT")),
            "humidity": f"{humidity_low}%-{humidity_high}%",
            "rainProb": _short_weather(today.get("report")),
            "wind": f"{today.get('ws', '--')}级",
            "dir": f"{today.get('wd', '--')}风",
            "icon": _icon_path(today.get("nextIcon") or today.get("icon")),
            "bg": "assets/images/background.jpg",
        },
        "FORECAST": forecasts,
        "SHORT_FORECAST": {
            "weather": _short_weather(today.get("report")),
            "period": today.get("timeDesc") or today.get("timeTitle") or "",
            "published_at": today.get("pubTime") or "",
        },
        "META": {"forecast_updated_at": data.get("pubDate", "")},
    }


def _warnings_payload(data):
    records = data.get("subAlarm")
    if not isinstance(records, list) or any(not isinstance(record, dict) for record in records):
        raise ValueError("预警资料缺少有效的预警列表")
    warnings = [_normalise_warning(record) for record in records]
    primary = warnings[0] if warnings else {}
    return {
        "WARNINGS": warnings,
        "ALERT_CONFIG": {"enabled": bool(primary), "title": primary.get("title", ""),
                         "image": primary.get("icon", ""), "message": primary.get("message", "")},
        "META": {"warnings_updated_at": data.get("alarmDate", "")},
    }


def observation_time(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M").replace(tzinfo=BEIJING)
    except (TypeError, ValueError):
        return None


def _live_payload(data, source):
    observed = observation_time(data.get("date"))
    age = datetime.now(BEIJING)-observed if observed else None
    if age is None or not -timedelta(minutes=5) <= age <= MAX_LIVE_AGE:
        raise ValueError(f"实况观测时刻不可用（{data.get('date', '--')}）")
    measurements = ("t", "maxt", "mint", "r24h", "h01r", "p")
    if any(not isinstance(data.get(key), (int, float)) or isinstance(data[key], bool)
           or not math.isfinite(data[key]) for key in measurements):
        raise ValueError("实况资料缺少有效的气温、雨量或气压")
    return {
        "LIVE_DATA": {
            "time": data["date"],
            "t": _temperature(data["t"]),
            "th": _temperature(data["maxt"]),
            "tl": _temperature(data["mint"]),
            "r_day": _millimetres(data["r24h"]),
            "r_1h": _millimetres(data["h01r"]),
            "p": _hectopascals(data["p"]),
        },
        "META": {"updated_at": data["date"], "live_source": source},
    }


def _station_data():
    data = _fetch_data(STATION_URL, json.loads)
    names = {"date": "时间", "t": "气温", "maxt": "最高气温", "mint": "最低气温",
             "r24h": "日雨量", "h01r": "1小时雨量", "p": "本站气压"}
    return {key: data.get(label) for key, label in names.items()}


def _source_warning(logger, source, error):
    logger.log_error("autoupdate."+source, str(error))
    message = str(error).replace("\r", " ").replace("\n", " ")
    print(f"::warning title={source}::{message}", flush=True)


def fetch_shenzhen_weather(logger):
    """Update each available weather product independently."""
    payload = {}
    metadata = {"source": "深圳市气象台"}
    sources = (
        ("深圳市气象台实况", lambda: _live_payload(_fetch_jsonp(LIVE_URL), "深圳市气象台")),
        ("SMCA 深圳站实况", lambda: _live_payload(_station_data(), "SMCA 深圳站")),
        ("深圳市气象台预报", lambda: _forecast_payload(_fetch_jsonp(FORECAST_URL))),
        ("深圳市气象台预警", lambda: _warnings_payload(_fetch_jsonp(ALARM_URL))),
    )
    for source, fetch_product in sources:
        if source == "SMCA 深圳站实况" and "LIVE_DATA" in payload:
            continue
        try:
            product = fetch_product()
        except (OSError, ValueError, AttributeError, TypeError) as error:
            _source_warning(logger, source, error)
            continue
        metadata.update(product.pop("META"))
        payload.update(product)
    if payload:
        payload["META"] = metadata
    return payload
