"""Run the production rain nowcast locally and preview one image."""
import argparse
from datetime import datetime
from functools import lru_cache
from io import BytesIO
import json
import math
from pathlib import Path
import subprocess
import sys
from tempfile import NamedTemporaryFile

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from auto_update.utils import radar_nowcast as radar
from auto_update.utils.util_thunder import china_now

PREVIEW_SCRIPT = Path(__file__).with_name("radar_image_preview.js")
COLORS = {"missing": "#505964", "clear": "#456878", "yellow": "#d3a52c", "red": "#c53849"}
CENTERS = {
    "罗湖区": (114.14, 22.59), "福田区": (114.055, 22.545), "南山区": (113.94, 22.57),
    "宝安区": (113.86, 22.68), "龙岗区": (114.22, 22.73), "大鹏新区": (114.49, 22.58),
    "盐田区": (114.28, 22.61), "龙华区": (114.04, 22.69), "坪山区": (114.36, 22.70),
    "光明区": (113.94, 22.77),
}


@lru_cache
def font(size, mono=False):
    paths = ("/System/Library/Fonts/Menlo.ttc", "DejaVuSansMono.ttf") if mono else (
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    )
    for path in paths:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def dashed_outline(draw, points, color, width, dash=9, gap=5):
    offset = 0
    for first, last in zip(points, [*points[1:], points[0]]):
        x, y = first
        dx, dy = last[0]-x, last[1]-y
        length = math.hypot(dx, dy)
        start = -offset
        while start < length:
            low, high = max(0, start), min(length, start+dash)
            if low < high:
                draw.line([(x+dx*low/length, y+dy*low/length),
                           (x+dx*high/length, y+dy*high/length)], fill=color, width=width)
            start += dash+gap
        offset = (offset+length) % (dash+gap)


def overlaps(box, other):
    return box[0]<other[2] and box[2]>other[0] and box[1]<other[3] and box[3]>other[1]


def contains(bounds, box):
    return (bounds[0] <= box[0] and bounds[1] <= box[1]
            and box[2] <= bounds[2] and box[3] <= bounds[3])


def fit_arrow(coords, box, view):
    if box[2]-box[0] > view[2]-view[0] or box[3]-box[1] > view[3]-view[1]:
        return None
    dx = min(max(0, view[0]-box[0]), view[2]-box[2])
    dy = min(max(0, view[1]-box[1]), view[3]-box[3])
    x1, y1, x2, y2 = coords
    return (x1+dx, y1+dy, x2+dx, y2+dy), (box[0]+dx, box[1]+dy, box[2]+dx, box[3]+dy)


