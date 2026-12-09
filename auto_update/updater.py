import argparse
import os
import json
from pathlib import Path

VERIFICATION = Path(".github/radar-verification.json")
RADAR_IMAGE = Path("assets/data/radar-latest.webp")

if __package__:
    from .utils.radar_nowcast import update_verification
    from .utils import ConfigurationService, LoggingService, fetch_shenzhen_weather
    from .utils.util_thunder import apply_monitor_mode, fetch_thunder_alert
    from .utils.util_updater import observation_time
else:
    from utils.radar_nowcast import update_verification
    from utils import ConfigurationService, LoggingService, fetch_shenzhen_weather
    from utils.util_thunder import apply_monitor_mode, fetch_thunder_alert
    from utils.util_updater import observation_time


def main(*, weather_only=False):
    log_path = os.environ.get("WEATHER_LOG_PATH")
    logging_service = LoggingService(Path(log_path)) if log_path else LoggingService()
    config_service = ConfigurationService(logger=logging_service)
    if not weather_only:
        monitor_settings = apply_monitor_mode(
            config_service.get_value("THUNDER_MONITOR_CONFIG", {}),
            os.environ.get("THUNDER_MONITOR_MODE", "keep"),
        )
    try:
        weather_data = fetch_shenzhen_weather(logging_service) or {}
    except Exception as error:
        logging_service.log_error("autoupdate.main", str(error))
        print(f"::warning title=天气数据更新失败::{error}")
        weather_data = {}

    if "LIVE_DATA" in weather_data:
        previous = observation_time(config_service.get_value("LIVE_DATA", {}).get("time"))
        observed = observation_time(weather_data["LIVE_DATA"].get("time"))
        if not observed or (previous and observed < previous):
            weather_data.pop("LIVE_DATA")
            for key in ("updated_at", "live_source"):
                weather_data.get("META", {}).pop(key, None)
            print("::warning title=深圳实况::数据源返回了无效或更早的观测时刻，保留已有实况。")
        else:
            print(f"深圳实况观测时刻 {weather_data['LIVE_DATA']['time']}")
    if "META" in weather_data:
        weather_data["META"] = {**config_service.get_value("META", {}), **weather_data["META"]}
    if weather_only:
        if weather_data:
            config_service.set_values(weather_data)
        return

    print("全年降水监测模式:", monitor_settings["default_mode"])
    # A Shenzhen-source failure must not prevent the regional monitor from running.
    weather_data["THUNDER_ALERT_CONFIG"] = fetch_thunder_alert(
        monitor_settings, logging_service, weather_data, image_output=RADAR_IMAGE
    )
    alert = weather_data["THUNDER_ALERT_CONFIG"]
    previous = config_service.get_value("THUNDER_ALERT_CONFIG", {})
    last_analysis = previous.get("last_analysis", previous)
    if not alert["radar"] and last_analysis.get("radar", {}).get("observed_at"):
        alert["last_analysis"] = last_analysis
    if VERIFICATION.exists():
        previous = {"verification": json.loads(VERIFICATION.read_text())}
    # Keep existing totals for audit and start a fresh evaluation on ASCN.
    stored = previous.get("verification", {})
    if stored.get("product") == "ASCN":
        legacy = stored.get("previous_product")
    else:
        legacy = {key: value for key, value in stored.items() if key != "pending"} or None
        previous = {}
    totals = update_verification(previous, alert, alert["radar"].get("districts", []))
    totals["product"] = "ASCN"
    if legacy:
        totals["previous_product"] = legacy
    VERIFICATION.write_text(json.dumps(totals, ensure_ascii=False, indent=2) + "\n")
    weather_data["THUNDER_MONITOR_CONFIG"] = monitor_settings

    # Keep all front-end weather blocks in sync from the official Shenzhen source.
    config_service.set_values(weather_data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--weather-only", action="store_true")
    main(weather_only=parser.parse_args().weather_only)
