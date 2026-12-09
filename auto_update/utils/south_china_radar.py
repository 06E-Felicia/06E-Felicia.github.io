"""South China composite radar from the National Meteorological Centre."""
import io
import re
from datetime import datetime, timezone

import numpy as np
from PIL import Image
from scipy import ndimage

INDEX = "https://www.nmc.cn/publish/radar/huanan.html"
IMAGE_PREFIX = "https://image.nmc.cn/product/"
IMAGE_WIDTH = 990
IMAGE_HEIGHT = 959
CROP = (475, 95, 950, 565)
KM_PIXEL = 1.36
DISPLAY_RADIUS_KM = 200
SHENZHEN_CENTER = (114.0579, 22.5431)
# Local affine registration against the Natural Earth coast around the Pearl
# River Delta. Coordinates describe this specific published ASCN image layout.
IMAGE_PROJECTION = ((71.2053, .4128, 721.3561), (.4473, -78.9261, 321.5138))
PALETTE = np.array([
    (109, 250, 61), (0, 216, 0), (1, 144, 0), (255, 255, 0),
    (231, 192, 0), (255, 144, 0), (255, 0, 0), (214, 0, 0),
    (192, 0, 0), (255, 0, 240), (150, 0, 180), (173, 144, 240),
])
# NMC ASCN legend bins increase by 5 dBZ, beginning at 15 here.
FORECAST_PALETTE = PALETTE[3:]  # Yellow, 30 dBZ and above.
CORE_PALETTE = PALETTE[5:]  # Orange, 40 dBZ and above.
RED_PALETTE = PALETTE[6:]  # Red or a higher color on the radar scale.
FRAME_URL = re.compile(
    r'https://image\.nmc\.cn/product/\d{4}/\d{2}/\d{2}/RDCP/'
    r'SEVP_AOC_RDCP_SLDAS3_ECREF_ASCN_L88_PI_(\d{12})\d{5}\.PNG'
)


def frames_from_page(data):
    entries = {}
    for match in FRAME_URL.finditer(data.decode("utf-8", errors="replace")):
        at = datetime.strptime(match[1], "%Y%m%d%H%M").replace(tzinfo=timezone.utc)
        entries[at] = match[0]
    return entries


def target_pixels(coordinates):
    points = np.asarray(coordinates)
    centered = points - [114, 22.5]
    image_points = centered @ np.asarray(IMAGE_PROJECTION)[:, :2].T + np.asarray(IMAGE_PROJECTION)[:, 2]
    return image_points - CROP[:2] - .5


def display_view():
    # Keep the view and trajectories in the input raster's pixel coordinates.
    center = target_pixels([SHENZHEN_CENTER])[0] + np.asarray(CROP[:2]) + .5
    radius = round(DISPLAY_RADIUS_KM / KM_PIXEL)
    return [round(center[0])-radius, round(center[1])-radius, 2*radius, 2*radius]


def visible_echo_mask(image, view):
    """Find visible precipitation colors, including weak echoes, for label placement."""
    left, top, width, height = view
    rgb = np.asarray(image.crop((left, top, left+width, top+height)).convert("RGB"))
    echo = np.zeros((height, width), dtype=bool)
    for color in ((100, 231, 235), (0, 236, 236), (1, 160, 246), *PALETTE):
        echo |= np.all(rgb == color, axis=2)
    return ndimage.maximum_filter(echo, size=3)


def decode_layers(data, archived=False, *, core_colors=CORE_PALETTE):
    with Image.open(io.BytesIO(data)) as image:
        if image.format != "PNG" or image.size not in ((990, 959), (990, 958)):
            raise ValueError("Unexpected ASCN image format")
        # Legend sample detects changes in the raster layout before issuing
        # warnings. Archived video frames have modest compression artefacts.
        key = np.asarray(image.convert("RGB").crop((240, 891, 241, 892))).astype(int)[0, 0]
        tolerance = 24 if archived else 2
        if abs(key - PALETTE[0]).max() > tolerance:
            raise ValueError("Unexpected ASCN reflectivity legend")
        rgb = np.asarray(image.convert("RGB").crop(CROP), dtype=np.int16)
    masks = []
    for colors in (FORECAST_PALETTE, core_colors):
        match = np.zeros(rgb.shape[:2], dtype=bool)
        for color in colors:
            delta = abs(rgb - color)
            match |= delta.max(axis=2) <= tolerance
        masks.append(ndimage.gaussian_filter(match.astype(np.float32), .85) >= .32)
    return masks
