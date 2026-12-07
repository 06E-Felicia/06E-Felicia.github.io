"""Track and extrapolate South China composite radar echoes."""
import io
import json
import math
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import urlopen

from . import south_china_radar as south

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


def motion_scores(mask, top, left, previous, minutes, km_pixel):
    """Return Dice scores in the physical displacement search window."""
    radius = math.ceil(100 / 60 * minutes / km_pixel)
    h, w = mask.shape
    y0, x0 = max(0, top-radius), max(0, left-radius)
    search = previous[y0:top+h+radius, x0:left+w+radius].astype(float)
    area = signal.fftconvolve(search, np.ones(mask.shape), mode="valid")
    overlap = signal.fftconvolve(search, mask[::-1, ::-1], mode="valid")
    score = 2 * overlap / (mask.sum() + area)
    return score, np.array([left-x0, top-y0])


def motion(mask, top, left, previous, minutes, km_pixel):
    scores, origin = motion_scores(mask, top, left, previous, minutes, km_pixel)
    y, x = np.unravel_index(scores.argmax(), scores.shape)
    shift = origin - [x, y]
    if scores[y, x] < .58 or np.linalg.norm(shift)*km_pixel*60/minutes > 100:
        return None
    return shift / minutes


def coherent_motion(mask, top, left, history, km_pixel):
    """Fit one velocity to several full score surfaces, not their separate peaks."""
    # Candidate velocities have integer displacements at 24 minutes, with
    # sub-pixel interpolation in the score surfaces for each independent lag.
    lags = [m for m in (6, 12, 18, 24, 30, 36) if m in history]
    if len(lags) < 3:
        return None
    radius = math.ceil(100 / 60 * 24 / km_pixel)
    dy, dx = np.mgrid[-radius:radius+1, -radius:radius+1]
    velocity = np.array([dx, dy]) / 24
    speeds = np.linalg.norm(velocity, axis=0)*km_pixel*60
    fields = []
    for minutes in lags:
        scores, origin = motion_scores(mask, top, left, history[minutes], minutes, km_pixel)
        px, py = origin[:, None, None] - velocity*minutes
        fields.append(ndimage.map_coordinates(scores, [py, px], order=1, prefilter=False))
    fields = np.array(fields)
    # An older deformation can lower overlap. Require both recent agreement
    # and persistence to at least 24 minutes, plus a gain over zero displacement.
    objective = fields.mean(axis=0)
    feasible = ((fields[lags.index(12)] >= .57)
                & (np.median(fields, axis=0) >= .53)
                & (np.max(fields[np.array(lags) >= 24], axis=0) >= .51)
                & (speeds >= 8) & (speeds <= 100))
    best = np.unravel_index(np.where(feasible, objective, -1).argmax(), objective.shape)
    if not feasible[best] or objective[best] < objective[radius, radius]+ .06:
        return None
    return velocity[:, best[0], best[1]], float(objective[best])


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
        if len(series) >= 4 and series.all(axis=0).any():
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
    dry_indices = {d: np.flatnonzero(districts == d) for d in sorted(set(districts)-wet)}
    sample_times = np.arange(0, 124, 3)
    for top, left, mask, kind in echo_objects(grids[-1]):
        area = mask.sum() * km_pixel**2
        if area < 12:
            continue
        lags = [36, 24, 12]
        vectors = [motion(mask, top, left, history[m], m, km_pixel) for m in lags]
        turn = rotation_rate(vectors, lags) if all(v is not None for v in vectors) else 0.
        fitted = False
        horizon = 120
        velocity = None
        if all(v is not None for v in vectors):
            estimate = vectors[-1] if turn else np.median(vectors, axis=0)
            if turn or max(np.linalg.norm(v-estimate) for v in vectors) <= .22*np.linalg.norm(estimate) + .025:
                velocity = estimate
        if velocity is None:
            fit = coherent_motion(mask, top, left, history, km_pixel)
            if fit is not None:
                velocity, quality = fit
                fitted = True
                if quality < .59 or area < 28:
                    horizon = 60
        if velocity is None:
            if 6 not in history or vectors[-1] is None:
                continue
            recent = motion(mask, top, left, history[6], 6, km_pixel)
            if recent is None:
                continue
            vectors, horizon, kind = [vectors[-1], recent], 30, "短时发展回波"
            velocity = np.median(vectors, axis=0)
            if np.linalg.norm(recent-vectors[0]) > .44*np.linalg.norm(velocity)+.05:
                continue
        speed = np.linalg.norm(velocity)
        if speed*km_pixel*60 < 8:
            continue
        if area < 20 and not fitted:
            horizon = min(horizon, 30)
        tracks += 1
        if turn:
            kind = "转向回波"
        elif fitted:
            kind = "多时次匹配回波"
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
        times = sample_times[sample_times <= horizon]
        if fitted:
            # Joint fit has a single best speed. Test sensitivity to both
            # speed and heading instead of counting that solution repeatedly.
            vx, vy = velocity
            lateral = np.array([-vy, vx])
            scenarios = [velocity, .85*velocity, 1.15*velocity,
                         velocity+.12*lateral, velocity-.12*lateral]
        else:
            scenarios = [velocity, *vectors, .85*velocity, 1.15*velocity]
        if turn:
            scenarios = [velocity*k for k in (.85, 1., 1.15) for _ in range(3)]
        district_hits = {d: [] for d in dry_indices}
        for i, v in enumerate(scenarios):
            path = displacement(times, v, turn*(.6, 1., 1.4)[i%3])
            paths = points[None, :, :] - path[:, None, :]
            x, y = np.rint(paths).astype(int).transpose(2, 0, 1)
            x -= left
            y -= top
            inside = (x >= 0) & (y >= 0) & (x < mask.shape[1]) & (y < mask.shape[0])
            hit = inside & mask[y.clip(0, mask.shape[0]-1), x.clip(0, mask.shape[1]-1)]
            persistent = hit[:-1] & hit[1:]
            first = np.where(persistent.any(axis=0), persistent.argmax(axis=0), len(times))
            for district, idx in dry_indices.items():
                onset = first[idx].min()
                if onset < len(times):
                    district_hits[district].append(times[onset])
        for district, hits in district_hits.items():
            if len(hits) < len(scenarios)-1:
                continue
            low, high = min(hits)-age, max(hits)-age
            if low < 1 or high-low > 36:
                continue
            if fitted and low >= 60 and (len(hits) < len(scenarios) or high-low > 24):
                continue
            candidate = (math.floor(low), math.ceil(high), round(speed*km_pixel*60))
            if district not in arrivals or candidate < arrivals[district]:
                if diagnostics is not None:
                    diagnostics.setdefault("arrival_basis", {})[district] = kind
                arrivals[district] = candidate
    return arrivals, tracks, sorted(wet)


