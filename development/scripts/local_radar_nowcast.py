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
def font(size, mono=False, bold=False):
    if mono:
        fonts = (("/System/Library/Fonts/Menlo.ttc", 0), ("DejaVuSansMono.ttf", 0))
    else:
        fonts = (("/System/Library/Fonts/Hiragino Sans GB.ttc", 2 if bold else 0),
                 ("/System/Library/Fonts/STHeiti Medium.ttc", 0),
                 (f"/usr/share/fonts/opentype/noto/NotoSansCJK-{'Bold' if bold else 'Regular'}.ttc", 0))
    for path, index in fonts:
        try:
            return ImageFont.truetype(path, size, index=index)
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


def draw_motion_arrow(draw, start, end, color, scale, uncertain):
    x1, y1 = start
    x2, y2 = end
    length = math.hypot(x2-x1,y2-y1)
    if not length:
        return
    dx, dy = (x2-x1)/length, (y2-y1)/length
    head = min(length, 5.5*scale)
    shaft = length-head
    base = x2-head*dx, y2-head*dy
    width = max(1, round(1.5*scale))
    if uncertain and shaft > 0:
        period = min(5*scale, shaft/2)
        for step in range(math.ceil(shaft/period)):
            offset = step*period
            finish = min(shaft, offset+.58*period)
            draw.line((x1+offset*dx,y1+offset*dy,x1+finish*dx,y1+finish*dy), fill=color, width=width)
    else:
        draw.line((*start,*base), fill=color, width=width)
    wing = 2.5*scale
    draw.polygon([end, (base[0]-wing*dy,base[1]+wing*dx), (base[0]+wing*dy,base[1]-wing*dx)], fill=color)


def draw_radar(image, snapshot, side):
    left, top, width, height = snapshot["image_view"]
    sx, sy = side/width, side/height

    def project(x, y):
        return (x-left)*sx, (y-top)*sy

    pane = image.crop((left, top, left+width, top+height)).convert("RGB").resize((side, side), Image.Resampling.BILINEAR)
    draw = ImageDraw.Draw(pane)
    for track in snapshot.get("system_vectors", ()):
        if track.get("outline"):
            dashed_outline(draw, [project(*point) for point in track["outline"]], "black", 3)
    annotations = snapshot.get("annotations")
    if annotations is None or snapshot.get("annotation_callouts"):
        view = snapshot["image_view"]
        annotations = radar.layout(snapshot, view, echo_mask=radar.south.visible_echo_mask(image, view))
    for annotation in annotations:
        if annotation.get("connector"):
            x1, y1, x2, y2 = annotation["connector"]
            draw.line((*project(x1,y1), *project(x2,y2)), fill="#444", width=1)
    for annotation in annotations:
        speed = annotation["speed"]
        if annotation["arrow"]:
            x1, y1, x2, y2 = annotation["arrow"]
            draw_motion_arrow(draw, project(x1,y1), project(x2,y2), "black", sx,
                              annotation.get("uncertain", speed.startswith("≈")))
        typeface = font(max(1, round(8*sx)), mono=not any(ord(char)>0x2e80 for char in speed))
        draw.text(project(*annotation["label"]), speed, "black", font=typeface,
                  anchor="mm", stroke_width=max(1,round(sx)), stroke_fill="white")
    return pane


def district_state(snapshot, arrivals, name):
    if name not in snapshot["districts"]:
        return "missing", "", False
    for color, current, forecast in (
        ("red", name in snapshot.get("red_wet", ()), snapshot.get("red_arrivals", {})),
        ("yellow", any(name in snapshot.get(key, ()) for key in ("wet_districts", "coverage", "core_wet")), arrivals),
    ):
        if current:
            return color, "影响中", False
        eta = forecast.get(name)
        if eta:
            lead = f"预计 {eta[0]} 分钟后" if eta[0] > 0 else "预计即将"
            return color, f"{lead}\n受影响", True
    return "clear", "", False


