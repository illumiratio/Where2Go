"""把 OSM 原始数据预处理成网页端使用的紧凑路网图与地铁网络。

输入: data/raw/roads_*.json, data/raw/metro.json   (由 fetch_osm.py 下载)
输出: web/data/graph.bin, web/data/metro.json

坐标约定:
  * 边长 (米) 用 WGS84 计算 (真实距离)
  * 节点坐标先转 GCJ-02 (与高德底图对齐)，再投影为"以上海为原点、按 cos(lat0) 缩放的 Web 墨卡托米"，
    该平面内距离≈真实米 (误差 <0.3%)，且与 Leaflet 的墨卡托像素线性对应，栅格叠加无畸变。

graph.bin 布局 (little-endian):
  0  char[4]  magic 'W2G1'
  4  uint32   N  节点数
  8  uint32   M  有向边数
  12 uint32   reserved
  16 float64  lon0 (GCJ-02)
  24 float64  lat0
  32 float32[N] x
     float32[N] y
     uint32[N+1] offsets (CSR)
     uint32[M] target
     float32[M] length (m)
     uint8[M]  flags: bit0 可步行; bit1-2 骑行方式(0禁止 1推行 2骑行); bit3 台阶;
                      bit4-5 进入目标节点时的过街等待类型(0无 1红绿灯路口 2推断路口 3路段信号人行横道)
"""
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
RAW = os.path.join(ROOT, "data", "raw")
OUT = os.path.join(ROOT, "web", "data")

LON0, LAT0 = 121.47, 31.23  # 投影原点 (GCJ-02)
R_EARTH = 6378137.0
K0 = math.cos(math.radians(LAT0))

MAX_EDGE_LEN = 200.0       # 收缩后单条边最长 (m)，保证栅格化时沿路采样足够密
MIN_COMPONENT = 200        # 小于该节点数的孤立连通分量丢弃
SIGNAL_CLUSTER_R = 40.0    # 同一路口的多个信号灯节点合并半径
ZONE_R = 25.0              # 路口"区域"半径：区域内节点视为同一路口
INFER_EXCLUDE_R = 60.0     # 推断信号路口：附近已有标注信号灯则不推断
CROSSING_MERGE_R = 30.0    # 人行横道信号灯距路口信号灯小于此值时并入路口

WALK_HIGHWAYS = {
    "trunk", "trunk_link", "primary", "primary_link", "secondary", "secondary_link",
    "tertiary", "tertiary_link", "unclassified", "residential", "living_street", "service",
    "pedestrian", "footway", "path", "steps", "cycleway", "track", "corridor", "road", "bridleway",
}
FOOT_CLASS = {"footway", "path", "pedestrian", "steps", "cycleway", "corridor", "bridleway"}
MAJOR = {"trunk", "primary", "secondary", "tertiary"}
NO_VALUES = {"no", "private_no"}


# ---------------------------------------------------------------- 坐标工具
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


def wgs2gcj(lon, lat):
    a, ee = 6378245.0, 0.00669342162296594323
    dlat = _tlat(lon - 105.0, lat - 35.0)
    dlng = _tlng(lon - 105.0, lat - 35.0)
    rad = lat / 180.0 * math.pi
    magic = 1 - ee * math.sin(rad) ** 2
    sm = math.sqrt(magic)
    dlat = (dlat * 180.0) / ((a * (1 - ee)) / (magic * sm) * math.pi)
    dlng = (dlng * 180.0) / (a / sm * math.cos(rad) * math.pi)
    return lon + dlng, lat + dlat


MERC0 = math.log(math.tan(math.pi / 4 + math.radians(LAT0) / 2))


def project(lon_gcj, lat_gcj):
    x = R_EARTH * math.radians(lon_gcj - LON0) * K0
    y = R_EARTH * (math.log(math.tan(math.pi / 4 + math.radians(lat_gcj) / 2)) - MERC0) * K0
    return x, y


