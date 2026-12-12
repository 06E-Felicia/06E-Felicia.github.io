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

    def test_arriving_echo_still_warns_after_publication_delay(self):
        self.assertEqual(self.forecast([28, 34, 40, 46], target=65, age=18)[0]["福田"], (3, 6, 30))
        self.assertFalse(self.forecast([28, 34, 40, 46], target=57, age=36)[0])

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

    def test_district_notices_distinguish_current_yellow_from_forecast_red(self):
        now = datetime(2026, 12, 6, 8, tzinfo=radar.HKT)
        snapshot = {
            "observed_at": now.isoformat(),
            "coverage": {"福田区": "持续覆盖"},
            "red_wet": ["罗湖区"],
            "red_arrivals": {"福田区": (63, 72, 28)},
        }
        with patch.object(radar, "run", return_value=(snapshot, {"南山区": (24, 30, 30)})), \
                patch("auto_update.utils.util_thunder._read_url", return_value='{"DATA":[]}'):
            result = fetch_thunder_alert({"default_mode": "auto"}, Mock(), now=now)
        grades = {(n["district"], n.get("ongoing", False)): n["echo_color"] for n in result["notices"]}
        self.assertEqual(len(result["notices"]), 4)
        self.assertEqual(grades, {("福田区", True): "yellow", ("福田区", False): "red",
                                 ("罗湖区", True): "red", ("南山区", False): "yellow"})
        self.assertTrue(result["event_id"].endswith("|福田区|罗湖区"))

    def test_district_motion_uses_covering_and_arriving_echoes_of_each_color(self):
        yellow, red = [], []
        for x in (28, 34, 40, 46):
            grid = np.zeros((160, 160), dtype=bool)
            grid[80:88, x:x+10] = True
            yellow.append(grid)
            core = np.zeros_like(grid)
            core[82:87, x+3:x+8] = True
            red.append(core)
        points = np.array([[47, 84], [51, 84], [100, 84], [120, 20]])
        districts = np.array(["黄波影响", "红波影响", "预计移入", "无回波"])
        details, arrivals = radar.analyze_grids(yellow, red, [36, 24, 12], points, districts, 1, 0)
        self.assertIn("预计移入", arrivals)
        self.assertEqual(details["district_motion"], {
            "yellow": {"current": {"黄波影响": 90, "红波影响": 90}, "forecast": {"预计移入": 90}},
            "red": {"current": {"红波影响": 90}, "forecast": {"预计移入": 90}},
        })

    def test_local_map_displays_higher_severity_before_active_lower_severity(self):
        from development.scripts.local_radar_nowcast import district_state

        district = "南山区"
        snapshot = {"districts":[district], "coverage":{district:"持续覆盖"},
                    "red_arrivals":{district:[16,24,35]}}
        self.assertEqual(district_state(snapshot, {}, district), ("red", "预计 16 分钟后\n受影响", True))
        snapshot["red_arrivals"].clear()
        self.assertEqual(district_state(snapshot, {district:[20,25,40]}, district), ("yellow", "影响中", False))
        snapshot["red_wet"] = [district]
        self.assertEqual(district_state(snapshot, {district:[20,25,40]}, district), ("red", "影响中", False))

    def test_district_forecast_does_not_pool_unrelated_single_station_hits(self):
        times = np.arange(12, 78, 3)
        missing = len(times)
        isolated = np.full((5, 5), missing)
        np.fill_diagonal(isolated, 5)
        self.assertEqual(radar.district_arrival_samples(isolated, np.arange(5), times).size, 0)
        corroborated = isolated.copy()
        corroborated[1:4, 0] = (4, 5, 6)
        np.testing.assert_array_equal(
            radar.district_arrival_samples(corroborated, np.arange(5), times), [27, 24, 27, 30])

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
        for dt in (-25, 1, 0):
            entries = {now+timedelta(minutes=dt): "sample"}
            with patch.object(radar.south, "frames_from_page", return_value=entries), patch.object(radar, "fetch") as fetch:
                with self.assertRaises((ValueError, KeyError)):
                    radar.run(now)
                fetch.assert_called_once()

    def test_scan_loader_uses_the_latest_complete_window_when_index_has_a_gap(self):
        from datetime import timedelta
        from io import BytesIO
        from PIL import Image

        latest = datetime(2026, 12, 9, 9, 18, tzinfo=radar.HKT)
        now = latest+timedelta(minutes=14)
        entries = {latest-timedelta(minutes=lag): str(lag) for lag in (0, 6, 18, 24, 30, 36, 42)}
        png = BytesIO()
        Image.new("RGB", (990, 959)).save(png, "PNG")
        with (
            patch.object(radar.south, "frames_from_page", return_value=entries),
            patch.object(radar, "fetch", return_value=png.getvalue()) as fetch,
        ):
            at, minutes, images, url = radar.load_scans(now)
        self.assertEqual(at, latest-timedelta(minutes=6))
        self.assertEqual(minutes, [36, 30, 24, 18, 12])
        self.assertEqual(len(images), 6)
        self.assertEqual(url, "6")
        self.assertNotIn("0", [call.args[0] for call in fetch.call_args_list])

    def test_scan_loader_reuses_downloads_and_skips_unavailable_optional_frames(self):
        from datetime import timedelta
        from io import BytesIO
        from urllib.error import HTTPError
        from PIL import Image

        latest = datetime(2026, 12, 9, 9, 18, tzinfo=radar.HKT)
        entries = {latest-timedelta(minutes=lag): str(lag) for lag in range(0, 49, 6)}
        png = BytesIO()
        Image.new("RGB", (990, 959)).save(png, "PNG")

        def fetch(url):
            if url == "12":
                raise HTTPError(url, 404, "Not Found", {}, None)
            if url == "36":
                return b"broken image"
            return png.getvalue()

        with (
            patch.object(radar.south, "frames_from_page", return_value=entries),
            patch.object(radar, "fetch", side_effect=fetch) as request,
        ):
            at, minutes, images, url = radar.load_scans(latest)
        self.assertEqual(at, latest-timedelta(minutes=6))
        self.assertEqual(minutes, [36, 24, 18, 12])
        self.assertEqual(len(images), 5)
        self.assertEqual(url, "6")
        self.assertEqual([call.args[0] for call in request.call_args_list].count("12"), 1)

    def test_archive_window_can_be_opened_in_local_preview(self):
        from datetime import timedelta
        from io import BytesIO
        from PIL import Image

        latest = datetime(2026, 12, 9, 9, 12, tzinfo=radar.HKT)
        now = latest+timedelta(minutes=40)
        entries = {latest-timedelta(minutes=lag): str(lag) for lag in (0, 12, 24, 36)}
        png = BytesIO()
        Image.new("RGB", (990, 959)).save(png, "PNG")
        with (
            patch.object(radar.south, "frames_from_page", return_value=entries),
            patch.object(radar, "fetch", return_value=png.getvalue()),
        ):
            with self.assertRaises(ValueError):
                radar.load_scans(now)
            at, minutes, images, _ = radar.load_scans(now, allow_archive=True)
        self.assertEqual(at, latest)
        self.assertEqual(minutes, [36, 24, 12])
        self.assertEqual(len(images), 4)

    def test_local_preview_uses_observation_time_for_the_arrival_window(self):
        import sys
        from datetime import timedelta
        from io import BytesIO
        from PIL import Image
        from development.scripts import local_radar_nowcast as local

        at = datetime(2026,12,10,22,36,tzinfo=radar.HKT)
        buffer = BytesIO()
        Image.new("RGB", (10,10)).save(buffer, "PNG")
        scans = (at, [36,24,12], [buffer.getvalue()], "fixture")
        with (
            patch.object(local, "china_now", return_value=at+timedelta(minutes=14)),
            patch.object(radar, "load_scans", return_value=scans),
            patch.object(radar, "analyze_scans", return_value=({}, {})) as analyze,
            patch.object(local, "render"),
            patch("builtins.print"),
            patch.object(sys, "argv", ["preview", "--output", "unused.png"]),
        ):
            self.assertEqual(local.main(), 0)
        self.assertEqual(analyze.call_args.args[:2], (at, at))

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

    def test_south_china_projection_and_timestamp(self):
        from datetime import timezone
        path = ("https://image.nmc.cn/product/2026/12/07/RDCP/"
                "SEVP_AOC_RDCP_SLDAS3_ECREF_ASCN_L88_PI_20261207020000000.PNG")
        feeds = radar.south.frames_from_page((path+" "+path).encode())
        self.assertEqual(feeds, {datetime(2026, 12, 7, 2, tzinfo=timezone.utc): path})
        projection = radar.south.target_pixels([(114.17, 22.30)])[0] + np.array(radar.south.CROP[:2])
        np.testing.assert_allclose(projection, [733, 338], atol=2)

    def test_impossible_diagonal_does_not_mask_a_valid_peak(self):
        old = np.zeros((90, 90), bool)
        mask = np.ones((6, 6), bool)
        old[21:27, 21:27] = True  # 19 px on both axes in twelve minutes.
        old[40:46, 34:40] = mask
        old[42, 36] = False
        velocity, score = radar.motion_match(mask, 40, 40, old, 12, 1)
        np.testing.assert_allclose(velocity, [.5, 0])
        self.assertAlmostEqual(score, 70/71)

    def test_density_score_matches_direct_normalized_overlap_at_grid_edge(self):
        old = np.arange(80).reshape(8, 10)/80
        patch = old[:4, -5:]
        scores, origin = radar.motion_scores(patch, 0, 5, old, 12, 1)
        self.assertEqual(tuple(origin), (5, 0))
        for y, x in np.ndindex(scores.shape):
            other = old[y:y+4, x:x+5]
            expected = 2*(other*patch).sum()/((other**2).sum()+(patch**2).sum())
            self.assertAlmostEqual(scores[y, x], expected)

    def test_intervening_scans_veto_alias_before_district_warning(self):
        minutes = [36, 30, 24, 18, 12, 6]
        for alias in (False, True):
            grids = []
            for lag in minutes + [0]:
                grid = np.zeros((180, 180), bool)
                sign = 1 if alias and lag % 12 else -1
                x = 75 + sign*lag*4//3
                grid[70:78, x:x+10] = True
                grids.append(grid)
            details = {}
            hits, _, _ = radar.predict(grids, minutes, np.array([[115, 74]]),
                                       np.array(["甲"]), 1, 0, details)
            if alias:
                self.assertFalse(hits)
                self.assertNotIn("arrival_motion", details)
            else:
                self.assertEqual(hits["甲"][2], 80)
                self.assertEqual(details["arrival_motion"]["甲"], 90)

    def test_density_motion_needs_neighbors_and_preserves_dry_corridor(self):
        minutes = [36, 30, 24, 18, 12, 6]
        grids = []
        for lag in minutes + [0]:
            grid = np.zeros((162, 216), bool)
            for col in range(42, 111, 8):
                x = col-lag//2
                grid[65:71, x:x+4] = True
                grid[84:90, x:x+4] = True
            grids.append(grid)
        history = dict(zip(minutes, grids))
        patches = list(radar.density_tracks(grids[-1], history, 1))
        self.assertGreater(len(patches), 1)
        for *_, (vector, _) in patches:
            np.testing.assert_allclose(vector, [.5, 0], atol=.05)
        # Exercise only the fallback on a broken band.
        with patch.object(radar, "object_motion", return_value=None):
            hits, _, _ = radar.predict(grids, minutes, np.array([[115, 68], [115, 77], [150, 68]]),
                                       np.array(["近", "间隙", "远"]), 1, 0)
        self.assertEqual(set(hits), {"近"})
        self.assertLessEqual(hits["近"][1], 60)
        # With just one possible patch there is no neighbor to corroborate it.
        tile = np.s_[54:108, 54:108]
        self.assertFalse(list(radar.density_tracks(grids[-1][tile],
                              {lag: grid[tile] for lag, grid in history.items()}, 1)))

    def test_density_fallback_does_not_replace_an_established_arrival(self):
        minutes = [36, 24, 12]
        grids = []
        for lag in minutes + [0]:
            grid = np.zeros((160, 160), bool)
            x = 46-lag//2
            grid[80:88, x:x+10] = True
            grids.append(grid)
        points = np.array([[100, 84], [120, 15]])
        districts = np.array(["已有轨迹", "无回波"])
        # A fragmented echo travels along the same row ahead of the main
        # cell. Only the fallback supplies a track for these small fragments.
        for lag, grid in zip(minutes + [0], grids):
            x = 85-lag//2
            grid[82:84, x:x+6] = True
        fallback = (82, 85, np.ones((2, 6), bool), "雨带密度场", (np.array([.5, 0]), .9))
        details = {}
        with patch.object(radar, "density_tracks", return_value=[fallback]), \
                patch.object(radar, "echo_objects", return_value=[(80, 46, np.ones((8, 10), bool), "整片回波")]):
            hits, _, _ = radar.predict(grids, minutes, points, districts, 1, 0, details)
        self.assertEqual(details["track_types"]["雨带密度场"], 1)
        self.assertEqual(set(hits), {"已有轨迹"})
        self.assertGreaterEqual(hits["已有轨迹"][0], 60)
        self.assertEqual(details["arrival_basis"]["已有轨迹"], "整片回波")

    def test_regional_band_recovers_long_arrival_without_filling_gap_or_promoting_red(self):
        # The envelope translates east by 30 km/h. Each line keeps changing
        # shape, with no pixel-by-pixel persistence of individual cells.
        rng = np.random.default_rng(3)
        minutes = [36, 30, 24, 18, 12, 6]
        grids = []
        for lag in minutes + [0]:
            grid = np.zeros((192, 224), bool)
            x = 80-lag//2
            for y in (37, 101):
                grid[y:y+48, x:x+24] = rng.random((48, 24)) < .61
            grids.append(grid)
        points = np.array([[146, 73], [146, 92], [40, 60]])
        names = np.array(["下游", "间隙", "上游"])
        # Isolate the regional fit from the two smaller-scale estimators.
        with patch.object(radar, "object_motion", return_value=None), \
                patch.object(radar, "density_tracks", return_value=[]):
            details, arrivals = radar.analyze_grids(grids, grids, minutes, points, names, 1, 6)
        self.assertEqual(set(arrivals), {"下游"})
        early, late, speed = arrivals["下游"]
        self.assertGreaterEqual(early, 60)
        self.assertLessEqual(late-early, 30)
        self.assertAlmostEqual(speed, 30, delta=3)
        self.assertEqual(details["arrival_basis"]["下游"], "持续雨带")
        self.assertEqual(details["district_motion"]["yellow"]["forecast"], {"下游": 90})
        self.assertFalse(details["red_arrivals"])
        self.assertEqual(details["tracks"], 0)

    def test_regional_fit_rejects_stationary_and_single_scan_expansion(self):
        current = np.zeros((192, 192), bool)
        current[36:145, 60:95] = True
        empty = np.zeros_like(current)
        for previous in ([current]*3, [empty, empty, current]):
            self.assertFalse(list(radar.organized_bands(current, dict(zip([36, 24, 12], previous)), 1)))

    def test_slow_regional_motion_needs_corroboration_for_long_leads(self):
        grid = np.ones((256, 256), bool)
        smooth = {lag: grid.astype(np.float32) for lag in (0, 12, 24, 36)}
        surfaces = {lag: (np.full((25, 25), .85), np.array([12, 12])) for lag in (12, 24, 36)}

        def window(left, vx, quality=.85):
            fit = np.array([vx, 0.]), quality
            return 64, left, grid[:128, :128], fit, smooth, surfaces

        single = window(64, .25)
        for windows, expected in (([single], 60), ([single, window(128, -.25)], 60),
                                  ([single, window(128, .25)], 120), ([window(64, .25, .95)], 120)):
            with patch.object(radar, "density_windows", return_value=windows):
                result = list(radar.organized_bands(grid, {}, 1))
            self.assertEqual([horizon for *_, (_, horizon) in result], [expected]*len(windows))

    def test_regional_forecast_cannot_override_local_motion_or_extend_unsupported_pixels(self):
        minutes = [36, 24, 12]
        grids = []
        for lag in minutes + [0]:
            grid = np.zeros((180, 180), bool)
            x = 46-lag//2
            grid[80:88, x:x+10] = True
            grids.append(grid)
        # An overlapping band would arrive earlier from the north. It has
        # no aligned historical support for extrapolation beyond 45 minutes.
        mask = np.ones((16, 32), bool)
        band = (58, 90, mask, "持续雨带", (np.array([0., 1.]), .92), (np.zeros_like(mask), 120))
        details = {}
        with patch.object(radar, "organized_bands", return_value=[band]):
            hits, _, _ = radar.predict(grids, minutes, np.array([[100, 84], [110, 149], [110, 94]]),
                                       np.array(["已有", "远", "近"]), 1, 0, details)
        self.assertEqual(set(hits), {"已有", "近"})
        self.assertGreaterEqual(hits["已有"][0], 60)
        self.assertEqual(details["arrival_motion"], {"已有": 90, "近": 180})

    def test_fading_echo_checks_area_in_the_moving_frame(self):
        def scan(x, width):
            result = np.zeros((120, 120), bool)
            result[50:60, x:x+width] = True
            return result

        current = scan(60, 8)
        args = (50, 60, current[50:60, 60:68], current)
        v = np.array([.5, 0])
        self.assertTrue(radar.fading_echo(*args, {12: scan(54, 11), 24: scan(48, 14)}, v, 1))
        self.assertFalse(radar.fading_echo(*args, {12: scan(54, 8), 24: scan(48, 8)}, v, 1))

    def test_ambiguous_joint_fit_shortens_horizon_only_for_a_persistent_rival(self):
        mask = np.ones((6, 6), bool)
        for rival, expected in ((True, 36), (False, 120)):
            with self.subTest(rival=rival):
                history = {}
                for lag in (12, 24, 36):
                    grid = np.zeros((150, 150), bool)
                    dx = lag//2
                    grid[65:71, 70-dx:76-dx] = True
                    if rival or lag == 24:
                        grid[65:71, 70+dx:76+dx] = True
                    # The independent 24-minute peak favors the opposite direction.
                    grid[66, 71+(-dx if lag == 24 else dx)] = False
                    history[lag] = grid
                velocity, _, _, horizon = radar.object_motion(65, 70, mask, history, 1, 36)
                np.testing.assert_allclose(velocity, [.5, 0])
                self.assertEqual(horizon, expected)

    def test_joint_fit_recovers_deforming_echo(self):
        mask = np.ones((8, 12), dtype=bool)
        history = {}
        for minutes in range(6, 37, 6):
            grid = np.zeros((100, 120), dtype=bool)
            left = 65-minutes//2
            grid[40:48, left:left+12] = True
            # The oldest frame has a smaller footprint, so its independent
            # translation no longer clears the legacy Dice threshold.
            if minutes == 36:
                grid[40:48, left+4:left+12] = False
            history[minutes] = grid
        self.assertIsNone(radar.motion(mask, 40, 65, history[36], 36, 1))
        velocity, quality = radar.coherent_motion(mask, 40, 65, history, 1)
        np.testing.assert_allclose(velocity, [.5, 0], atol=.05)
        self.assertGreater(quality, .59)

    def test_south_china_palette_does_not_track_the_basemap(self):
        import io
        from PIL import Image, ImageDraw
        image = Image.new("RGB", (990, 959), (178, 228, 253))
        draw = ImageDraw.Draw(image)
        draw.rectangle((236, 883, 280, 898), fill=(109, 250, 61))
        draw.rectangle((590, 230, 605, 245), fill=(109, 250, 61))
        draw.rectangle((610, 230, 625, 245), fill=(255, 0, 0))
        draw.rectangle((630, 230, 645, 245), fill=(255, 255, 0))
        draw.rectangle((650, 230, 665, 245), fill=(214, 0, 0))
        draw.rectangle((670, 230, 685, 245), fill=(255, 144, 0))
        encoded = io.BytesIO()
        image.save(encoded, format="PNG")
        echo, core = radar.south.decode_layers(encoded.getvalue())
        self.assertEqual(np.count_nonzero(echo), 1024)
        self.assertEqual(np.count_nonzero(core), 768)
        self.assertFalse(echo[142, 122])  # Green (15 dBZ).
        self.assertTrue(echo[142, 162])   # Yellow (30 dBZ).
        self.assertFalse(core[142, 162])
        _, red = radar.south.decode_layers(encoded.getvalue(), core_colors=radar.south.RED_PALETTE)
        self.assertEqual(np.count_nonzero(red), 512)
        self.assertTrue(red[142, 142])   # Red.
        self.assertTrue(red[142, 182])   # Dark red.
        self.assertFalse(red[142, 202])  # Orange.

    def test_south_china_display_is_centered_on_shenzhen(self):
        south = radar.south
        left, top, width, height = south.display_view()
        center = south.target_pixels([south.SHENZHEN_CENTER])[0] + np.array(south.CROP[:2]) + .5
        np.testing.assert_allclose([left+width/2, top+height/2], center, atol=.5)
        self.assertAlmostEqual(width*south.KM_PIXEL/2, 200, delta=1)
        self.assertEqual(width, height)
        self.assertLess(left+width, south.IMAGE_WIDTH)
        self.assertLess(top+height, south.IMAGE_HEIGHT)


    def test_neighboring_cells_are_matched_as_one_system(self):
        grids = []
        for x in (15, 21, 27, 33):
            grid = np.zeros((100, 120), dtype=bool)
            grid[36:38, x:x+5] = True
            grid[51:53, x:x+5] = True
            grids.append(grid)
        # Neither component alone meets the minimum area. The gap stays dry.
        grouping = radar.echo_systems(grids[-1], 1)
        self.assertEqual(len(grouping[1]), 1)
        details = {}
        arrivals, tracks, _ = radar.predict(
            grids, [36, 24, 12], np.array([[43, 37], [43, 44]]),
            np.array(["路径内", "间隙"]), 1, 0, details, grouping=grouping)
        self.assertIn("路径内", arrivals)
        self.assertNotIn("间隙", arrivals)
        self.assertEqual(tracks, 1)
        history = dict(zip([36, 24, 12, 0], grids))
        mapped = radar.map_tracks(details["vectors"], details["vectors"], grouping, 1, history)
        self.assertEqual(mapped["vectors"], [])
        self.assertEqual(mapped["core_vectors"], [])
        self.assertEqual(mapped["system_vectors"], [])

    def test_display_uses_echo_area_and_rejects_outbound_edge_fragments(self):
        view = (0, 0, 120, 120)
        sparse = np.eye(25, dtype=bool)
        dense = np.ones((20, 15), dtype=bool)
        self.assertFalse(radar.displayable_echo(20, 20, sparse, 1, view, (0, 0)))
        self.assertFalse(radar.displayable_echo(-13, 20, dense, 1, view, (0, -.3)))
        self.assertTrue(radar.displayable_echo(-13, 20, dense, 1, view, (0, .3)))
        self.assertFalse(radar.displayable_echo(-4, 20, dense, 1, view, (0, -.35)))
        self.assertTrue(radar.displayable_echo(2, 20, dense, 1, view, (0, -.35)))
        self.assertFalse(radar.displayable_echo(-22, 20, dense, 1, view, (0, .3)))

    def test_mainland_station_selection_and_offshore_color(self):
        import json
        from development.scripts.local_radar_nowcast import draw_districts, COLORS

        mainland = {"district": "南山区", "lon": 113.9343, "lat": 22.4944}
        island = {"district": "南山区", "lon": 113.8058, "lat": 22.409}
        source = Mock()
        source.read_text.return_value = json.dumps({"stations": [mainland, island]})
        with patch.object(radar, "TARGETS", source):
            self.assertEqual(radar.mainland_stations(), [mainland])
        snapshot = {"districts": ["南山区"], "red_wet": [], "red_arrivals": {},
                    "wet_districts": [], "coverage": {}}
        side = 574
        image = draw_districts(snapshot, {"南山区": [12, 24, 28]}, side)
        for station, color in ((mainland, "yellow"), (island, "clear")):
            x = round(8+(station["lon"]-113.73)*580*side/550)
            y = round((81+(22.88-station["lat"])*630)*side/550)
            self.assertEqual(image.getpixel((x,y)), tuple(bytes.fromhex(COLORS[color][1:])))

    def test_parallel_systems_are_separate_and_long_band_is_boxed(self):
        grid = np.zeros((150, 150), dtype=bool)
        grid[15:20, 15:83] = True
        grid[73:79, 20:26] = True
        grid[73:79, 36:42] = True
        grid[125:131, 66:72] = True
        labels, systems = radar.echo_systems(grid, 1)
        self.assertNotEqual(labels[16, 20], labels[74, 20])
        self.assertEqual(labels[74, 20], labels[74, 36])
        self.assertNotIn(labels[126, 66], systems)
        self.assertEqual({s[3] for s in systems.values()}, {"线状回波系统", "多单体回波"})

    def test_nearby_diagonal_bands_get_separate_tilted_boxes(self):
        grid = np.zeros((150, 150), dtype=bool)
        for x in range(20, 100):
            y = x//2
            grid[y:y+4, x] = True
            grid[y+20:y+24, x] = True
        labels, systems = radar.echo_systems(grid, 1)
        self.assertNotEqual(labels[20, 40], labels[40, 40])
        self.assertEqual(len(systems), 2)
        top, left, mask, _, _ = systems[labels[20, 40]]
        area, outline = radar.oriented_box(top, left, mask)
        self.assertLess(area, mask.size * .4)
        self.assertTrue(np.all(np.abs(outline[1] - outline[0]) > 0))
        center = outline.mean(axis=0)
        start_x, start_y, end_x, end_y = radar.arrow_path(
            {"x": center[0], "y": center[1], "outline": outline, "vx": 0, "vy": -.5})
        self.assertEqual(start_x, end_x)
        self.assertAlmostEqual(start_y-end_y, 30)
        edge = np.roll(outline, -1, axis=0)-outline
        relative = np.array([start_x, start_y])-outline
        self.assertTrue(np.any(edge[:,0]*relative[:,1] - edge[:,1]*relative[:,0] < 0))

    def test_bent_echo_uses_smaller_display_boxes(self):
        grid = np.zeros((110, 110), dtype=bool)
        grid[:, :5] = True
        grid[-5:, :] = True
        sections = list(radar.outline_sections(0, 0, grid, 1.36))
        self.assertGreater(len(sections), 1)
        self.assertEqual(sum(mask.sum() for _, _, mask, _ in sections), grid.sum())

    def test_dense_rainband_sections_cover_the_echo_without_oversized_boxes(self):
        grid = np.zeros((240, 240), dtype=bool)
        for x in range(5, 220):
            grid[x//2:x//2+22, x] = True
        sections = list(radar.outline_sections(*radar.section_mask(np.argwhere(grid)[:, ::-1]), 1.36))
        self.assertEqual(sum(mask.sum() for _, _, mask, _ in sections), grid.sum())
        self.assertGreater(len(sections), 2)
        for _, _, _, outline in sections:
            lengths = np.linalg.norm(np.roll(outline, -1, axis=0)-outline, axis=1)
            self.assertLessEqual(lengths.max()*1.36, 120)

    def test_close_parts_of_one_band_share_an_outline_without_merging_opposed_motion(self):
        def part(top, left, vx):
            mask = np.ones((14, 20), dtype=bool)
            _, outline = radar.oriented_box(top, left, mask)
            return (top, left, mask, outline), {
                "vx":vx, "vy":-.15, "speed":abs(vx)*60, "forward_propagation":False,
                "direction_reliable":True, "approximate":False,
            }

        parts = [part(30, 10, .5), part(36, 31, .53), part(46, 51, .5),
                 part(57, 71, -.5), part(60, 109, .5)]
        groups = list(radar.combine_echo_sections(parts, 1))
        self.assertEqual(len(groups), 3)
        (top, left, mask, outline), motion = groups[0]
        self.assertEqual((top, left, mask.sum()), (30, 10, 840))
        self.assertLessEqual(len(outline), 8)
        _, enclosing = radar.oriented_box(top, left, mask)
        coordinates = np.roll(outline, -1, axis=0)
        area = abs((outline[:,0]*coordinates[:,1]-outline[:,1]*coordinates[:,0]).sum())/2
        self.assertLessEqual(area, np.linalg.norm(enclosing[1]-enclosing[0])*np.linalg.norm(enclosing[2]-enclosing[1])+1e-7)
        self.assertGreater(motion["vx"], 0)
        self.assertLess(groups[1][1]["vx"], 0)

    def test_deforming_middle_of_a_band_uses_neighbors_to_estimate_speed(self):
        parts = []
        for x, vx, reliable in ((20,.45,True), (41,-.1,False), (62,.55,True)):
            mask = np.ones((12,20), dtype=bool)
            _, outline = radar.oriented_box(26, x, mask)
            parts.append(((26,x,mask,outline), {
                "vx":vx, "vy":0., "speed":abs(vx)*60, "direction_reliable":reliable,
                "approximate":not reliable, "forward_propagation":False,
            }))
        ((_, _, shape, _), motion), = radar.combine_echo_sections(parts, 1)
        self.assertEqual(shape.sum(), 720)
        self.assertAlmostEqual(motion["speed"], 30)
        self.assertTrue(motion["direction_reliable"])

    def test_overlapping_tilted_envelopes_are_trimmed_between_distinct_echoes(self):
        from PIL import Image, ImageDraw

        x = np.arange(20, 80)
        first = np.column_stack((np.repeat(x, 4), np.repeat(x//2+15, 4)+np.tile(np.arange(4), len(x))))
        regions = []
        for points in (first, first+[0, 7]):
            _, outline = radar.oriented_box(*radar.section_mask(points), pad=5)
            regions.append(({"outline":outline.tolist()}, points+.5))

        def mask(track):
            image = Image.new("1", (100, 100))
            ImageDraw.Draw(image).polygon(list(map(tuple, track["outline"])), fill=1)
            return np.asarray(image)

        self.assertTrue((mask(regions[0][0]) & mask(regions[1][0])).any())
        radar.separate_display_outlines(regions, (0,0,100,100))
        self.assertFalse((mask(regions[0][0]) & mask(regions[1][0])).any())
        for track, points in regions:
            px, py = points.astype(int).T
            self.assertGreaterEqual(mask(track)[py,px].mean(), .97)
            self.assertLessEqual(len(track["outline"]), 8)

    def test_training_front_is_distinguished_from_rigid_translation(self):
        def scans(training):
            history = {}
            for lag in (24, 18, 12, 6, 0):
                grid = np.zeros((130, 180), dtype=bool)
                rear = 38 if training else 38-lag
                grid[54:62, rear:134-lag] = True
                history[lag] = grid
            return history

        advancing = scans(True)
        section = radar.section_mask(np.argwhere(advancing[0])[:, ::-1])
        vector, tip = radar.leading_edge_motion(*section, advancing, 1)
        self.assertGreater(vector[0], .8)
        self.assertLess(abs(vector[1]), .12)
        self.assertGreater(tip[0], 125)
        self.assertIsNone(radar.leading_edge_motion(*section, scans(False), 1))

    def test_motion_labels_reject_mismatched_echoes_and_keep_supported_fast_motion(self):
        lags = (6, 12, 18, 24, 30, 36)
        def echo_history(shifts):
            result = {}
            for lag, (dx, dy) in zip(lags, shifts):
                frame = np.zeros((180, 200), dtype=bool)
                frame[60-dy:70-dy, 100-dx:113-dx] = True
                frame[70-dy:76-dy, 109-dx:113-dx] = True
                result[lag] = frame
            return result
        mask = echo_history([(0, 0)])[6][60:76, 100:113]
        stable = echo_history([(round(1.4*m), 0) for m in lags])
        velocity = radar.verified_motion(60, 100, mask, stable, 1)
        self.assertAlmostEqual(velocity[0]*60, 84, delta=3)
        self.assertAlmostEqual(velocity[1], 0)
        jumps = echo_history([(3,-3), (6,-6), (-15,18), (-12,15), (-6,8), (-9,7)])
        self.assertIsNone(radar.verified_motion(60, 100, mask, jumps, 1))
        isolated_bad_match = echo_history([(3,-3), (6,-6), (-15,18), (12,-12), (15,-15), (18,-18)])
        velocity = radar.verified_motion(60, 100, mask, isolated_bad_match, 1)
        np.testing.assert_allclose(velocity, [.5, -.5], atol=.12)

    def test_speed_fit_gives_longer_agreeing_displacements_more_weight(self):
        history = {}
        mask = np.ones((8,12), dtype=bool)
        for lag, dx in ((6,2), (12,3), (18,5), (24,6), (30,7), (36,9)):
            frame = np.zeros((100,100), dtype=bool)
            frame[40:48,52-dx:64-dx] = mask
            history[lag] = frame
        vx, vy = radar.verified_motion(40,52,mask,history,1)
        self.assertAlmostEqual(vx*60,15,delta=.7)
        self.assertAlmostEqual(vy,0.)

    def test_weak_fast_match_alone_does_not_supply_a_speed(self):
        fast = np.array([1.2, -.8])
        self.assertIsNone(radar.tentative_motion([(fast,.46)],1,None))
        np.testing.assert_array_equal(radar.tentative_motion([(fast,.63)],1,None),fast)
        slower = np.array([.6,-.4])
        result = radar.tentative_motion([(fast,.46), (slower,.55), (slower,.57)],1,None)
        np.testing.assert_allclose(result, slower)

    def test_motion_check_repairs_a_wrong_heading_but_keeps_real_opposing_motion(self):
        small = np.ones((6,8), dtype=bool)
        large = np.ones((9,17), dtype=bool)
        parts = [((42,54,small,None), {"vx":-.8, "vy":0., "speed":48., "approximate":True,
                                      "uncertain":True, "direction_reliable":True}),
                 ((52,56,large,None), {"vx":.5, "vy":0., "speed":30., "approximate":False,
                                       "uncertain":False, "direction_reliable":True})]
        for actual_dx, expected_dx in ((.5,.5), (-.8,-.8)):
            history = {}
            for lag in (6,12,18,24,30):
                grid = np.zeros((110,120), dtype=bool)
                x = 54-round(actual_dx*lag)
                grid[42:48,x:x+8] = small
                x = 56-round(.5*lag)
                grid[52:61,x:x+17] = large
                history[lag] = grid
            checks = {}
            (_, first), (_, second) = radar.review_display_motion(parts,history,1,checks)
            self.assertEqual(first["vx"], expected_dx)
            self.assertEqual(second["vx"], .5)
            if actual_dx == .5:
                self.assertTrue(first["approximate"])
                self.assertEqual(checks, {"direction_conflict":{"reestimated":1,"pending":0}})
            else:
                self.assertEqual(checks, {})

    def test_motion_check_requires_a_fast_displacement_to_recur(self):
        mask = np.ones((8,12), dtype=bool)
        candidate = {"vx":1.4, "vy":0., "speed":84., "approximate":True,
                     "uncertain":True, "direction_reliable":False}
        for repeated in (True,False):
            history = {}
            for lag in (6,12,18,24,30):
                grid = np.zeros((105,125), dtype=bool)
                left = 62-round(1.4*lag) if repeated or lag==6 else 62
                grid[35:43,left:left+12] = mask
                history[lag] = grid
            checks = {}
            (_, result), = radar.review_display_motion([((35,62,mask,None),candidate)],history,1,checks)
            self.assertEqual(result["speed"], 84. if repeated else None)
            self.assertEqual(checks, {} if repeated else {"unconfirmed_high_speed":{"reestimated":0,"pending":1}})

    def test_motion_check_detects_a_reverse_alias_without_a_neighbor_reference(self):
        mask = np.ones((8,12), dtype=bool)
        candidate = {"vx":-.6, "vy":0., "speed":36., "approximate":True,
                     "uncertain":True, "direction_reliable":False}
        history = {}
        for lag in (6,12,18,24):
            grid = np.zeros((100,100), dtype=bool)
            left = 48-round(.6*lag)
            grid[35:43,left:left+12] = mask
            history[lag] = grid
        checks = {}
        (_, result), = radar.review_display_motion([((35,48,mask,None),candidate)],history,1,checks)
        self.assertIsNone(result["speed"])
        self.assertEqual(checks, {"reverse_match":{"reestimated":0,"pending":1}})

    def test_rainband_motion_requires_support_in_the_section_itself(self):
        from scipy import ndimage

        top, left = 28, 40
        mask = np.ones((8, 9), dtype=bool)
        velocity = np.array([.6, -.4])
        shifted, stationary = {}, {}
        for lag in (6, 12, 18, 24, 30):
            dx, dy = np.rint(velocity*lag).astype(int)
            frame = np.zeros((100, 100), dtype=bool)
            frame[top-dy:top-dy+8, left-dx:left-dx+9] = mask
            shifted[lag] = ndimage.maximum_filter(frame, size=3)
            fixed = np.zeros_like(frame)
            fixed[top:top+8, left:left+9] = mask
            stationary[lag] = ndimage.maximum_filter(fixed, size=3)
        self.assertTrue(radar.supports_system_motion(top, left, mask, shifted, velocity, 1))
        self.assertFalse(radar.supports_system_motion(top, left, mask, stationary, velocity, 1))
        self.assertFalse(radar.supports_system_motion(top, left, mask, shifted, -velocity, 1))

    def test_corner_annotations_keep_speed_next_to_unobstructed_one_hour_arrows(self):
        from auto_update.utils import radar_overlay

        scan = {"arrow_minutes":60, "system_vectors":[
            {"outline":[[90,18],[118,18],[118,49],[90,49]], "arrow":[106,15,125,-12],
             "speed":44, "forward_propagation":True},
            {"outline":[[57,32],[87,32],[87,60],[57,60]], "arrow":[76,28,95,1], "speed":39},
            {"outline":[[66,34],[90,34],[90,59],[66,59]], "arrow":[76,28,95,1], "speed":38},
        ]}
        annotations = radar_overlay.layout(scan, (0,0,120,120))
        self.assertGreaterEqual(len(annotations), 2)
        self.assertEqual(annotations[0]["speed"], "44 km/h")
        self.assertIsNotNone(annotations[0]["connector"])
        labels, lines = [], []
        for annotation in annotations:
            x1,y1,x2,y2 = annotation["arrow"]
            self.assertAlmostEqual(x2-x1, 19)
            self.assertAlmostEqual(y2-y1, -27)
            bounds = radar_overlay.bounds([(x1,y1),(x2,y2)], 5)
            self.assertTrue(radar_overlay.contains((2,2,118,118), bounds))
            lines.append((annotation["arrow"], 3))
            if annotation["connector"]:
                lines.append((annotation["connector"], 1))
            x,y = annotation["label"]
            half = len(annotation["speed"])*2.4+2
            labels.append((x-half,y-7,x+half,y+7))
        for index, box in enumerate(labels):
            self.assertTrue(radar_overlay.contains((2,2,118,118), box))
            self.assertFalse(any(radar_overlay.overlaps(box, other) for other in labels[:index]))
            self.assertFalse(any(radar_overlay.segment_hits_box(line, box, pad) for line, pad in lines))
        arrows = [a["arrow"] for a in annotations]
        for index, arrow in enumerate(arrows):
            self.assertFalse(any(radar_overlay.segments_touch(arrow, other, 6) for other in arrows[:index]))

    def test_parallel_arrows_fit_without_moving_them_out_of_place(self):
        from auto_update.utils import radar_overlay

        tracks = [{"arrow":[32,90,62,40], "speed":45},
                  {"arrow":[47,90,77,40], "speed":46, "approximate":True}]
        annotations = radar_overlay.layout({"arrow_minutes":60, "system_vectors":tracks}, (0,0,130,130))
        self.assertEqual([a["arrow"] for a in annotations], [t["arrow"] for t in tracks])
        self.assertEqual([a["speed"] for a in annotations], ["45 km/h", "≈46 km/h"])
        self.assertEqual([a["uncertain"] for a in annotations], [False, True])
        for own, other in (annotations, annotations[::-1]):
            own_distance = radar_overlay.distance_to_segment(own["label"], own["arrow"])
            self.assertGreaterEqual(radar_overlay.distance_to_segment(own["label"], other["arrow"]), own_distance+5)

    def test_arrow_moves_clear_of_neighboring_echo_and_keeps_its_label(self):
        from auto_update.utils import radar_overlay

        tracks = [
            {"outline":[[18,35],[45,35],[45,51],[18,51]], "arrow":[49,43,85,43], "speed":39},
            {"outline":[[59,32],[91,32],[91,54],[59,54]], "arrow":[95,43,124,43], "speed":31},
        ]
        result = radar_overlay.layout({"arrow_minutes":60, "system_vectors":tracks}, (0,0,140,120))
        first, second = result
        self.assertEqual(first["arrow"][2]-first["arrow"][0], 36)
        self.assertIsNotNone(first["connector"])
        other = tracks[1]["outline"]
        self.assertFalse(radar_overlay.crosses_outline(first["arrow"], other, radar_overlay.bounds(other)))
        own_distance = radar_overlay.distance_to_segment(first["label"],first["arrow"])
        self.assertGreaterEqual(radar_overlay.distance_to_segment(first["label"],second["arrow"]),own_distance+5)

    def test_sparse_scan_history_includes_weak_and_unresolved_echoes(self):
        latest = np.zeros((120,120), dtype=bool)
        latest[35:43,40:48] = True
        recent = np.zeros_like(latest)
        recent[35:43,37:45] = True
        grouping = radar.echo_systems(latest, 1)
        vectors, = radar.map_tracks([], [], grouping, 1, {6:recent,0:latest})["vectors"]
        self.assertEqual((vectors["vx"],vectors["vy"],vectors["speed"]), (.5,0.,30.))
        self.assertTrue(vectors["uncertain"])
        self.assertFalse(vectors["direction_reliable"])
        older = np.zeros_like(latest)
        older[35:43,28:36] = True
        label, = radar.map_tracks([], [], grouping, 1, {6:recent,12:older,0:latest})["vectors"]
        self.assertTrue(label["approximate"])
        self.assertTrue(label["direction_reliable"])
        vectors, = radar.map_tracks([], [], grouping, 1, {6:np.zeros_like(latest),0:latest})["vectors"]
        self.assertIsNone(vectors["speed"])
        single_pixel = np.zeros_like(latest)
        single_pixel[35:43,39:47] = True
        vector, = radar.map_tracks([], [], grouping, 1, {6:single_pixel,0:latest})["vectors"]
        self.assertIsNone(vector["speed"])

    def test_too_long_arrow_and_unresolved_motion_stay_inline(self):
        from auto_update.utils.radar_overlay import bounds, contains, layout

        tracks = [
            {"x":70, "y":70, "footprint":[48,58,20,20], "arrow":[75,70,175,45],
             "speed":55, "approximate":True},
            {"x":48, "y":80, "footprint":[35,70,20,20], "arrow":None, "speed":None, "uncertain":True},
            {"x":22, "y":10, "footprint":[9,4,23,12], "arrow":None, "speed":0},
        ]
        labels = layout({"arrow_minutes":60, "vectors":tracks}, (0,0,100,100))
        by_text = {annotation["speed"]: annotation for annotation in labels}
        speed = by_text["≈55 km/h"]
        self.assertTrue(speed["uncertain"])
        self.assertTrue(speed["direction_only"])
        x1,y1,x2,y2 = speed["arrow"]
        self.assertGreater(x2, x1)
        self.assertAlmostEqual((y2-y1)/(x2-x1), -.25)
        self.assertTrue(contains((2,2,98,98),bounds(((x1,y1),(x2,y2)),5)))
        self.assertIsNone(by_text["待定"]["arrow"])
        self.assertIsNone(by_text["≈0"]["arrow"])
        self.assertEqual(len({tuple(annotation["label"]) for annotation in labels}), 3)

    def test_pending_motion_label_avoids_even_weak_echoes_at_the_map_edge(self):
        import math
        from PIL import Image, ImageDraw
        from auto_update.utils.radar_overlay import label_width, layout

        image = Image.new("RGB", (180, 180), "#b1e5fa")
        draw = ImageDraw.Draw(image)
        draw.rectangle((100, 20, 145, 70), fill=(0, 236, 236))
        draw.rectangle((112, 28, 136, 47), fill="yellow")
        view = (20, 20, 125, 125)
        mask = radar.south.visible_echo_mask(image, view)
        scan = {"vectors":[{"x":124, "y":36, "footprint":[112,28,25,20], "speed":None}]}
        label, = layout(scan, view, echo_mask=mask)
        self.assertEqual(label["speed"], "待定")
        self.assertIsNotNone(label["connector"])
        x, y = label["label"]
        half = label_width("待定")/2
        self.assertFalse(mask[math.floor(y-7-20):math.ceil(y+7-20),
                              math.floor(x-half-20):math.ceil(x+half-20)].any())

    def test_crowded_boundary_tracks_keep_one_hour_arrows_and_unique_labels(self):
        from auto_update.utils import radar_overlay

        tracks = [{"outline":[[242,7],[282,7],[282,30],[242,30]], "x":262, "y":18,
                   "arrow":[280,12,328,-24], "speed":speed} for speed in range(30,40)]
        placed = radar_overlay.layout({"arrow_minutes":60, "system_vectors":tracks}, (0,0,294,294))
        self.assertEqual(len(placed), len(tracks))
        label_boxes = []
        for annotation in placed:
            self.assertFalse(annotation["direction_only"])
            x1,y1,x2,y2 = annotation["arrow"]
            self.assertAlmostEqual(x2-x1, 48)
            self.assertAlmostEqual(y2-y1, -36)
            self.assertTrue(radar_overlay.contains((2,2,292,292),radar_overlay.bounds(((x1,y1),(x2,y2)),5)))
            x, y = annotation["label"]
            half = radar_overlay.label_width(annotation["speed"])/2
            box = (x-half,y-7,x+half,y+7)
            self.assertTrue(radar_overlay.contains((2,2,292,292),box))
            self.assertFalse(any(radar_overlay.overlaps(box, other) for other in label_boxes))
            label_boxes.append(box)

    def test_heading_consensus_disagrees_with_opposite_motion(self):
        matches = [(np.array([1.,0.]), .7), (np.array([.4,.03]), .69)]
        self.assertTrue(radar.reliable_heading(np.array([.5,0.]), matches, 1))
        matches.append((np.array([-.5,0.]), .62))
        self.assertFalse(radar.reliable_heading(np.array([.5,0.]), matches, 1))

    def test_png_weather_arrows_and_speed_labels_stay_inside_crop(self):
        from PIL import Image, ImageChops
        from development.scripts.local_radar_nowcast import draw_radar

        image = Image.new("RGB", (320, 320), "white")
        scan = {"image_view": [40, 60, 120, 120], "arrow_minutes": 60, "vectors": [
            {"arrow": [60, 80, 53, 58], "speed": 39.8},
            {"arrow": [49, 100, 41, 100], "speed": 32},
            {"arrow": [150, 110, 161, 110], "speed": 50},
            {"arrow": [100, 170, 100, 181], "speed": 42},
        ]}
        empty = Image.new("RGB", (120, 120), "white")
        bounds = ImageChops.difference(draw_radar(image, scan, 120), empty).getbbox()
        self.assertIsNotNone(bounds)
        self.assertTrue(all(2 <= edge <= 118 for edge in bounds))
        self.assertLess(bounds[0], 15)
        self.assertGreater(bounds[2], 105)

    def test_successful_scan_persists_exact_cropped_picture(self):
        from io import BytesIO
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from PIL import Image

        buffer = BytesIO()
        original = Image.new("RGB", (60, 30), "#abcdef")
        original.putpixel((10, 11), (255, 0, 0))
        original.save(buffer, "PNG")
        now = datetime.now(radar.HKT)
        with TemporaryDirectory() as work, \
             patch.object(radar, "load_scans", return_value=(now, [], [buffer.getvalue()], "test")), \
             patch.object(radar, "analyze_scans", return_value=({"image_view": [10, 11, 20, 15]}, {})):
            target = Path(work)/"radar-latest.webp"
            snapshot, _ = radar.run(now, image_output=target)
            self.assertEqual(snapshot["display_image"], target.as_posix())
            with Image.open(target) as cropped:
                self.assertEqual(cropped.size, (20, 15))
                self.assertEqual(cropped.getpixel((0, 0)), (255, 0, 0))

    def test_locally_growing_echo_gets_only_short_range_warning(self):
        y, x = np.mgrid[:120, :120]
        grids = [(x-50)**2 + (y-50)**2 <= radius**2 for radius in (6, 8, 10, 12)]
        arrivals, _, _ = radar.predict(grids, [36, 24, 12], np.array([[64, 50], [74, 50]]),
                                        np.array(["邻近", "远处"]), 1, 0)
        self.assertIn("邻近", arrivals)
        self.assertLessEqual(arrivals["邻近"][1], 24)
        self.assertNotIn("远处", arrivals)
        contracting = grids[::-1]
        arrivals, _, _ = radar.predict(contracting, [36, 24, 12], np.array([[64, 50]]),
                                        np.array(["邻近"]), 1, 0)
        self.assertFalse(arrivals)

    def test_repeated_coverage_allows_a_longer_latest_pulse(self):
        grid = np.zeros((24, 24), dtype=bool)
        wet = grid.copy()
        wet[10, 10] = True
        points, districts = np.array([[10, 10]]), np.array(["甲区"])
        self.assertEqual(radar.contact_history([wet, wet, grid, grid, wet, wet, wet], points, districts),
                         {"甲区": "回波再次覆盖"})
        self.assertEqual(radar.contact_history([grid, wet, wet, grid, wet, wet, wet], points, districts),
                         {"甲区": "当前有回波"})

    def test_new_band_extension_is_removed_from_long_range_footprint(self):
        mask = np.ones((5, 16), dtype=bool)
        old_12 = np.zeros((60, 80), dtype=bool)
        old_24 = old_12.copy()
        old_12[20:25, 14:22] = True
        old_24[20:25, 8:16] = True
        stable = radar.persistent_footprint(mask, 20, 20, {12: old_12, 24: old_24},
                                            np.array([.5, 0.]), 0.)
        self.assertTrue(stable[:, :8].all())
        self.assertFalse(stable[:, 8:].any())

    def test_disconnected_line_produces_overlapping_local_tiles(self):
        grid = np.zeros((150, 150), dtype=bool)
        for x in (12, 34, 56, 78):
            grid[30:40, x:x+12] = True
        _, systems = radar.echo_systems(grid, 1)
        (top, left, mask, kind, cells), = systems.values()
        self.assertEqual((kind, cells), ("线状回波系统", 4))
        tiles = list(radar.band_tiles(top, left, mask))
        self.assertGreaterEqual(len(tiles), 3)
        self.assertTrue(all(tile.shape[1] <= 36 for _, _, tile, _ in tiles))

    def test_new_cell_still_gets_short_forecast_with_twelve_minute_scans(self):
        grids = [np.zeros((140, 150), dtype=bool) for _ in range(4)]
        for grid, x in zip(grids[-3:], (34, 40, 46)):
            grid[70:80, x:x+10] = True
        points = np.array([[61, 75], [98, 75]])
        districts = np.array(["近", "远"])
        arrivals, _, _ = radar.predict(grids, [36, 24, 12], points, districts, 1, 0)
        self.assertIn("近", arrivals)
        self.assertLessEqual(arrivals["近"][1], 30)
        self.assertNotIn("远", arrivals)
