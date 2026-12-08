"""Track and extrapolate South China composite radar echoes."""
import io
import json
import math
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from itertools import chain
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

from . import south_china_radar as south
from .radar_overlay import layout

import numpy as np
from PIL import Image
from scipy import ndimage, signal, spatial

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
    peak = scores.max()
    if peak < .58:
        return None
    # A growing cell or long straight band can have multiple nearly equal
    # peaks. Avoid inventing movement along a direction with weak evidence.
    y, x = np.nonzero(scores >= max(.58, peak-.005))
    shifts = origin - np.column_stack((x, y))
    shift = shifts[np.argmin(np.sum(shifts**2, axis=1))]
    if np.linalg.norm(shift)*km_pixel*60/minutes > 100:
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


def split_echo_sections(pixels, km_pixel):
    """Separate large branches across resolved gaps while retaining compact systems."""
    if len(pixels) < 2:
        yield pixels
        return
    centered = pixels - pixels.mean(axis=0)
    _, spread, directions = np.linalg.svd(centered, full_matrices=False)
    main, across = directions
    if np.ptp(centered @ main)*km_pixel < 65:
        yield pixels
        return
    top, left, mask = section_mask(pixels)
    components, count = ndimage.label(mask, structure=np.ones((3, 3)))
    if count == 1:
        yield pixels
        return
    x, y = pixels.T
    membership = components[y-top, x-left]
    component_sizes = np.bincount(membership)
    candidates = [across, main, np.array([1., 0.]), np.array([0., 1.])]
    # The combined principal axis can be skewed by two adjacent slanted bands.
    for identifier in component_sizes.argsort()[-3:]:
        if component_sizes[identifier]*km_pixel**2 < 24:
            continue
        branch = pixels[membership == identifier]
        if len(branch) >= 2:
            _, _, axes = np.linalg.svd(branch-branch.mean(axis=0), full_matrices=False)
            candidates.append(axes[1])
    best = None
    min_pixels = math.ceil(12/km_pixel**2)
    linear = spread[0] >= 2.8*max(spread[1], 1)
    for direction in candidates:
        projection = centered @ direction
        order = np.argsort(projection)
        gaps = (np.diff(projection[order]) - abs(direction).sum()) * km_pixel
        gaps[:min_pixels-1] = 0
        if min_pixels > 1:
            gaps[-(min_pixels-1):] = 0
        cut = int(gaps.argmax())
        # Retain the usual breaks along one straight squall line.
        minimum = 15 if linear and abs(direction @ main) > .75 else 10
        if gaps[cut] >= minimum and (best is None or gaps[cut] > best[0]):
            best = gaps[cut], order[:cut+1], order[cut+1:]
    if best is None:
        yield pixels
    else:
        for indices in best[1:]:
            yield from split_echo_sections(pixels[indices], km_pixel)


def section_mask(points):
    left, top = map(int, points.min(axis=0))
    width, height = map(int, points.max(axis=0) + 1 - (left, top))
    mask = np.zeros((height, width), dtype=bool)
    mask[points[:, 1]-top, points[:, 0]-left] = True
    return top, left, mask


def echo_systems(grid, km_pixel, *, split=True):
    """Associate cells separated by no more than about 20 km of clear air."""
    if not grid.any():
        return np.zeros(grid.shape, dtype=np.int32), {}
    neighborhood = ndimage.distance_transform_edt(~grid) <= 10 / km_pixel
    associated, latest_identifier = ndimage.label(neighborhood, structure=np.ones((3, 3)))
    labels = np.where(grid, associated, 0)
    systems = {}
    for identifier, box in enumerate(ndimage.find_objects(labels), 1):
        if box is None:
            continue
        rows, columns = box
        mask = labels[box] == identifier
        if mask.sum() * km_pixel**2 < 12:
            continue
        y, x = np.nonzero(mask)
        pixels = np.column_stack((x+columns.start, y+rows.start))
        sections = split_echo_sections(pixels, km_pixel) if split else (pixels,)
        for section, points in enumerate(sections):
            x, y = points.T
            top, left, local = section_mask(points)
            if section:
                latest_identifier += 1
                labels[y, x] = latest_identifier
            else:
                labels[y, x] = identifier
            _, cells = ndimage.label(local, structure=np.ones((3, 3)))
            centered = points - points.mean(axis=0)
            variance = np.linalg.svd(centered, compute_uv=False)
            is_line = (len(variance)>1 and max(local.shape)*km_pixel >= 55
                       and variance[0] >= 2.8*max(variance[1], 1))
            if is_line or cells > 1:
                kind = "线状回波系统" if is_line else "多单体回波"
                systems[labels[y[0], x[0]]] = (top, left, local, kind, cells)
    return labels, systems


