"""从 OpenStreetMap Overpass API 下载上海市的步行/骑行路网与轨道交通数据。

用法: python scripts/fetch_osm.py [--only roads|metro]
输出: data/raw/roads_*.json, data/raw/metro.json
"""
import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")

ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]

AREA = 'area["boundary"="administrative"]["admin_level"="4"]["name"="上海市"]->.sh;'

HIGHWAY_RE = (
    "^(trunk|trunk_link|primary|primary_link|secondary|secondary_link|tertiary|tertiary_link|"
    "unclassified|residential|living_street|service|pedestrian|footway|path|steps|cycleway|"
    "track|corridor|road|bridleway)$"
)

# 上海市范围 (lat_min, lon_min, lat_max, lon_max)，切成网格分块下载，避免单次请求过大
BBOX = (30.66, 120.85, 31.88, 122.13)
ROWS, COLS = 3, 3


def overpass(query: str, label: str) -> dict:
    data = urllib.parse.urlencode({"data": query}).encode()
    last_err = None
    for attempt in range(6):
        url = ENDPOINTS[attempt % len(ENDPOINTS)]
        try:
            req = urllib.request.Request(url, data=data, headers={"User-Agent": "Where2Go-isochrone/0.1"})
            t0 = time.time()
            with urllib.request.urlopen(req, timeout=900) as r:
                raw = r.read()
            print(f"  [{label}] {url} -> {len(raw) / 1e6:.1f} MB in {time.time() - t0:.0f}s")
            obj = json.loads(raw)
            if obj.get("remark") and "error" in obj["remark"].lower():
                raise RuntimeError(obj["remark"])
            return obj
        except Exception as e:  # noqa: BLE001
            last_err = e
            print(f"  [{label}] {url} failed: {e}; retrying...", file=sys.stderr)
            time.sleep(10 + attempt * 10)
    raise RuntimeError(f"Overpass failed for {label}: {last_err}")


def fetch_roads():
    lat0, lon0, lat1, lon1 = BBOX
    dlat, dlon = (lat1 - lat0) / ROWS, (lon1 - lon0) / COLS
    for i in range(ROWS):
        for j in range(COLS):
            out = os.path.join(RAW, f"roads_{i}_{j}.json")
            if os.path.exists(out):
                print(f"skip {out}")
                continue
            bb = f"{lat0 + i * dlat:.4f},{lon0 + j * dlon:.4f},{lat0 + (i + 1) * dlat:.4f},{lon0 + (j + 1) * dlon:.4f}"
            q = (
                f"[out:json][timeout:900][maxsize:1073741824];{AREA}"
                f'(way["highway"~"{HIGHWAY_RE}"](area.sh)({bb}););'
                "out body qt;>;out body qt;"
            )
            obj = overpass(q, f"roads {i},{j}")
            with open(out, "w", encoding="utf-8") as f:
                json.dump(obj, f, ensure_ascii=False)


def fetch_metro():
    out = os.path.join(RAW, "metro.json")
    q = (
        f"[out:json][timeout:600];{AREA}"
        "("
        'relation["route"~"^(subway|light_rail|monorail|train)$"](area.sh);'
        ")->.routes;"
        "("
        ".routes;"
        'node["railway"="subway_entrance"](area.sh);'
        'node["railway"="station"](area.sh);'
        'node["public_transport"="station"](area.sh);'
        'relation["public_transport"="stop_area"](area.sh);'
        ");"
        "out body qt;>;out body qt;"
    )
    obj = overpass(q, "metro")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["roads", "metro"])
    args = ap.parse_args()
    os.makedirs(RAW, exist_ok=True)
    if args.only in (None, "metro"):
        fetch_metro()
    if args.only in (None, "roads"):
        fetch_roads()


if __name__ == "__main__":
    main()
