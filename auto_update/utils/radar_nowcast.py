"""Object-based advection of georeferenced HKO 256 km radar echoes."""
import io
import json
import math
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import urlopen

import numpy as np
from PIL import Image
from scipy import ndimage, signal

BASE = "https://www.hko.gov.hk/wxinfo/radars/R4_GIS_rad_256/"
INDEX = BASE + "R4_GIS_server_Radar_256.kml"
HKT = timezone(timedelta(hours=8))
TARGETS = Path(__file__).resolve().parents[2] / "assets/data/vacation-warning-stations.json"
SIZE = 475


def fetch(url):
    with urlopen(url, timeout=15) as response:
        data = response.read(4_000_001)
    if len(data) > 4_000_000:
        raise ValueError("Radar resource too large")
    return data


def frames_from_index(data):
    frames = {}
    for node in ET.fromstring(data).findall(".//{*}GroundOverlay"):
        href = node.findtext("{*}Icon/{*}href", "")
        match = re.fullmatch(r"(\d{12})\d{2}_rad_256\.png", href)
        if not match:
            continue
        # HKO labels and filenames use local time even when KML 'when' ends in Z.
        at = datetime.strptime(match[1], "%Y%m%d%H%M").replace(tzinfo=HKT)
        box = tuple(float(node.findtext("{*}LatLonBox/{*}" + k)) for k in ("west", "south", "east", "north"))
        w, s, e, n = box
        if not (w < 113.7 < 114.7 < e and s < 22.4 < 22.9 < n and 4 < e-w < 6 and 4 < n-s < 6):
            raise ValueError("Unexpected radar bounds")
        frames[at] = (at, BASE + href, box)
    return sorted(frames.values())


def decode_layers(data):
    with Image.open(io.BytesIO(data)) as img:
        if img.size != (1900, 1900) or img.format != "PNG" or "transparency" not in img.info:
            raise ValueError("Unrecognised radar grid")
        rgba = np.asarray(img.convert("RGBA"))
        # Opaque chromatic pixels on the standalone GIS echo layer. Transparent
        # background and monochrome marks have no precipitation information.
        rgb = rgba[:, :, :3]
        echo = (rgba[:, :, 3] > 128) & (np.ptp(rgb, axis=2) > 32)
        # Warm-colour bins of the HKO rainfall-rate legend. Keep the proxy
        # categorical: GIS colours do not directly measure hail or surface gusts.
        r, g, b = rgb.transpose(2, 0, 1)
        core = echo & (r >= 200) & ((b < 80) | ((b >= 180) & (g < 80)))
        layers = []
        for layer in (echo, core):
            coverage = layer.reshape(SIZE, 4, SIZE, 4).mean(axis=(1, 3))
            layers.append(ndimage.gaussian_filter(coverage, 1) >= 0.32)
    return layers


def decode(data):
    return decode_layers(data)[0]


def target_grid(box):
    w, s, e, n = box
    points = json.loads(TARGETS.read_text())["stations"]
    xy = np.array([[(p["lon"]-w)/(e-w)*SIZE-.5, (n-p["lat"])/(n-s)*SIZE-.5] for p in points])
    return xy, np.array([p["district"] for p in points])


def motion(mask, top, left, previous, minutes, km_pixel):
    """Find the shift with the best Dice overlap, allowing shape changes."""
    radius = math.ceil(100 / 60 * minutes / km_pixel)
    h, w = mask.shape
    y0, x0 = max(0, top-radius), max(0, left-radius)
    search = previous[y0:top+h+radius, x0:left+w+radius].astype(float)
    area = signal.fftconvolve(search, np.ones(mask.shape), mode="valid")
    overlap = signal.fftconvolve(search, mask[::-1, ::-1], mode="valid")
    score = 2 * overlap / (mask.sum() + area)
    y, x = np.unravel_index(score.argmax(), score.shape)
    d = np.array([left-x0-x, top-y0-y])
    if score[y, x] < .58 or np.linalg.norm(d)*km_pixel*60/minutes > 100:
        return None
    return d / minutes


def echo_objects(grid):
    labels, _ = ndimage.label(grid, structure=np.ones((3, 3)))
    for label, slices in enumerate(ndimage.find_objects(labels), 1):
        yy, xx = slices
        mask = labels[slices] == label
        yield yy.start, xx.start, mask, "整片回波"
        # Broad curved bands can move differently at their two ends. Match
        # overlapping edge patches as well as the entire connected component.
        if max(mask.shape) < 48 or mask.sum() < 140:
            continue
        for y in range(0, mask.shape[0], 24):
            for x in range(0, mask.shape[1], 24):
                tile = mask[y:y+36, x:x+36]
                if tile.size >= 120 and .12 <= tile.mean() <= .82:
                    yield yy.start+y, xx.start+x, tile, "雨带局部"