def oriented_box(top, left, mask, pad=2):
    """The minimum-area rectangle containing the occupied radar pixels."""
    rows = np.flatnonzero(mask.any(axis=1))
    active = mask[rows]
    west = active.argmax(axis=1) + left
    east = mask.shape[1] - active[:, ::-1].argmax(axis=1) + left
    y = rows + top
    corners = np.column_stack((np.r_[west, east, east, west], np.r_[y, y, y+1, y+1]))
    hull = corners[spatial.ConvexHull(corners).vertices]
    edges = np.roll(hull, -1, axis=0) - hull
    angles = np.unique(np.round(np.arctan2(edges[:, 1], edges[:, 0]) % (math.pi/2), 10))
    best = None
    for angle in angles:
        c, s = math.cos(angle), math.sin(angle)
        axes = np.array([[c, -s], [s, c]])
        aligned = hull @ axes
        x1, y1 = aligned.min(axis=0) - pad
        x2, y2 = aligned.max(axis=0) + pad
        area = (x2-x1)*(y2-y1)
        if best is None or area < best[0]:
            outline = np.array([[x1,y1], [x2,y1], [x2,y2], [x1,y2]]) @ axes.T
            best = area, outline
    return best


def outline_sections(top, left, mask, km_pixel, depth=0):
    """Keep the displayed envelopes local, including dense continuous bands."""
    area, outline = oriented_box(top, left, mask)
    axes = outline[1:3]-outline[:2]
    sides = np.linalg.norm(axes, axis=1)
    span = max(sides)*km_pixel
    oversized = span > 120 or area*km_pixel**2 > 7200
    y, x = np.nonzero(mask)
    points = np.column_stack((x+left, y+top))
    if depth >= 5 or (not oversized and (span < 85 or len(points) > .58*area)):
        yield top, left, mask, outline
        return
    best = None
    minimum = max(math.ceil(12/km_pixel**2), math.ceil(.20*len(points))) if not oversized else math.ceil(12/km_pixel**2)
    for axis in axes/sides[:, None]:
        projected = points @ axis
        cuts = np.quantile(projected, [.30, .40, .50, .60, .70])
        if oversized:
            cuts = np.r_[cuts, projected.min()+np.ptp(projected)*np.array([.25,.4,.5,.6,.75])]
        for cut in np.unique(cuts):
            first = projected <= cut
            if min(first.sum(), (~first).sum()) < minimum:
                continue
            pieces = [section_mask(points[side]) for side in (first, ~first)]
            boxes = [oriented_box(*piece) for piece in pieces]
            combined = sum(piece_area for piece_area, _ in boxes)
            if not oversized and combined >= .80*area:
                continue
            child_span = max(np.linalg.norm(np.roll(box, -1, axis=0)-box, axis=1).max() for _, box in boxes)*km_pixel
            child_area = max(piece_area for piece_area, _ in boxes)*km_pixel**2
            overflow = max(child_span/120, child_area/7200)
            across_cut = np.mean(abs(projected-cut) <= 2/km_pixel)
            score = combined/area + .8*across_cut + 2*max(0., overflow-1) if oversized else combined/area
            if best is None or score < best[0]:
                best = score, pieces
    if best is None:
        yield top, left, mask, outline
    else:
        for piece in best[1]:
            yield from outline_sections(*piece, km_pixel, depth+1)