def haversine(lon1, lat1, lon2, lat2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371008.8 * math.asin(math.sqrt(a))


class Grid:
    """简单的空间哈希，用于邻近查询 (平面米坐标)。"""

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


# ---------------------------------------------------------------- 路网
def way_modes(t):
    """返回 (walk, bike_fwd, bike_bwd, steps)；bike 取值 0禁止/1推行/2骑行。"""
    hw = t.get("highway")
    if hw not in WALK_HIGHWAYS or t.get("area") == "yes":
        return None
    foot, bic, acc = t.get("foot"), t.get("bicycle"), t.get("access")
    excluded = t.get("motorroad") == "yes"
    if hw in ("trunk", "trunk_link"):
        layer = t.get("layer", "0")
        try:
            layer = int(float(layer.split(";")[0]))
        except ValueError:
            layer = 0
        # 高架 / 隧道形式的快速路：行人与自行车无法通行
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

    # 骑行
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


def load_roads():
    ways, nodes = {}, {}
    for f in sorted(glob.glob(os.path.join(RAW, "roads_*.json"))):
        with open(f, encoding="utf-8") as fh:
            d = json.load(fh)
        for e in d["elements"]:
            if e["type"] == "way":
                ways[e["id"]] = e
            elif e["type"] == "node":
                nodes[e["id"]] = e
    return ways, nodes


def build_roads():
    t0 = time.time()
    ways, nodes = load_roads()
    print(f"loaded {len(ways)} ways, {len(nodes)} nodes in {time.time() - t0:.0f}s")

    use = defaultdict(int)
    good_ways = []
    for w in ways.values():
        m = way_modes(w.get("tags", {}))
        if m is None:
            continue
        nds = [n for n in w["nodes"] if n in nodes]
        if len(nds) < 2:
            continue
        good_ways.append((w, m, nds))
        for i, n in enumerate(nds):
            use[n] += 2 if i in (0, len(nds) - 1) else 1

    def ntags(n):
        return nodes[n].get("tags", {})

    def is_junction_signal(n):
        t = ntags(n)
        return t.get("highway") == "traffic_signals"

    def is_crossing_signal(n):
        t = ntags(n)
        return t.get("highway") != "traffic_signals" and (
            t.get("crossing") == "traffic_signals" or t.get("crossing:signals") == "yes"
            or (t.get("highway") == "crossing" and t.get("crossing") == "controlled"))

    # 选出图节点：端点、交叉点、信号灯节点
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
            gx, gy = wgs2gcj(nd["lon"], nd["lat"])
            x, y = project(gx, gy)
            xs.append(x)
            ys.append(y)
        return i

    # 边 (u, v, len, flags_uv, flags_vu, footclass)
    edges = []
    node_ways = defaultdict(set)  # 图节点 -> {(highway, name)}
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
    print(f"graph nodes {N}, undirected edges {len(edges)}")

    # 连通分量过滤
    dsu = DSU(N)
    for u, v, *_ in edges:
        dsu.union(u, v)
    size = defaultdict(int)
    for i in range(N):
        size[dsu.find(i)] += 1
    alive = [size[dsu.find(i)] >= MIN_COMPONENT for i in range(N)]
    print(f"components >= {MIN_COMPONENT}: {sum(1 for r, s in size.items() if s >= MIN_COMPONENT)}, "
          f"nodes kept {sum(alive)}")

    # 信号灯路口区域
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
        # 区域内的图节点 (取最近信号节点所属区域)
        best = {}
        for n in sig_nodes:
            z = cid[d.find(idx[n])]
            for dist, m in grid.query(xs[n], ys[n], ZONE_R):
                if zone[m] >= 0 and zone_type[zone[m]] != ztype:
                    continue  # 不覆盖已有的其他类型区域
                if m not in best or dist < best[m][0]:
                    best[m] = (dist, z)
        for m, (_, z) in best.items():
            zone[m] = z

    make_zones(tagged, 1)
    make_zones(inferred, 2)
    print(f"signal zones: tagged {zone_type.count(1)} (junction sig nodes {len(junction_sig)}, "
          f"merged crossings {len(merged_cross)}), inferred {zone_type.count(2)}, midblock crossings {len(midblock)}")

    # 重新编号 (仅保留活节点)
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
    print(f"final graph: N={N2} M={M}")

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "graph.bin"), "wb") as f:
        f.write(b"W2G1")
        f.write(struct.pack("<III", N2, M, 0))
        f.write(struct.pack("<dd", LON0, LAT0))
        for arr in (X, Y, offsets, tgt, lens, flags):
            if sys.byteorder != "little":
                arr.byteswap()
            arr.tofile(f)
    print(f"wrote graph.bin ({os.path.getsize(os.path.join(OUT, 'graph.bin')) / 1e6:.1f} MB) "
          f"in {time.time() - t0:.0f}s")
    return X, Y


# ---------------------------------------------------------------- 地铁
def norm_name(s):
    if not s:
        return ""
    s = re.sub(r"[（(].*?[)）]", "", s).strip()
    s = re.sub(r"\s+", "", s)
    # 保留火车站、南站、松江站等自带“站”字的正式站名；其余去除末尾“站”
    keep_zhan = ("火车站", "上海南站", "松江站", "西站", "东站", "北站")
    if s.endswith("站") and len(s) > 2 and not s.endswith(keep_zhan):
        s = s[:-1]
    return s


