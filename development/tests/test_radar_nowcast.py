import unittest
from unittest.mock import Mock, patch
from datetime import datetime
import numpy as np
from auto_update.utils import radar_nowcast as radar
from auto_update.utils.util_thunder import fetch_thunder_alert


class RadarTests(unittest.TestCase):
    def forecast(self, shifts, target=100, age=0):
        grids = []
        for x in shifts:
            grid = np.zeros((160, 160), dtype=bool)
            grid[80:88, x:x+10] = True
            grids.append(grid)
        return radar.predict(grids, [36, 24, 12], np.array([[target, 84]]),
                             np.array(["福田"]), 1, age)

    def test_long_lead_and_observation_lag(self):
        hits, tracks, wet = self.forecast([28, 34, 40, 46])
        early, late, speed = hits["福田"]
        self.assertLessEqual(early, 90)
        self.assertGreaterEqual(late, 90)
        self.assertGreaterEqual(early, 60)
        self.assertEqual(speed, 30)
        self.assertEqual(self.forecast([28, 34, 40, 46], age=10)[0]["福田"][0], early-10)

    def test_departing_stationary_inconsistent_or_already_wet(self):
        for shifts in ([46, 40, 34, 28], [45]*4, [90, 25, 40, 46]):
            self.assertFalse(self.forecast(shifts)[0])
        self.assertFalse(self.forecast([28, 34, 40, 46], target=50)[0])

    def test_no_popup_from_bulletin_or_missing_sequence(self):
        now = datetime.now(radar.HKT)
        weather = {"LIVE_DATA": {"time": now.isoformat(), "r_1h": "15mm"}}
        with patch.object(radar, "run", return_value=({"observed_at": now.isoformat()}, {})):
            result = fetch_thunder_alert({"default_mode": "auto"}, Mock(), weather, now)
            self.assertFalse(result["enabled"])
            self.assertEqual(result["status"], "no_approaching_echo")
        with patch.object(radar, "run", side_effect=ValueError("missing scan")):
            self.assertEqual(fetch_thunder_alert({"default_mode": "auto"}, Mock(), weather, now)["status"],
                             "source_error")

    def test_prospective_scoring_and_missing_scans(self):
        from datetime import timedelta
        start = datetime(2026, 12, 6, 8, tzinfo=radar.HKT)
        names = ["命中", "漏报", "空报", "无雨", "已湿"]
        previous = {}
        for minutes in range(0, 145, 12):
            at = start + timedelta(minutes=minutes)
            wet = ["已湿"]
            if minutes >= 72:
                wet.extend(["命中", "漏报"])
            result = {"generated_at": at.isoformat(), "radar": {"observed_at": at.isoformat(), "wet_districts": wet},
                      "arrivals": {"命中": [60, 84, 30], "空报": [70, 88, 35]}}
            previous = {"verification": radar.update_verification(previous, result, names)}
        totals = previous["verification"]
        for key in ("cases", "hits", "misses", "false_alarms", "correct_negatives"):
            self.assertEqual(totals[key], 1)
        self.assertEqual(totals["absolute_error_minutes"], 0)
        self.assertEqual(radar.update_verification(previous, {}, names)["incomplete"], 1)

    def test_missing_or_stale_radar_fails_before_fetching_images(self):
        from datetime import timedelta
        now = datetime.now(radar.HKT)
        for dt in (-16, 1, 0):
            entries = [(now+timedelta(minutes=dt), "sample", (111, 20, 116, 24))]
            with patch.object(radar, "frames_from_index", return_value=entries), patch.object(radar, "fetch") as fetch:
                with self.assertRaises((ValueError, KeyError)):
                    radar.run(now)
                fetch.assert_called_once()

    def test_turning_and_local_band_patches(self):
        angles = np.arange(3) * .20
        segments = np.column_stack((np.cos(angles), np.sin(angles)))
        vectors = [segments.mean(axis=0), segments[1:].mean(axis=0), segments[-1]]
        turn = radar.rotation_rate(vectors, [36, 24, 12])
        self.assertAlmostEqual(turn, .20/12)
        path = radar.displacement(np.array([0, 36, 72, 108]), vectors[-1], turn)
        np.testing.assert_allclose(path[3]-path[2], path[2]-path[1])
        grid = np.zeros((100, 120), dtype=bool)
        for i in range(75):
            grid[10+i:18+i, 15+i] = True
        self.assertIn("雨带局部", [kind for _, _, _, kind in radar.echo_objects(grid)])

    def test_new_cell_short_horizon_and_repeated_coverage(self):
        grids = [np.zeros((140, 150), dtype=bool) for _ in range(7)]
        for g, x in zip(grids[-3:], [40, 43, 46]):
            g[70:80, x:x+10] = True
        points = np.array([[61, 75], [98, 75]])
        hits, _, _ = radar.predict(grids, [36, 30, 24, 18, 12, 6], points, np.array(["近", "远"]), 1, 0)
        self.assertIn("近", hits)
        self.assertNotIn("远", hits)
        for i in [0, 1, 5, 6]:
            grids[i][75, 98] = True
        self.assertEqual(radar.contact_history(grids, points, np.array(["近", "远"]))["远"], "回波再次覆盖")