def leading_edge_motion(top, left, mask, history, km_pixel):
    """Identify sustained expansion at a rainband end, separately from cell advection."""
    y, x = np.nonzero(mask)
    points = np.column_stack((x+left, y+top))
    center = points.mean(axis=0)
    _, spread, axes = np.linalg.svd(points-center, full_matrices=False)
    axis, across = axes
    along, cross = ((points-center) @ axes.T).T
    if np.ptp(along)*km_pixel < 65 or spread[0] < 2.8*max(spread[1], 1):
        return None
    radius = max(abs(along)) + 46/km_pixel
    x1, y1 = np.maximum(0, np.floor(center-radius).astype(int))
    x2, y2 = np.minimum(history[0].shape[::-1], np.ceil(center+radius).astype(int)+1)
    lags = sorted((lag for lag in history if lag <= 24), reverse=True)
    if len(lags) < 4 or lags[0] < 18:
        return None
    ends = []
    tip_positions = []
    # Measure occupied bins within a corridor around the latest band.
    lateral_limit = np.quantile(abs(cross), .93) + 6/km_pixel
    bin_width = 3/km_pixel
    minimum = max(2, math.ceil(4/km_pixel**2))
    for lag in lags:
        local = history[lag][y1:y2, x1:x2]
        yy, xx = np.nonzero(local)
        pixels = np.column_stack((xx+x1, yy+y1))
        u, v = ((pixels-center) @ axes.T).T
        in_corridor = (abs(v) <= lateral_limit) & (u >= along.min()-36/km_pixel) & (u <= along.max()+36/km_pixel)
        if not in_corridor.any():
            return None
        u, v = u[in_corridor], v[in_corridor]
        bins = np.floor(u/bin_width).astype(int)
        occupied, counts = np.unique(bins, return_counts=True)
        occupied = occupied[counts >= minimum]
        if not len(occupied):
            return None
        runs = np.split(occupied, np.flatnonzero(np.diff(occupied)>2)+1)
        run = max(runs, key=lambda part: np.count_nonzero((part*bin_width >= along.min()) & (part*bin_width <= along.max())))
        if len(run)*3 < 36:
            return None
        near, far = run[0]*bin_width, (run[-1]+1)*bin_width
        ends.append([near, far])
        tip_positions.append([np.median(v[(u >= near) & (u < near+2*bin_width)]),
                              np.median(v[(u >= far-2*bin_width) & (u < far)])])
    times = -np.asarray(lags)
    positions = np.asarray(ends)
    advance = (positions[-1]-positions[0])*[-1, 1]
    candidates = []
    for side, sign in enumerate((-1, 1)):
        steps = np.diff(positions[:, side])*sign
        if (advance[side]*km_pixel < 8 or advance[side] + advance[1-side] < .38*advance[side]
                or (steps < -bin_width).any() or np.count_nonzero(steps > 0) < 2):
            continue
        tip_cross = np.asarray(tip_positions)[:, side]
        longitudinal_fit = np.polyfit(times, positions[:, side], 1)
        lateral_fit = np.polyfit(times, tip_cross, 1)
        longitudinal, lateral = longitudinal_fit[0], lateral_fit[0]
        along_error = abs(positions[:, side] - np.polyval(longitudinal_fit, times))
        lateral_error = abs(tip_cross - np.polyval(lateral_fit, times))
        rate = np.hypot(longitudinal, lateral)*km_pixel*60
        if (longitudinal*sign <= 0 or abs(lateral) > .65*abs(longitudinal) or not 12 <= rate <= 95
                or along_error.max() > bin_width or lateral_error.max()*km_pixel > 6
                or sum(steps[-2:]) < bin_width):
            continue
        tip = center + positions[-1, side]*axis + tip_cross[-1]*across
        candidates.append((advance[side], longitudinal*axis+lateral*across, tip))
    if candidates:
        _, vector, tip = max(candidates, key=lambda item: item[0])
        return vector, tip


