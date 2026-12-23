"""通用化路网与轨道交通预处理脚本 (从 OpenStreetMap 原始数据构建多城市二进制图)。

用法:
  python scripts/build_graph.py --city shanghai
  python scripts/build_graph.py --city wuhan
  python scripts/build_graph.py --all
输出:
  web/data/cities/<city_id>/graph.bin
  web/data/cities/<city_id>/metro.json
  web/data/cities/<city_id>/config.json
  web/data/cities.json  (全局城市清单)
"""
import argparse
import glob
import json
import math
import os
import re
import struct
import sys
import time
from array import array
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC_PATH = os.path.join(ROOT, "scripts", "cities_spec.json")
RAW_ROOT = os.path.join(ROOT, "data", "raw")
OUT_ROOT = os.path.join(ROOT, "web", "data")
CITIES_OUT = os.path.join(OUT_ROOT, "cities")

R_EARTH = 6378137.0
MAX_EDGE_LEN = 200.0
MIN_COMPONENT = 200
SIGNAL_CLUSTER_R = 40.0
ZONE_R = 25.0
INFER_EXCLUDE_R = 60.0
CROSSING_MERGE_R = 30.0

WALK_HIGHWAYS = {
    "trunk", "trunk_link", "primary", "primary_link", "secondary", "secondary_link",
    "tertiary", "tertiary_link", "unclassified", "residential", "living_street", "service",
    "pedestrian", "footway", "path", "steps", "cycleway", "track", "corridor", "road", "bridleway",
}
FOOT_CLASS = {"footway", "path", "pedestrian", "steps", "cycleway", "corridor", "bridleway"}
MAJOR = {"trunk", "primary", "secondary", "tertiary"}
DEFAULT_KEEP_ZHAN = ("火车站", "东站", "西站", "南站", "北站", "武汉站", "松江站")


# ---------------------------------------------------------------- 坐标工具
def is_in_mainland_china(lon, lat):
    # 粗略判断是否在中国大陆范围内 (港澳台及海外不做 GCJ-02 偏移)
    if not (72.004 <= lon <= 137.8347 and 0.8293 <= lat <= 55.8271):
        return False
    if 113.8 <= lon <= 114.5 and 22.15 <= lat <= 22.55:  # 香港 (approx)
        return False
    if 113.5 <= lon <= 113.62 and 22.1 <= lat <= 22.22:  # 澳门 (approx)
        return False
    if 119.9 <= lon <= 122.1 and 21.8 <= lat <= 25.4:    # 台湾 (approx)
        return False
    return True


