"""从 Geofabrik .osm.pbf 离线提取指定城市的路网 JSON 与轨交 JSON (与 build_graph.py 完全兼容)。

特点：无 Overpass 限流，速度极快。
依赖：pip install osmium

用法:
  python scripts/extract_pbf.py --city changsha --pbf data/raw/pbf/hunan-latest.osm.pbf --replace --metro
  python scripts/extract_pbf.py --city suzhou --pbf data/raw/pbf/jiangsu-latest.osm.pbf --replace --metro
"""
import argparse
import glob
import json
import os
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
METRO_ROUTES = {"subway", "light_rail", "monorail", "train", "tram"}
KEEP_METRO_NODE_TAGS = {"railway", "public_transport", "name", "name:zh", "ref", "network", "operator", "subway"}


class WayCollector(osmium.SimpleHandler):
    def __init__(self, bbox):
        super().__init__()
        self.lat0, self.lon0, self.lat1, self.lon1 = bbox
        self.ways = []
        self.needed_nodes = set()

    def way(self, w):
        hw = w.tags.get("highway")
        if hw not in HIGHWAYS or w.tags.get("area") == "yes":
            return
        nrefs = [n.ref for n in w.nodes]
        if len(nrefs) < 2:
            return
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
        if n.id not in self.needed or not n.location.valid():
            return
        el = {"type": "node", "id": n.id, "lat": round(n.location.lat, 7), "lon": round(n.location.lon, 7)}
        tags = {k: n.tags.get(k) for k in KEEP_NODE_TAGS if k in n.tags}
        if tags:
            el["tags"] = tags
        self.nodes.append(el)


class MetroRelCollector(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.rels = []
        self.stop_node_ids = set()

    def relation(self, r):
        rt = r.tags.get("route")
        if rt not in METRO_ROUTES:
            return
        members = []
        for m in r.members:
            if m.type == "n" and m.role in ("stop", "stop_entry_only", "stop_exit_only", "platform"):
                members.append({"type": "node", "ref": m.ref, "role": m.role})
                self.stop_node_ids.add(m.ref)
        if not members:
            return
        tags = {k: r.tags.get(k) for k in ("route", "ref", "name", "colour", "network", "operator", "type") if k in r.tags}
        self.rels.append({"type": "relation", "id": r.id, "members": members, "tags": tags})


class MetroNodeCollector(osmium.SimpleHandler):
    def __init__(self, bbox, stop_ids):
        super().__init__()
        self.lat0, self.lon0, self.lat1, self.lon1 = bbox
        self.stop_ids = stop_ids
        self.nodes = {}

    def node(self, n):
        if not n.location.valid():
            return
        in_box = self.lat0 <= n.location.lat <= self.lat1 and self.lon0 <= n.location.lon <= self.lon1
        is_stop = n.id in self.stop_ids
        rw = n.tags.get("railway")
        pt = n.tags.get("public_transport")
        is_poi = in_box and (rw in ("subway_entrance", "station") or pt == "station")
        if not (is_stop or is_poi):
            return
        el = {"type": "node", "id": n.id, "lat": round(n.location.lat, 7), "lon": round(n.location.lon, 7)}
        tags = {k: n.tags.get(k) for k in KEEP_METRO_NODE_TAGS if k in n.tags}
        if tags:
            el["tags"] = tags
        self.nodes[n.id] = el


def extract(city, pbf_path, replace, do_roads=True, do_metro=False):
    cid = city["id"]
    bbox = city["bbox"]
    raw_dir = os.path.join(RAW_ROOT, cid)
    os.makedirs(raw_dir, exist_ok=True)
    if not os.path.exists(pbf_path):
        raise FileNotFoundError(pbf_path)

    if do_roads:
        if replace:
            for old in glob.glob(os.path.join(raw_dir, "roads_*.json")):
                os.remove(old)
        t0 = time.time()
        print(f"[{cid}] roads pass 1 from {os.path.basename(pbf_path)} ...", flush=True)
        wc = WayCollector(bbox)
        wc.apply_file(pbf_path, locations=True, idx="flex_mem")
        print(f"  ways={len(wc.ways):,}, needed_nodes={len(wc.needed_nodes):,} in {time.time() - t0:.1f}s", flush=True)

        t1 = time.time()
        nc = NodeCollector(wc.needed_nodes)
        nc.apply_file(pbf_path, locations=False)
        out = os.path.join(raw_dir, "roads_0_0.json")
        with open(out, "w", encoding="utf-8") as f:
            json.dump({"elements": nc.nodes + wc.ways}, f, ensure_ascii=False, separators=(",", ":"))
        print(f"[{cid}] wrote roads_0_0.json ({os.path.getsize(out)/1e6:.1f} MB) in {time.time() - t0:.1f}s", flush=True)

    if do_metro:
        t0 = time.time()
        mc = MetroRelCollector()
        mc.apply_file(pbf_path, locations=False)
        mnc = MetroNodeCollector(bbox, mc.stop_node_ids)
        mnc.apply_file(pbf_path, locations=False)
        # 仅保留至少有一个停靠节点位于 bbox 内的线路关系 (避免把外市地铁全装进来)
        lat0, lon0, lat1, lon1 = bbox
        kept_rels = []
        for r in mc.rels:
            hit = False
            for m in r["members"]:
                nd = mnc.nodes.get(m["ref"])
                if nd and lat0 <= nd["lat"] <= lat1 and lon0 <= nd["lon"] <= lon1:
                    hit = True
                    break
            if hit:
                kept_rels.append(r)
        out = os.path.join(raw_dir, "metro.json")
        with open(out, "w", encoding="utf-8") as f:
            json.dump({"elements": list(mnc.nodes.values()) + kept_rels}, f, ensure_ascii=False, separators=(",", ":"))
        print(f"[{cid}] wrote metro.json ({os.path.getsize(out)/1e6:.1f} MB, rels={len(kept_rels)}, nodes={len(mnc.nodes)}) in {time.time() - t0:.1f}s", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--city", required=True)
    ap.add_argument("--pbf", required=True)
    ap.add_argument("--replace", action="store_true")
    ap.add_argument("--metro", action="store_true", help="同时提取 metro.json")
    ap.add_argument("--only-metro", action="store_true", help="仅提取 metro.json")
    args = ap.parse_args()
    spec = json.load(open(SPEC_PATH, encoding="utf-8"))
    if args.city not in spec["cities"]:
        raise SystemExit(f"未知城市: {args.city}")
    extract(
        spec["cities"][args.city],
        args.pbf,
        args.replace,
        do_roads=not args.only_metro,
        do_metro=args.metro or args.only_metro,
    )


if __name__ == "__main__":
    main()