def verified_motion(top, left, mask, history, km_pixel):
    """Require mostly agreeing recent and older matches on this exact footprint."""
    observations = [(lag, motion(mask, top, left, grid, lag, km_pixel))
                    for lag, grid in sorted(history.items()) if lag]
    observations = [(lag, vector) for lag, vector in observations
                    if vector is not None and np.linalg.norm(vector)*km_pixel*60 >= 8]
    if len(observations) < 3:
        return None
    lags = np.array([lag for lag, _ in observations])
    vectors = np.array([vector for _, vector in observations])
    # Each candidate is tested against independently matched scans. A fast
    # peak or a reverse match with insufficient support cannot win on its own.
    differences = np.linalg.norm(vectors[:, None]-vectors[None, :], axis=2)*km_pixel*60
    tolerances = 9 + .16*np.linalg.norm(vectors, axis=1)*km_pixel*60
    agreement = differences <= tolerances[:, None]
    eligible = (agreement.sum(axis=1) >= max(3, math.ceil(.60*len(vectors))))
    required_recent = min(2, sum(0 < lag <= 18 for lag in history))
    eligible &= ((agreement[:, lags <= 18].sum(axis=1) >= required_recent)
                 & agreement[:, lags <= 12].any(axis=1)
                 & agreement[:, lags >= 24].any(axis=1))
    if not eligible.any():
        return None
    best = np.argmax(np.where(eligible, agreement.sum(axis=1), -1))
    return np.median(vectors[agreement[best]], axis=0)


def map_tracks(vectors, core_vectors, grouping, km_pixel, history):
    """Show one motion and envelope per system, keeping isolated arrows."""
    labels, systems = grouping
    separate = {"vectors": [], "core_vectors": [], "system_vectors": []}
    members = {}
    isolated_motion = {}
    for key, tracks in (("vectors", vectors), ("core_vectors", core_vectors)):
        for track in tracks:
            y, x = track["anchor"]
            identifier = labels[y, x]
            if identifier in systems:
                members.setdefault(identifier, []).append((key, track))
            else:
                if not identifier:
                    continue
                if identifier not in isolated_motion:
                    yy, xx = np.nonzero(labels == identifier)
                    isolated = section_mask(np.column_stack((xx, yy)))
                    isolated_motion[identifier] = verified_motion(*isolated, history, km_pixel)
                velocity = isolated_motion[identifier]
                if velocity is None:
                    continue
                entry = {k: v for k, v in track.items() if k != "anchor"}
                entry.update(vx=float(velocity[0]), vy=float(velocity[1]),
                             speed=round(float(np.linalg.norm(velocity))*km_pixel*60, 1))
                separate[key].append(entry)
    for identifier, group in members.items():
        top, left, mask, kind, cells = systems[identifier]
        sections = list(outline_sections(top, left, mask, km_pixel))
        front = leading_edge_motion(top, left, mask, history, km_pixel) if kind == "线状回波系统" else None
        front_section = min(range(len(sections)), key=lambda i: np.linalg.norm(
            sections[i][3].mean(axis=0)-front[1])) if front else None
        for index, (top, left, section, outline) in enumerate(sections):
            height, width = section.shape
            near = []
            for key, track in group:
                y, x = track["anchor"]
                if 0 <= y-top < height and 0 <= x-left < width and section[y-top, x-left]:
                    near.append((key, track))
            if index == front_section:
                velocity = front[0]
            else:
                velocity = verified_motion(top, left, section, history, km_pixel)
            if velocity is None:
                # An outline is still useful when scan matching cannot resolve motion.
                velocity = np.zeros(2)
            x, y = outline.mean(axis=0)
            separate["system_vectors"].append({
                "x": round(float(x), 2), "y": round(float(y), 2),
                "vx": float(velocity[0]), "vy": float(velocity[1]),
                "speed": round(float(np.linalg.norm(velocity))*km_pixel*60, 1),
                "type": kind, "cells": cells,
                "forward_propagation": index == front_section,
                "box": [left, top, width, height],
                "outline": outline.round(2).tolist(),
                "strong": any(key == "core_vectors" for key, _ in near),
            })
    return separate


ARROW_MINUTES = 60