def rotation_rate(vectors, minutes):
    # Reconstruct velocities in three successive 12-minute intervals.
    if minutes != [36, 24, 12]:
        return 0.
    a, b, c = vectors
    intervals = np.array([3*a-2*b, 2*b-c, c])
    speeds = np.linalg.norm(intervals, axis=1)
    if min(speeds) < .12 or max(speeds) > 1.4*min(speeds):
        return 0.
    turns = np.diff(np.unwrap(np.arctan2(intervals[:, 1], intervals[:, 0])))
    if turns.prod() <= 0 or min(abs(turns)) < .045 or max(abs(turns)) > .36 or abs(turns[0]-turns[1]) > .12:
        return 0.
    return float(turns.mean()/12)


def displacement(times, vector, turn):
    if not turn:
        return times[:, None]*vector
    # Integrate the turning velocity for at most 36 minutes, then continue
    # along its tangent; indefinite circular orbits would overfit four scans.
    theta = np.minimum(times, 36)*turn
    vx, vy = vector
    sine, cosine = np.sin(theta), np.cos(theta)
    arc = np.column_stack((vx*sine+vy*(cosine-1), vx*(1-cosine)+vy*sine))/turn
    tangent = np.column_stack((vx*cosine-vy*sine, vx*sine+vy*cosine))
    return arc + np.maximum(times-36, 0)[:, None]*tangent


def contact_history(grids, points, districts):
    x, y = np.rint(points).astype(int).T
    scans = np.array([ndimage.maximum_filter(g, size=3)[y, x] for g in grids])
    patterns = {}
    for d in set(districts):
        series = scans[:, districts == d]
        if series.all(axis=0).any():
            patterns[d] = "持续覆盖"
        elif len(series) >= 7 and ((series[0] & series[1]) & ~(series[2] | series[3]) &
                                   (series[-2] & series[-1])).any():
            patterns[d] = "回波再次覆盖"
        elif series[-1].any():
            patterns[d] = "当前有回波"
    return patterns


def predict(grids, minutes, points, districts, km_pixel, age, diagnostics=None):
    history = dict(zip(minutes, grids[:-1]))
    current = ndimage.maximum_filter(grids[-1], size=3)
    px, py = np.rint(points).astype(int).T
    wet = set(districts[current[py, px]])
    arrivals = {}
    tracks = 0
    for top, left, mask, kind in echo_objects(grids[-1]):
        if mask.sum() * km_pixel**2 < 20:
            continue
        lags = [36, 24, 12]
        vectors = [motion(mask, top, left, history[m], m, km_pixel) for m in lags]
        horizon = 120
        if any(v is None for v in vectors):
            if 6 not in history or vectors[-1] is None:
                continue
            recent = motion(mask, top, left, history[6], 6, km_pixel)
            if recent is None:
                continue
            lags, vectors, horizon, kind = [12, 6], [vectors[-1], recent], 30, "短时发展回波"
        turn = rotation_rate(vectors, lags)
        velocity = vectors[-1] if turn else np.median(vectors, axis=0)
        speed = np.linalg.norm(velocity)
        if speed*km_pixel*60 < 8 or (not turn and max(np.linalg.norm(v-velocity) for v in vectors) > .22*speed + .025):
            continue
        tracks += 1
        if turn:
            kind = "转向回波"
        if diagnostics is not None:
            counts = diagnostics.setdefault("track_types", {})
            counts[kind] = counts.get(kind, 0)+1
            cy, cx = ndimage.center_of_mass(mask)
            diagnostics.setdefault("vectors", []).append({
                "x": round(left+cx+.5, 2), "y": round(top+cy+.5, 2),
                "vx": round(float(velocity[0]), 4), "vy": round(float(velocity[1]), 4),
                "type": kind, "speed": round(speed*km_pixel*60, 1)})
        # Trace each target backwards into the latest echo footprint. Require
        # hits on multiple consecutive steps and agreement under motion perturbations.
        times = np.arange(0, horizon+1, 3)
        scenarios = [velocity, *vectors, .85*velocity, 1.15*velocity]
        if turn:
            scenarios = [velocity*k for k in (.85, 1., 1.15) for _ in range(3)]
        district_hits = {d: [] for d in set(districts)-wet}
        for i, v in enumerate(scenarios):
            path = displacement(times, v, turn*(.6, 1., 1.4)[i%3])
            paths = points[None, :, :] - path[:, None, :]
            x, y = np.rint(paths).astype(int).transpose(2, 0, 1)
            x -= left
            y -= top
            inside = (x >= 0) & (y >= 0) & (x < mask.shape[1]) & (y < mask.shape[0])
            hit = inside & mask[y.clip(0, mask.shape[0]-1), x.clip(0, mask.shape[1]-1)]
            for district, hits in district_hits.items():
                contact = hit[:, districts == district].any(axis=1)
                starts = np.flatnonzero(contact[:-1] & contact[1:])
                if len(starts):
                    hits.append(times[starts[0]])
        for district, hits in district_hits.items():
            if len(hits) < len(scenarios)-1:
                continue
            low, high = min(hits)-age, max(hits)-age
            if low < 1 or high-low > 36:
                continue
            candidate = (math.floor(low), math.ceil(high), round(speed*km_pixel*60))
            if district not in arrivals or candidate < arrivals[district]:
                if diagnostics is not None:
                    diagnostics.setdefault("arrival_basis", {})[district] = kind
                arrivals[district] = candidate
    return arrivals, tracks, sorted(wet)