def draw_districts(snapshot, arrivals, side):
    pane = Image.new("RGB", (side, side), "#102131")
    draw = ImageDraw.Draw(pane)
    geometry = json.loads(radar.DISTRICT_GEOMETRY.read_text())
    scale = side/550
    def project(lon, lat):
        return 8 + (lon-113.73)*580*scale, (81 + (22.88-lat)*630)*scale
    outlines = []
    states = {name: district_state(snapshot, arrivals, name) for name in CENTERS}
    for feature in geometry["features"]:
        properties = feature["properties"]
        for index, polygon in enumerate(feature["geometry"]["coordinates"]):
            name = properties["name"]
            if name == "龙岗区" and min(p[0] for p in polygon[0]) > 114.33:
                name = "大鹏新区"
            color, _, predicted = ("clear", "", False) if index in properties.get("offshorePolygons", ()) else states[name]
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
        color, status, predicted = states[name]
        directions = snapshot.get("district_motion", {}).get(color, {})
        bearing = directions.get("forecast" if predicted else "current", {}).get(name)
        if bearing is not None:
            theta = math.radians(bearing)
            sine, cosine = math.sin(theta), math.cos(theta)
            arrow = [(0,-10),(6,-2),(2,-2),(2,9),(-2,9),(-2,-2),(-6,-2)]
            draw.polygon([(x+(dx*cosine-dy*sine)*scale, y+(-18+dx*sine+dy*cosine)*scale)
                          for dx, dy in arrow], fill="#fff", outline="#102131")
        draw.text((x,y), name, "#fff", font=font(15), anchor="mm", stroke_width=2, stroke_fill="#102131")
        for row, line in enumerate(status.splitlines(), 1):
            draw.text((x,y+row*14), line, "#fff", font=font(11, bold=status=="影响中"),
                      anchor="mm", stroke_width=1, stroke_fill="#102131")
    return pane


def render(image, snapshot, arrivals, output=None, *, archived=False,
           title="深圳雷达预警", source="中央气象台华南雷达拼图"):
    side, margin, gap = 574, 32, 24
    right = margin+side+gap
    board = Image.new("RGB", (2*side+2*margin+gap, 785), "#102437")
    draw = ImageDraw.Draw(board)
    draw.text((margin, 22), title, "#f3f7fb", font=font(28))
    scan = datetime.fromisoformat(snapshot["observed_at"]).astimezone(radar.HKT)
    period = "历史回放" if archived else "未来两小时降水外推"
    period += "，预计分钟数从观测时刻起算"
    draw.text((margin, 63), f"观测 {scan:%Y-%m-%d %H:%M} 北京时间  ·  {period}", "#bacfdf", font=font(15))
    for x, heading in ((margin, source), (right, "深圳分区预警")):
        draw.text((x, 102), heading, "#f3f7fb", font=font(19))
    board.paste(draw_radar(image, snapshot, side), (margin, 136))
    board.paste(draw_districts(snapshot, arrivals, side), (right, 136))
    arrow_note = ("箭头表示预计 1 小时位移，短箭头仅示移向。" if any(
        annotation.get("direction_only") for annotation in snapshot.get("annotations", ()))
        else "箭头表示预计 1 小时位移，细线连接移位后的箭头与原回波。")
    draw.text((margin, 727), "虚线框圈出成组回波。"+arrow_note, "#bacfdf", font=font(13))
    draw.text((margin, 750), "虚线箭头表示移向不确定，≈ 表示估算移速。官方预警以气象部门发布为准。", "#bacfdf", font=font(13))
    x = right
    for key, label in (("missing","资料不足"), ("clear","暂无预警"), ("yellow","黄波"), ("red","红波")):
        draw.rectangle((x, 730, x+12, 742), fill=COLORS[key])
        draw.text((x+18, 725), label, "#f3f7fb", font=font(13))
        x += 26 + math.ceil(draw.textlength(label, font=font(13)))
    draw.text((right, 750), "白箭头为风暴移向。虚线区界表示预计移入。离岛不计入预警。", "#bacfdf", font=font(13))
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
        at, minutes, images, url = radar.load_scans(now, allow_archive=True)
        archived = now-at > radar.MAX_SCAN_AGE
        print(f"使用 {at.astimezone(radar.HKT):%Y-%m-%d %H:%M} 的雷达序列"
              + ("（历史回放）。" if archived else "。"), flush=True)
        snapshot, arrivals = radar.analyze_scans(at, at, minutes, images, url)
        checks = snapshot.get("motion_checks", {})
        if checks:
            reestimated = sum(item["reestimated"] for item in checks.values())
            pending = sum(item["pending"] for item in checks.values())
            print(f"移速与移向复核后，{reestimated} 条候选轨迹重新估算，{pending} 条待定。", flush=True)
        with Image.open(BytesIO(images[-1])) as image:
            png = render(image, snapshot, arrivals, output, archived=archived)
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
