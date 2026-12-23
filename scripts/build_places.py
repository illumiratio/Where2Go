"""从 Geofabrik .osm.pbf 提取各城市主要地标 (places.json)，供前端免 API 本地检索。

类别编码 (cat):
  hub   = 火车站 / 机场 / 航站楼
  edu   = 高校 / 学院
  hosp  = 医院
  mall  = 商场 / 购物中心 / 百货
  park  = 公园 / 景区 / 博物馆 / 动物园 / 乐园
  civic = 图书馆 / 剧院 / 体育场馆 / 政府地标

输出格式 (compact JSON):
  { "city": "<id>", "count": N, "places": [[name, lon, lat, cat], ...] }
  坐标与 graph.bin / config.json 保持完全一致 (GCJ-02，除非城市配置关闭)。

用法:
  python scripts/build_places.py --city shanghai
  python scripts/build_places.py --all
"""
import argparse
import json
import math
import os
import re
import sys
import time
from collections import Counter

try:
    import osmium
except ImportError as e:
    raise SystemExit("请先安装 osmium: python -m pip install --user osmium") from e

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC_PATH = os.path.join(ROOT, "scripts", "cities_spec.json")
CITIES_DIR = os.path.join(ROOT, "web", "data", "cities")
PBF_DIR = os.path.join(ROOT, "data", "raw", "pbf")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_graph import _tlat, _tlng, is_in_mainland_china  # noqa: E402


def to_gcj02(lon, lat, use_gcj=True, force_gcj=False):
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

CAT_PRIORITY = {
    "hub": 1,
    "edu": 2,
    "park": 3,
    "hosp": 4,
    "mall": 5,
    "civic": 6,
}

# 跳过明显无意义或过细的名字（如小区门、停车场、卫生室、便利店等）
SKIP_NAME_RE = re.compile(
    r"(停车场|出入口|入口|出口|公交站|地铁站|东门|西门|南门|北门|正门|后门|侧门|"
    r"卫生室|社区卫生|诊所|药房|药店|口腔|牙科|美容|宠物|动物医院|诊所|"
    r"附属.*(?:小学|中学|幼儿园)|小学|幼儿园|教学楼|实验楼|宿舍|食堂|体育馆?门|售票处|游客中心|厕所|卫生间)"
)


def classify(tags):
    rw = tags.get("railway")
    aero = tags.get("aeroway")
    am = tags.get("amenity")
    sh = tags.get("shop")
    ls = tags.get("leisure")
    tr = tags.get("tourism")
    hi = tags.get("historic")

    if rw == "station" and tags.get("station") != "subway" and tags.get("subway") != "yes":
        return "hub"
    if aero in ("aerodrome", "terminal"):
        return "hub"
    if am in ("university", "college"):
        return "edu"
    if am == "hospital":
        return "hosp"
    if sh in ("mall", "department_store"):
        return "mall"
    if tr in ("attraction", "museum", "zoo", "theme_park", "aquarium"):
        return "park"
    if ls == "park":
        return "park"
    if hi in ("monument", "memorial", "castle"):
        return "park"
    if am in ("library", "theatre", "arts_centre", "townhall"):
        return "civic"
    if ls in ("stadium", "sports_centre"):
        return "civic"
    return None


def norm_name(s):
    s = re.sub(r"\s+", "", (s or "").strip())
    return s.lower()


def approx_dist_m(lon1, lat1, lon2, lat2):
    k = math.cos(math.radians((lat1 + lat2) * 0.5)) * 111320.0
    dx = (lon2 - lon1) * k
    dy = (lat2 - lat1) * 110540.0
    return math.hypot(dx, dy)


