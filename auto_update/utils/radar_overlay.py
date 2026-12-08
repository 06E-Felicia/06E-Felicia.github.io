"""Collision-free radar annotations in source image coordinates."""

import math


def overlaps(box, other):
    return box[0] < other[2] and box[2] > other[0] and box[1] < other[3] and box[3] > other[1]


def contains(bounds, box):
    return bounds[0] <= box[0] and bounds[1] <= box[1] and bounds[2] >= box[2] and bounds[3] >= box[3]


def bounds(points, pad=0):
    x, y = zip(*points)
    return min(x)-pad, min(y)-pad, max(x)+pad, max(y)+pad


def closest_outline_point(points, target, view):
    """Use the visible part of the track nearest the shifted arrow."""
    nearest = None
    for (x, y), (xx, yy) in zip(points, [*points[1:], points[0]]):
        dx, dy = xx-x, yy-y
        length = math.hypot(dx, dy)
        for step in range(max(2, math.ceil(length))+1):
            fraction = step/max(2, math.ceil(length))
            px, py = x+fraction*dx, y+fraction*dy
            if contains(view, (px, py, px, py)):
                distance = math.hypot(px-target[0], py-target[1])
                if nearest is None or distance < nearest[0]:
                    nearest = distance, px, py
    return nearest


def layout(snapshot, view, arrow_minutes=60):
    left, top, width, height = view
    crop = left, top, left+width, top+height
    view = left+2, top+2, left+width-2, top+height-2
    ratio = arrow_minutes/(snapshot.get("arrow_minutes") or 30)
    tracks = [track for layer in ("system_vectors", "vectors", "core_vectors")
              for track in snapshot.get(layer, ())]
    tracks.sort(key=lambda track: not track.get("forward_propagation"))
    placed, occupied, visible_echoes = [], [], []
    for track in tracks:
        if not track.get("arrow") or track.get("speed") is None:
            continue
        x1, y1, end_x, end_y = track["arrow"]
        dx, dy = (end_x-x1)*ratio, (end_y-y1)*ratio
        length = math.hypot(dx, dy)
        if length < .01:
            continue
        footprint = track.get("outline")
        box = track.get("box") or track.get("footprint")
        if not footprint and box:
            x, y, w, h = box
            footprint = [(x,y), (x+w,y), (x+w,y+h), (x,y+h)]
        echo = bounds(footprint) if footprint else bounds([(x1,y1), (x1+dx,y1+dy)])
        if not overlaps(crop, echo):
            continue
        # Skip redundant yellow/red arrows when the smaller footprint belongs to
        # the same unboxed echo and has nearly the same displacement.
        echo_area = (echo[2]-echo[0])*(echo[3]-echo[1])
        if not track.get("outline") and echo_area and any(
            overlaps(echo, other) and math.hypot(dx-ox, dy-oy) < 9
            and (min(echo[2],other[2])-max(echo[0],other[0]))
            * (min(echo[3],other[3])-max(echo[1],other[1])) >= .7*echo_area
            for other, ox, oy in visible_echoes
        ):
            continue
        source = (x1, y1)
        arrow_box = bounds([source, (x1+dx,y1+dy)], 5)
        min_x, max_x = view[0]-arrow_box[0], view[2]-arrow_box[2]
        min_y, max_y = view[1]-arrow_box[1], view[3]-arrow_box[3]
        if min_x > max_x or min_y > max_y:
            continue
        base_x = min(max(0, min_x), max_x)
        base_y = min(max(0, min_y), max_y)
        # Preserve the original direction and 60-minute length.
        normal = -dy/length, dx/length
        shifts = [(base_x,base_y)]
        for step in (9,-9,18,-18,28,-28):
            shifts.append((min(max(base_x+step*normal[0], min_x), max_x),
                           min(max(base_y+step*normal[1], min_y), max_y)))
        speed = f'{track["speed"]:g} km/h'
        half_width, half_height = len(speed)*2.4+2, 7
        for sx, sy in dict.fromkeys(shifts):
            start, end = (x1+sx,y1+sy), (x1+dx+sx,y1+dy+sy)
            arrow = bounds([start,end], 5)
            if any(overlaps(arrow, other) for other in occupied):
                continue
            connector = None
            if footprint and math.hypot(sx, sy) > 6:
                nearest = closest_outline_point(footprint, start, view)
                if nearest is None or nearest[0] > 24:
                    continue
                connector = [*nearest[1:], *start]
                link_box = bounds([nearest[1:], start], 1)
                if any(overlaps(link_box, other) for other in occupied):
                    continue
            else:
                link_box = None
            mid_x, mid_y = (start[0]+end[0])/2,(start[1]+end[1])/2
            label_positions = [
                (mid_x, arrow[1]-half_height-2), (mid_x, arrow[3]+half_height+2),
                (arrow[0]-half_width-2, mid_y), (arrow[2]+half_width+2, mid_y),
            ]
            for lx, ly in label_positions:
                lx = min(max(lx, view[0]+half_width), view[2]-half_width)
                ly = min(max(ly, view[1]+half_height), view[3]-half_height)
                label = lx-half_width, ly-half_height, lx+half_width, ly+half_height
                if (not contains(view, label) or overlaps(arrow, label)
                        or (link_box and overlaps(label, link_box))
                        or any(overlaps(label, other) for other in occupied)):
                    continue
                placed.append(dict(arrow=[*start,*end], label=[lx,ly], speed=speed, connector=connector))
                occupied.extend([arrow,label])
                if link_box:
                    occupied.append(link_box)
                visible_echoes.append((echo, dx, dy))
                break
            else:
                continue
            break
    return placed