def draw_radar(image, snapshot, side):
    left, top, width, height = snapshot["image_view"]
    sx, sy = side/width, side/height
    def project(x, y):
        return (x-left)*sx, (y-top)*sy
    pane = image.crop((left, top, left+width, top+height)).convert("RGB").resize((side, side), Image.Resampling.BILINEAR)
    draw = ImageDraw.Draw(pane)
    crop = (0, 0, side, side)
    view = (2, 2, side-2, side-2)
    arrow_scale = radar.ARROW_MINUTES / snapshot.get("arrow_minutes", 30)
    arrows = []
    for layer in ("vectors", "core_vectors", "system_vectors"):
        for track in snapshot.get(layer, []):
            outline = track.get("outline")
            if outline:
                dashed_outline(draw, [project(*p) for p in outline], "black", 3)
            if track.get("arrow") is None:
                continue
            x1, y1 = project(*track["arrow"][:2])
            x2, y2 = project(*track["arrow"][2:])
            x2, y2 = x1+(x2-x1)*arrow_scale, y1+(y2-y1)*arrow_scale
            arrow_box = (min(x1,x2)-8, min(y1,y2)-8, max(x1,x2)+8, max(y1,y2)+8)
            footprint = outline
            if not footprint and track.get("footprint"):
                x, y, w, h = track["footprint"]
                footprint = [(x, y), (x+w, y+h)]
            echo_box = arrow_box
            if footprint:
                px, py = zip(*(project(*point) for point in footprint))
                echo_box = (min(px), min(py), max(px), max(py))
            if (x1, y1) != (x2, y2) and overlaps(echo_box, crop):
                placed = fit_arrow((x1, y1, x2, y2), arrow_box, view)
                if placed:
                    arrows.append((*placed, track["speed"]))
    obstacles = [box for _, box, _ in arrows]
    typeface = font(15, mono=True)
    for (x1,y1,x2,y2), (west,north,east,south), speed in arrows:
        text = f"{speed:g} km/h"
        text_left, text_top, text_right, text_bottom = draw.textbbox(
            (0, 0), text, font=typeface, anchor="mm", stroke_width=2)
        w, h = text_right-text_left, text_bottom-text_top
        x, y = (x1+x2)/2, (y1+y2)/2
        places = [(east+3+w/2,y,0,h,1,0,x2-x1), (west-3-w/2,y,0,h,-1,0,x1-x2),
                  (x,south+3+h/2,w/2,0,0,1,y2-y1), (x,north-3-h/2,w/2,0,0,-1,y1-y2)]
        places.sort(key=lambda place: -place[-1])
        offsets = [(distance, shift) for distance in (0, 26, 52) for shift in (0,-1,1,-2,2)]
        for distance, shift in offsets:
            for px,py,dx,dy,nx,ny,_ in places:
                cx = min(view[2]-text_right, max(view[0]-text_left, px+shift*dx+distance*nx))
                cy = min(view[3]-text_bottom, max(view[1]-text_top, py+shift*dy+distance*ny))
                box = draw.textbbox((cx,cy), text, font=typeface, anchor="mm", stroke_width=2)
                if contains(view, box) and not any(overlaps(box, other) for other in obstacles):
                    draw.text((cx,cy), text, "black", font=typeface, anchor="mm", stroke_width=2, stroke_fill="white")
                    obstacles.append(box)
                    break
            else:
                continue
            break
    for (x1,y1,x2,y2), _, _ in arrows:
        length = math.hypot(x2-x1,y2-y1)
        if not length:
            continue
        dx,dy = (x2-x1)/length, (y2-y1)/length
        head = min(length, 11)
        base = (x2-head*dx,y2-head*dy)
        draw.line((x1,y1,*base), fill="black", width=3)
        draw.polygon([(x2,y2), (base[0]-5*dy,base[1]+5*dx), (base[0]+5*dy,base[1]-5*dx)], fill="black")
    return pane


def district_state(snapshot, arrivals, name):
    if name not in snapshot["districts"]:
        return "missing", "", False
    if name in snapshot["red_wet"]:
        return "red", "影响中", False
    red = snapshot["red_arrivals"].get(name)
    if red:
        return "red", f"预计 {red[0]} 分钟后\n受影响", True
    if name in snapshot["wet_districts"] or name in snapshot["coverage"]:
        return "yellow", "影响中", False
    yellow = arrivals.get(name)
    if yellow:
        return "yellow", f"预计 {yellow[0]} 分钟后\n受影响", True
    return "clear", "", False