def arrow_path(track):
    center = np.array([track["x"], track["y"]])
    velocity = np.array([track["vx"], track["vy"]])
    speed = np.linalg.norm(velocity)
    if not speed:
        return None
    forward = velocity/speed
    outline = track.get("outline")
    if outline is None:
        left, top, width, height = track["footprint"]
        outline = [[left, top], [left+width, top], [left+width, top+height], [left, top+height]]
    outline = np.asarray(outline)
    # Restrict the ray to the interior side of each clockwise screen edge.
    edges = np.roll(outline, -1, axis=0) - outline
    normals = edges[:, [1, 0]] * [1, -1]
    rate = normals @ forward
    exit_edges = rate > 1e-8
    edge_distance = ((outline-center)*normals).sum(axis=1)[exit_edges]/rate[exit_edges]
    start = center + (max(0., edge_distance.min())+4)*forward
    return np.r_[start, start+ARROW_MINUTES*velocity].round(2).tolist()


def band_tiles(top, left, mask):
    # Adjacent tiles overlap so each line segment can move independently.
    if max(mask.shape) < 48 or mask.sum() < 140:
        return
    for y in range(0, mask.shape[0], 24):
        for x in range(0, mask.shape[1], 24):
            tile = mask[y:y+36, x:x+36]
            if tile.size >= 120 and .12 <= tile.mean() <= .82:
                yield top+y, left+x, tile, "雨带局部"


def echo_objects(grid):
    labels, _ = ndimage.label(grid, structure=np.ones((3, 3)))
    for label, slices in enumerate(ndimage.find_objects(labels), 1):
        yy, xx = slices
        mask = labels[slices] == label
        yield yy.start, xx.start, mask, "整片回波"
        yield from band_tiles(yy.start, xx.start, mask)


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
    for district in set(districts):
        series = scans[:, districts == district]
        if len(series) >= 4 and series.all(axis=0).any():
            patterns[district] = "持续覆盖"
        elif len(series) >= 6 and (series[-2] & series[-1]).any():
            # Detect an earlier two-scan pulse and a two-scan break at the
            # same point, allowing the most recent sustained pulse to grow.
            repeated = np.zeros(series.shape[1], dtype=bool)
            wet = series[:-1] & series[1:]
            dry = ~series[:-1] & ~series[1:]
            for i in range(2, len(series)-3):
                repeated |= wet[:i-1].any(axis=0) & dry[i] & wet[i+2:].any(axis=0)
            patterns[district] = "回波再次覆盖" if (repeated & wet[-1]).any() else "当前有回波"
        elif series[-1].any():
            patterns[district] = "当前有回波"
    return patterns


def persistent_footprint(mask, top, left, support, velocity, turn):
    """Select the echo pixels supported by both previous aligned scans."""
    y, x = np.nonzero(mask)
    stable = np.ones(len(x), dtype=bool)
    lags = np.array(list(support))
    offsets = displacement(lags, velocity, -turn)
    for grid, (dx, dy) in zip(support.values(), offsets):
        px = np.rint(left+x-dx).astype(int)
        py = np.rint(top+y-dy).astype(int)
        valid = (px >= 0) & (py >= 0) & (px < grid.shape[1]) & (py < grid.shape[0])
        stable &= valid & grid[py.clip(0, grid.shape[0]-1), px.clip(0, grid.shape[1]-1)]
    footprint = np.zeros_like(mask)
    footprint[y[stable], x[stable]] = True
    return footprint


def growth_rate(mask, top, left, history, velocity, km_pixel):
    """Estimate short-range edge growth after removing the fitted translation."""
    if mask.sum()*km_pixel**2 < 36:
        return 0.
    yy, xx = np.nonzero(mask)
    area = mask.sum()
    radii = [math.sqrt(area / math.pi)]
    for lag in (12, 24):
        grid = history[lag]
        px = np.rint(left+xx-lag*velocity[0]).astype(int)
        py = np.rint(top+yy-lag*velocity[1]).astype(int)
        if (px < 0).any() or (py < 0).any() or (px >= grid.shape[1]).any() or (py >= grid.shape[0]).any():
            return 0.
        matched = int(grid[py, px].sum())
        if matched < .25*area:
            return 0.
        radii.append(math.sqrt(matched / math.pi))
    recent, previous = radii[0]-radii[1], radii[1]-radii[2]
    if recent*km_pixel < .7 or previous*km_pixel < .4:
        return 0.
    return min(recent, previous)/12


