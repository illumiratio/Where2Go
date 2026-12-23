"""从 Geofabrik .osm.pbf 构建城市级分类地形掩膜 (mask.bin, W2M1 RLE 格式)。

编码 (2-bit):
  0 = 普通地块 (步行/骑行离路外扩均可)
  1 = 绝对禁入 (水域、机场飞行区、军事禁区；禁止任何离路外扩，但不阻断路网节点本身如跨江大桥)
  2 = 仅步行可入 (航站楼、火车站/地铁站厅、站台、步行广场；允许步行外扩，禁止纯骑行直接涂入)

优先级 (后者覆盖前者):
  Layer 1 (val=1): aeroway=aerodrome/runway/taxiway/apron/helipad, landuse=military
  Layer 2 (val=2): aeroway=terminal, building=terminal/train_station, railway=platform, highway=pedestrian(area), public_transport=station(area)
  Layer 3 (val=1): natural=water(排除喷泉/泳池), waterway=riverbank, landuse=reservoir

用法:
  python scripts/build_mask.py --city wuhan --pbf data/raw/pbf/hubei-latest.osm.pbf [--cell 60]
"""
import argparse
import json
import math
import os
import re
import struct
import sys
import time
from array import array

try:
    import osmium
except ImportError as e:
    raise SystemExit("请先安装 osmium: python -m pip install --user osmium") from e

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC_PATH = os.path.join(ROOT, "scripts", "cities_spec.json")
CITIES_DIR = os.path.join(ROOT, "web", "data", "cities")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_graph import make_converter  # noqa: E402

SKIP_WATER = {"fountain", "pool", "swimming_pool", "reflecting_pool"}
RESTRICTED_AERO = {"aerodrome", "runway", "taxiway", "apron", "helipad"}
LINEAR_WATERWAYS = {"river"}
DEFAULT_WATERWAY_WIDTH_M = 15.0


def parse_width_m(raw, default_m=DEFAULT_WATERWAY_WIDTH_M):
    if not raw:
        return default_m
    s = str(raw).lower().replace("m", "").strip()
    m = re.search(r"(\d+(?:\.\d+)?)", s)
    if not m:
        return default_m
    w = float(m.group(1))
    return max(2.0, min(400.0, w))


def rasterize_polyline(buf, cols, rows, x0, y0, cell, pts, width_m, val=1):
    """连续线段栅格化：按步长采样并在半宽范围内标记，保证 15m 细小河道在 60m 栅格下不断裂。"""
    half = width_m * 0.5
    # 若河宽 <= 格边长，至少标记采样点所在格，确保河道连续无断口
    pad_cells = int(math.ceil(half / cell)) if half > cell * 0.5 else 0
    step = max(4.0, cell * 0.4)
    for i in range(len(pts) - 1):
        ax, ay = pts[i]
        bx, by = pts[i + 1]
        dx, dy = bx - ax, by - ay
        seg_len = math.hypot(dx, dy)
        if seg_len < 1e-3:
            continue
        n_steps = max(1, int(math.ceil(seg_len / step)))
        for s in range(n_steps + 1):
            frac = s / n_steps
            px = ax + dx * frac
            py = ay + dy * frac
            c = int(math.floor((px - x0) / cell))
            r = int(math.floor((py - y0) / cell))
            if pad_cells == 0:
                if 0 <= c < cols and 0 <= r < rows:
                    buf[r * cols + c] = val
            else:
                for dr in range(-pad_cells, pad_cells + 1):
                    rr = r + dr
                    if rr < 0 or rr >= rows:
                        continue
                    cy = y0 + (rr + 0.5) * cell
                    roff = rr * cols
                    for dc in range(-pad_cells, pad_cells + 1):
                        cc = c + dc
                        if cc < 0 or cc >= cols:
                            continue
                        cx = x0 + (cc + 0.5) * cell
                        if (cx - px) ** 2 + (cy - py) ** 2 <= half * half:
                            buf[roff + cc] = val


def read_graph_bounds(gpath):
    with open(gpath, "rb") as f:
        magic = f.read(4)
        if magic != b"W2G1":
            raise ValueError(f"Bad magic: {magic}")
        N, M, _ = struct.unpack("<III", f.read(12))
        lon0, lat0 = struct.unpack("<dd", f.read(16))
        X = array("f")
        Y = array("f")
        X.fromfile(f, N)
        Y.fromfile(f, N)
    return lon0, lat0, min(X), min(Y), max(X), max(Y)


def ring_to_xy(ring, project):
    pts = []
    for n in ring:
        if n.location.valid():
            pts.append(project(n.location.lon, n.location.lat))
    return pts


