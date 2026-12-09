"""Collision-free radar annotations in source image coordinates."""

import math
from unicodedata import east_asian_width


def overlaps(box, other):
    return box[0] < other[2] and box[2] > other[0] and box[1] < other[3] and box[3] > other[1]


def contains(bounds, box):
    return bounds[0] <= box[0] and bounds[1] <= box[1] and bounds[2] >= box[2] and bounds[3] >= box[3]


def bounds(points, pad=0):
    x, y = zip(*points)
    return min(x)-pad, min(y)-pad, max(x)+pad, max(y)+pad


def clip_segment(segment, box, padding=0):
    start_x, start_y, end_x, end_y = segment
    enter, leave = 0., 1.
    for start, end, low, high in ((start_x, end_x, box[0], box[2]), (start_y, end_y, box[1], box[3])):
        low, high = low-padding, high+padding
        step = end-start
        if not step:
            if not low <= start <= high:
                return None
            continue
        first, last = sorted(((low-start)/step, (high-start)/step))
        enter, leave = max(enter, first), min(leave, last)
        if enter > leave:
            return None
    return enter, leave


def segment_hits_box(segment, box, padding=0):
    return clip_segment(segment, box, padding) is not None


def segments_touch(first, second, padding):
    """Check a narrow strip along the first line, including its ends."""
    x, y, xx, yy = first
    length = math.hypot(xx-x, yy-y)
    if not length:
        return segment_hits_box(second, (x, y, x, y), padding)
    dx, dy = (xx-x)/length, (yy-y)/length

    def project(px, py):
        return (px-x)*dx+(py-y)*dy, (py-y)*dx-(px-x)*dy

    return segment_hits_box((*project(*second[:2]), *project(*second[2:])),
                            (0, 0, length, 0), padding)


def distance_to_segment(point, segment):
    x, y, end_x, end_y = segment
    dx, dy = end_x-x, end_y-y
    length_squared = dx*dx+dy*dy
    along = ((point[0]-x)*dx+(point[1]-y)*dy)/length_squared if length_squared else 0
    fraction = min(1, max(0, along))
    return math.hypot(point[0]-x-fraction*dx, point[1]-y-fraction*dy)


def track_footprint(track):
    if track.get("outline"):
        return track["outline"]
    box = track.get("box") or track.get("footprint")
    if box:
        x, y, w, h = box
        return [(x,y), (x+w,y), (x+w,y+h), (x,y+h)]
    return None


def crosses_outline(segment, footprint, envelope):
    if not segment_hits_box(segment, envelope, 1):
        return False
    x, y = segment[:2]
    inside = False
    for (ax, ay), (bx, by) in zip(footprint, [*footprint[1:], footprint[0]]):
        if segments_touch((ax,ay,bx,by), segment, 1):
            return True
        if (ay > y) != (by > y) and x < ax+(bx-ax)*(y-ay)/(by-ay):
            inside = not inside
    return inside


def closest_outline_point(points, target, view):
    nearest = None
    for (x, y), (xx, yy) in zip(points, [*points[1:], points[0]]):
        visible = clip_segment((x,y,xx,yy), view)
        if visible is None:
            continue
        dx, dy = xx-x, yy-y
        along = ((target[0]-x)*dx+(target[1]-y)*dy)/(dx*dx+dy*dy) if dx or dy else 0
        fraction = min(max(along, visible[0]), visible[1])
        px, py = x+fraction*dx, y+fraction*dy
        distance = math.hypot(px-target[0], py-target[1])
        if nearest is None or distance < nearest[0]:
            nearest = distance, px, py
    return nearest


def grid_positions(preferred, area):
    left, top, right, bottom = area
    x, y = preferred
    positions = [(min(max(x,left),right), min(max(y,top),bottom))]
    xs = [left, *range(math.ceil(left), math.floor(right)+1, 7), right]
    ys = [top, *range(math.ceil(top), math.floor(bottom)+1, 7), bottom]
    positions.extend(sorted({(px,py) for px in xs for py in ys}, key=lambda p: (
        math.hypot(p[0]-x,p[1]-y), p[1], p[0])))
    return positions


def label_width(text):
    return sum(8 if east_asian_width(char) in ("W", "F") else 4.8 for char in text)+4


