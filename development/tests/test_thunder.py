import unittest
from datetime import datetime, timedelta, timezone

from auto_update.utils.util_thunder import (
    CHINA_TZ, local_notices, regional_notices,
)


class ThunderTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 5, 20, 12, 5, tzinfo=CHINA_TZ)

    def warning(self, **overrides):
        return {
            "INDENTIFIER": "test-zhongshan", "AREA_CODE": "442000",
            "DISTRICTS_NAME": "中山市", "CATEGORY_CNNAME": "雷雨大风",
            "SEVERITY": "3", "ALERT_TYPE": "2", "PUBLISHDATE": "2026-05-20 12:00:00.0",
            "TITLE": "测试雷雨大风黄色预警", "CONTENT": "测试正文，不是真实预警",
            **overrides,
        }

    def test_regional_types_and_cancellations(self):
        for kind in ("暴雨", "雷雨大风", "冻雨", "暴雪", "雨夹雪", "冰雹", "霰"):
            row = self.warning(CATEGORY_CNNAME=kind)
            self.assertEqual(len(regional_notices({"DATA": [row]}, self.now)), 1)
            cleared = dict(row, SEVERITY="6")
            for rows in ([cleared, row], [row, cleared]):
                self.assertFalse(regional_notices({"DATA": rows}, self.now))
        for row in (self.warning(CATEGORY_CNNAME="大雾"), self.warning(PUBLISHDATE="invalid"),
                    self.warning(PUBLISHDATE="2026-05-19 23:00"), self.warning(PUBLISHDATE="2026-05-21 00:00")):
            self.assertFalse(regional_notices({"DATA": [row]}, self.now))

    def test_local_conditions_each_month(self):
        for month in range(1, 13):
            now = self.now.replace(month=month)
            day = {"valid_date": now.date().isoformat(), "published_at": now.isoformat()}
            for weather in ("毛毛雨", "雷阵雨", "冰粒", "阵雪", "上午无雨，夜间有雨夹雪"):
                self.assertTrue(local_notices({"FORECAST": [dict(day, weather=weather)]}, now))
            for weather in ("无明显降水", "晴", "无雨"):
                self.assertFalse(local_notices({"FORECAST": [dict(day, weather=weather)]}, now))
            self.assertFalse(local_notices({"FORECAST": [dict(day, valid_date="2025-01-01", weather="小雨")]}, now))
        for age, amount, expected in ((0, "0.1mm", True), (60, "1mm", False), (-1, "1mm", False), (0, "0mm", False)):
            live = {"time": (now - timedelta(minutes=age)).isoformat(), "r_1h": amount}
            self.assertEqual(bool(local_notices({"LIVE_DATA": live}, now)), expected)
