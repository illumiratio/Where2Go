"""通用化 Overpass API 路网与轨道交通下载工具。

用法:
  python scripts/fetch_osm.py --city wuhan
  python scripts/fetch_osm.py --city beijing --only metro
  python scripts/fetch_osm.py --all --only roads
输出:
  data/raw/<city_id>/roads_i_j.json
  data/raw/<city_id>/metro.json
"""
import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC_PATH = os.path.join(ROOT, "scripts", "cities_spec.json")
RAW_ROOT = os.path.join(ROOT, "data", "raw")

ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]

HIGHWAY_RE = (
    "^(trunk|trunk_link|primary|primary_link|secondary|secondary_link|tertiary|tertiary_link|"
    "unclassified|residential|living_street|service|pedestrian|footway|path|steps|cycleway|"
    "track|corridor|road|bridleway)$"
)


def load_spec():
    with open(SPEC_PATH, encoding="utf-8") as f:
        return json.load(f)


def area_clause(city: dict) -> str:
    rel_id = city.get("osmRelationId")
    if rel_id:
        return f"rel({rel_id});map_to_area->.city;"
    lv = city.get("adminLevel", "4")
    nm = city["osmName"]
    return f'area["boundary"="administrative"]["admin_level"="{lv}"]["name"="{nm}"]->.city;'


def overpass(query: str, label: str) -> dict:
    data = urllib.parse.urlencode({"data": query}).encode()
    last_err = None
    for attempt in range(6):
        url = ENDPOINTS[attempt % len(ENDPOINTS)]
        try:
            req = urllib.request.Request(url, data=data, headers={"User-Agent": "Where2Go-isochrone/0.2"})
            t0 = time.time()
            with urllib.request.urlopen(req, timeout=900) as r:
                raw = r.read()
            print(f"  [{label}] {url} -> {len(raw) / 1e6:.1f} MB in {time.time() - t0:.0f}s", flush=True)
            if len(raw) == 0:
                raise RuntimeError("Empty response body")
            obj = json.loads(raw)
            if obj.get("remark") and "error" in obj["remark"].lower():
                raise RuntimeError(obj["remark"])
            return obj
        except Exception as e:  # noqa: BLE001
            last_err = e
            print(f"  [{label}] {url} failed: {e}; retrying...", file=sys.stderr, flush=True)
            time.sleep(10 + attempt * 10)
    raise RuntimeError(f"Overpass failed for {label}: {last_err}")


def fetch_roads(city: dict, raw_dir: str):
    lat0, lon0, lat1, lon1 = city["bbox"]
    rows, cols = city.get("grid", [3, 3])
    dlat, dlon = (lat1 - lat0) / rows, (lon1 - lon0) / cols
    area = area_clause(city)
    cid = city["id"]
    for i in range(rows):
        for j in range(cols):
            out = os.path.join(raw_dir, f"roads_{i}_{j}.json")
            if os.path.exists(out):
                print(f"  [{cid}] skip existing roads_{i}_{j}.json", flush=True)
                continue
            bb = f"{lat0 + i * dlat:.4f},{lon0 + j * dlon:.4f},{lat0 + (i + 1) * dlat:.4f},{lon0 + (j + 1) * dlon:.4f}"
            q = (
                f"[out:json][timeout:900][maxsize:1073741824];{area}"
                f'(way["highway"~"{HIGHWAY_RE}"](area.city)({bb}););'
                "out body qt;>;out body qt;"
            )
            obj = overpass(q, f"{cid} roads {i},{j}")
            with open(out, "w", encoding="utf-8") as f:
                json.dump(obj, f, ensure_ascii=False)
            time.sleep(2.5)


def fetch_metro(city: dict, raw_dir: str):
    cid = city["id"]
    out = os.path.join(raw_dir, "metro.json")
    if os.path.exists(out):
        print(f"  [{cid}] skip existing metro.json", flush=True)
        return
    area = area_clause(city)
    routes = city.get("metroFilter", {}).get("routes", ["subway", "light_rail", "monorail"])
    train_refs = city.get("metroFilter", {}).get("trainRefs", [])
    route_re = "^(" + "|".join(sorted(set(routes + (["train"] if train_refs else [])))) + ")$"
    q = (
        f"[out:json][timeout:600];{area}"
        "("
        f'relation["route"~"{route_re}"](area.city);'
        ")->.routes;"
        "("
        ".routes;"
        'node["railway"="subway_entrance"](area.city);'
        'node["railway"="station"](area.city);'
        'node["public_transport"="station"](area.city);'
        'relation["public_transport"="stop_area"](area.city);'
        ");"
        "out body qt;>;out body qt;"
    )
    obj = overpass(q, f"{cid} metro")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--city", help="城市 ID (见 scripts/cities_spec.json)")
    ap.add_argument("--all", action="store_true", help="下载配置中的所有城市")
    ap.add_argument("--only", choices=["roads", "metro"])
    args = ap.parse_args()
    spec = load_spec()
    if args.all:
        ids = list(spec["cities"].keys())
    elif args.city:
        if args.city not in spec["cities"]:
            raise SystemExit(f"未知城市: {args.city}，可选: {', '.join(spec['cities'])}")
        ids = [args.city]
    else:
        raise SystemExit("请指定 --city <id> 或 --all")

    for cid in ids:
        city = spec["cities"][cid]
        raw_dir = os.path.join(RAW_ROOT, cid)
        os.makedirs(raw_dir, exist_ok=True)
        print(f"=== Fetching {cid} ({city['name']}) ===", flush=True)
        if args.only in (None, "metro"):
            fetch_metro(city, raw_dir)
        if args.only in (None, "roads"):
            fetch_roads(city, raw_dir)


if __name__ == "__main__":
    main()
