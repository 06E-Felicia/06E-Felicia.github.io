import os
import json
from pathlib import Path

VERIFICATION = Path(".github/radar-verification.json")
RADAR_IMAGE = Path("assets/data/radar-latest.webp")

if __package__:
    from .utils.radar_nowcast import update_verification
    from .utils import ConfigurationService, LoggingService, fetch_shenzhen_weather
    from .utils.util_thunder import apply_monitor_mode, fetch_thunder_alert
else:
    from utils.radar_nowcast import update_verification
    from utils import ConfigurationService, LoggingService, fetch_shenzhen_weather
    from utils.util_thunder import apply_monitor_mode, fetch_thunder_alert


def main():
    logging_service = LoggingService()
    config_service = ConfigurationService(logger=logging_service)
    monitor_settings = apply_monitor_mode(
        config_service.get_value("THUNDER_MONITOR_CONFIG", {}),
        os.environ.get("THUNDER_MONITOR_MODE", "keep"),
    )
    print("全年降水监测模式:", monitor_settings["default_mode"])
    try:
        weather_data = fetch_shenzhen_weather(logging_service)
    except Exception as e:
        logging_service.log_error("autoupdate.main", str(e))
        weather_data = None

    if not weather_data:
        logging_service.log_error("autoupdate.main", "Official weather data was empty.")
        weather_data = {}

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
    main()