class PlaceCollector(osmium.SimpleHandler):
    def __init__(self, bbox):
        super().__init__()
        self.lat0, self.lon0, self.lat1, self.lon1 = bbox
        self.items = []  # (name, wgs_lon, wgs_lat, cat, is_area, area_pts)

    def _in_box(self, lat, lon):
        return self.lat0 <= lat <= self.lat1 and self.lon0 <= lon <= self.lon1

    def node(self, n):
        t = n.tags
        name = t.get("name")
        if not name or not n.location.valid():
            return
        cat = classify(t)
        if not cat:
            return
        if not self._in_box(n.location.lat, n.location.lon):
            return
        # 避免把纯地铁站重复收入（地铁站单独从 metro.json 读，带线路标签）
        if t.get("station") == "subway" or t.get("subway") == "yes":
            return
        if cat == "hub" and t.get("public_transport") == "station" and t.get("railway") != "station" and not t.get("aeroway"):
            return
        self.items.append((name.strip(), n.location.lon, n.location.lat, cat, False, 1))

    def area(self, a):
        t = a.tags
        name = t.get("name")
        if not name:
            return
        cat = classify(t)
        if not cat:
            return
        if t.get("station") == "subway" or t.get("subway") == "yes":
            return
        # 仅取第一个外环质心近似作为地标位置
        try:
            outers = list(a.outer_rings())
        except Exception:
            return
        if not outers:
            return
        pts = [(n.location.lon, n.location.lat) for n in outers[0] if n.location.valid()]
        if len(pts) < 3:
            return
        clon = sum(p[0] for p in pts) / len(pts)
        clat = sum(p[1] for p in pts) / len(pts)
        if not self._in_box(clat, clon):
            return
        # 过滤太小的口袋绿地（parks 顶点极少且面积非常小，保留景区/博物馆/商圈/医院等）
        if cat == "park" and t.get("leisure") == "park" and not t.get("tourism"):
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            w_m = approx_dist_m(min(xs), clat, max(xs), clat)
            h_m = approx_dist_m(clon, min(ys), clon, max(ys))
            if w_m * h_m < 25000:  # < 2.5 公顷的小口袋公园跳过，避免列表太杂
                return
        self.items.append((name.strip(), clon, clat, cat, True, len(pts)))


def build_city_places(cid, spec):
    city = spec["cities"][cid]
    pbf = os.path.join(PBF_DIR, city["pbf"])
    if not os.path.exists(pbf):
        print(f"[{cid}] skip: missing PBF {pbf}")
        return

    t0 = time.time()
    pc = PlaceCollector(city["bbox"])
    pc.apply_file(pbf, locations=True, idx="flex_mem")

    use_gcj = city.get("useGcj02", True)
    force_gcj = city.get("forceGcj02", False)

    # 先收集 metro.json 站名集合，用于避免重复录入同名非换乘点（仅跳过同名 hub/重复）
    metro_names = set()
    mpath = os.path.join(CITIES_DIR, cid, "metro.json")
    if os.path.exists(mpath):
        metro = json.load(open(mpath, encoding="utf-8"))
        for st in metro.get("stations", []):
            metro_names.add(norm_name(st["name"]))

    # 清洗 + 排序（优先面要素/高优先级类别）
    cleaned = []
    for name, wlon, wlat, cat, is_area, npts in pc.items:
        if len(name) < 2 or len(name) > 28:
            continue
        if SKIP_NAME_RE.search(name):
            continue
        nn = norm_name(name)
        if cat == "hub" and nn in metro_names and not any(k in name for k in ("火车站", "高铁", "机场", "航站楼", "客运")):
            continue
        glon, glat = to_gcj02(wlon, wlat, use_gcj=use_gcj, force_gcj=force_gcj)
        cleaned.append((CAT_PRIORITY[cat], 0 if is_area else 1, -npts, name, round(glon, 5), round(glat, 5), cat, nn))

    cleaned.sort()

    # 按归一化名称去重（同名且距离 <= 800m 只保留最优一条）
    kept = []
    by_name = {}
    for _, _, _, name, lon, lat, cat, nn in cleaned:
        dup = False
        for plon, plat in by_name.get(nn, ()):
            if approx_dist_m(plon, plat, lon, lat) <= 800:
                dup = True
                break
        if dup:
            continue
        by_name.setdefault(nn, []).append((lon, lat))
        kept.append([name, lon, lat, cat])

    # 按类别统计并输出紧凑 JSON
    out_path = os.path.join(CITIES_DIR, cid, "places.json")
    payload = {"city": cid, "count": len(kept), "places": kept}
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))

    cnt = Counter(x[3] for x in kept)
    print(f"[{cid:<10}] {len(kept):5d} places ({os.path.getsize(out_path)/1024:6.1f} KB) in {time.time()-t0:4.1f}s | {dict(sorted(cnt.items()))}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--city")
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()
    spec = json.load(open(SPEC_PATH, encoding="utf-8"))
    if args.all:
        ids = sorted(spec["cities"].keys())
    elif args.city:
        ids = [args.city]
    else:
        raise SystemExit("请指定 --city <id> 或 --all")
    for cid in ids:
        build_city_places(cid, spec)


if __name__ == "__main__":
    main()