def rasterize_polygon(buf, cols, rows, x0, y0, cell, rings, val):
    """偶奇规则扫描线填充 (同时自动处理外环与所有内环孔洞)。"""
    min_y = float("inf")
    max_y = float("-inf")
    min_x = float("inf")
    max_x = float("-inf")
    edges = []
    for ring in rings:
        m = len(ring)
        if m < 3:
            continue
        for i in range(m):
            ax, ay = ring[i]
            bx, by = ring[(i + 1) % m]
            if ax < min_x: min_x = ax
            if ax > max_x: max_x = ax
            if ay < min_y: min_y = ay
            if ay > max_y: max_y = ay
            if ay == by:
                continue
            if ay > by:
                ax, ay, bx, by = bx, by, ax, ay
            edges.append((ax, ay, bx, by, (bx - ax) / (by - ay)))
    if not edges:
        return
    if max_x < x0 or min_x > x0 + cols * cell or max_y < y0 or min_y > y0 + rows * cell:
        return

    r_start = max(0, int(math.floor((min_y - y0) / cell)))
    r_end = min(rows - 1, int(math.ceil((max_y - y0) / cell)))
    for r in range(r_start, r_end + 1):
        sy = y0 + (r + 0.5) * cell
        xs = []
        for ax, ay, bx, by, inv_slope in edges:
            if ay <= sy < by:
                xs.append(ax + (sy - ay) * inv_slope)
        if len(xs) < 2:
            continue
        xs.sort()
        row_off = r * cols
        for k in range(0, len(xs) - 1, 2):
            xa, xb = xs[k], xs[k + 1]
            c0 = max(0, int(math.ceil((xa - x0) / cell - 0.5)))
            c1 = min(cols - 1, int(math.floor((xb - x0) / cell - 0.5)))
            if c0 <= c1:
                buf[row_off + c0:row_off + c1 + 1] = bytes([val]) * (c1 - c0 + 1)


class MaskCollector(osmium.SimpleHandler):
    def __init__(self, bbox, project, include_linear_water=False, default_ww_width=DEFAULT_WATERWAY_WIDTH_M):
        super().__init__()
        # 略微放宽 bbox 以捕获跨边大湖/大河
        self.lat0, self.lon0, self.lat1, self.lon1 = bbox[0] - 0.15, bbox[1] - 0.15, bbox[2] + 0.15, bbox[3] + 0.15
        self.project = project
        self.include_linear_water = include_linear_water
        self.default_ww_width = default_ww_width
        self.layer1_aero = []    # val = 1
        self.layer2_walk = []    # val = 2
        self.layer3_water = []   # val = 1
        self.layer3_ww_lines = []  # (pts, width_m)
        self.counts = {"aero_mil": 0, "walk_only": 0, "water": 0, "waterway_lines": 0, "waterway_with_width": 0}

    def way(self, w):
        if not self.include_linear_water:
            return
        t = w.tags
        ww = t.get("waterway")
        if ww not in LINEAR_WATERWAYS:
            return
        if t.get("tunnel") in ("yes", "culvert"):
            return
        layer = t.get("layer", "0")
        try:
            if int(float(layer.split(";")[0])) < 0:
                return
        except ValueError:
            pass
        pts = []
        in_box = False
        for n in w.nodes:
            if not n.location.valid():
                continue
            if self.lat0 <= n.location.lat <= self.lat1 and self.lon0 <= n.location.lon <= self.lon1:
                in_box = True
            pts.append(self.project(n.location.lon, n.location.lat))
        if not in_box or len(pts) < 2:
            return
        has_w = "width" in t
        wm = parse_width_m(t.get("width"), self.default_ww_width)
        self.layer3_ww_lines.append((pts, wm))
        self.counts["waterway_lines"] += 1
        if has_w:
            self.counts["waterway_with_width"] += 1

    def area(self, a):
        t = a.tags
        nat = t.get("natural")
        ww = t.get("waterway")
        lu = t.get("landuse")
        aero = t.get("aeroway")
        bld = t.get("building")
        rw = t.get("railway")
        hw = t.get("highway")
        pt = t.get("public_transport")

        is_water = (
            (nat == "water" and t.get("water") not in SKIP_WATER)
            or ww == "riverbank"
            or lu == "reservoir"
        )
        is_walk = (
            aero == "terminal"
            or bld in ("terminal", "train_station")
            or rw == "platform"
            or hw == "pedestrian"
            or pt == "station"
        )
        is_aero_mil = (aero in RESTRICTED_AERO) or (lu == "military")

        if not (is_water or is_walk or is_aero_mil):
            return

        try:
            outers = list(a.outer_rings())
        except Exception:
            return
        if not outers:
            return

        # 粗筛 bbox (检查任意外环有顶点落在 bbox 内)
        in_box = False
        for outer in outers:
            for n in outer:
                if n.location.valid() and self.lat0 <= n.location.lat <= self.lat1 and self.lon0 <= n.location.lon <= self.lon1:
                    in_box = True
                    break
            if in_box:
                break
        if not in_box:
            return

        rings = []
        for outer in outers:
            r = ring_to_xy(outer, self.project)
            if len(r) >= 3:
                rings.append(r)
            for inner in a.inner_rings(outer):
                ir = ring_to_xy(inner, self.project)
                if len(ir) >= 3:
                    rings.append(ir)
        if not rings:
            return

        # 若同时命中多个类别，按最精准语义分类 (水 > 航站楼/站厅 > 飞行区/军事)
        if is_water:
            self.layer3_water.append(rings)
            self.counts["water"] += 1
        elif is_walk:
            self.layer2_walk.append(rings)
            self.counts["walk_only"] += 1
        elif is_aero_mil:
            self.layer1_aero.append(rings)
            self.counts["aero_mil"] += 1