def draw_districts(snapshot, arrivals, side):
    pane = Image.new("RGB", (side, side), "#102131")
    draw = ImageDraw.Draw(pane)
    geometry = json.loads((ROOT/"assets/data/vacation-shenzhen.json").read_text())
    scale = side/550
    def project(lon, lat):
        return 8 + (lon-113.73)*580*scale, (81 + (22.88-lat)*630)*scale
    outlines = []
    states = {name: district_state(snapshot, arrivals, name) for name in CENTERS}
    for feature in geometry["features"]:
        for polygon in feature["geometry"]["coordinates"]:
            name = feature["properties"]["name"]
            if name == "龙岗区" and min(p[0] for p in polygon[0]) > 114.33:
                name = "大鹏新区"
            color, _, predicted = states[name]
            rings = [[project(*point) for point in ring] for ring in polygon]
            draw.polygon(rings[0], fill=COLORS[color])
            for hole in rings[1:]:
                draw.polygon(hole, fill="#102131")
            outlines.extend((ring, predicted) for ring in rings)
    for ring,predicted in outlines:
        if predicted:
            dashed_outline(draw, ring, "#e5edf1", 2, 5, 3)
        else:
            draw.line([*ring, ring[0]], fill="#b8c9d2", width=1)
    for name, coords in CENTERS.items():
        x,y = project(*coords)
        draw.text((x,y), name, "#fff", font=font(15), anchor="mm", stroke_width=2, stroke_fill="#102131")
        for row, line in enumerate(states[name][1].splitlines(), 1):
            draw.text((x,y+row*14), line, "#fff", font=font(11), anchor="mm", stroke_width=1, stroke_fill="#102131")
    return pane


def render(image, snapshot, arrivals, output=None, *, title="深圳雷达预警", source="中央气象台华南雷达拼图"):
    side, margin, gap = 574, 32, 24
    right = margin+side+gap
    board = Image.new("RGB", (2*side+2*margin+gap, 785), "#102437")
    draw = ImageDraw.Draw(board)
    draw.text((margin, 22), title, "#f3f7fb", font=font(28))
    scan = datetime.fromisoformat(snapshot["observed_at"]).astimezone(radar.HKT)
    draw.text((margin, 63), f"观测 {scan:%Y-%m-%d %H:%M} 北京时间  ·  未来两小时降水外推", "#bacfdf", font=font(15))
    for x, heading in ((margin, source), (right, "深圳分区预警")):
        draw.text((x, 102), heading, "#f3f7fb", font=font(19))
    board.paste(draw_radar(image, snapshot, side), (margin, 136))
    board.paste(draw_districts(snapshot, arrivals, side), (right, 136))
    draw.text((margin, 727), "虚线框圈出成组回波。箭头表示预计 1 小时位移，贴边时平移至图内。", "#bacfdf", font=font(13))
    draw.text((margin, 750), "图中反映高空雷达回波，官方预警以气象部门发布为准。", "#bacfdf", font=font(13))
    x = right
    for key, label in (("missing","资料不足"), ("clear","暂无预警"), ("yellow","黄波"), ("red","红波")):
        draw.rectangle((x, 730, x+12, 742), fill=COLORS[key])
        draw.text((x+18, 725), label, "#f3f7fb", font=font(13))
        x += 26 + math.ceil(draw.textlength(label, font=font(13)))
    draw.text((right, 750), "区界虚线表示预计移入，分钟数为最早到达区内代表点的时间。", "#bacfdf", font=font(13))
    if output is None:
        with BytesIO() as png:
            board.save(png, format="PNG")
            return png.getvalue()
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent, suffix=".png", delete=False) as handle:
        temporary = Path(handle.name)
    try:
        board.save(temporary, format="PNG", optimize=True)
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Export a PNG to the given path")
    parser.add_argument("--open", action="store_true", help="Open an exported PNG in macOS Preview")
    args = parser.parse_args()
    output = args.output.expanduser().resolve() if args.output else None
    print("正在读取华南雷达并运行外推…", flush=True)
    try:
        now = china_now()
        at,minutes,images,url = radar.load_scans(now)
        snapshot,arrivals = radar.analyze_scans(now, at, minutes, images, url)
        with Image.open(BytesIO(images[-1])) as image:
            png = render(image, snapshot, arrivals, output)
        if output is None:
            return subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", str(PREVIEW_SCRIPT)],
                                  input=png, check=False).returncode
    except (OSError, ValueError) as error:
        print(f"生成预警图失败：{error}", file=sys.stderr)
        return 1
    print(f"已生成 {output}")
    if args.open:
        return subprocess.call(["open", "-a", "Preview", str(output)])
    return 0


if __name__ == "__main__":
    sys.exit(main())
