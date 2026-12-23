"""自动化城市数据体检脚本 (QA)：检查路网与地铁数据质量、交路对称性、缺失出入口与预设起点挂接。

用法:
  python scripts/check_city.py --city shanghai
  python scripts/check_city.py --all
"""
import argparse
import json
import math
import os
import struct
import sys
from array import array
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC_PATH = os.path.join(ROOT, "scripts", "cities_spec.json")
CITIES_DIR = os.path.join(ROOT, "web", "data", "cities")

R_EARTH = 6378137.0


def project(lon, lat, lon0, lat0):
    k0 = math.cos(math.radians(lat0))
    m0 = math.log(math.tan(math.pi / 4 + math.radians(lat0) / 2))
    x = R_EARTH * math.radians(lon - lon0) * k0
    y = R_EARTH * (math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) - m0) * k0
    return x, y


def read_graph_meta(path):
    with open(path, "rb") as f:
        magic = f.read(4)
        if magic != b"W2G1":
            raise ValueError(f"Bad magic: {magic}")
        N, M, _ = struct.unpack("<III", f.read(12))
        lon0, lat0 = struct.unpack("<dd", f.read(16))
        X = array("f")
        Y = array("f")
        X.fromfile(f, N)
        Y.fromfile(f, N)
        offsets = array("I")
        offsets.fromfile(f, N + 1)
        f.seek(M * 4 + M * 4, 1)  # skip target, length
        flags = array("B")
        flags.fromfile(f, M)
    sig_j = sum(1 for fl in flags if ((fl >> 4) & 3) == 1)
    sig_i = sum(1 for fl in flags if ((fl >> 4) & 3) == 2)
    sig_m = sum(1 for fl in flags if ((fl >> 4) & 3) == 3)
    return {
        "N": N,
        "M": M,
        "lon0": lon0,
        "lat0": lat0,
        "X": X,
        "Y": Y,
        "minX": min(X), "maxX": max(X),
        "minY": min(Y), "maxY": max(Y),
        "sigEdges": {"junction": sig_j, "inferred": sig_i, "midblock": sig_m},
        "sizeMB": os.path.getsize(path) / 1e6,
    }


def check_city(cid):
    cdir = os.path.join(CITIES_DIR, cid)
    gpath = os.path.join(cdir, "graph.bin")
    mpath = os.path.join(cdir, "metro.json")
    cfgpath = os.path.join(cdir, "config.json")
    for p in (gpath, mpath, cfgpath):
        if not os.path.exists(p):
            print(f"[{cid}] ERROR missing {p}")
            return False

    g = read_graph_meta(gpath)
    metro = json.load(open(mpath, encoding="utf-8"))
    cfg = json.load(open(cfgpath, encoding="utf-8"))
    S = metro["stations"]
    P = metro["patterns"]

    print(f"\n==================== {cid} ({cfg['name']}) ====================")
    print(f"Road graph: N={g['N']:,}, M={g['M']:,}, size={g['sizeMB']:.2f} MB, origin=({g['lon0']:.3f}, {g['lat0']:.3f})")
    print(f"  span: X=[{g['minX']/1000:.1f}, {g['maxX']/1000:.1f}] km, Y=[{g['minY']/1000:.1f}, {g['maxY']/1000:.1f}] km")
    print(f"  signal edges: junction={g['sigEdges']['junction']:,}, inferred={g['sigEdges']['inferred']:,}, midblock={g['sigEdges']['midblock']:,}")

    issues = []
    # Duplicate station names
    dups = {k: v for k, v in Counter(s["name"] for s in S).items() if v > 1}
    if dups:
        issues.append(f"重复站名: {dups}")

    # Missing entrances
    no_ent = [s["name"] for s in S if not s["entrances"]]
    virtual = [s["name"] for s in S if s["entrances"] and all(e["ref"] == "virtual" for e in s["entrances"])]
    print(f"Metro: stations={len(S)}, patterns={len(P)}, no_road={len(no_ent)}, virtual_only={len(virtual)} ({len(virtual)/max(1,len(S))*100:.0f}%)")
    if no_ent:
        print(f"  无路网连接站 (常为跨城边界): {no_ent[:15]}")
    if virtual and len(virtual) / max(1, len(S)) > 0.4:
        issues.append(f"缺真实出入口比例偏高: {len(virtual)}/{len(S)}")

    # Missing lineConfig
    lines = sorted(set(p["line"] for p in P), key=lambda z: (len(z), z))
    lcfg = cfg.get("lineConfig", {})
    missing_cfg = [ln for ln in lines if ln not in lcfg]
    print(f"  lines ({len(lines)}): {lines}")
    if missing_cfg:
        print(f"  使用 _default 默认配置的线路: {missing_cfg}")

    # Line direction symmetry & extreme segment lengths
    by_line = defaultdict(list)
    long_segs = []
    short_segs = []
    for p in P:
        by_line[p["line"]].append(p)
        for k, d in enumerate(p["dist"]):
            u, v = S[p["stations"][k]]["name"], S[p["stations"][k + 1]]["name"]
            if d > 15000:
                long_segs.append((p["line"], u, v, d))
            elif d < 250:
                short_segs.append((p["line"], u, v, d))

    for ln, ps in sorted(by_line.items(), key=lambda kv: (len(kv[0]), kv[0])):
        if len(ps) % 2 != 0:
            issues.append(f"线路 {ln} 交路数为奇数 ({len(ps)}): {[p['name'] for p in ps]}")
        for p in ps:
            if len(p["stations"]) < 2:
                issues.append(f"异常短交路: {p['name']}")
    if long_segs:
        print(f"  超长站间距 (>15km): {long_segs[:8]}")
    if short_segs:
        print(f"  超短站间距 (<250m): {short_segs[:8]}")

    # Preset origin snapping check (brute force fine for <10 presets)
    bad_presets = []
    for pr in cfg.get("presets", []):
        px, py = project(pr["lon"], pr["lat"], g["lon0"], g["lat0"])
        best_d2 = float("inf")
        X, Y = g["X"], g["Y"]
        for i in range(g["N"]):
            d2 = (X[i] - px) ** 2 + (Y[i] - py) ** 2
            if d2 < best_d2:
                best_d2 = d2
        bd = math.sqrt(best_d2)
        if bd > 250:
            bad_presets.append((pr["name"], round(bd)))
    if bad_presets:
        issues.append(f"预设起点距最近道路 >250m: {bad_presets}")

    if issues:
        print("  ⚠️  Issues:")
        for it in issues:
            print("    -", it)
    else:
        print("  ✅ No structural issues detected")
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--city")
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()
    spec = json.load(open(SPEC_PATH, encoding="utf-8"))
    ids = list(spec["cities"].keys()) if args.all else ([args.city] if args.city else [])
    if not ids:
        raise SystemExit("请指定 --city <id> 或 --all")
    ok = True
    for cid in ids:
        ok = check_city(cid) and ok
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