def build_metro(X, Y):
    with open(os.path.join(RAW, "metro.json"), encoding="utf-8") as fh:
        d = json.load(fh)
    els = d["elements"]
    nodes = {e["id"]: e for e in els if e["type"] == "node"}
    rels = [e for e in els if e["type"] == "relation"]

    def include(t):
        r = t.get("route")
        if r in ("subway", "light_rail", "monorail"):
            return "机场旅客捷运" not in (t.get("network") or "")
        if r == "train":
            return t.get("ref") in ("市域机场线", "金山铁路")
        return False

    station_nodes = [n for n in nodes.values()
                     if n.get("tags", {}).get("railway") == "station" or n.get("tags", {}).get("public_transport") == "station"]
    sgrid = Grid(100.0)
    for n in station_nodes:
        gx, gy = wgs2gcj(n["lon"], n["lat"])
        x, y = project(gx, gy)
        sgrid.add(x, y, n)

    def stop_name(n):
        t = n.get("tags", {})
        nm = norm_name(t.get("name:zh") or t.get("name"))
        if nm:
            return nm
        gx, gy = wgs2gcj(n["lon"], n["lat"])
        x, y = project(gx, gy)
        c = sorted(sgrid.query(x, y, 300), key=lambda z: z[0])
        for _, s in c:
            nm = norm_name(s.get("tags", {}).get("name"))
            if nm:
                return nm
        return ""

    patterns = []
    for r in rels:
        t = r.get("tags", {})
        if not include(t):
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
                print("  warn: unnamed stop", m["ref"], t.get("name"))
                continue
            if stops and stops[-1][0] == nm:
                continue
            stops.append((nm, n["lon"], n["lat"]))
        if len(stops) < 2:
            continue
        # 跳过 16 号线直达车 (班次极少且 OSM 有错，不代表常态)
        if t.get("ref") == "16" and "直达" in (t.get("name") or ""):
            print(f"  skip pattern: {t.get('name')} ({len(stops)} stops)")
            continue
        colour = t.get("colour")
        if not colour and t.get("ref") == "市域机场线":
            colour = "#0057B8"
        patterns.append({"osm": r["id"], "line": t.get("ref"), "name": t.get("name"),
                         "colour": colour, "stops": stops})
    print(f"metro patterns: {len(patterns)}")

    # 站点合并：同名且相距 < 950 m 视为同一车站 (如国家会展中心 2/17 换乘，可站内换乘)
    stations = []  # {name, pts:[(lon,lat)]}
    by_name = defaultdict(list)

    def station_id(nm, lon, lat):
        for sid in by_name[nm]:
            s = stations[sid]
            clon = sum(p[0] for p in s["pts"]) / len(s["pts"])
            clat = sum(p[1] for p in s["pts"]) / len(s["pts"])
            if haversine(clon, clat, lon, lat) < 950:
                s["pts"].append((lon, lat))
                return sid
        sid = len(stations)
        stations.append({"name": nm, "pts": [(lon, lat)]})
        by_name[nm].append(sid)
        return sid

    for p in patterns:
        p["sids"] = [station_id(nm, lon, lat) for nm, lon, lat in p["stops"]]
        p["dist"] = [round(haversine(p["stops"][i][1], p["stops"][i][2], p["stops"][i + 1][1], p["stops"][i + 1][2]))
                     for i in range(len(p["stops"]) - 1)]

    for s in stations:
        lon = sum(q[0] for q in s["pts"]) / len(s["pts"])
        lat = sum(q[1] for q in s["pts"]) / len(s["pts"])
        gx, gy = wgs2gcj(lon, lat)
        s["x"], s["y"] = project(gx, gy)
        s["lines"] = set()
        s["entrances"] = []
    for p in patterns:
        for sid in p["sids"]:
            stations[sid]["lines"].add(p["line"])

    # 方向分组 (共享同向站间区段的同线交路属于同一方向组)，用于默认分配列车比例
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

    # 出入口 -> 车站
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
        gx, gy = wgs2gcj(n["lon"], n["lat"])
        x, y = project(gx, gy)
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
    print(f"stations {len(stations)}, entrances linked {n_ent}, stations without entrance data {no_ent}")

    out = {
        "stations": [{"name": s["name"], "x": round(s["x"], 1), "y": round(s["y"], 1),
                      "lines": sorted(s["lines"], key=lambda z: (len(z), z)), "entrances": s["entrances"]}
                     for s in stations],
        "patterns": [{"line": p["line"], "name": p["name"], "colour": p["colour"], "stations": p["sids"],
                      "dist": p["dist"], "share": p["share"]} for p in patterns],
    }
    with open(os.path.join(OUT, "metro.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print("wrote metro.json")


if __name__ == "__main__":
    X, Y = build_roads()
    build_metro(X, Y)