def layout(snapshot, view, arrow_minutes=60, *, echo_mask=None):
    left, top, width, height = view
    crop = left, top, left+width, top+height
    view = left+2, top+2, left+width-2, top+height-2
    ratio = arrow_minutes/(snapshot.get("arrow_minutes") or 30)
    tracks = [track for layer in ("system_vectors", "vectors", "core_vectors")
              for track in snapshot.get(layer, ())]
    tracks.sort(key=lambda track: (bool(track.get("uncertain")), not track.get("forward_propagation"),
                                  bool(track.get("approximate"))))
    footprints = [track_footprint(track) for track in tracks]
    vectors = [tuple((end-start)*ratio for start,end in zip(arrow[:2],arrow[2:])) if arrow else (0,0)
               for arrow in (track.get("arrow") for track in tracks)]
    intended = [(*arrow[:2], arrow[0]+dx, arrow[1]+dy) if arrow else None
                for arrow, (dx,dy) in zip((track.get("arrow") for track in tracks), vectors)]
    obstacles = [(footprint, bounds(footprint)) for footprint in footprints if footprint]
    placed, lines, labels, leaders, pairs = [], [], [], [], []
    displaced, stationary = [], []

    def line_occupied(segment, padding):
        return (any(segment_hits_box(segment, label, padding) for label in labels)
                or any(segments_touch(segment, other, padding+other_padding) for other, other_padding in lines))

    def label_open(box):
        spaced = (box[0]-6, box[1]-6, box[2]+6, box[3]+6)
        return (not any(overlaps(spaced, other) for other in labels)
                and not any(segment_hits_box(line, box, pad+2) for line, pad in lines)
                and not any(segment_hits_box(line, box, 1) for line in leaders))

    def echo_pixels(box, footprint):
        if echo_mask is None:
            return int(bool(footprint) and overlaps(box, bounds(footprint)))
        x1, y1 = math.floor(box[0]-left), math.floor(box[1]-top)
        x2, y2 = math.ceil(box[2]-left), math.ceil(box[3]-top)
        return int(echo_mask[y1:y2, x1:x2].sum())

    def connect(footprint, target):
        nearest = closest_outline_point(footprint, target, view) if footprint else None
        if nearest is None or nearest[0] < 3:
            return None
        return [*nearest[1:], *target]

    def add(arrow, label, box, speed, connector, uncertain, direction_only=False):
        placed.append(dict(arrow=arrow, label=list(label), speed=speed, connector=connector,
                           uncertain=uncertain, direction_only=direction_only))
        labels.append(box)
        if arrow:
            lines.append((arrow, 3))
            pairs.append((label, arrow, distance_to_segment(label, arrow)))
        if connector:
            leaders.append(connector)

    def place_arrow(source, vector, footprint, speed, uncertain, *, local=False,
                    relaxed=False, direction_only=False, upcoming=()):
        x1, y1 = source
        dx, dy = vector
        length = math.hypot(dx, dy)
        along_x, along_y = dx/length, dy/length
        arrow_box = bounds([source, (x1+dx,y1+dy)], 5)
        min_x, max_x = view[0]-arrow_box[0], view[2]-arrow_box[2]
        min_y, max_y = view[1]-arrow_box[1], view[3]-arrow_box[3]
        if min_x > max_x or min_y > max_y:
            return False
        if local:
            base_x, base_y = min(max(0,min_x),max_x), min(max(0,min_y),max_y)
            shifts = [(min(max(base_x+a*along_x-b*along_y,min_x),max_x),
                       min(max(base_y+a*along_y+b*along_x,min_y),max_y))
                      for a in (0, -10, 10, -20, 20) for b in (0, 9, -9, 18, -18, 28, -28)]
        else:
            shifts = grid_positions((0,0), (min_x,min_y,max_x,max_y))
        half_width, half_height = label_width(speed)/2, 7
        normal_clearance = abs(along_y)*half_width+abs(along_x)*half_height+5
        foreign = [(outline, envelope) for outline, envelope in obstacles if outline is not footprint]
        fallback = None
        for sx, sy in dict.fromkeys(shifts):
            start, end = (x1+sx,y1+sy), (x1+dx+sx,y1+dy+sy)
            line = [*start, *end]
            if line_occupied(line, 3) or (not relaxed and any(segments_touch(line, link, 4) for link in leaders)):
                continue
            if any(distance_to_segment(label, line) < own_distance+5 for label, _, own_distance in pairs):
                continue
            if not relaxed and any(crosses_outline(line, outline, envelope) for outline, envelope in foreign):
                continue
            connector = connect(footprint, start) if math.hypot(sx,sy) > 3 else None
            if connector:
                blocked = (any(segment_hits_box(connector, label, 1) for label in labels)
                           if relaxed else line_occupied(connector, 1))
                if blocked or (local and math.dist(connector[:2], connector[2:]) > 24):
                    continue
                if not relaxed and any(segments_touch(connector, link, 2) for link in leaders):
                    continue
            arrow = bounds([start,end], 5)
            mid_x, mid_y = (start[0]+end[0])/2, (start[1]+end[1])/2
            neighbors = [other for other in upcoming if other and not segments_touch(line, other, 8)]
            for offset in (0, -10, 10):
                candidates = ((mid_x+offset*along_x-along_y*normal_clearance, mid_y+offset*along_y+along_x*normal_clearance),
                              (mid_x+offset*along_x+along_y*normal_clearance, mid_y+offset*along_y-along_x*normal_clearance),
                              (mid_x+offset, arrow[1]-half_height-2), (mid_x+offset, arrow[3]+half_height+2),
                              (arrow[0]-half_width-2, mid_y+offset), (arrow[2]+half_width+2, mid_y+offset))
                for lx, ly in candidates:
                    lx = min(max(lx, view[0]+half_width), view[2]-half_width)
                    ly = min(max(ly, view[1]+half_height), view[3]-half_height)
                    label = lx-half_width, ly-half_height, lx+half_width, ly+half_height
                    distance = distance_to_segment((lx,ly), line)
                    if (contains(view, label) and label_open(label)
                            and not segment_hits_box(line, label, 3)
                            and not any(distance_to_segment((lx,ly), other) < distance+5 for _, other, _ in pairs)
                            and not (connector and segment_hits_box(connector, label, 1))):
                        candidate = line, (lx,ly), label, speed, connector, uncertain, direction_only
                        if any(distance_to_segment((lx,ly), other) < distance+5 for other in neighbors):
                            if fallback is None:
                                fallback = candidate
                            continue
                        add(*candidate)
                        return True
        if fallback:
            add(*fallback)
            return True
        return False

    for index, (track, footprint, vector) in enumerate(zip(tracks, footprints, vectors)):
        arrow = track.get("arrow")
        if not footprint and not arrow:
            continue
        echo = bounds(footprint) if footprint else bounds((arrow[:2], arrow[2:]))
        if not overlaps(crop, echo):
            continue
        center = (track.get("x", (echo[0]+echo[2])/2), track.get("y", (echo[1]+echo[3])/2))
        direction_reliable = track.get("direction_reliable")
        uncertain = (not direction_reliable if direction_reliable is not None
                     else bool(track.get("uncertain") or track.get("approximate")))
        speed = track.get("speed")
        if math.hypot(*vector) < .01:
            stationary.append((center, footprint, "待定" if speed is None else "≈0", uncertain, None))
            continue
        note = "待定" if speed is None else f"≈{speed:.0f} km/h" if track.get("approximate") else f"{speed:g} km/h"
        item = arrow[:2], vector, footprint, note, uncertain
        if not place_arrow(*item, local=True, upcoming=intended[index+1:]):
            displaced.append((center, item))

    for center, item in displaced:
        if place_arrow(*item) or place_arrow(*item, relaxed=True):
            continue
        _, (dx,dy), footprint, note, uncertain = item
        length = math.hypot(dx,dy)
        short = 11*dx/length, 11*dy/length
        if not place_arrow(center, short, footprint, note, uncertain, direction_only=True):
            stationary.append((center, footprint, note, uncertain, short))

    for center, footprint, note, uncertain, short in stationary:
        # Reserve the same amount of space for full-width text in PNG and SVG.
        arrow_room = 18 if short else 0
        label_half_width = min((label_width(note)+arrow_room)/2, (view[2]-view[0])/2)
        height = 7
        positions = grid_positions(center, (view[0]+label_half_width, view[1]+height,
                                           view[2]-label_half_width, view[3]-height))
        candidates = [((x, y), (x-label_half_width, y-height, x+label_half_width, y+height)) for x,y in positions]
        candidates.sort(key=lambda pair: (echo_pixels(pair[1], footprint), math.dist(pair[0], center)))
        for (x, y), label in candidates:
            if not label_open(label) or any(distance_to_segment((x,y), line) < 12 for line, _ in lines):
                continue
            connector = connect(footprint, (x, y-height if center[1]<y else y+height))
            if not connector or not any(segment_hits_box(connector, other, 1) for other in labels):
                break
        else:
            (x, y), label = min(candidates, key=lambda pair: sum(overlaps(pair[1], b) for b in labels))
            connector = None
        arrow = None
        if short:
            ax = label[0]+arrow_room/2
            dx, dy = short
            arrow = [ax-dx/2,y-dy/2,ax+dx/2,y+dy/2]
        add(arrow, (x+arrow_room/2,y), label, note, connector, uncertain, direction_only=bool(short))
    return placed