def predict(grids, minutes, points, districts, km_pixel, age, diagnostics=None, *, grouping=None):
    history = dict(zip(minutes, grids[:-1]))
    current = ndimage.maximum_filter(grids[-1], size=3)
    px, py = np.rint(points).astype(int).T
    wet = set(districts[current[py, px]])
    arrivals = {}
    tracks = 0
    dry_indices = {d: np.flatnonzero(districts == d) for d in sorted(set(districts)-wet)}
    sample_times = np.arange(0, 124, 3)
    support = {lag: ndimage.maximum_filter(history[lag], size=3) for lag in (12, 24)}
    _, systems = grouping if grouping is not None else echo_systems(grids[-1], km_pixel, split=False)
    # Also match the joined system when individually small or deforming cells
    # share a motion. Retain the original echo footprint, including its gaps.
    joined = ((top, left, mask, kind) for top, left, mask, kind, cells in systems.values() if cells > 1)
    segmented = (tile for top, left, mask, kind, cells in systems.values()
                 if kind == "线状回波系统" and cells > 1 for tile in band_tiles(top, left, mask))
    for top, left, mask, kind in chain(echo_objects(grids[-1]), joined, segmented):
        single_echo = kind == "整片回波"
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
            companion_lag = 6 if 6 in history else 24
            if vectors[-1] is None:
                continue
            recent = motion(mask, top, left, history[companion_lag], companion_lag, km_pixel)
            if recent is None:
                continue
            vectors, horizon, kind = [vectors[-1], recent], 30, "短时发展回波"
            velocity = np.median(vectors, axis=0)
            if np.linalg.norm(recent-vectors[0]) > .44*np.linalg.norm(velocity)+.05:
                continue
        speed = np.linalg.norm(velocity)
        growth = 0.
        if single_echo and not turn and max(mask.shape)*km_pixel < 55:
            growth = growth_rate(mask, top, left, history, velocity, km_pixel)
        if speed*km_pixel*60 < 8:
            if not growth:
                continue
            horizon = min(horizon, 24)
            kind = "短时扩展回波"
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
            seed_y, seed_x = np.unravel_index(mask.argmax(), mask.shape)
            diagnostics.setdefault("vectors", []).append({
                "x": round(left+cx+.5, 2), "y": round(top+cy+.5, 2),
                "vx": round(float(velocity[0]), 4), "vy": round(float(velocity[1]), 4),
                "type": kind, "speed": round(speed*km_pixel*60, 1),
                "footprint": [left, top, mask.shape[1], mask.shape[0]],
                "anchor": (top+seed_y, left+seed_x)})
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
        # The low-coherence ends of bands can travel a long way along the
        # line. Narrow their forecast sooner than an individual cell's.
        support_after = 60 if single_echo and max(mask.shape)*km_pixel < 55 else 45
        if horizon > support_after:
            stable = persistent_footprint(mask, top, left, support, velocity, turn)
            stable_times = times > support_after
        if growth:
            padding = math.ceil(3 / km_pixel)
            edge_distance = ndimage.distance_transform_edt(~np.pad(mask, padding))
        for i, v in enumerate(scenarios):
            path = displacement(times, v, turn*(.6, 1., 1.4)[i%3])
            paths = points[None, :, :] - path[:, None, :]
            x, y = np.rint(paths).astype(int).transpose(2, 0, 1)
            x -= left
            y -= top
            inside = (x >= 0) & (y >= 0) & (x < mask.shape[1]) & (y < mask.shape[0])
            px = x.clip(0, mask.shape[1]-1)
            py = y.clip(0, mask.shape[0]-1)
            hit = inside & mask[py, px]
            if horizon > support_after:
                hit[stable_times] &= stable[py[stable_times], px[stable_times]]
            if growth:
                gx, gy = x+padding, y+padding
                in_pad = (gx >= 0) & (gy >= 0) & (gx < edge_distance.shape[1]) & (gy < edge_distance.shape[0])
                dist = edge_distance[gy.clip(0, edge_distance.shape[0]-1), gx.clip(0, edge_distance.shape[1]-1)]
                margin = np.minimum(times*growth, 3/km_pixel)
                hit |= in_pad & (times[:, None] <= 24) & (dist <= margin[:, None])
            persistent = hit[:-1] & hit[1:]
            # A track already arriving at analysis time may still cover the
            # point after publication. Ignore only coverage that has passed.
            persistent[times[:-1] < age+1] = False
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