def encode_rle(buf):
    runs = array("I")
    n = len(buf)
    if n == 0:
        return runs
    cur = buf[0]
    cnt = 1
    for i in range(1, n):
        v = buf[i]
        if v == cur and cnt < (1 << 29):
            cnt += 1
        else:
            runs.append((cnt << 2) | (cur & 3))
            cur = v
            cnt = 1
    runs.append((cnt << 2) | (cur & 3))
    return runs


def build_mask(cid, pbf_path, cell=60.0, include_linear_water=False, default_ww_width=DEFAULT_WATERWAY_WIDTH_M):
    spec = json.load(open(SPEC_PATH, encoding="utf-8"))
    city = spec["cities"][cid]
    cdir = os.path.join(CITIES_DIR, cid)
    gpath = os.path.join(cdir, "graph.bin")
    lon0, lat0, min_x, min_y, max_x, max_y = read_graph_bounds(gpath)
    # 留 500m 边距
    x0 = math.floor((min_x - 500) / cell) * cell
    y0 = math.floor((min_y - 500) / cell) * cell
    cols = int(math.ceil((max_x + 500 - x0) / cell))
    rows = int(math.ceil((max_y + 500 - y0) / cell))

    print(f"[{cid}] mask grid: {cols}x{rows} @ {cell:.0f}m ({cols*rows/1e6:.2f}M cells), origin=({lon0:.3f},{lat0:.3f}), linear_ww={include_linear_water}(def={default_ww_width}m)", flush=True)
    project = make_converter(city.get("useGcj02", True), lon0, lat0, force_gcj=city.get("forceGcj02", False))

    t0 = time.time()
    mc = MaskCollector(city["bbox"], project, include_linear_water=include_linear_water, default_ww_width=default_ww_width)
    mc.apply_file(pbf_path, locations=True, idx="flex_mem")
    print(f"  collected polygons/lines in {time.time()-t0:.1f}s: {mc.counts}", flush=True)

    t1 = time.time()
    buf = bytearray(cols * rows)
    for rings in mc.layer1_aero:
        rasterize_polygon(buf, cols, rows, x0, y0, cell, rings, 1)
    for rings in mc.layer2_walk:
        rasterize_polygon(buf, cols, rows, x0, y0, cell, rings, 2)
    for rings in mc.layer3_water:
        rasterize_polygon(buf, cols, rows, x0, y0, cell, rings, 1)
    for pts, wm in mc.layer3_ww_lines:
        rasterize_polyline(buf, cols, rows, x0, y0, cell, pts, wm, 1)

    c1 = buf.count(1)
    c2 = buf.count(2)
    total = cols * rows
    print(f"  rasterized in {time.time()-t1:.1f}s: restricted/water={c1:,} ({c1/total*100:.1f}%), walk_only={c2:,} ({c2/total*100:.2f}%)", flush=True)

    runs = encode_rle(buf)
    mpath = os.path.join(cdir, "mask.bin")
    with open(mpath, "wb") as f:
        f.write(b"W2M1")
        f.write(struct.pack("<IIfffI", cols, rows, cell, x0, y0, len(runs)))
        if sys.byteorder != "little":
            runs.byteswap()
        runs.tofile(f)
    sz = os.path.getsize(mpath)
    print(f"  wrote {mpath}: {sz/1024:.1f} KB ({len(runs):,} runs)", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--city", required=True)
    ap.add_argument("--pbf", required=True)
    ap.add_argument("--cell", type=float, default=60.0)
    ap.add_argument("--waterways", action="store_true", help="同时补提 waterway=river 线要素 (排除窄 canal、暗河与涵洞)")
    ap.add_argument("--default-width", type=float, default=DEFAULT_WATERWAY_WIDTH_M, help="无 width 标签的线状河道默认宽度(m)")
    args = ap.parse_args()
    build_mask(args.city, args.pbf, args.cell, include_linear_water=args.waterways, default_ww_width=args.default_width)


if __name__ == "__main__":
    main()
