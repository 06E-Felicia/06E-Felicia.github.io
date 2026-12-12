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
from PIL import Image, ImageDraw
from scipy import ndimage, signal, spatial

BASE = "https://www.hko.gov.hk/wxinfo/radars/R4_GIS_rad_256/"
INDEX = BASE + "R4_GIS_server_Radar_256.kml"
HKT = timezone(timedelta(hours=8))
TARGETS = Path(__file__).resolve().parents[2] / "assets/data/vacation-warning-stations.json"
DISTRICT_GEOMETRY = TARGETS.with_name("vacation-shenzhen.json")
SIZE = 475
MIN_DISPLAY_ECHO_KM2 = 40
ARROW_MINUTES = 60
MAX_SCAN_AGE = timedelta(minutes=24)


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


def inside_ring(lon, lat, ring):
    inside = False
    x0, y0 = ring[-1]
    for x1, y1 in ring:
        if (y0 > lat) != (y1 > lat) and lon < x0+(x1-x0)*(lat-y0)/(y1-y0):
            inside = not inside
        x0, y0 = x1, y1
    return inside


def mainland_stations():
    geometry = json.loads(DISTRICT_GEOMETRY.read_text())
    islands = [feature["geometry"]["coordinates"][index] for feature in geometry["features"]
               for index in feature["properties"].get("offshorePolygons", ())]
    stations = json.loads(TARGETS.read_text())["stations"]
    return [station for station in stations if not any(
        inside_ring(station["lon"], station["lat"], outer)
        and not any(inside_ring(station["lon"], station["lat"], ring) for ring in holes)
        for outer, *holes in islands
    )]


def target_grid(box):
    w, s, e, n = box
    points = mainland_stations()
    xy = np.array([[(p["lon"]-w)/(e-w)*SIZE-.5, (n-p["lat"])/(n-s)*SIZE-.5] for p in points])
    return xy, np.array([p["district"] for p in points])