def load_scans(now):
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
    return at, minutes, images, entries[at]


def analyze_grids(grids, red_grids, minutes, points, districts, km_pixel, age, origin=(0, 0)):
    details = {"coverage": contact_history(grids, points, districts)}
    arrivals, tracks, wet = predict(grids, minutes, points, districts, km_pixel, age, details)
    red_details = {}
    red_arrivals, _, red_wet = predict(red_grids, minutes, points, districts, km_pixel, age, red_details)
    # Display cuts must not introduce new forecast tracks or widen warnings.
    display_groups = echo_systems(grids[-1], km_pixel)
    mapped = map_tracks(details.get("vectors", []), red_details.get("vectors", []), display_groups,
                        km_pixel, dict(zip([*minutes, 0], grids)))
    for layer in mapped.values():
        for track in layer:
            track["x"] += origin[0]
            track["y"] += origin[1]
            bounds = track.get("box", track.get("footprint"))
            bounds[0] += origin[0]
            bounds[1] += origin[1]
            if "outline" in track:
                track["outline"] = (np.array(track["outline"])+origin).round(2).tolist()
            track["arrow"] = arrow_path(track)
    details.update(mapped)
    return {**details, "km_pixel": km_pixel, "arrow_minutes": ARROW_MINUTES,
            "red_arrivals": red_arrivals, "red_wet": red_wet,
            "districts": sorted(set(districts)), "frame_count": len(grids), "tracks": tracks,
            "wet_districts": wet}, arrivals


def analyze_scans(now, at, minutes, images, image_url):
    stations = json.loads(TARGETS.read_text())["stations"]
    points = south.target_pixels([(s["lon"], s["lat"]) for s in stations])
    districts = np.array([s["district"] for s in stations])
    grids, red_grids = zip(*(south.decode_layers(img, core_colors=south.RED_PALETTE) for img in images))
    age = (now-at).total_seconds()/60
    details, arrivals = analyze_grids(grids, red_grids, minutes, points, districts, south.KM_PIXEL, age, south.CROP[:2])
    view = south.display_view()
    return {**details, "annotations": layout(details, view), "product": "ASCN", "image": image_url, "observed_at": at.astimezone(HKT).isoformat(),
            "source_url": south.INDEX, "image_size": [south.IMAGE_WIDTH, south.IMAGE_HEIGHT],
            "image_view": view,
            "valid_until": (at+timedelta(minutes=30)).astimezone(HKT).isoformat()}, arrivals


def run(now, *, image_output=None):
    at, minutes, images, image_url = load_scans(now)
    snapshot, arrivals = analyze_scans(now, at, minutes, images, image_url)
    if image_output is not None:
        x, y, width, height = snapshot["image_view"]
        with Image.open(io.BytesIO(images[-1])) as image:
            cropped = image.crop((x, y, x+width, y+height)).convert("RGB")
        with NamedTemporaryFile(dir=image_output.parent, suffix=".webp", delete=False) as handle:
            temporary = Path(handle.name)
        try:
            cropped.save(temporary, "WEBP", lossless=True)
            temporary.replace(image_output)
        finally:
            temporary.unlink(missing_ok=True)
        snapshot["display_image"] = image_output.as_posix()
    return snapshot, arrivals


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