def run(now):
    entries = frames_from_index(fetch(INDEX))
    if not entries:
        raise ValueError("Radar index empty")
    at, url, box = entries[-1]
    age = (now-at).total_seconds()/60
    if not 0 <= age <= 15:
        raise ValueError("Radar sequence stale or future dated")
    by_time = {t: (u, b) for t, u, b in entries}
    minutes = [36, 30, 24, 18, 12, 6]
    selected = [by_time[at-timedelta(minutes=m)] for m in [*minutes, 0]]
    if any(b != box for _, b in selected):
        raise ValueError("Radar grid changed")
    with ThreadPoolExecutor(max_workers=3) as pool:
        images = list(pool.map(fetch, [u for u, _ in selected]))
    points, districts = target_grid(box)
    km_pixel = (box[3]-box[1])*111.2/SIZE
    grids, cores = zip(*(decode_layers(img) for img in images))
    details = {"coverage": contact_history(grids, points, districts)}
    arrivals, tracks, wet = predict(grids, minutes, points, districts, km_pixel, age, details)
    core_details = {}
    core_arrivals, _, core_wet = predict(cores, minutes, points, districts, km_pixel, age, core_details)
    details.update(core_vectors=core_details.get("vectors", []), grid_size=SIZE, km_pixel=km_pixel, bounds=box)
    details.update(core_arrivals=core_arrivals, core_wet=core_wet)
    return {**details, "image": url, "observed_at": at.isoformat(), "source_url": INDEX,
            "districts": sorted(set(districts)), "frame_count": len(selected), "tracks": tracks, "wet_districts": wet}, arrivals


def update_verification(previous, result, district_names):
    """One non-overlapping prospective case. Count only adequately sampled windows."""
    history = previous.get("verification", {})
    totals = {key: history.get(key, 0) for key in
              ("cases", "incomplete", "hits", "false_alarms", "misses", "correct_negatives", "absolute_error_minutes")}
    radar = result.get("radar") or {}
    pending = history.get("pending")
    if not radar.get("observed_at"):
        if pending:
            totals["incomplete"] += 1
        return totals
    scan = int(datetime.fromisoformat(radar["observed_at"]).timestamp())
    issued = int(datetime.fromisoformat(result["generated_at"]).timestamp())
    wet = set(radar["wet_districts"])
    if pending:
        pending = dict(pending)
        delta = scan - pending["last_scan"]
        elapsed = (scan-pending["issue"])/60
        if delta <= 0:
            return dict(totals, pending=pending)
        if delta > 18*60:
            totals["incomplete"] += 1
        else:
            first = dict(pending["arrived"])
            for d in wet.intersection(pending["last_wet"], pending["districts"]):
                onset = (pending["last_scan"]-pending["issue"])/60
                if onset >= 0:
                    first.setdefault(d, round(onset))
            pending.update(arrived=first, last_scan=scan, last_wet=sorted(wet))
            if elapsed <= 120:
                return dict(totals, pending=pending)
            # Allow one more scan to confirm an onset at the end of the window.
            if not pending.get("past_end"):
                pending["past_end"] = True
                return dict(totals, pending=pending)
            totals["cases"] += 1
            for d in pending["districts"]:
                expected = pending["forecast"].get(d)
                actual = first.get(d)
                observed = actual is not None and 60 <= actual <= 120
                if expected is not None and observed:
                    totals["hits"] += 1
                    totals["absolute_error_minutes"] += abs(expected-actual)
                elif expected is not None:
                    totals["false_alarms"] += 1
                elif observed:
                    totals["misses"] += 1
                else:
                    totals["correct_negatives"] += 1
    totals["pending"] = dict(issue=issued, last_scan=scan, last_wet=sorted(wet),
                             districts=sorted(set(district_names)-wet), arrived={},
                             forecast={d: round((v[0]+v[1])/2) for d, v in result.get("arrivals", {}).items()
                                       if v[0] >= 60})
    return totals
