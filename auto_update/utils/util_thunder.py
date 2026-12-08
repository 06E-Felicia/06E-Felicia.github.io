"""Year-round Shenzhen precipitation notices from local and regional bulletins."""
import json
import re
from datetime import datetime, timedelta, timezone
from . import radar_nowcast
from urllib.request import Request, urlopen

CHINA_TZ = timezone(timedelta(hours=8))
WARNING_URL = "https://www.gd121.cn/api/ftproot/ActiveYJ.json"
CITIES = {
    "4417": "阳江", "4412": "肇庆", "4407": "江门", "4420": "中山",
    "4404": "珠海", "4406": "佛山", "4401": "广州", "4419": "东莞",
}
def china_now():
    return datetime.now(CHINA_TZ)


def parse_time(value):
    value = str(value or "").strip().replace(" ", "T", 1)
    # Guangdong uses a one-digit fraction (.0); Python 3.9/3.10 expect 3 or 6.
    value = re.sub(r"(\d{2}:\d{2}:\d{2})\.(\d{1,6})(?=$|[+-])",
                   lambda match: match[1] + "." + match[2].ljust(6, "0"), value)
    parsed = datetime.fromisoformat(value)
    return (parsed.replace(tzinfo=CHINA_TZ) if parsed.tzinfo is None else parsed).astimezone(CHINA_TZ)


def timestamp(value):
    return value.isoformat(timespec="seconds")


def apply_monitor_mode(config, requested="keep"):
    """GitHub's admin-only workflow input; scheduled runs preserve the last mode."""
    aliases = {"保持当前设置": "keep", "自动（全年）": "auto", "自动（3–5 月）": "auto", "开启": "on", "关闭": "off"}
    requested = aliases.get(requested, requested)
    if requested not in {"keep", "auto", "on", "off"}:
        raise ValueError("Unknown backend monitor mode")
    settings = {"default_mode": (config or {}).get("default_mode", "auto")}
    if settings["default_mode"] not in {"auto", "on", "off"}:
        raise ValueError("Invalid saved monitor mode")
    if requested != "keep":
        settings["default_mode"] = requested
    return settings


def _read_url(url):
    request = Request(url, headers={
        "User-Agent": "ShenzhenWeatherBoard/1.0",
        "Cache-Control": "no-cache",
    })
    with urlopen(request, timeout=25) as response:
        return response.read().decode("utf-8-sig")


def mentions_precipitation(text):
    # Evaluate clauses separately so “上午无雨，夜间有阵雨” is retained.
    for clause in re.split(r"[，,。；;、]", str(text or "")):
        positive = re.sub(r"(?:无|没有|未见|不出现|不下|暂无)(?:明显|显著)?(?:降水|降?[雨雪雹霰]+|冰粒|冰晶)", "", clause)
        if re.search(r"降水|[雨雪雹霰]|冰粒|冰晶", positive):
            return True
    return False


def recent(value, now, lifetime):
    try:
        start = parse_time(value)
    except (ValueError, TypeError):
        return None
    return start + lifetime if start <= now < start + lifetime else None


def local_notices(weather, now):
    notices = []
    live = weather.get("LIVE_DATA", {})
    expiry = recent(live.get("time"), now, timedelta(hours=1))
    amount = re.fullmatch(r"(\d+(?:\.\d+)?)mm", str(live.get("r_1h", "")))
    if expiry and amount and float(amount[1]) > 0:
        notices.append(("深圳降水实况", f"{live['time']} 近一小时降水量 {amount[0]}",
                        expiry, f"实况-{now.date()}"))
    # The evening issue often rolls the daily table forward to tomorrow.
    short = weather.get("SHORT_FORECAST", {})
    expiry = recent(short.get("published_at"), now, timedelta(hours=24))
    if expiry and mentions_precipitation(short.get("weather")):
        wording = f"{short['published_at']} 发布 · {short.get('period', '')} {short['weather']}"
        notices.append(("深圳短期降水预报", wording, expiry, wording))
        return notices
    for day in weather.get("FORECAST", []):
        expiry = recent(day.get("published_at"), now, timedelta(hours=36))
        if expiry and day.get("valid_date") == now.date().isoformat() and mentions_precipitation(day.get("weather")):
            midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            notices.append(("深圳今日降水预报", day["weather"], min(expiry, midnight),
                            f"预报-{now.date()}-{day['weather']}"))
    return notices