def _tlat(x, y):
    r = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
    r += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    r += (20.0 * math.sin(y * math.pi) + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
    r += (160.0 * math.sin(y / 12.0 * math.pi) + 320 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
    return r


def _tlng(x, y):
    r = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
    r += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    r += (20.0 * math.sin(x * math.pi) + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
    r += (150.0 * math.sin(x / 12.0 * math.pi) + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
    return r


def make_converter(use_gcj, lon0, lat0, force_gcj=False):
    k0 = math.cos(math.radians(lat0))
    merc0 = math.log(math.tan(math.pi / 4 + math.radians(lat0) / 2))

    def to_map_lonlat(lon, lat):
        if not use_gcj or (not force_gcj and not is_in_mainland_china(lon, lat)):
            return lon, lat
        a, ee = 6378245.0, 0.00669342162296594323
        dlat = _tlat(lon - 105.0, lat - 35.0)
        dlng = _tlng(lon - 105.0, lat - 35.0)
        rad = lat / 180.0 * math.pi
        magic = 1 - ee * math.sin(rad) ** 2
        sm = math.sqrt(magic)
        dlat = (dlat * 180.0) / ((a * (1 - ee)) / (magic * sm) * math.pi)
        dlng = (dlng * 180.0) / (a / sm * math.cos(rad) * math.pi)
        return lon + dlng, lat + dlat

    def project(lon, lat):
        gx, gy = to_map_lonlat(lon, lat)
        x = R_EARTH * math.radians(gx - lon0) * k0
        y = R_EARTH * (math.log(math.tan(math.pi / 4 + math.radians(gy) / 2)) - merc0) * k0
        return x, y

    return project


def haversine(lon1, lat1, lon2, lat2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371008.8 * math.asin(math.sqrt(a))


class Grid:
    def __init__(self, cell):
        self.cell = cell
        self.d = defaultdict(list)

    def add(self, x, y, item):
        self.d[(int(x // self.cell), int(y // self.cell))].append((x, y, item))

    def query(self, x, y, r):
        c = self.cell
        out = []
        for i in range(int((x - r) // c), int((x + r) // c) + 1):
            for j in range(int((y - r) // c), int((y + r) // c) + 1):
                for px, py, it in self.d.get((i, j), ()):
                    d2 = (px - x) ** 2 + (py - y) ** 2
                    if d2 <= r * r:
                        out.append((math.sqrt(d2), it))
        return out


class DSU:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, a):
        p = self.p
        while p[a] != a:
            p[a] = p[p[a]]
            a = p[a]
        return a

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.p[b] = a


def is_blocked_bridge(t, nds, nodes, blocked_bridges, blocked_zones):
    if blocked_bridges:
        names = " ".join(t.get(k, "") for k in ("name", "bridge:name", "alt_name", "old_name", "loc_name", "short_name"))
        if names:
            for b in blocked_bridges:
                if b in names:
                    return True
    if blocked_zones and t.get("bridge") in ("yes", "viaduct"):
        hw = t.get("highway")
        for z in blocked_zones:
            hws = z.get("highways")
            if hws and hw not in hws:
                continue
            lat0, lon0, lat1, lon1 = z["bbox"]
            for nid in nds:
                nd = nodes.get(nid)
                if nd and lat0 <= nd["lat"] <= lat1 and lon0 <= nd["lon"] <= lon1:
                    return True
    return False


# ---------------------------------------------------------------- 路网
def way_modes(t):
    hw = t.get("highway")
    if hw not in WALK_HIGHWAYS or t.get("area") == "yes":
        return None
    # 全局规则：所有城市机动车道隧道（不含 building_passage 骑楼/楼底通道与人行/非机动地道）一律禁止步行和骑行
    if hw not in FOOT_CLASS and t.get("tunnel") in ("yes", "flooded", "culvert"):
        return None
    foot, bic, acc = t.get("foot"), t.get("bicycle"), t.get("access")
    excluded = t.get("motorroad") == "yes"
    if hw in ("trunk", "trunk_link"):
        layer = t.get("layer", "0")
        try:
            layer = int(float(layer.split(";")[0]))
        except ValueError:
            layer = 0
        if t.get("bridge") in ("yes", "viaduct") and layer >= 1:
            excluded = True
        if t.get("tunnel") in ("yes", "building_passage") or layer < 0:
            excluded = True
    walk = not excluded
    if foot in ("no", "use_sidepath"):
        walk = False
    elif acc == "no" and foot not in ("yes", "designated", "permissive"):
        walk = False
    if foot in ("yes", "designated", "permissive"):
        walk = True

    if hw in ("footway", "pedestrian", "path", "corridor", "bridleway", "steps"):
        ride = bic in ("yes", "designated", "permissive") and hw != "steps"
    else:
        ride = not excluded
    if bic in ("no", "dismount"):
        ride = False
    if acc == "no" and bic not in ("yes", "designated", "permissive"):
        ride = False
    if bic in ("yes", "designated") and not excluded:
        ride = True
    base = 2 if ride else (1 if walk else 0)
    fwd = bwd = base
    if base == 2:
        ow = t.get("oneway")
        if t.get("junction") in ("roundabout", "circular") and ow is None:
            ow = "yes"
        if t.get("oneway:bicycle") == "no":
            ow = None
        if ow in ("yes", "1", "true"):
            bwd = 1 if walk else 0
        elif ow == "-1":
            fwd = 1 if walk else 0
    if not walk and fwd == 0 and bwd == 0:
        return None
    return walk, fwd, bwd, hw == "steps"


def load_roads(raw_dir):
    ways, nodes = {}, {}
    files = sorted(glob.glob(os.path.join(raw_dir, "roads_*.json")))
    if not files:
        raise FileNotFoundError(f"未找到路网原始文件: {raw_dir}/roads_*.json")
    for f in files:
        with open(f, encoding="utf-8") as fh:
            d = json.load(fh)
        for e in d["elements"]:
            if e["type"] == "way":
                ways[e["id"]] = e
            elif e["type"] == "node":
                nodes[e["id"]] = e
    return ways, nodes


def build_roads(city, raw_dir, out_dir, project):
    t0 = time.time()
    lon0, lat0 = city["center"]
    ways, nodes = load_roads(raw_dir)
    print(f"  loaded {len(ways):,} ways, {len(nodes):,} nodes in {time.time() - t0:.1f}s")

    use = defaultdict(int)
    good_ways = []
    blocked_bridges = city.get("blockedBridges") or []
    blocked_zones = city.get("blockedBridgeZones") or []
    skipped_tunnels = 0
    skipped_bridges = 0
    for w in ways.values():
        wt = w.get("tags", {})
        hw = wt.get("highway")
        if hw in WALK_HIGHWAYS and hw not in FOOT_CLASS and wt.get("tunnel") in ("yes", "flooded", "culvert"):
            skipped_tunnels += 1
            continue
        nds = [n for n in w["nodes"] if n in nodes]
        if len(nds) < 2:
            continue
        if (blocked_bridges or blocked_zones) and hw in WALK_HIGHWAYS and is_blocked_bridge(wt, nds, nodes, blocked_bridges, blocked_zones):
            skipped_bridges += 1
            continue
        m = way_modes(wt)
        if m is None:
            continue
        good_ways.append((w, m, nds))
        for i, n in enumerate(nds):
            use[n] += 2 if i in (0, len(nds) - 1) else 1
    if skipped_tunnels or skipped_bridges:
        print(f"  blocked vehicular tunnels={skipped_tunnels}, special bridges={skipped_bridges}")

    def ntags(n):
        return nodes[n].get("tags", {})

    def is_junction_signal(n):
        return ntags(n).get("highway") == "traffic_signals"

    def is_crossing_signal(n):
        t = ntags(n)
        return t.get("highway") != "traffic_signals" and (
            t.get("crossing") == "traffic_signals" or t.get("crossing:signals") == "yes"
            or (t.get("highway") == "crossing" and t.get("crossing") == "controlled"))

    keep = set()
    for w, m, nds in good_ways:
        for i, n in enumerate(nds):
            if i == 0 or i == len(nds) - 1 or use[n] >= 2 or is_junction_signal(n) or is_crossing_signal(n):
                keep.add(n)

    gid = {}
    xs, ys = array("f"), array("f")

    def node_index(n):
        i = gid.get(n)
        if i is None:
            i = len(xs)
            gid[n] = i
            nd = nodes[n]
            x, y = project(nd["lon"], nd["lat"])
            xs.append(x)
            ys.append(y)
        return i

    edges = []
    node_ways = defaultdict(set)
    for w, (walk, bf, bb, steps), nds in good_ways:
        t = w.get("tags", {})
        hw = t.get("highway")
        foot_class = hw in FOOT_CLASS
        fl_uv = (1 if walk else 0) | (bf << 1) | ((1 << 3) if steps else 0)
        fl_vu = (1 if walk else 0) | (bb << 1) | ((1 << 3) if steps else 0)
        name = t.get("name", "")
        start = nds[0]
        acc = 0.0
        prev = start
        for k in range(1, len(nds)):
            n = nds[k]
            a, b = nodes[prev], nodes[n]
            acc += haversine(a["lon"], a["lat"], b["lon"], b["lat"])
            prev = n
            if n in keep or acc >= MAX_EDGE_LEN or k == len(nds) - 1:
                if n not in keep:
                    keep.add(n)
                if start != n:
                    u, v = node_index(start), node_index(n)
                    edges.append((u, v, acc, fl_uv, fl_vu, foot_class))
                    node_ways[u].add((hw, name))
                    node_ways[v].add((hw, name))
                start, acc = n, 0.0
    N = len(xs)

    dsu = DSU(N)
    for u, v, *_ in edges:
        dsu.union(u, v)
    size = defaultdict(int)
    for i in range(N):
        size[dsu.find(i)] += 1
    alive = [size[dsu.find(i)] >= MIN_COMPONENT for i in range(N)]

    osm_of = {i: n for n, i in gid.items()}
    grid = Grid(50.0)
    for i in range(N):
        if alive[i]:
            grid.add(xs[i], ys[i], i)

    junction_sig = [i for i in range(N) if alive[i] and is_junction_signal(osm_of[i])]
    crossing_sig = [i for i in range(N) if alive[i] and is_crossing_signal(osm_of[i])]
    jgrid = Grid(50.0)
    for i in junction_sig:
        jgrid.add(xs[i], ys[i], i)
    midblock = set()
    merged_cross = []
    for i in crossing_sig:
        if jgrid.query(xs[i], ys[i], CROSSING_MERGE_R):
            merged_cross.append(i)
        else:
            midblock.add(i)
    tagged = junction_sig + merged_cross
    tgrid = Grid(50.0)
    for i in tagged:
        tgrid.add(xs[i], ys[i], i)
    for i in midblock:
        tgrid.add(xs[i], ys[i], i)

    inferred = []
    for i in range(N):
        if not alive[i]:
            continue
        names = {nm for hw, nm in node_ways.get(i, ()) if hw in MAJOR and nm}
        if len(names) >= 2 and not tgrid.query(xs[i], ys[i], INFER_EXCLUDE_R):
            inferred.append(i)

    zone = array("i", [-1]) * N
    zone_type = []

    def make_zones(sig_nodes, ztype):
        if not sig_nodes:
            return
        idx = {n: k for k, n in enumerate(sig_nodes)}
        d = DSU(len(sig_nodes))
        g = Grid(50.0)
        for n in sig_nodes:
            g.add(xs[n], ys[n], n)
        for n in sig_nodes:
            for _, m in g.query(xs[n], ys[n], SIGNAL_CLUSTER_R):
                d.union(idx[n], idx[m])
        cid = {}
        for n in sig_nodes:
            r = d.find(idx[n])
            if r not in cid:
                cid[r] = len(zone_type)
                zone_type.append(ztype)
        best = {}
        for n in sig_nodes:
            z = cid[d.find(idx[n])]
            for dist, m in grid.query(xs[n], ys[n], ZONE_R):
                if zone[m] >= 0 and zone_type[zone[m]] != ztype:
                    continue
                if m not in best or dist < best[m][0]:
                    best[m] = (dist, z)
        for m, (_, z) in best.items():
            zone[m] = z

    make_zones(tagged, 1)
    make_zones(inferred, 2)
    print(f"  signal zones: tagged={zone_type.count(1)}, inferred={zone_type.count(2)}, midblock={len(midblock)}")

    newid = array("i", [-1]) * N
    k = 0
    for i in range(N):
        if alive[i]:
            newid[i] = k
            k += 1
    N2 = k
    adj = [[] for _ in range(N2)]

    def penalty(u, v, foot_class):
        zv = zone[v]
        if zv >= 0 and zone[u] != zv:
            return zone_type[zv]
        if v in midblock and foot_class:
            return 3
        return 0

    for u, v, length, fuv, fvu, fc in edges:
        if not alive[u]:
            continue
        nu, nv = newid[u], newid[v]
        if fuv & 0b111:
            adj[nu].append((nv, length, fuv | (penalty(u, v, fc) << 4)))
        if fvu & 0b111:
            adj[nv].append((nu, length, fvu | (penalty(v, u, fc) << 4)))

    X = array("f", (xs[i] for i in range(N) if alive[i]))
    Y = array("f", (ys[i] for i in range(N) if alive[i]))
    offsets = array("I", [0])
    tgt, lens, flags = array("I"), array("f"), array("B")
    for nbrs in adj:
        for v, length, f in nbrs:
            tgt.append(v)
            lens.append(length)
            flags.append(f)
        offsets.append(len(tgt))
    M = len(tgt)

    os.makedirs(out_dir, exist_ok=True)
    gpath = os.path.join(out_dir, "graph.bin")
    with open(gpath, "wb") as f:
        f.write(b"W2G1")
        f.write(struct.pack("<III", N2, M, 0))
        f.write(struct.pack("<dd", lon0, lat0))
        for arr in (X, Y, offsets, tgt, lens, flags):
            if sys.byteorder != "little":
                arr.byteswap()
            arr.tofile(f)
    sz = os.path.getsize(gpath) / 1e6
    print(f"  graph.bin: N={N2:,}, M={M:,}, {sz:.2f} MB in {time.time() - t0:.1f}s")
    return X, Y, N2, M, round(sz, 2)


# ---------------------------------------------------------------- 地铁
def norm_name(s, keep_zhan):
    if not s:
        return ""
    s = re.sub(r"[（(].*?[)）]", "", s).strip()
    s = re.sub(r"\s+", "", s)
    if s.endswith("站") and len(s) > 2 and not s.endswith(keep_zhan):
        s = s[:-1]
    return s


def infer_line_ref(tags, aliases):
    raw_ref = (tags.get("ref") or "").strip()
    if raw_ref in aliases:
        return aliases[raw_ref]
    if raw_ref:
        return raw_ref
    nm = tags.get("name") or ""
    m = re.search(r"([\u4e00-\u9fa5A-Za-z0-9]+?)线", nm)
    if m:
        cand = m.group(1).replace("地铁", "").replace("轻轨", "").replace("磁悬浮", "").strip()
        cand = re.sub(r"^(\d+)号$", r"\1", cand)
        return aliases.get(cand, cand)
    return ""


def build_metro(city, raw_dir, out_dir, X, Y, project):
    mpath = os.path.join(raw_dir, "metro.json")
    if not os.path.exists(mpath):
        out = {"stations": [], "patterns": []}
        with open(os.path.join(out_dir, "metro.json"), "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
        return 0, 0

    with open(mpath, encoding="utf-8") as fh:
        d = json.load(fh)
    els = d["elements"]
    nodes = {e["id"]: e for e in els if e["type"] == "node"}
    rels = [e for e in els if e["type"] == "relation"]

    mf = city.get("metroFilter", {})
    allowed_routes = set(mf.get("routes", ["subway", "light_rail", "monorail"]))
    train_refs = set(mf.get("trainRefs", []))
    exclude_nets = mf.get("excludeNetworks", [])
    include_nets = mf.get("includeNetworks", [])
    skip_rules = mf.get("skipPatterns", [])
    skip_refs = set(mf.get("skipRefs", []))
    aliases = mf.get("refAliases", {})
    require_net = mf.get("requireNetwork", False)
    keep_zhan = tuple(city.get("keepZhanSuffix", DEFAULT_KEEP_ZHAN))
    merge_m = city.get("stationMergeM", 850)

    def include(t):
        r = t.get("route")
        net = t.get("network") or ""
        if any(ex in net for ex in exclude_nets):
            return False
        if include_nets and not any(inc in net for inc in include_nets):
            return False
        if r in allowed_routes:
            if require_net and not net:
                return False
            return True
        if r == "train":
            return (t.get("ref") in train_refs) or any(tr in (t.get("name") or "") for tr in train_refs)
        return False

    station_nodes = [
        n for n in nodes.values()
        if n.get("tags", {}).get("railway") == "station" or n.get("tags", {}).get("public_transport") == "station"
    ]
    sgrid = Grid(100.0)
    for n in station_nodes:
        x, y = project(n["lon"], n["lat"])
        sgrid.add(x, y, n)

    def stop_name(n):
        t = n.get("tags", {})
        nm = norm_name(t.get("name:zh") or t.get("name"), keep_zhan)
        if nm:
            return nm
        x, y = project(n["lon"], n["lat"])
        c = sorted(sgrid.query(x, y, 300), key=lambda z: z[0])
        for _, s in c:
            nm = norm_name(s.get("tags", {}).get("name"), keep_zhan)
            if nm:
                return nm
        return ""

    patterns = []
    lcfg = city.get("lineConfig", {})
    for r in rels:
        t = r.get("tags", {})
        if not include(t):
            continue
        raw_ref = (t.get("ref") or "").strip()
        if raw_ref in skip_refs:
            print(f"  skip ref={raw_ref}: {t.get('name')}")
            continue
        line = infer_line_ref(t, aliases)
        if not line or line in skip_refs:
            continue
        nm_full = t.get("name") or ""
        skip = False
        for rule in skip_rules:
            ln_match = ("line" not in rule) or (rule["line"] == line)
            nm_match = ("nameContains" not in rule) or (rule["nameContains"] in nm_full)
            if ln_match and nm_match:
                skip = True
                break
        if skip:
            print(f"  skip pattern: {nm_full}")
            continue

        stops = []
        for m in r["members"]:
            if m["type"] != "node" or m["role"] not in ("stop", "stop_entry_only", "stop_exit_only"):
                continue
            n = nodes.get(m["ref"])
            if n is None:
                continue
            nm = stop_name(n)
            if not nm:
                continue
            if stops and stops[-1][0] == nm:
                continue
            stops.append((nm, n["lon"], n["lat"]))
        if len(stops) < 2:
            continue
        colour = t.get("colour") or (lcfg.get(line) or {}).get("color") or (lcfg.get("_default") or {}).get("color") or "#64748b"
        patterns.append({"osm": r["id"], "line": line, "name": nm_full or f"{line}号线", "colour": colour, "stops": stops})

    # 站点合并
    stations = []
    by_name = defaultdict(list)

    def station_id(nm, lon, lat):
        for sid in by_name[nm]:
            s = stations[sid]
            clon = sum(p[0] for p in s["pts"]) / len(s["pts"])
            clat = sum(p[1] for p in s["pts"]) / len(s["pts"])
            if haversine(clon, clat, lon, lat) < merge_m:
                s["pts"].append((lon, lat))
                return sid
        sid = len(stations)
        stations.append({"name": nm, "pts": [(lon, lat)]})
        by_name[nm].append(sid)
        return sid

    for p in patterns:
        p["sids"] = [station_id(nm, lon, lat) for nm, lon, lat in p["stops"]]
        p["dist"] = [
            round(haversine(p["stops"][i][1], p["stops"][i][2], p["stops"][i + 1][1], p["stops"][i + 1][2]))
            for i in range(len(p["stops"]) - 1)
        ]

    # 去重完全相同的 (线路, 站点序列) 关系，避免 OSM 重复映射摊薄发车频率
    dedup_patterns = []
    seen_pat = set()
    for p in patterns:
        sig = (p["line"], tuple(p["sids"]))
        if sig in seen_pat:
            continue
        seen_pat.add(sig)
        dedup_patterns.append(p)
    patterns = dedup_patterns

    for s in stations:
        lon = sum(q[0] for q in s["pts"]) / len(s["pts"])
        lat = sum(q[1] for q in s["pts"]) / len(s["pts"])
        s["x"], s["y"] = project(lon, lat)
        s["lines"] = set()
        s["entrances"] = []
    for p in patterns:
        for sid in p["sids"]:
            stations[sid]["lines"].add(p["line"])

    # 方向分组计算 share
    by_line = defaultdict(list)
    for k, p in enumerate(patterns):
        by_line[p["line"]].append(k)
    for line, ks in by_line.items():
        dsu = DSU(len(ks))
        pairs = [set(zip(patterns[k]["sids"], patterns[k]["sids"][1:])) for k in ks]
        for a in range(len(ks)):
            for b in range(a + 1, len(ks)):
                if pairs[a] & pairs[b]:
                    dsu.union(a, b)
        groups = defaultdict(list)
        for a in range(len(ks)):
            groups[dsu.find(a)].append(ks[a])
        for g in groups.values():
            for k in g:
                patterns[k]["share"] = round(1.0 / len(g), 4)

    # 出入口挂接
    st_grid = Grid(200.0)
    for sid, s in enumerate(stations):
        st_grid.add(s["x"], s["y"], sid)
    road_grid = Grid(100.0)
    for i in range(len(X)):
        road_grid.add(X[i], Y[i], i)

    def nearest_road(x, y, r=150.0):
        c = road_grid.query(x, y, r)
        return min(c) if c else None

    n_ent = 0
    for n in nodes.values():
        if n.get("tags", {}).get("railway") != "subway_entrance":
            continue
        x, y = project(n["lon"], n["lat"])
        c = st_grid.query(x, y, 350)
        if not c:
            continue
        _, sid = min(c)
        nr = nearest_road(x, y)
        if nr is None:
            continue
        dist, ni = nr
        stations[sid]["entrances"].append({"node": ni, "d": round(dist, 1), "ref": n.get("tags", {}).get("ref", "")})
        n_ent += 1

    no_ent = 0
    for s in stations:
        if s["entrances"]:
            continue
        no_ent += 1
        c = sorted(road_grid.query(s["x"], s["y"], 450.0))[:3]
        for dist, ni in c:
            s["entrances"].append({"node": ni, "d": round(dist, 1), "ref": "virtual"})

    print(f"  metro.json: stations={len(stations)}, patterns={len(patterns)}, entrances={n_ent}, virtual_only={no_ent}")
    out = {
        "stations": [
            {
                "name": s["name"],
                "x": round(s["x"], 1),
                "y": round(s["y"], 1),
                "lines": sorted(s["lines"], key=lambda z: (len(z), z)),
                "entrances": s["entrances"],
            }
            for s in stations
        ],
        "patterns": [
            {
                "line": p["line"],
                "name": p["name"],
                "colour": p["colour"],
                "stations": p["sids"],
                "dist": p["dist"],
                "share": p["share"],
            }
            for p in patterns
        ],
    }
    with open(os.path.join(out_dir, "metro.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    return len(stations), len(patterns)


def write_city_config(city, out_dir):
    cfg = {
        "id": city["id"],
        "name": city["name"],
        "shortName": city["shortName"],
        "center": city["center"],
        "zoom": city.get("zoom", 11),
        "useGcj02": city.get("useGcj02", True),
        "presets": city.get("presets", []),
        "lineConfig": city.get("lineConfig", {}),
        "patternHeadwayOverride": city.get("patternHeadwayOverride", {}),
        "stationTransferExtra": city.get("stationTransferExtra", {}),
        "features": city.get("features", {"suburban": False, "maglev": False}),
    }
    with open(os.path.join(out_dir, "config.json"), "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def update_manifest(spec):
    manifest_path = os.path.join(OUT_ROOT, "cities.json")
    existing = {}
    if os.path.exists(manifest_path):
        try:
            old = json.load(open(manifest_path, encoding="utf-8"))
            for item in old.get("cities", []):
                existing[item["id"]] = item
        except Exception:  # noqa: BLE001
            pass

    items = []
    for cid, city in spec["cities"].items():
        cdir = os.path.join(CITIES_OUT, cid)
        gpath = os.path.join(cdir, "graph.bin")
        mpath = os.path.join(cdir, "metro.json")
        if not os.path.exists(gpath):
            continue
        with open(gpath, "rb") as f:
            f.read(4)
            N, M, _ = struct.unpack("<III", f.read(12))
        metro = json.load(open(mpath, encoding="utf-8")) if os.path.exists(mpath) else {"stations": [], "patterns": []}
        items.append({
            "id": cid,
            "name": city["name"],
            "shortName": city["shortName"],
            "center": city["center"],
            "zoom": city.get("zoom", 11),
            "nodes": N,
            "edges": M,
            "stations": len(metro["stations"]),
            "patterns": len(metro["patterns"]),
            "graphMB": round(os.path.getsize(gpath) / 1e6, 2),
        })
    manifest = {"defaultCity": spec.get("defaultCity", items[0]["id"] if items else ""), "cities": items}
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(f"\nUpdated web/data/cities.json ({len(items)} cities)")


def build_city(city):
    cid = city["id"]
    print(f"\n=== Building {cid} ({city['name']}) ===")
    raw_dir = os.path.join(RAW_ROOT, cid)
    out_dir = os.path.join(CITIES_OUT, cid)
    lon0, lat0 = city["center"]
    project = make_converter(city.get("useGcj02", True), lon0, lat0, force_gcj=city.get("forceGcj02", False))
    X, Y, *_ = build_roads(city, raw_dir, out_dir, project)
    build_metro(city, raw_dir, out_dir, X, Y, project)
    write_city_config(city, out_dir)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--city")
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()
    spec = json.load(open(SPEC_PATH, encoding="utf-8"))
    if args.all:
        ids = list(spec["cities"].keys())
    elif args.city:
        if args.city not in spec["cities"]:
            raise SystemExit(f"未知城市: {args.city}")
        ids = [args.city]
    else:
        raise SystemExit("请指定 --city <id> 或 --all")

    for cid in ids:
        build_city(spec["cities"][cid])
    update_manifest(spec)


if __name__ == "__main__":
    main()
