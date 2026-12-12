"""Replay withheld South China or HKO radar scans and score first sustained radar-echo arrivals."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import io
import inspect
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import statistics
import sys
from urllib.error import HTTPError

import numpy as np
from PIL import Image
from scipy import ndimage

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from auto_update.utils import radar_nowcast as radar
from auto_update.utils import south_china_radar as south

PRD_BOX = (111.68321, 19.98259, 116.66013, 24.58614)
BANDS = {"all": (1, 120), "long": (60, 120)}
HKO_MAP_SIDE = 400
HKO_MAP_KM_PIXEL = 256 / (HKO_MAP_SIDE/2)


def frame_bytes(at, directory=None):
    stamp = at.strftime("%Y%m%d%H%M")
    if directory is not None:
        return (directory / f"{stamp}.png").read_bytes()
    for second in ("01", "02", "00", "03"):
        try:
            return radar.fetch(f"{radar.BASE}{stamp}{second}_rad_256.png")
        except HTTPError as error:
            if error.code != 404:
                raise
    raise ValueError(f"Missing scan at {at.isoformat()}")


def decode_hkust(data):
    """Read the older, map-composited 480-pixel HKO pane used by HKUST."""
    with Image.open(io.BytesIO(data)) as image:
        if image.size != (700, 480):
            raise ValueError("Unexpected HKUST radar archive image")
        rgb = np.asarray(image.convert("RGB"), dtype=np.int16)
    palette = rgb[np.arange(220, 461, 16), 548]
    if not np.array_equal(palette[-1], [0, 200, 250]):
        raise ValueError("Unexpected HKUST rain-rate legend")
    pane = rgb[:, :480]
    echo = np.zeros((480, 480), dtype=bool)
    core = np.zeros_like(echo)
    for index, color in enumerate(palette):
        # The composite has shaded sectors and compressed colours. Retain
        # matches to the legend or the corresponding shaded swatch.
        distance = np.minimum(abs(pane-color).max(axis=2), abs(pane-.70*color).max(axis=2))
        match = distance <= 28
        # The archive renders rain rate, not ASCN dBZ. Use the nearest
        # available bins to the 30/40 dBZ thresholds under Z=200 R^1.6.
        if index < 12:  # 3 mm/h
            echo |= match
        if index < 8:   # 15 mm/h
            core |= match
    return [ndimage.gaussian_filter(mask.astype("float32"), 1) >= .35 for mask in (echo, core)]


def hkust_pixels(coordinates):
    # Using the displayed range rings and the HKO radar site. This is a
    # local approximation in the domain and is only for archive comparison.
    return (np.asarray(coordinates)-[114.172, 22.285])*[96., -104.2] + [239.5, 239.5]


def decode_hko_map(data):
    """Read a 256-km HKO event animation frame without a lightning layer."""
    with Image.open(io.BytesIO(data)) as image:
        if image.size != (577, HKO_MAP_SIDE):
            raise ValueError("Unexpected HKO event frame dimensions")
        rgb = np.asarray(image.convert("RGB"), dtype=np.int16)
    palette = rgb[[136,152,167,182,198,213,229,245,260,276,292,307,322,338,354,369], 459]
    if np.max(np.abs(palette[-1] - [0,200,250])) > 18:
        raise ValueError("Unexpected HKO event frame rain-rate legend")
    pane = rgb[:, :HKO_MAP_SIDE]
    masks = []
    for colors in (palette[:12], palette[:7]):  # 3 and 30 mm/h as proxies for yellow and red.
        matches = np.zeros(pane.shape[:2], dtype=bool)
        for color in colors:
            matches |= abs(pane-color).max(axis=2) <= 18
        masks.append(ndimage.gaussian_filter(matches.astype(np.float32), .85) >= .32)
    return masks


def hko_map_pixels(coordinates):
    return (hkust_pixels(coordinates)+.5) * (HKO_MAP_SIDE/480) - .5


def first_arrivals(observations, districts, cadence=6):
    # Require the same point in both observed scans. A district can contain
    # several disconnected sites, so two independent single hits do not count.
    persistent = observations[:-1] & observations[1:]
    arrivals = {}
    for district in sorted(set(districts)):
        onset = np.flatnonzero(persistent[:, districts == district].any(axis=1))
        if onset.size:
            arrivals[district] = int(onset[0]) * cadence
    return arrivals


def score(predictions, observed, eligible, bounds, lag, counts, errors):
    low, high = bounds
    for district in eligible:
        forecast = predictions.get(district)
        actual = observed.get(district, -1) - lag
        predicted = forecast is not None and low <= forecast[0] <= high
        occurred = low <= actual <= high
        if predicted and occurred:
            counts["hits"] += 1
            errors.append(abs((forecast[0]+forecast[1])/2-actual))
            counts["within_30_minutes"] += errors[-1] <= 30
        elif predicted:
            counts["false_alarms"] += 1
        elif occurred:
            counts["misses"] += 1
        else:
            counts["correct_negatives"] += 1


def summarize(counts, errors):
    hits, false, misses = (int(counts[key]) for key in ("hits", "false_alarms", "misses"))
    return {
        **{key: int(counts[key]) for key in ("hits", "false_alarms", "misses", "correct_negatives", "within_30_minutes")},
        "precision": hits/(hits+false) if hits+false else None,
        "recall": hits/(hits+misses) if hits+misses else None,
        "csi": hits/(hits+false+misses) if hits+false+misses else None,
        "arrival_mae_minutes": statistics.mean(errors) if errors else None,
    }


def targets(box, region, project=None):
    if region == "shenzhen":
        if project is None:
            return radar.target_grid(box)
        stations = radar.mainland_stations()
        return project([(p["lon"], p["lat"]) for p in stations]), np.array([p["district"] for p in stations])
    # Fixed independent transfer grid throughout the inland and offshore PRD.
    # Each point is scored individually; these are not Shenzhen districts.
    west, south_lat, east, north = box
    lons = np.arange(112.6, 115.51, .18)
    lats = np.arange(21.2, 23.55, .18)
    ll = [(lon, lat) for lat in lats for lon in lons]
    xy = [[(lon-west)/(east-west)*radar.SIZE-.5, (north-lat)/(north-south_lat)*radar.SIZE-.5]
          for lon, lat in ll]
    return (project(ll) if project else np.array(xy)), np.array([f"{lon:.2f},{lat:.2f}" for lon, lat in ll])


def evaluate(issues, box, loader, predictors, lag=0, region="shenzhen", *,
             project=None, km=None, cadence=6):
    points, districts = targets(box, region, project)
    km = km or (box[3]-box[1])*111.2/radar.SIZE
    history = list(range(36, 0, -cadence))
    issue_index = len(history)
    x, y = np.rint(points).astype(int).T
    accum = {(name, layer, band): (Counter(), []) for name in predictors
             for layer in ("echo", "core") for band in BANDS}
    # Older baseline modules use a single predictor for both colors.
    layer_options = {name: ({"regional": False} if "regional" in inspect.signature(fn).parameters else {})
                     for name, fn in predictors.items()}
    failures, completed = [], []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for issue in issues:
            times = [issue+timedelta(minutes=offset) for offset in range(-36, 121+cadence, cadence)]
            tasks = [pool.submit(loader, at) for at in times]
            layers = []
            for at, task in zip(times, tasks):
                try:
                    layers.append(task.result())
                except (OSError, ValueError) as error:
                    failures.append({"issue": issue.isoformat(), "scan": at.isoformat(), "error": str(error)})
                    break
            if len(layers) != len(times):
                for task in tasks:
                    task.cancel()
                continue
            completed.append(issue.isoformat())
            for layer, grids in zip(("echo", "core"), zip(*layers)):
                observations = np.array([ndimage.maximum_filter(grid, size=3)[y, x] for grid in grids[issue_index:]])
                observed = first_arrivals(observations, districts, cadence)
                eligible = sorted(set(districts)-set(districts[observations[0]]))
                for name, predict in predictors.items():
                    options = layer_options[name] if layer == "core" else {}
                    forecasts, _, _ = predict(grids[:issue_index+1], history, points, districts, km, lag, **options)
                    for band, bounds in BANDS.items():
                        score(forecasts, observed, eligible, bounds, lag, *accum[name, layer, band])
    return {"region": region, "scan_age_minutes": lag, "complete": completed, "incomplete": failures,
            "scores": {name: {layer: {band: summarize(*accum[name, layer, band]) for band in BANDS}
                              for layer in ("echo", "core")} for name in predictors}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("start", type=datetime.fromisoformat, nargs="+", help="Scan times in HKT")
    parser.add_argument("--cases", type=int, default=4, help="Number of scans to replay per start")
    parser.add_argument("--step", type=int, default=180, help="Minutes between replays")
    parser.add_argument("--lag", type=int, default=0, help="Minutes from scan to issuance")
    parser.add_argument("--region", choices=("shenzhen", "prd"), default="shenzhen")
    parser.add_argument("--source", choices=("nmc", "hko", "hko-map", "hkust"), default="nmc")
    parser.add_argument("--frames-dir", type=Path, help="Directory of YYYYMMDDHHMM.png files in HKT (HKO also needs box.json)")
    parser.add_argument("--baseline", type=Path, help="Path to a previous radar_nowcast.py")
    args = parser.parse_args()
    if args.cases < 1 or args.step < 6 or args.step % 6 or not 0 <= args.lag <= 24:
        parser.error("Use positive case/step values on a six-minute grid and a lag of 0–24 minutes")
    starts = [at.astimezone(radar.HKT) if at.tzinfo else at.replace(tzinfo=radar.HKT) for at in args.start]
    if any(at.minute % 6 or at.second or at.microsecond for at in starts):
        parser.error("Start times must be exact six-minute HKT scan times")
    issues = sorted({at + timedelta(minutes=i*args.step) for at in starts for i in range(args.cases)})
    if args.source == "hkust" and (not args.frames_dir or args.step % 12 or any(at.minute % 12 for at in starts)):
        parser.error("HKUST needs local archive frames and exact 12-minute time steps")
    if args.source == "hko-map" and not args.frames_dir:
        parser.error("HKO event animation frames must be saved in --frames-dir")
    if args.source != "hko":
        box = PRD_BOX
    elif args.frames_dir:
        box = json.loads((args.frames_dir / "box.json").read_text())
    else:
        box = radar.frames_from_index(radar.fetch(radar.INDEX))[-1][2]
    predictors = {"current": radar.predict}
    if args.baseline:
        spec = spec_from_file_location("auto_update.utils.verification_baseline", args.baseline)
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        predictors["baseline"] = module.predict

    @lru_cache(maxsize=48)
    def load(at):
        if args.source == "hko":
            return radar.decode_layers(frame_bytes(at, args.frames_dir))
        if args.source == "hkust":
            return decode_hkust(frame_bytes(at, args.frames_dir))
        if args.source == "hko-map":
            return decode_hko_map(frame_bytes(at, args.frames_dir))
        if args.frames_dir:
            data = frame_bytes(at, args.frames_dir)
        else:
            utc = at.astimezone(timezone.utc)
            endpoint = "https://eia-data.com/wp-json/api/get?url=%2Fradar%2Fframe&is_image=1&product=ASCN&time="
            data = radar.fetch(endpoint + utc.strftime("%Y%m%d%H%M"))
        return south.decode_layers(data, archived=True, core_colors=south.RED_PALETTE)

    projection = {"project": south.target_pixels, "km": south.KM_PIXEL} if args.source == "nmc" else {}
    if args.source == "hkust":
        projection = {"project": hkust_pixels, "km": 256/240, "cadence": 12}
    if args.source == "hko-map":
        projection = {"project": hko_map_pixels, "km": HKO_MAP_KM_PIXEL}
    result = evaluate(issues, box, load, predictors, args.lag, args.region, **projection)
    result["source"] = args.source
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["complete"] else 1


if __name__ == "__main__":
    sys.exit(main())
