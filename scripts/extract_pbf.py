"""从 Geofabrik .osm.pbf 离线提取指定城市的路网 JSON (与 build_graph.py 完全兼容)。

特点：无 Overpass 限流，速度极快 (几十 MB 省包仅需数秒)。
依赖：pip install osmium

用法:
  python scripts/extract_pbf.py --city beijing --pbf data/raw/pbf/beijing-latest.osm.pbf
  python scripts/extract_pbf.py --city wuhan --pbf data/raw/pbf/hubei-latest.osm.pbf --replace
"""
import argparse
import glob
import json
import os
import sys
import time

try:
    import osmium
except ImportError as e:
    raise SystemExit("请先安装 osmium: python -m pip install --user osmium") from e

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC_PATH = os.path.join(ROOT, "scripts", "cities_spec.json")
RAW_ROOT = os.path.join(ROOT, "data", "raw")

HIGHWAYS = {
    "trunk", "trunk_link", "primary", "primary_link", "secondary", "secondary_link",
    "tertiary", "tertiary_link", "unclassified", "residential", "living_street", "service",
    "pedestrian", "footway", "path", "steps", "cycleway", "track", "corridor", "road", "bridleway",
}

KEEP_WAY_TAGS = {
    "highway", "name", "foot", "bicycle", "access", "oneway", "oneway:bicycle",
    "junction", "bridge", "tunnel", "layer", "motorroad", "area",
}
KEEP_NODE_TAGS = {"highway", "crossing", "crossing:signals"}


class WayCollector(osmium.SimpleHandler):
    def __init__(self, bbox):
        super().__init__()
        self.lat0, self.lon0, self.lat1, self.lon1 = bbox
        self.ways = []
        self.needed_nodes = set()

    def way(self, w):
        hw = w.tags.get("highway")
        if hw not in HIGHWAYS:
            return
        if w.tags.get("area") == "yes":
            return
        nrefs = [n.ref for n in w.nodes]
        if len(nrefs) < 2:
            return
        # 通过 locations=True 粗筛 bbox (若至少一个节点在 bbox 内则保留)
        hit = False
        for n in w.nodes:
            if n.location.valid():
                lat, lon = n.location.lat, n.location.lon
                if self.lat0 <= lat <= self.lat1 and self.lon0 <= lon <= self.lon1:
                    hit = True
                    break
        if not hit:
            return
        tags = {k: w.tags.get(k) for k in KEEP_WAY_TAGS if k in w.tags}
        self.ways.append({"type": "way", "id": w.id, "nodes": nrefs, "tags": tags})
        self.needed_nodes.update(nrefs)


class NodeCollector(osmium.SimpleHandler):
    def __init__(self, needed):
        super().__init__()
        self.needed = needed
        self.nodes = []

    def node(self, n):
        if n.id not in self.needed:
            return
        if not n.location.valid():
            return
        el = {"type": "node", "id": n.id, "lat": round(n.location.lat, 7), "lon": round(n.location.lon, 7)}
        tags = {k: n.tags.get(k) for k in KEEP_NODE_TAGS if k in n.tags}
        if tags:
            el["tags"] = tags
        self.nodes.append(el)


def extract(city, pbf_path, replace):
    cid = city["id"]
    bbox = city["bbox"]
    raw_dir = os.path.join(RAW_ROOT, cid)
    os.makedirs(raw_dir, exist_ok=True)
    if not os.path.exists(pbf_path):
        raise FileNotFoundError(pbf_path)

    if replace:
        for old in glob.glob(os.path.join(raw_dir, "roads_*.json")):
            os.remove(old)

    t0 = time.time()
    print(f"[{cid}] pass 1: collecting ways from {os.path.basename(pbf_path)} ...", flush=True)
    wc = WayCollector(bbox)
    wc.apply_file(pbf_path, locations=True, idx="flex_mem")
    print(f"  ways={len(wc.ways):,}, needed_nodes={len(wc.needed_nodes):,} in {time.time() - t0:.1f}s", flush=True)

    t1 = time.time()
    print(f"[{cid}] pass 2: collecting node coords & signal tags ...", flush=True)
    nc = NodeCollector(wc.needed_nodes)
    nc.apply_file(pbf_path, locations=False)
    print(f"  nodes={len(nc.nodes):,} in {time.time() - t1:.1f}s", flush=True)

    out = os.path.join(raw_dir, "roads_0_0.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"elements": nc.nodes + wc.ways}, f, ensure_ascii=False, separators=(",", ":"))
    sz = os.path.getsize(out) / 1e6
    print(f"[{cid}] wrote {out} ({sz:.1f} MB) total {time.time() - t0:.1f}s", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--city", required=True)
    ap.add_argument("--pbf", required=True)
    ap.add_argument("--replace", action="store_true", help="清理已有 roads_*.json 分块")
    args = ap.parse_args()
    spec = json.load(open(SPEC_PATH, encoding="utf-8"))
    if args.city not in spec["cities"]:
        raise SystemExit(f"未知城市: {args.city}")
    extract(spec["cities"][args.city], args.pbf, args.replace)


if __name__ == "__main__":
    main()