def motion_scores(mask, top, left, previous, minutes, km_pixel):
    """Return Dice scores in the physical displacement search window."""
    radius = math.ceil(100 / 60 * minutes / km_pixel)
    h, w = mask.shape
    y0, x0 = max(0, top-radius), max(0, left-radius)
    search = previous[y0:top+h+radius, x0:left+w+radius].astype(float)
    # The same normalized overlap works on binary echoes and on smoothed
    # echo density. Both terms in the denominator use squared intensities.
    # Summed-area tables avoid a second FFT at each scan and patch.
    integral = np.pad(search**2, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    area = integral[h:, w:] - integral[:-h, w:] - integral[h:, :-w] + integral[:-h, :-w]
    overlap = signal.fftconvolve(search, mask[::-1, ::-1], mode="valid")
    score = 2 * overlap / (np.sum(mask**2, dtype=float) + area)
    return score, np.array([left-x0, top-y0])


def motion_match(mask, top, left, previous, minutes, km_pixel, *, minimum=.58):
    scores, origin = motion_scores(mask, top, left, previous, minutes, km_pixel)
    return peak_motion(scores, origin, minutes, km_pixel, minimum)


def peak_motion(scores, origin, minutes, km_pixel, minimum=.58):
    # The FFT window is square. Exclude impossible diagonal displacements
    # before finding the peak, so they cannot hide a slower valid match.
    y, x = np.ogrid[:scores.shape[0], :scores.shape[1]]
    valid = (x-origin[0])**2 + (y-origin[1])**2 <= (100*minutes/(60*km_pixel))**2
    peak = scores.max(where=valid, initial=0.)
    if peak < minimum:
        return None
    # A growing cell or long straight band can have multiple nearly equal
    # peaks. Avoid inventing movement along a direction with weak evidence.
    y, x = np.nonzero(valid & (scores >= max(minimum, peak-.005)))
    shifts = origin - np.column_stack((x, y))
    shift = shifts[np.argmin(np.sum(shifts**2, axis=1))]
    return shift / minutes, float(peak)


def motion(mask, top, left, previous, minutes, km_pixel):
    match = motion_match(mask, top, left, previous, minutes, km_pixel)
    return match[0] if match is not None else None


def coherent_motion(mask, top, left, history, km_pixel):
    """Fit one velocity to several full score surfaces, not their separate peaks."""
    scores = {m: motion_scores(mask, top, left, grid, m, km_pixel) for m, grid in history.items() if m}
    fit = fit_velocity(scores, km_pixel)
    return fit[:2] if fit is not None else None


def fit_velocity(surfaces, km_pixel, *, density=False):
    # Candidate velocities have integer displacements at 24 minutes, with
    # sub-pixel interpolation in the score surfaces for each independent lag.
    lags = [m for m in (6, 12, 18, 24, 30, 36) if m in surfaces]
    if len(lags) < 3 or 12 not in lags or max(lags) < 24:
        return None
    radius = math.ceil(100 / 60 * 24 / km_pixel)
    dy, dx = np.mgrid[-radius:radius+1, -radius:radius+1]
    velocity = np.array([dx, dy]) / 24
    speeds = np.linalg.norm(velocity, axis=0)*km_pixel*60
    fields = []
    for minutes in lags:
        scores, origin = surfaces[minutes]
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
    if density:
        # Density fields are easier to match, so require agreement across
        # the window and check the stationary and reversed alternatives.
        feasible &= (fields.min(axis=0) >= .50) & (objective >= .65)
        feasible &= objective >= objective[::-1, ::-1]+.08
    best = np.unravel_index(np.where(feasible, objective, -1).argmax(), objective.shape)
    if not feasible[best] or objective[best] < objective[radius, radius]+ .06:
        return None
    chosen = velocity[:, best[0], best[1]]
    quality = float(objective[best])
    # Similar cells can produce a second plausible path with a very different
    # bearing or speed. Limit its use to the length of the observed history.
    ambiguous = False
    if not density:
        delta = np.linalg.norm(velocity-chosen[:, None, None], axis=0)*km_pixel*60
        distinct = delta >= max(20, .35*speeds[best])
        ambiguous = bool(np.any(feasible & distinct & (objective >= quality-.04)))
    return chosen, quality, ambiguous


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
    """Find local footprints for estimating motion within dense bands."""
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


def band_outline(points, km_pixel):
    """Keep a rotated rectangle unless a bend leaves substantial empty space."""
    top, left, mask = section_mask(points)
    area, box = oriented_box(top, left, mask)
    edges = box[1:3]-box[:2]
    axis = edges[np.linalg.norm(edges, axis=1).argmax()]
    axis /= np.linalg.norm(axis)
    axes = np.column_stack((axis, [-axis[1], axis[0]]))
    along, across = ((points+.5) @ axes).T
    slices = np.floor((along-along.min())*km_pixel/12).astype(int)
    sections = [slices == identifier for identifier in np.unique(slices)]
    samples = np.r_[along.min()-2, [along[part].mean() for part in sections], along.max()+2]

    def side(extreme, outward):
        edge = np.array([extreme(across[part]) for part in sections])
        edge = np.r_[edge[0], edge, edge[-1]]
        vertices = [0, len(samples)-1]
        # Retain at most two major changes in direction on either side.
        while len(vertices) < 4:
            deviation = abs(edge-np.interp(samples, samples[vertices], edge[vertices]))
            peak = deviation.argmax()
            if deviation[peak]*km_pixel < 8:
                break
            vertices = sorted([*vertices, peak])
        x, y = samples[vertices], edge[vertices]
        # Keep the envelope outside the echo even where smaller bends were removed.
        padding = max(0., (outward*(across-np.interp(along, x, y))).max())+1.5
        return np.column_stack((x, y+outward*padding))

    outline = np.vstack((side(np.min, -1), side(np.max, 1)[::-1]))
    next_vertex = np.roll(outline, -1, axis=0)
    outline_area = abs((outline[:,0]*next_vertex[:,1]-outline[:,1]*next_vertex[:,0]).sum())/2
    return outline @ axes.T if outline_area < .85*area else box


def combine_echo_sections(sections, km_pixel):
    """Rejoin nearby parts of one system unless their reliable motion conflicts."""
    points, motions = [], []
    for (top, left, mask, _), entry in sections:
        y, x = np.nonzero(mask)
        points.append(np.column_stack((x+left, y+top)))
        motions.append(np.array([entry["vx"], entry["vy"]])*km_pixel*60)
    trees = [spatial.cKDTree(part) for part in points]
    speeds = np.linalg.norm(motions, axis=1) if motions else np.array([])
    reliable = [entry["direction_reliable"] and speed >= 8
                for (_, entry), speed in zip(sections, speeds)]

    def same_flow(first, second):
        a, b = speeds[first], speeds[second]
        return (abs(a-b) <= 11+.20*max(a,b)
                and motions[first] @ motions[second] >= math.cos(math.radians(28))*a*b)

    def compatible(first, second):
        return not (reliable[first] and reliable[second]) or same_flow(first, second)

    neighbors = []
    groups = {i: [i] for i in range(len(sections))}
    owners = list(groups)
    for first, tree in enumerate(trees):
        for second in range(first+1, len(points)):
            if compatible(first, second):
                gap = tree.query(points[second])[0].min()*km_pixel
                # A weak local estimate can join a nearly touching echo. Require
                # agreeing observed motion to bridge a wider gap.
                if gap <= (16 if reliable[first] and reliable[second] else 6):
                    neighbors.append((gap, first, second))
    for _, first, second in sorted(neighbors):
        a, b = owners[first], owners[second]
        if a == b or not all(compatible(i, j) for i in groups[a] for j in groups[b]):
            continue
        members = groups[a]+groups[b]
        merged = np.concatenate([points[i] for i in members])
        # Axis-aligned diagonals overstate the span of tilted bands.
        if np.linalg.norm(np.ptp(merged, axis=0))*km_pixel > 210:
            _, envelope = oriented_box(*section_mask(merged), pad=0)
            short, span = np.sort(np.linalg.norm(envelope[1:3]-envelope[:2], axis=1))*km_pixel
            if span > (245 if span >= 2.4*short else 210):
                continue
        groups[a] = members
        for i in groups.pop(b):
            owners[i] = a

    for members in groups.values():
        if len(members) == 1:
            yield sections[members[0]]
            continue
        merged = np.concatenate([points[i] for i in members])
        top, left, mask = section_mask(merged)
        front = next((i for i in members if sections[i][1]["forward_propagation"]), None)
        representative = max(members, key=lambda i: (sections[i][1]["speed"] is not None, len(points[i])))
        entry = sections[front if front is not None else representative][1]
        if front is None:
            measured = [i for i in members if reliable[i]]
            if measured:
                weights = [math.sqrt(len(points[i]))*(.65 if sections[i][1]["approximate"] else 1)
                           for i in measured]
                motion = np.average([motions[i] for i in measured], axis=0, weights=weights)
                vx, vy = motion/(km_pixel*60)
                exact_area = sum(len(points[i]) for i in measured if not sections[i][1]["approximate"])
                entry = dict(entry, vx=float(vx), vy=float(vy), speed=round(float(np.linalg.norm(motion)), 1),
                             direction_reliable=True, approximate=exact_area < .5*len(merged), uncertain=False)
        yield (top, left, mask, band_outline(merged, km_pixel)), entry


def clip_echo_outline(outline, normal, limit):
    distances = outline @ normal - limit
    inside = distances <= 0
    if inside.all():
        return outline
    next_inside = np.roll(inside, -1)
    if np.count_nonzero(inside != next_inside) != 2:
        return None
    clipped = []
    for i, point in enumerate(outline):
        if inside[i]:
            clipped.append(point)
        if inside[i] != next_inside[i]:
            j = (i+1) % len(outline)
            clipped.append(point + (outline[j]-point)*distances[i]/(distances[i]-distances[j]))
    return np.asarray(clipped) if 3 <= len(clipped) <= 8 else None


def separate_display_outlines(regions, view):
    """Trim overlapping envelopes while retaining at least 97% of each echo."""
    left, top, width, height = view
    origin = np.array([left, top])

    def rasterize(outline):
        canvas = Image.new("1", (width, height))
        ImageDraw.Draw(canvas).polygon(list(map(tuple, outline-origin)), fill=1)
        return np.asarray(canvas)

    outlines = [np.asarray(track["outline"]) for track, _ in regions]
    rasters = [rasterize(outline) for outline in outlines]
    retained = [np.ones(len(points), dtype=bool) for _, points in regions]
    pairs = sorted(((np.count_nonzero(a & b), i, j) for i, a in enumerate(rasters)
                    for j, b in enumerate(rasters) if j > i), reverse=True)
    # A second pass can trim a different corner after a neighboring cut exposes it.
    for initial_overlap, i, j in pairs+pairs:
        if initial_overlap < 4:
            continue
        overlap = np.count_nonzero(rasters[i] & rasters[j])
        if overlap < 4:
            continue
        first, second = regions[i][1], regions[j][1]
        direction = second.mean(axis=0)-first.mean(axis=0)
        edges = np.concatenate([np.roll(outlines[k], -1, axis=0)-outlines[k] for k in (i,j)])
        normals = np.vstack((direction, edges[:, [1,0]]*[-1,1]))
        angles = np.unique(np.round(np.arctan2(normals[:,1], normals[:,0]) % math.pi, 3))
        best = overlap, 0
        chosen = None
        for angle in angles:
            axis = np.array([math.cos(angle), math.sin(angle)])
            if axis @ direction < 0:
                axis = -axis
            a, b = first @ axis, second @ axis
            for tail in (0, .015, .03):
                upper, lower = np.quantile(a[retained[i]], 1-tail)+.8, np.quantile(b[retained[j]], tail)-.8
                if upper < lower:
                    middle = (upper+lower)/2
                    upper, lower = middle-1, middle+1
                keep_i = retained[i] & (a <= upper)
                keep_j = retained[j] & (b >= lower)
                if min(keep_i.mean(), keep_j.mean()) < .97:
                    continue
                clipped_i = clip_echo_outline(outlines[i], axis, upper)
                clipped_j = clip_echo_outline(outlines[j], -axis, -lower)
                if clipped_i is None or clipped_j is None:
                    continue
                mask_i, mask_j = rasterize(clipped_i), rasterize(clipped_j)
                score = np.count_nonzero(mask_i & mask_j), -keep_i.mean()-keep_j.mean()
                if score[0] < overlap and score < best:
                    best = score
                    chosen = clipped_i, clipped_j, mask_i, mask_j, keep_i, keep_j
                if score[0] == 0 and tail == 0:
                    break
        if chosen:
            outlines[i], outlines[j], rasters[i], rasters[j], retained[i], retained[j] = chosen
    for (track, _), outline in zip(regions, outlines):
        track["outline"] = outline.round(2).tolist()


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
    observations = []
    for lag, grid in sorted(history.items()):
        if lag:
            match = motion_match(mask, top, left, grid, lag, km_pixel)
            if match is not None and np.linalg.norm(match[0])*km_pixel*60 >= 8:
                observations.append((lag, *match))
    if len(observations) < 3:
        return None
    lags = np.array([lag for lag, _, _ in observations])
    vectors = np.array([vector for _, vector, _ in observations])
    scores = np.array([score for _, _, score in observations])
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
    # A one-pixel error in a six-minute displacement changes the inferred
    # speed four times as much as it does in a 24-minute displacement.
    weights = scores**2*np.minimum(lags, 24)
    best = np.argmax(np.where(eligible, agreement @ weights, -1))
    good = agreement[best]
    return np.average(vectors[good], axis=0, weights=weights[good])


def supports_system_motion(top, left, mask, history, velocity, km_pixel):
    """Check a section against its system's motion, persistence and reverse motion."""
    y, x = np.nonzero(mask)
    if len(x)*km_pixel**2 < 24:
        return False
    x, y = x+left, y+top
    supported = []
    for lag, grid in history.items():
        if not 6 <= lag <= 30:
            continue
        dx, dy = np.rint(velocity*lag).astype(int)
        offsets = ((dx, dy), (0, 0), (-dx, -dy))
        coverage = []
        for shift_x, shift_y in offsets:
            px, py = x-shift_x, y-shift_y
            inside = (px >= 0) & (py >= 0) & (px < grid.shape[1]) & (py < grid.shape[0])
            coverage.append(np.count_nonzero(grid[py[inside], px[inside]])/len(x))
        matched, stationary, reverse = coverage
        if matched >= .55 and matched - max(stationary, reverse) >= .05:
            supported.append(lag)
    return len(supported) >= 3 and min(supported) <= 12 and max(supported) >= 18


def displayable_echo(top, left, mask, km_pixel, view, velocity):
    if mask.sum()*km_pixel**2 < MIN_DISPLAY_ECHO_KM2:
        return False
    if view is None:
        return True
    west, north, width, height = view
    east, south = west+width, north+height
    y, x = np.nonzero(mask)
    x, y = x+left+.5, y+top+.5
    if not ((x >= west) & (x < east) & (y >= north) & (y < south)).any():
        return False
    vx, vy = velocity
    # Suppress an edge-straddling echo if most of it will be outside during
    # the first half of the plotted hour and it is moving away through that edge.
    outward = np.zeros(len(x), dtype=bool)
    for distances, speed in ((west-x, -vx), (x-east, vx), (north-y, -vy), (y-south, vy)):
        if speed > 0 and (distances > 0).any():
            outward |= distances + speed*(ARROW_MINUTES/2) > 0
    return outward.mean() <= .5


def tentative_motion(matches, km_pixel, system_motion):
    if not matches:
        return system_motion
    vectors = np.array([vector for vector, _ in matches])
    quality = np.array([score for _, score in matches])
    speeds = np.linalg.norm(vectors, axis=1)*km_pixel*60
    separation = np.linalg.norm(vectors[:, None]-vectors[None, :], axis=2)*km_pixel*60
    agreement = separation <= 18+.08*np.minimum(speeds[:, None], speeds)
    support = agreement.sum(axis=1) >= 2
    if support.any():
        weights = quality**2
        best = np.argmax(np.where(support, agreement @ weights, -1))
        good = agreement[best]
        return np.average(vectors[good], axis=0, weights=weights[good])
    if system_motion is not None:
        return system_motion
    # A single low-overlap displacement is often the wrong cell in a rainband.
    plausible = (speeds <= 60) | (quality >= .58)
    return vectors[np.flatnonzero(plausible)[0]] if plausible.any() else None


def reliable_heading(velocity, matches, km_pixel):
    """Confirm a heading in multiple strong recent matches, independently of speed agreement."""
    if velocity is None or np.linalg.norm(velocity)*km_pixel*60 < 8:
        return False
    directions = [vector/np.linalg.norm(vector) for vector, score in matches
                  if score >= .58 and np.linalg.norm(vector)*km_pixel*60 >= 8]
    forward = velocity/np.linalg.norm(velocity)
    return len(directions) >= 2 and all(vector @ forward >= math.cos(math.radians(25)) for vector in directions)


def motion_path_scores(section, history, km_pixel, velocities):
    """Check the same velocity at several independent radar times."""
    top, left, mask, _ = section
    paths = {}
    for lag in (6, 12, 18, 24, 30):
        if lag not in history:
            continue
        scores, origin = motion_scores(mask, top, left, history[lag], lag, km_pixel)
        x, y = (origin-np.asarray(velocities)*lag).T
        paths[lag] = ndimage.map_coordinates(scores, [y,x], order=1, prefilter=False)
    return paths


def supported_motion_lags(lags):
    return len(lags) >= 2 and min(lags) <= 12 and max(lags) >= 12


def review_display_motion(sections, history, km_pixel, checks):
    """Resolve large deviations before small display sections are combined."""
    points = [np.argwhere(mask)[:, ::-1]+[left,top] for (top,left,mask,_), _ in sections]
    trusted = [(i, spatial.cKDTree(points[i])) for i, (_, entry) in enumerate(sections)
               if entry["direction_reliable"] and not entry["approximate"] and entry["speed"] >= 18]
    for index, (section, entry) in enumerate(sections):
        velocity = np.array([entry["vx"], entry["vy"]])
        speed = entry["speed"]
        if not speed or speed < 8 or entry.get("forward_propagation"):
            yield section, entry
            continue
        neighbors = [(tree.query(points[index])[0].min()*km_pixel, i) for i, tree in trusted
                     if i != index and len(points[i]) >= 1.3*len(points[index])]
        gap, nearest = min(neighbors, default=(math.inf, None))
        reference = None
        issue = None
        if gap <= 10:
            neighbor = sections[nearest][1]
            vector = np.array([neighbor["vx"], neighbor["vy"]])
            cosine = (velocity @ vector)/(np.linalg.norm(velocity)*np.linalg.norm(vector))
            if cosine < math.cos(math.radians(75)):
                issue = "direction_conflict"
            elif abs(speed-neighbor["speed"]) >= max(24, .45*neighbor["speed"]):
                issue = "speed_conflict"
            if issue:
                reference = vector
        if issue is None and speed >= 70:
            issue = "unconfirmed_high_speed"
        if issue is None and not entry["approximate"]:
            yield section, entry
            continue
        if reference is not None:
            candidates = [velocity, reference, -reference, np.zeros(2)]
        else:
            candidates = [velocity, -velocity]
        scores = motion_path_scores(section, history, km_pixel, candidates)
        original_supported = supported_motion_lags([lag for lag, values in scores.items() if values[0] >= .52])
        if original_supported:
            yield section, entry
            continue
        if issue is None:
            if not supported_motion_lags([lag for lag, (forward, reverse) in scores.items()
                                          if reverse >= .52 and reverse >= forward+.08]):
                yield section, entry
                continue
            issue = "reverse_match"
        use_reference = reference is not None and supported_motion_lags([
            lag for lag, (_, forward, reverse, stationary) in scores.items()
            if forward >= .46 and forward >= max(reverse, stationary)+.04
        ])
        if use_reference:
            replacement = dict(entry, vx=float(reference[0]), vy=float(reference[1]),
                               speed=round(float(np.linalg.norm(reference)*km_pixel*60), 1),
                               approximate=True, uncertain=False, direction_reliable=True)
            action = "reestimated"
        else:
            replacement = dict(entry, vx=0., vy=0., speed=None, approximate=True,
                               uncertain=True, direction_reliable=False)
            action = "pending"
        checks.setdefault(issue, {"reestimated": 0, "pending": 0})[action] += 1
        yield section, dict(replacement, motion_issue=issue)


def map_tracks(vectors, core_vectors, grouping, km_pixel, history, view=None, *, motion_checks=None):
    """Annotate qualifying echo footprints, including tentative or unresolved motion."""
    labels, systems = grouping
    separate = {"vectors": [], "core_vectors": [], "system_vectors": []}
    core_anchors = [track["anchor"] for track in core_vectors]
    track_types = {labels[tuple(track["anchor"])]: track["type"] for track in vectors
                   if track["type"] != "雨带密度场"}
    soft_history = None
    outlined = []
    checks = {} if motion_checks is None else motion_checks

    def estimate(top, left, section, velocity, system_velocity, approximate=False):
        uncertain = velocity is None
        direction_reliable = not (uncertain or approximate)
        if not direction_reliable:
            matches = []
            for lag in (6, 12, 18):
                if lag not in history:
                    continue
                match = motion_match(section, top, left, history[lag], lag, km_pixel, minimum=.45)
                if match is not None:
                    # A one-pixel change can come from an echo edge changing
                    # reflectivity bins between scans.
                    displacement = np.linalg.norm(match[0])*lag
                    if displacement == 0 or displacement >= 2:
                        matches.append(match)
            if uncertain:
                velocity = tentative_motion(matches, km_pixel, system_velocity)
            direction_reliable = reliable_heading(velocity, matches, km_pixel)
        direction = (0., 0.) if velocity is None else velocity
        return {"vx": float(direction[0]), "vy": float(direction[1]),
                "speed": None if velocity is None else round(float(np.linalg.norm(velocity))*km_pixel*60, 1),
                "approximate": approximate or uncertain, "uncertain": uncertain,
                "direction_reliable": direction_reliable}

    def reviewed(sections):
        for section, entry in review_display_motion(sections, history, km_pixel, checks):
            if displayable_echo(*section[:3], km_pixel, view, (entry["vx"], entry["vy"])):
                yield section, entry

    for identifier, slices in enumerate(ndimage.find_objects(labels), 1):
        if slices is None:
            continue
        rows, cols = slices
        local_mask = labels[slices] == identifier
        if not displayable_echo(rows.start, cols.start, local_mask, km_pixel, view, (0., 0.)):
            continue
        if identifier not in systems:
            top, left = rows.start, cols.start
            entry = estimate(top, left, local_mask, verified_motion(top, left, local_mask, history, km_pixel), None)
            for _, entry in reviewed([((top, left, local_mask, None), entry)]):
                cy, cx = ndimage.center_of_mass(local_mask)
                separate["vectors"].append(dict(entry, type=track_types.get(identifier, "单体回波"),
                    x=round(left+cx+.5, 2), y=round(top+cy+.5, 2),
                    footprint=[left, top, local_mask.shape[1], local_mask.shape[0]]))
            continue
        top, left, mask, kind, cells = systems[identifier]
        sections = [part for part in outline_sections(top, left, mask, km_pixel)
                    if displayable_echo(*part[:3], km_pixel, view, (0., 0.))]
        if not sections:
            continue
        front = leading_edge_motion(top, left, mask, history, km_pixel) if kind == "线状回波系统" else None
        system_velocity = verified_motion(top, left, mask, history, km_pixel) if len(sections) > 1 else None
        if system_velocity is not None and soft_history is None:
            # A one-pixel tolerance allows an echo to change shape at a display cut.
            soft_history = {lag: ndimage.maximum_filter(grid, size=3) for lag, grid in history.items() if 6 <= lag <= 30}
        front_section = min(range(len(sections)), key=lambda i: np.linalg.norm(
            sections[i][3].mean(axis=0)-front[1])) if front else None
        motion_sections = []
        for index, (top, left, section, outline) in enumerate(sections):
            if index == front_section:
                velocity = front[0]
            else:
                velocity = verified_motion(top, left, section, history, km_pixel)
            approximate = (velocity is None and system_velocity is not None
                           and supports_system_motion(top, left, section, soft_history, system_velocity, km_pixel))
            if approximate:
                velocity = system_velocity
            entry = estimate(top, left, section, velocity, system_velocity, approximate)
            entry["forward_propagation"] = index == front_section
            motion_sections.append(((top, left, section, outline), entry))
        for (top, left, section, outline), entry in combine_echo_sections(list(reviewed(motion_sections)), km_pixel):
            height, width = section.shape
            y, x = ndimage.center_of_mass(section)
            track = {
                **entry,
                "x": round(left+x+.5, 2), "y": round(top+y+.5, 2),
                "type": kind, "cells": cells,
                "box": [left, top, width, height],
                "outline": outline.round(2).tolist(),
                "strong": any(0 <= yy-top < height and 0 <= xx-left < width and section[yy-top, xx-left]
                              for yy, xx in core_anchors),
            }
            separate["system_vectors"].append(track)
            rows, cols = np.nonzero(section)
            outlined.append((track, np.column_stack((cols+left+.5, rows+top+.5))))
    if len(outlined) > 1:
        separate_display_outlines(outlined, view or (0, 0, labels.shape[1], labels.shape[0]))
    return separate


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
    edges = np.roll(outline, -1, axis=0) - outline
    normal = np.array([-forward[1], forward[0]])
    offsets = (outline-center) @ normal
    crossings = (offsets <= 0) != (np.roll(offsets, -1) <= 0)
    intersections = outline[crossings] - edges[crossings]*(offsets[crossings]/(edges[crossings] @ normal))[:, None]
    exit_distance = max(0., ((intersections-center) @ forward).max(initial=0.))
    start = center + (exit_distance+4)*forward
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
    """Select echo pixels supported by all supplied aligned scans."""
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


def motion_bearing(vector):
    """Convert motion in north-up radar pixels to a clockwise compass bearing."""
    return round(math.degrees(math.atan2(vector[0], -vector[1]))) % 360


def district_arrival_samples(first_hits, indices, times):
    """Accept evidence at representative points shared by multiple scenarios."""
    onsets = first_hits[:, indices]
    missing = len(times)
    supported = (onsets < missing).sum(axis=0) >= math.ceil(len(first_hits)/2)
    earliest = np.min(onsets, axis=1, where=supported[None, :], initial=missing)
    return times[earliest[earliest < missing]]


def density_windows(grid, history, km_pixel, side, sigma_km, minimum, maximum):
    """Joint displacement fits on overlapping windows, lazy on clear scans."""
    step = side//2
    smooth = {}
    for top in range(0, grid.shape[0]-side+1, step):
        for left in range(0, grid.shape[1]-side+1, step):
            region = np.s_[top:top+side, left:left+side]
            mask = grid[region]
            if not minimum <= mask.mean() <= maximum:
                continue
            if not smooth:
                smooth = {m: ndimage.gaussian_filter(g.astype(np.float32), sigma_km/km_pixel)
                          for m, g in {**history, 0: grid}.items()}
            surfaces = {m: motion_scores(smooth[0][region], top, left, smooth[m], m, km_pixel)
                        for m in history}
            fit = fit_velocity(surfaces, km_pixel, density=True)
            if fit is not None:
                yield top, left, mask, fit[:2], smooth, surfaces


def agreeing_neighbor(top, left, step, candidates, km_pixel):
    """Check the eight overlapping windows for a similar velocity vector."""
    velocity = candidates[top, left][1]
    neighbors = ((top+dy, left+dx) for dy in (-step, 0, step)
                 for dx in (-step, 0, step) if dx or dy)
    return any(key in candidates and np.linalg.norm(velocity-candidates[key][1])*km_pixel*60 <= 12
               for key in neighbors)


def density_tracks(grid, history, km_pixel):
    """Track the envelope of broken rainbands without filling their gaps."""
    side = max(2, round(54/km_pixel))
    step = side//2
    candidates = {}
    windows = density_windows(grid, history, km_pixel, side, 3, .045, .75)
    for top, left, mask, (velocity, quality), _, _ in windows:
        if np.linalg.norm(velocity)*km_pixel*60 >= 14:
            candidates[top, left] = mask, velocity, quality
    for (top, left), (mask, velocity, quality) in candidates.items():
        # A single expanding edge can mimic translation. Check the eight
        # overlapping neighbors before using a patch for warnings.
        if agreeing_neighbor(top, left, step, candidates, km_pixel):
            yield top, left, mask, "雨带密度场", (velocity, quality)


def organized_bands(grid, history, km_pixel):
    """Recover a translating rainband when its individual cells keep changing."""
    side = max(2, round(128/km_pixel))
    sigma_km = 6
    candidates = {}
    windows = density_windows(grid, history, km_pixel, side, sigma_km, .04, .80)
    for top, left, mask, (velocity, quality), smooth, surfaces in windows:
        if quality < .78 or not 14 <= np.linalg.norm(velocity)*km_pixel*60 <= 85:
            continue
        # Reject a compromise between two different motions. The same path
        # must stay near the independent peak on each mandatory scan.
        scores, losses = [], []
        for lag in (12, 24, 36):
            field, origin = surfaces[lag]
            x, y = origin-lag*velocity
            score = ndimage.map_coordinates(field, [[y], [x]], order=1)[0]
            scores.append(score)
            losses.append(field.max()-score)
        if min(scores) < .65 or np.mean(losses) > .075:
            continue

        # Sample density in the moving frame. Never fill a dry corridor
        # beyond the one-pixel tolerance used by station observations.
        y, x = np.mgrid[top:top+side, left:left+side]

        def aligned(lag):
            dx, dy = velocity*lag
            return ndimage.map_coordinates(smooth[lag], [y-dy, x-dx], order=1)

        current = smooth[0][top:top+side, left:left+side]
        older = np.minimum(aligned(12), aligned(24))
        band = ndimage.maximum_filter(mask, size=3) & (current >= .18) & (older >= .12)
        if band.sum()*km_pixel**2 < 80:
            continue
        stable = band & (current >= .31) & (older >= .20) & (aligned(36) >= .12)
        candidates[top, left] = band, velocity, quality, stable

    for (top, left), (band, velocity, quality, stable) in candidates.items():
        # Small shifts can be indistinguishable from smoothing plus the
        # one-pixel tolerance. Require corroboration for a longer forecast.
        small_shift = np.linalg.norm(velocity)*12*km_pixel < sigma_km+km_pixel
        horizon = 120
        if small_shift and quality < .90 and not agreeing_neighbor(top, left, side//2, candidates, km_pixel):
            horizon = 60
        yield top, left, band, "持续雨带", (velocity, quality), (stable, horizon)


def object_motion(top, left, mask, history, km_pixel, area):
    """Return velocity, independent estimates, turn and usable horizon."""
    surfaces = {}

    def scores(lag):
        if lag not in surfaces:
            surfaces[lag] = motion_scores(mask, top, left, history[lag], lag, km_pixel)
        return surfaces[lag]

    lags = [36, 24, 12]
    matches = [peak_motion(*scores(m), m, km_pixel) for m in lags]
    velocity = None
    turn, horizon = 0., 120
    if all(match is not None for match in matches):
        vectors = [match[0] for match in matches]
        turn = rotation_rate(vectors, lags)
        estimate = vectors[-1] if turn else np.median(vectors, axis=0)
        if turn or max(np.linalg.norm(v-estimate) for v in vectors) <= .22*np.linalg.norm(estimate) + .025:
            velocity = estimate
    if velocity is None:
        fit = fit_velocity({m: scores(m) for m in history}, km_pixel)
        if fit is not None:
            velocity, quality, ambiguous = fit
            vectors = []
            if ambiguous:
                horizon = 36
            elif quality < .59 or area < 28:
                horizon = 60
        else:
            lag = 6 if 6 in history else 24
            recent = peak_motion(*scores(lag), lag, km_pixel)
            if matches[-1] is None or recent is None:
                return None
            vectors, horizon = [matches[-1][0], recent[0]], 30
            velocity = np.median(vectors, axis=0)
            if np.linalg.norm(vectors[1]-vectors[0]) > .44*np.linalg.norm(velocity)+.05:
                return None

    # A series of unrelated cells can line up at 12-minute intervals.
    # Cross-check the intervening scans before predicting district impacts.
    speed = np.linalg.norm(velocity)*km_pixel*60
    if speed >= 8 and not turn:
        evidence = []
        for lag in (6, 18, 30):
            if lag not in history:
                continue
            field, origin = scores(lag)
            x, y = (origin-np.array([velocity, -velocity, [0, 0]])*lag).T
            direct, reverse, fixed = ndimage.map_coordinates(field, [y, x], order=1)
            evidence.append(direct >= .40 and direct >= max(reverse, fixed)-.06)
        if evidence and not any(evidence):
            return None
        if sum(evidence)*2 < len(evidence):
            if speed >= 70:
                return None
            horizon = min(horizon, 30)
    return velocity, vectors, turn, horizon


def fading_echo(top, left, mask, grid, history, velocity, km_pixel):
    """Check for two successive area losses in a moving neighborhood."""
    h, w = mask.shape
    pad = round(6/km_pixel)
    areas = []
    for lag, scan in ((0, grid), (12, history[12]), (24, history[24])):
        dx, dy = np.rint(lag*velocity).astype(int)
        x, y = left-dx, top-dy
        if x < pad or y < pad or y+h+pad > scan.shape[0] or x+w+pad > scan.shape[1]:
            return False
        areas.append(np.count_nonzero(scan[y-pad:y+h+pad, x-pad:x+w+pad]))
    return areas[0] < .75*areas[1] and areas[1] < .90*areas[2]


def predict(grids, minutes, points, districts, km_pixel, age, diagnostics=None, *, grouping=None, regional=True):
    history = dict(zip(minutes, grids[:-1]))
    current = ndimage.maximum_filter(grids[-1], size=3)
    target_x, target_y = np.rint(points).astype(int).T
    wet = set(districts[current[target_y, target_x]])
    arrivals = {}
    resolved = set()
    covering_motion = {}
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

    def candidates():
        for obj in chain(echo_objects(grids[-1]), joined, segmented):
            yield (*obj, None, None)
        # Build the density fields only if a district still needs a forecast.
        if len(resolved) < len(dry_indices) and grids[-1].any():
            for track in density_tracks(grids[-1], history, km_pixel):
                yield (*track, None)
        # The broad pattern only supplies missing yellow arrivals. Keep both
        # the earlier estimates and their bearings even if the band is faster.
        if regional and len(arrivals) < len(dry_indices) and grids[-1].any():
            resolved.update(arrivals)
            yield from organized_bands(grids[-1], history, km_pixel)

    for top, left, mask, kind, density_fit, band_forecast in candidates():
        regional_band = band_forecast is not None
        single_echo = kind == "整片回波"
        area = mask.sum() * km_pixel**2
        if area < 12:
            continue
        if regional_band:
            velocity, quality = density_fit
            vectors, turn = [], 0.
            stable, horizon = band_forecast
        elif density_fit is not None:
            velocity, quality = density_fit
            vectors, turn = [], 0.
            horizon = 30 if len(history) >= 5 else 24
            if quality >= .80:
                horizon = 60
            # Smoothing estimates motion only. Require actual echo pixels
            # on both the latest and the aligned previous scan.
            mask = persistent_footprint(mask, top, left, {12: support[12]}, velocity, turn)
            if mask.sum()*km_pixel**2 < 12:
                continue
        else:
            estimate = object_motion(top, left, mask, history, km_pixel, area)
            if estimate is None:
                continue
            velocity, vectors, turn, horizon = estimate
        fitted = not vectors
        if len(vectors) == 2:
            kind = "短时发展回波"
        speed = np.linalg.norm(velocity)
        if not turn and speed*km_pixel*60 >= 8 and fading_echo(
                top, left, mask, grids[-1], history, velocity, km_pixel):
            horizon = min(horizon, 18)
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
        # A regional window may overlap several actual tracks. It never
        # creates an extra map arrow or votes on current district motion.
        if not regional_band:
            tracks += 1
        if turn:
            kind = "转向回波"
        elif fitted and density_fit is None:
            kind = "多时次匹配回波"
        if diagnostics is not None and not regional_band:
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
            if wet and speed*km_pixel*60 >= 8:
                # One pixel of tolerance, as for the observed district coverage.
                nearby = ndimage.maximum_filter(np.pad(mask, 1), size=3)
                x, y = target_x-left+1, target_y-top+1
                inside = (x >= 0) & (y >= 0) & (x < nearby.shape[1]) & (y < nearby.shape[0])
                covered = districts[inside][nearby[y[inside], x[inside]]]
                for district in set(covered):
                    covering_motion.setdefault(district, []).append(velocity/speed)
        # Trace each target backwards into the latest echo footprint. Require
        # hits on multiple consecutive steps and agreement under motion perturbations.
        times = sample_times[sample_times <= horizon]
        if fitted:
            # Joint fit has a single best speed. Test sensitivity to both
            # speed and heading instead of counting that solution repeatedly.
            vx, vy = velocity
            lateral = np.array([-vy, vx])
            spread = .12 if regional_band else .15
            scenarios = [velocity, (1-spread)*velocity, (1+spread)*velocity,
                         velocity+.12*lateral, velocity-.12*lateral]
        else:
            scenarios = [velocity, *vectors, .85*velocity, 1.15*velocity]
        if turn:
            scenarios = [velocity*k for k in (.85, 1., 1.15) for _ in range(3)]
        first_hits = []
        # The low-coherence ends of bands can travel a long way along the
        # line. Narrow their forecast sooner than an individual cell's.
        support_after = 60 if single_echo and max(mask.shape)*km_pixel < 55 else 45
        if horizon > support_after:
            if not regional_band:
                stable = persistent_footprint(mask, top, left, support, velocity, turn)
            stable_times = times > support_after
        if growth:
            padding = math.ceil(3 / km_pixel)
            edge_distance = ndimage.distance_transform_edt(~np.pad(mask, padding))
        # For fragmented bands, use the same one-pixel tolerance as the
        # station observations, only on historically confirmed pixels.
        if density_fit is not None and not regional_band:
            mask = ndimage.maximum_filter(mask, size=3)
            if horizon > support_after:
                stable = ndimage.maximum_filter(stable, size=3)
        stride = 2 if density_fit is not None else 1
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
            if stride == 2:
                persistent = persistent[:-1] & hit[2:]
            # A track already arriving at analysis time may still cover the
            # point after publication. Ignore only coverage that has passed.
            persistent[times[:-stride] < age+1] = False
            first = np.where(persistent.any(axis=0), persistent.argmax(axis=0), len(times))
            first_hits.append(first)
        first_hits = np.asarray(first_hits)
        if not (first_hits < len(times)).any():
            continue
        for district, indices in dry_indices.items():
            # Preserve the arrival and bearing from raw echo matches.
            if density_fit is not None and district in resolved:
                continue
            hits = district_arrival_samples(first_hits, indices, times)
            if len(hits) < len(scenarios) - (0 if regional_band else 1):
                continue
            low, high = min(hits)-age, max(hits)-age
            if low < 1 or high-low > (30 if regional_band else 36):
                continue
            if fitted and low >= 60:
                limit = 30 if regional_band and quality >= .85 else 24
                if len(hits) < len(scenarios) or high-low > limit:
                    continue
            candidate = (math.floor(low), math.ceil(high), round(speed*km_pixel*60))
            if district not in arrivals or candidate < arrivals[district]:
                if diagnostics is not None:
                    diagnostics.setdefault("arrival_basis", {})[district] = kind
                    directions = diagnostics.setdefault("arrival_motion", {})
                    if speed*km_pixel*60 >= 8:
                        angle = turn*min(36, min(hits))
                        dx, dy = velocity
                        directions[district] = motion_bearing((dx*math.cos(angle)-dy*math.sin(angle),
                                                               dx*math.sin(angle)+dy*math.cos(angle)))
                    else:
                        directions.pop(district, None)
                arrivals[district] = candidate
                if density_fit is None:
                    resolved.add(district)
    if diagnostics is not None:
        for district, vectors in covering_motion.items():
            mean = np.mean(vectors, axis=0)
            if np.linalg.norm(mean) >= .80:
                diagnostics.setdefault("covering_motion", {})[district] = motion_bearing(mean)
    return arrivals, tracks, sorted(wet)


def load_scans(now, *, allow_archive=False):
    entries = south.frames_from_page(fetch(south.INDEX))
    if not entries:
        raise ValueError("ASCN radar index empty")
    candidates = sorted((at for at in entries if at <= now and (allow_archive or now-at <= MAX_SCAN_AGE)),
                        reverse=True)
    if not candidates:
        raise ValueError("Radar sequence stale or future dated")

    def download(at):
        try:
            data = fetch(entries[at])
            with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
                image.verify()
            return data
        except (OSError, ValueError, SyntaxError):
            return None

    required = (36, 24, 12, 0)
    downloads = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for at in candidates:
            times = {lag: at-timedelta(minutes=lag) for lag in (36, 30, 24, 18, 12, 6, 0)}
            if any(times[lag] not in entries for lag in required):
                continue
            selected = {lag: time for lag, time in times.items() if time in entries}
            for time in selected.values():
                if time not in downloads:
                    downloads[time] = pool.submit(download, time)
            images = {lag: downloads[time].result() for lag, time in selected.items()}
            if any(images[lag] is None for lag in required):
                continue
            minutes = [lag for lag, data in images.items() if lag and data is not None]
            return at, minutes, [images[lag] for lag in [*minutes, 0]], entries[at]
    raise ValueError("华南雷达暂缺可用序列，外推需要起报帧及此前 12、24、36 分钟的雷达图")


def analyze_grids(grids, red_grids, minutes, points, districts, km_pixel, age, origin=(0, 0), *, view=None):
    details = {"coverage": contact_history(grids, points, districts)}
    arrivals, tracks, wet = predict(grids, minutes, points, districts, km_pixel, age, details)
    red_details = {}
    # A band can persist while individual red cores decay and regenerate.
    red_arrivals, _, red_wet = predict(red_grids, minutes, points, districts, km_pixel, age, red_details,
                                       regional=False)
    # Display cuts must not introduce new forecast tracks or widen warnings.
    display_groups = echo_systems(grids[-1], km_pixel)
    grid_view = None if view is None else (view[0]-origin[0], view[1]-origin[1], *view[2:])
    mapped = map_tracks(details.get("vectors", []), red_details.get("vectors", []), display_groups,
                        km_pixel, dict(zip([*minutes, 0], grids)), grid_view,
                        motion_checks=details.setdefault("motion_checks", {}))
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
    district_motion = {
        color: {"current": result.pop("covering_motion", {}), "forecast": result.pop("arrival_motion", {})}
        for color, result in (("yellow", details), ("red", red_details))
    }
    return {**details, "km_pixel": km_pixel, "arrow_minutes": ARROW_MINUTES,
            "red_arrivals": red_arrivals, "red_wet": red_wet,
            "district_motion": district_motion,
            "districts": sorted(set(districts)), "frame_count": len(grids), "tracks": tracks,
            "wet_districts": wet}, arrivals


def analyze_scans(now, at, minutes, images, image_url):
    stations = mainland_stations()
    points = south.target_pixels([(s["lon"], s["lat"]) for s in stations])
    districts = np.array([s["district"] for s in stations])
    grids, red_grids = zip(*(south.decode_layers(img, core_colors=south.RED_PALETTE) for img in images))
    age = (now-at).total_seconds()/60
    view = south.display_view()
    details, arrivals = analyze_grids(grids, red_grids, minutes, points, districts, south.KM_PIXEL, age,
                                      south.CROP[:2], view=view)
    with Image.open(io.BytesIO(images[-1])) as image:
        annotations = layout(details, view, echo_mask=south.visible_echo_mask(image, view))
    return {**details, "annotations": annotations,
            "product": "ASCN", "image": image_url, "observed_at": at.astimezone(HKT).isoformat(),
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
