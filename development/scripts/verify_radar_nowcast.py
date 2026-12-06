"""Score independent radar analyses against withheld subsequent HKO scans; no disk cache."""
import argparse
import json
import statistics
import sys
from urllib.error import HTTPError
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from auto_update.utils import radar_nowcast as radar
import numpy as np


def evaluate(start, cases):
    box = radar.frames_from_index(radar.fetch(radar.INDEX))[-1][2]
    points, districts = radar.target_grid(box)
    km = (box[3]-box[1])*111.2/radar.SIZE
    x, y = np.rint(points).astype(int).T
    scores, errors = Counter(), []
    for index in range(cases):
        issue = start + timedelta(hours=index*3)
        offsets = list(range(-36, 127, 6))

        def load(offset):
            at = issue + timedelta(minutes=offset)
            for second in ("01", "02", "00", "03"):
                url = radar.BASE + at.strftime("%Y%m%d%H%M") + second + "_rad_256.png"
                try:
                    return radar.decode(radar.fetch(url))
                except HTTPError as error:
                    if error.code != 404:
                        raise
            raise ValueError(f"Missing scan at {at}")

        try:
            with ThreadPoolExecutor(max_workers=4) as pool:
                grids = list(pool.map(load, offsets))
        except (OSError, ValueError) as error:
            print(f"{issue}: {error}", file=sys.stderr)
            scores["incomplete_cases"] += 1
            continue
        pred, _, wet = radar.predict(grids[:7], [36, 30, 24, 18, 12, 6], points, districts, km, 0)
        scores["complete_cases"] += 1
        observed = np.stack([grid[y, x] for grid in grids[6:]])
        for district in set(districts)-set(wet):
            contact = observed[:, districts == district].any(axis=1)
            starts = np.flatnonzero(contact[:-1] & contact[1:])
            arrival = int(starts[0])*6 if len(starts) else None
            issued = district in pred and pred[district][0] >= 60
            occurred = arrival is not None and 60 <= arrival <= 120
            if issued and occurred:
                scores["hits"] += 1
                errors.append(abs(sum(pred[district][:2])/2-arrival))
            elif issued:
                scores["false_alarms"] += 1
            elif occurred:
                scores["misses"] += 1
            else:
                scores["correct_negatives"] += 1
    hits, false, misses = [scores[k] for k in ("hits", "false_alarms", "misses")]
    return dict(start=start.isoformat(), cases=cases, counts=dict(scores),
                precision=hits/(hits+false) if hits+false else None,
                recall=hits/(hits+misses) if hits+misses else None,
                arrival_mae_minutes=statistics.mean(errors) if errors else None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("start", help="First archived analysis, YYYY-MM-DDTHH:MM in HKT")
    parser.add_argument("--cases", type=int, default=4)
    args = parser.parse_args()
    start = datetime.fromisoformat(args.start).replace(tzinfo=radar.HKT)
    if start.minute % 6 or args.cases < 1:
        parser.error("Use a six-minute radar slot and at least one case")
    print(json.dumps(evaluate(start, args.cases), ensure_ascii=False))