def regional_notices(feed, now):
    rows = feed["DATA"]
    if not isinstance(rows, list):
        raise ValueError("Missing regional warning records")
    latest = {}
    for row in rows:
        area = str(row.get("AREA_CODE", ""))
        kind = str(row.get("CATEGORY_CNNAME", ""))
        if area[:4] not in CITIES or str(row.get("ALERT_TYPE")) != "2":
            continue
        if not mentions_precipitation(kind) and kind not in {"雷暴", "雷电"}:
            continue
        expiry = recent(row.get("PUBLISHDATE"), now, timedelta(hours=6))
        if expiry:
            cancelled = str(row.get("SEVERITY")) == "6" or "解除" in str(row.get("TITLE"))
            key = area, kind
            if key not in latest or (expiry, cancelled) >= latest[key][:2]:
                latest[key] = expiry, cancelled, row
    notices = []
    for (area, kind), (expiry, cancelled, row) in sorted(latest.items()):
        if not cancelled:
            place = row.get("DISTRICTS_NAME") or CITIES[area[:4]]
            notices.append((f"{place} · {kind}预警", f"{row['PUBLISHDATE']} {row.get('CONTENT', '')}",
                            expiry, f"{area}-{kind}-{row['PUBLISHDATE']}"))
    return notices


def fetch_thunder_alert(config, logger, weather=None, now=None, *, image_output=None):
    now = (now or china_now()).astimezone(CHINA_TZ)
    result = {"enabled": False, "status": "disabled", "generated_at": timestamp(now),
              "notices": [], "radar": {}, "settings": config}
    if config["default_mode"] == "off":
        return result
    try:
        radar, arrivals = (radar_nowcast.run(now, image_output=image_output) if image_output is not None
                           else radar_nowcast.run(now))
    except Exception as error:
        logger.log_error("precipitation.radar", str(error))
        result["status"] = "source_error"
        return result
    result.update(radar=radar, status="no_approaching_echo")
    result["local_source_available"] = isinstance((weather or {}).get("WARNINGS"), list)
    result["official_signals"] = [w["title"] for w in (weather or {}).get("WARNINGS", [])
                                  if w.get("title") and w.get("type") in {"台风", "暴雨", "雷雨大风", "冰雹", "雷电"}]
    ongoing = {d: state for d, state in radar.get("coverage", {}).items()
               if state in {"持续覆盖", "回波再次覆盖"}}
    red_arrivals = radar.get("red_arrivals", {})
    red_wet = radar.get("red_wet", [])
    if not any((arrivals, ongoing, red_arrivals, red_wet)):
        return result
    # Bulletin text can provide context only after a radar track reaches Shenzhen.
    notices = []
    scan_deadline = parse_time(radar["valid_until"]) if radar.get("valid_until") else (
        parse_time(radar["observed_at"]) + timedelta(minutes=25))
    for district, (early, late, speed) in sorted(arrivals.items(), key=lambda item: item[1]):
        start = now + timedelta(minutes=early)
        end = now + timedelta(minutes=late)
        label = "提前一小时以上" if early >= 60 else "临近"
        motion_note = "按相邻扫描的回波扩展趋势推算" if speed < 8 else f"估计移速 {speed} km/h"
        notices.append({"title": f"{district} · {label}降水提醒", "district": district, "echo_color": "yellow",
                        "arrival_start": timestamp(start), "arrival_end": timestamp(end),
                        "message": f"预计 {start:%H:%M}–{end:%H:%M} 回波到达区内代表点，"
                                   f"距本次分析 {early}–{late} 分钟，{motion_note}。"})
    for district, (early, late, speed) in sorted(red_arrivals.items()):
        start, end = now + timedelta(minutes=early), now + timedelta(minutes=late)
        motion_note = "扩展至区内代表点" if speed < 8 else f"移入，估计移速 {speed} km/h"
        notices.append({"title": f"{district} · 红波预计覆盖", "district": district,
                        "echo_color": "red", "arrival_start": timestamp(start), "arrival_end": timestamp(end),
                        "message": f"红波预计 {start:%H:%M}–{end:%H:%M} {motion_note}。"})
    for district in red_wet:
        notices.append({"title": f"{district} · 红波影响中", "district": district,
                        "ongoing": True, "echo_color": "red", "arrival_end": timestamp(scan_deadline),
                        "message": "最新扫描中，区内代表点已被红波覆盖。"})
    for district, state in sorted(ongoing.items()):
        notices.append({"title": f"{district} · {state}", "district": district, "ongoing": True, "echo_color": "yellow",
                        "arrival_end": timestamp(scan_deadline),
                        "message": "同一代表点过去36分钟各可用扫描时次出现回波。" if state == "持续覆盖"
                                   else "同一代表点先后出现两段回波，中间至少两次扫描出现间歇。"})
    try:
        context = regional_notices(json.loads(_read_url(WARNING_URL)), now)
    except Exception as error:
        logger.log_error("precipitation.regional_feed", str(error))
        context = []
    for title, message, _, _ in local_notices(weather or {}, now) + context:
        notices.append({"title": f"背景 · {title}", "message": message})
    expires = min(scan_deadline,
                  max(parse_time(n["arrival_end"]) for n in notices if n.get("district")))
    event_id = "radar-" + "|".join("-".join(sorted(group)) for group in (arrivals, ongoing, red_arrivals, red_wet))
    result.update(enabled=True, status="radar_nowcast", valid_until=timestamp(expires),
                  arrivals=arrivals, event_id=event_id, notices=notices)
    return result