def run(now):
    entries = south.frames_from_page(fetch(south.INDEX))
    if not entries:
        raise ValueError("ASCN radar index empty")
    at = max(entries)
    age = (now-at).total_seconds()/60
    if not 0 <= age <= 24:
        raise ValueError("Radar sequence stale or future dated")
    times = {m: at-timedelta(minutes=m) for m in (36, 30, 24, 18, 12, 6, 0)}
    if any(times[m] not in entries for m in (36, 24, 12)):
        raise ValueError("Incomplete ASCN radar history")
    minutes = [m for m in times if m and times[m] in entries]
    selected = [entries[times[m]] for m in [*minutes, 0]]
    with ThreadPoolExecutor(max_workers=4) as pool:
        images = list(pool.map(fetch, selected))
    stations = json.loads(TARGETS.read_text())["stations"]
    points = south.target_pixels([(s["lon"], s["lat"]) for s in stations])
    districts = np.array([s["district"] for s in stations])
    grids, cores = zip(*(south.decode_layers(img) for img in images))
    details = {"coverage": contact_history(grids, points, districts)}
    arrivals, tracks, wet = predict(grids, minutes, points, districts, south.KM_PIXEL, age, details)
    core_details = {}
    core_arrivals, _, core_wet = predict(cores, minutes, points, districts, south.KM_PIXEL, age, core_details)
    details["core_vectors"] = core_details.get("vectors", [])
    for key in ("vectors", "core_vectors"):
        for track in details.get(key, []):
            track["x"] += south.CROP[0]
            track["y"] += south.CROP[1]
    return {**details, "product": "ASCN", "image": entries[at], "observed_at": at.astimezone(HKT).isoformat(),
            "source_url": south.INDEX, "image_size": [south.IMAGE_WIDTH, south.IMAGE_HEIGHT],
            "valid_until": (at+timedelta(minutes=30)).astimezone(HKT).isoformat(),
            "km_pixel": south.KM_PIXEL, "core_arrivals": core_arrivals, "core_wet": core_wet,
            "districts": sorted(set(districts)), "frame_count": len(selected), "tracks": tracks,
            "wet_districts": wet}, arrivals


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
