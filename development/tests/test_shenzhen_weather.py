"""Independent updates and fallback for the Shenzhen observations card."""
import unittest
from datetime import datetime, timedelta
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from auto_update import updater
from auto_update.utils import util_updater as weather


class ShenzhenWeatherTests(unittest.TestCase):
    def setUp(self):
        self.at = datetime.now(weather.BEIJING).strftime("%Y-%m-%d %H:%M")
        self.live = {"date": self.at, "t": 23.4, "maxt": 25.9, "mint": 23.2,
                     "p": 1007.1, "r24h": 5.9, "h01r": 0.1}
        self.logger = Mock()

    def test_forecast_refusal_does_not_block_live_data_or_clear_warnings(self):
        def official(url):
            if url == weather.FORECAST_URL:
                raise HTTPError(url, 403, "Forbidden", {}, None)
            return self.live if url == weather.LIVE_URL else {"subAlarm": []}

        with (
            patch.object(weather, "_fetch_jsonp", side_effect=official),
            patch.object(weather, "_station_data") as station,
        ):
            result = weather.fetch_shenzhen_weather(self.logger)
        station.assert_not_called()
        self.assertEqual(result["LIVE_DATA"]["time"], self.at)
        self.assertEqual(result["LIVE_DATA"]["r_1h"], "0.1mm")
        self.assertEqual(result["WARNINGS"], [])
        self.assertFalse(result["ALERT_CONFIG"]["enabled"])
        self.assertNotIn("FORECAST", result)

    def test_fallback_uses_station_pressure_and_preserves_other_products(self):
        data = {"时间": self.at, "气温": 23.4, "最高气温": 25.9, "最低气温": 23.2,
                "日雨量": 5.9, "1小时雨量": 0.1, "本站气压": 1007.2, "海平面气压": 1014.4}
        with (
            patch.object(weather, "_fetch_jsonp", side_effect=HTTPError("", 403, "Forbidden", {}, None)),
            patch.object(weather, "_fetch_data", return_value=data) as station,
        ):
            result = weather.fetch_shenzhen_weather(self.logger)
        self.assertEqual(station.call_args.args[0], weather.STATION_URL)
        self.assertEqual(result["LIVE_DATA"]["p"], "1007.2hPa")
        self.assertEqual(result["META"]["live_source"], "SMCA 深圳站")
        self.assertNotIn("WARNINGS", result)
        self.assertNotIn("FORECAST", result)

    def test_old_feed_is_not_accepted_as_current_observations(self):
        self.live["date"] = (datetime.now(weather.BEIJING)-timedelta(days=1)).strftime("%Y-%m-%d %H:%M")
        with self.assertRaisesRegex(ValueError, "观测时刻不可用"):
            weather._live_payload(self.live, "深圳市气象台")

    def test_weather_only_keeps_newer_observations_and_radar(self):
        config = {"LIVE_DATA": {"time": "2026-12-09 10:00"}, "META": {"updated_at": "2026-12-09 10:00"},
                  "THUNDER_ALERT_CONFIG": {"status": "saved"}, "WARNINGS": [{"title": "已存预警"}]}
        source = {"LIVE_DATA": {"time": "2026-12-09 09:58"},
                  "META": {"updated_at": "2026-12-09 09:58", "forecast_updated_at": "12月9日 09:56"},
                  "FORECAST": [{"date": "12月9日"}]}
        service = Mock()
        service.get_value.side_effect = config.get
        service.set_values.side_effect = config.update
        with (
            patch.object(updater, "LoggingService"),
            patch.object(updater, "ConfigurationService", return_value=service),
            patch.object(updater, "fetch_shenzhen_weather", return_value=source),
            patch.object(updater, "fetch_thunder_alert") as radar,
        ):
            updater.main(weather_only=True)
        radar.assert_not_called()
        self.assertEqual(config["LIVE_DATA"]["time"], "2026-12-09 10:00")
        self.assertEqual(config["META"]["updated_at"], "2026-12-09 10:00")
        self.assertEqual(config["META"]["forecast_updated_at"], "12月9日 09:56")
        self.assertEqual(config["WARNINGS"], [{"title": "已存预警"}])
        self.assertEqual(config["THUNDER_ALERT_CONFIG"], {"status": "saved"})
