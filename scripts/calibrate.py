"""使用高德 Web 服务 API (v5) 抽样对比并离线拟合校准本模型默认参数。

安全说明:
  * API Key 仅通过环境变量 AMAP_WEB_KEY 读取，绝不写入代码或提交到 Git。
  * 仅做少量抽样 (默认 54 对 OD) 统计耗时标量用于校准全局参数，不分发高德路线几何数据。

用法 (PowerShell):
  $env:AMAP_WEB_KEY = "你的高德Web服务Key"
  python scripts/calibrate.py --city shanghai
  python scripts/calibrate.py --city wuhan --samples 45
  python scripts/calibrate.py --city shanghai --dry-run   # 仅生成 OD 并跑本地引擎自检
"""
import argparse
import json
import math
import os
import random
import subprocess
import sys
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CITIES_DIR = os.path.join(ROOT, "web", "data", "cities")
CAL_DIR = os.path.join(ROOT, "data", "calibration")

CITY_ADCODE = {
    "shanghai": "310000",
    "beijing": "110000",
    "guangzhou": "440100",
    "shenzhen": "440300",
    "hangzhou": "330100",
    "nanjing": "320100",
    "suzhou": "320500",
    "wuxi": "320200",
    "wuhan": "420100",
    "changsha": "430100",
}

R_EARTH = 6378137.0


def unproject(x, y, lon0, lat0):
    k0 = math.cos(math.radians(lat0))
    m0 = math.log(math.tan(math.pi / 4 + math.radians(lat0) / 2))
    scale = R_EARTH * k0
    lon = lon0 + (x / scale) * (180.0 / math.pi)
    lat = (2.0 * math.atan(math.exp(m0 + y / scale)) - math.pi / 2.0) * (180.0 / math.pi)
    return round(lon, 5), round(lat, 5)


def dist_m(lon1, lat1, lon2, lat2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371008.8 * math.asin(math.sqrt(a))


def sample_ods(cid, n_total, seed=42):
    rng = random.Random(seed)
    cdir = os.path.join(CITIES_DIR, cid)
    cfg = json.load(open(os.path.join(cdir, "config.json"), encoding="utf-8"))
    metro = json.load(open(os.path.join(cdir, "metro.json"), encoding="utf-8"))
    lon0, lat0 = cfg["center"]

    # 选取有真实路网连接且距离市中心不太远的地铁站作为稳定抽样点
    pts = []
    for s in metro["stations"]:
        if not s.get("entrances"):
            continue
        lon, lat = unproject(s["x"], s["y"], lon0, lat0)
        if dist_m(lon0, lat0, lon, lat) <= 22000:
            pts.append({"name": s["name"], "lon": lon, "lat": lat, "lines": s["lines"]})
    if len(pts) < 10:
        raise RuntimeError(f"{cid} 有效抽样站点过少 ({len(pts)})")

    n_walk = max(8, n_total // 3)
    n_bike = max(8, n_total // 3)
    n_metro = max(10, n_total - n_walk - n_bike)

    ods = []
    seen = set()

    def pick_pairs(mode, count, d_min, d_max):
        got = 0
        tries = 0
        while got < count and tries < count * 80:
            tries += 1
            a, b = rng.sample(pts, 2)
            key = (mode, a["name"], b["name"])
            if key in seen:
                continue
            d = dist_m(a["lon"], a["lat"], b["lon"], b["lat"])
            if d_min <= d <= d_max:
                seen.add(key)
                ods.append({
                    "mode": mode,
                    "from": a["name"],
                    "to": b["name"],
                    "o": [a["lon"], a["lat"]],
                    "d": [b["lon"], b["lat"]],
                    "straightM": round(d),
                })
                got += 1

    pick_pairs("walk", n_walk, 500, 2600)
    pick_pairs("bike", n_bike, 1200, 6200)
    pick_pairs("metro", n_metro, 2500, 18000)
    return ods


def amap_get(path, params, key):
    q = dict(params, key=key, output="json")
    url = "https://restapi.amap.com" + path + "?" + urllib.parse.urlencode(q)
    req = urllib.request.Request(url, headers={"User-Agent": "Where2Go-calibrate/1.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.loads(r.read().decode("utf-8"))
    if data.get("status") != "1":
        raise RuntimeError(f"AMap error ({data.get('infocode')}): {data.get('info')}")
    return data


def query_amap(od, adcode, key):
    o = f"{od['o'][0]},{od['o'][1]}"
    d = f"{od['d'][0]},{od['d'][1]}"
    if od["mode"] == "walk":
        res = amap_get("/v5/direction/walking", {"origin": o, "destination": d, "show_fields": "cost"}, key)
        p = (res.get("route", {}).get("paths") or [None])[0]
        if not p:
            return None
        dur = float(p["cost"]["duration"])
        return {"durMin": dur / 60.0, "distM": float(p.get("distance", 0)), "isSubwayOnly": True}
    elif od["mode"] == "bike":
        res = amap_get("/v5/direction/bicycling", {"origin": o, "destination": d, "show_fields": "cost"}, key)
        p = (res.get("route", {}).get("paths") or [None])[0]
        if not p:
            return None
        dur_raw = (p.get("cost") or {}).get("duration") or p.get("duration")
        if dur_raw is None:
            return None
        return {"durMin": float(dur_raw) / 60.0, "distM": float(p.get("distance", 0)), "isSubwayOnly": True}
    else:
        res = amap_get(
            "/v5/direction/transit/integrated",
            {"origin": o, "destination": d, "city1": adcode, "city2": adcode, "strategy": "0", "show_fields": "cost"},
            key,
        )
        transits = res.get("route", {}).get("transits") or []
        if not transits:
            return None
        # 优先挑只乘地铁(含步行)的方案，避免与含公交的方案错配
        chosen = None
        for tr in transits:
            segs = tr.get("segments") or []
            has_bus = False
            has_metro = False
            for sg in segs:
                bus = sg.get("bus") or {}
                for bl in bus.get("buslines") or []:
                    tp = bl.get("type") or ""
                    if "地铁" in tp or "轻轨" in tp or "磁浮" in tp or "城轨" in tp or "轨道" in tp:
                        has_metro = True
                    else:
                        has_bus = True
            if has_metro and not has_bus:
                chosen = tr
                break
        if chosen is None:
            return {"skip": "non-metro-route"}
        dur = float(chosen["cost"]["duration"])
        return {"durMin": dur / 60.0, "distM": float(chosen.get("distance", 0)), "isSubwayOnly": True}


def run_our_engine(cid, ods):
    """通过 Node.js 调用真实生产版 engine.js 计算全部 OD 的耗时与拆解特征。"""
    js = r"""
const fs = require('fs');
const path = require('path');
const { IsochroneEngine } = require('./web/js/engine.js');
const { DEFAULT_PARAMS } = require('./web/js/metro_config.js');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const d = path.join('web', 'data', 'cities', input.city);
const g = fs.readFileSync(path.join(d, 'graph.bin'));
const mPath = path.join(d, 'mask.bin');
const mk = fs.existsSync(mPath) ? fs.readFileSync(mPath) : null;
const e = new IsochroneEngine(
  g.buffer.slice(g.byteOffset, g.byteOffset + g.byteLength),
  JSON.parse(fs.readFileSync(path.join(d, 'metro.json'), 'utf8')),
  JSON.parse(fs.readFileSync(path.join(d, 'config.json'), 'utf8')),
  JSON.parse(fs.readFileSync(path.join(d, 'metro_segments.json'), 'utf8')),
  mk ? mk.buffer.slice(mk.byteOffset, mk.byteOffset + mk.byteLength) : null
);
const out = input.ods.map((od) => {
  const mode = od.mode === 'metro' ? 'walk-metro-walk' : od.mode;
  const p = { ...DEFAULT_PARAMS, mode, durationMin: 120, maxComputeMin: 120, bikePickupSec: 0 };
  e.compute(od.o[0], od.o[1], p);
  const ex = e.explainPoint(od.d[0], od.d[1]);
  if (!ex || !ex.reachable) return { reachable: false };
  let roadDist = 0, sigJ = 0, sigI = 0, sigM = 0, sigWait = 0;
  let stops = 0, rideSec = 0, waitSec = 0, xferCnt = 0, xferSec = 0, entryExitSec = 0;
  for (const lg of ex.legs) {
    if (lg.type === 'metro') {
      entryExitSec += (lg.entrySec || 0) + (lg.exitSec || 0);
      lg.legs.forEach((ml, i) => {
        stops += ml.stops;
        rideSec += ml.rideSec;
        waitSec += ml.waitSec;
        if (i > 0) { xferCnt++; xferSec += ml.transferSec || 0; }
      });
    } else {
      roadDist += lg.distanceM || 0;
      sigJ += lg.signalJunctions || 0;
      sigI += lg.signalInferred || 0;
      sigM += lg.signalMidblock || 0;
      sigWait += lg.signalWaitSec || 0;
    }
  }
  return {
    reachable: true,
    durMin: ex.totalMin,
    roadDist, sigJ, sigI, sigM, sigWait,
    stops, rideSec, waitSec, xferCnt, xferSec, entryExitSec,
    offRoadSec: ex.offRoadSec || 0,
  };
});
console.log(JSON.stringify(out));
"""
    proc = subprocess.run(
        ["node", "-e", js],
        input=json.dumps({"city": cid, "ods": ods}),
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=ROOT,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Node engine failed:\n{proc.stderr}")
    return json.loads(proc.stdout)


def stats(pairs):
    if not pairs:
        return None
    diffs = [o - a for a, o in pairs]
    mae = sum(abs(x) for x in diffs) / len(diffs)
    bias = sum(diffs) / len(diffs)
    rmse = math.sqrt(sum(x * x for x in diffs) / len(diffs))
    mape = sum(abs(o - a) / max(0.5, a) for a, o in pairs) / len(pairs) * 100
    return {"n": len(pairs), "mae": mae, "bias": bias, "rmse": rmse, "mape": mape}


def fit_simple_recommendations(records):
    """基于线性拆解特征做轻量网格拟合，给出推荐参考值（不修改源码）。"""
    recs = {}
    for mode, key_speed in (("walk", "walkSpeedKmh"), ("bike", "bikeSpeedKmh")):
        rows = [r for r in records if r["mode"] == mode and r.get("amapMin") and r["ours"]["reachable"]]
        if len(rows) < 5:
            continue
        best = None
        speeds = [round(3.5 + i * 0.1, 1) for i in range(26)] if mode == "walk" else [round(9.0 + i * 0.5, 1) for i in range(25)]
        sig_scales = [round(0.0 + i * 0.15, 2) for i in range(14)]
        for sp in speeds:
            sp_ms = sp / 3.6
            for sc in sig_scales:
                errs = []
                for r in rows:
                    o = r["ours"]
                    pred = (o["roadDist"] / sp_ms + o["sigWait"] * sc + o["offRoadSec"]) / 60.0
                    errs.append(abs(pred - r["amapMin"]))
                mae = sum(errs) / len(errs)
                if best is None or mae < best[0]:
                    best = (mae, sp, sc)
        if best:
            recs[mode] = {"mae": round(best[0], 2), key_speed: best[1], "signalScale": best[2]}

    mrows = [r for r in records if r["mode"] == "metro" and r.get("amapMin") and r["ours"]["reachable"]]
    if len(mrows) >= 5:
        best = None
        for speed_scale in [round(0.8 + i * 0.04, 2) for i in range(16)]:
            for ee_min in [2.0, 3.0, 4.0, 5.0, 6.0, 7.0]:
                for xfer_scale in [0.5, 0.75, 1.0, 1.25]:
                    errs = []
                    for r in mrows:
                        o = r["ours"]
                        walk_part = (o["roadDist"] / (4.5 / 3.6) + o["sigWait"] + o["offRoadSec"]) / 60.0
                        metro_part = (o["rideSec"] / speed_scale + o["waitSec"] + o["xferSec"] * xfer_scale) / 60.0 + ee_min
                        errs.append(abs(walk_part + metro_part - r["amapMin"]))
                    mae = sum(errs) / len(errs)
                    if best is None or mae < best[0]:
                        best = (mae, speed_scale, ee_min, xfer_scale)
        if best:
            recs["metro"] = {
                "mae": round(best[0], 2),
                "metroSpeedScale": best[1],
                "metroEntryPlusExitMin": best[2],
                "transferScale": best[3],
            }
    return recs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--city", default="shanghai")
    ap.add_argument("--samples", type=int, default=54)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if args.city not in CITY_ADCODE:
        raise SystemExit(f"未知城市: {args.city}，可选: {', '.join(CITY_ADCODE)}")

    ods = sample_ods(args.city, args.samples, args.seed)
    print(f"[{args.city}] generated {len(ods)} OD pairs (walk={sum(x['mode']=='walk' for x in ods)}, bike={sum(x['mode']=='bike' for x in ods)}, metro={sum(x['mode']=='metro' for x in ods)})")

    print("Running local JS engine (exact production model, bikePickup=0s for fair AMap comparison)...")
    ours_list = run_our_engine(args.city, ods)

    if args.dry_run:
        for mode in ("walk", "bike", "metro"):
            ok = [o for od, o in zip(ods, ours_list) if od["mode"] == mode and o["reachable"]]
            print(f"  [dry-run] {mode}: reachable {len(ok)}/{sum(x['mode']==mode for x in ods)}")
        return

    key = os.environ.get("AMAP_WEB_KEY", "").strip()
    if not key:
        raise SystemExit("未检测到环境变量 AMAP_WEB_KEY。请在 PowerShell 执行：\n  $env:AMAP_WEB_KEY = \"你的Web服务Key\"")

    adcode = CITY_ADCODE[args.city]
    records = []
    skipped = 0
    for idx, (od, ours) in enumerate(zip(ods, ours_list), 1):
        try:
            amap = query_amap(od, adcode, key)
        except Exception as e:  # noqa: BLE001
            print(f"  [{idx}/{len(ods)}] {od['mode']} {od['from']}->{od['to']} FAILED: {e}", file=sys.stderr)
            continue
        if not amap or amap.get("skip"):
            skipped += 1
            continue
        records.append({**od, "amapMin": round(amap["durMin"], 2), "amapDistM": round(amap["distM"]), "ours": ours})
        time.sleep(0.55)

    print(f"\nCollected {len(records)} matched OD pairs (skipped {skipped} non-metro/empty transit routes).")
    print("\n=== 当前默认参数 vs 高德实测 ===")
    for mode in ("walk", "bike", "metro"):
        pairs = [(r["amapMin"], r["ours"]["durMin"]) for r in records if r["mode"] == mode and r["ours"]["reachable"]]
        st = stats(pairs)
        if not st:
            continue
        print(f"  {mode:5s} | n={st['n']:2d} | MAE={st['mae']:.2f}m | Bias(ours-amap)={st['bias']:+.2f}m | RMSE={st['rmse']:.2f}m | MAPE={st['mape']:.1f}%")

    # 显示偏差最大的 8 条
    ranked = [r for r in records if r["ours"]["reachable"]]
    ranked.sort(key=lambda r: abs(r["ours"]["durMin"] - r["amapMin"]), reverse=True)
    print("\n=== 偏差最大的样本 (Top 8) ===")
    for r in ranked[:8]:
        o = r["ours"]
        print(f"  [{r['mode']:5s}] {r['from']}->{r['to']} ({r['amapDistM']}m): amap={r['amapMin']:.1f}m | ours={o['durMin']:.1f}m | diff={o['durMin']-r['amapMin']:+.1f}m | sig={o['sigJ']}+{o['sigI']}+{o['sigM']}({round(o['sigWait'])}s) stops={o['stops']}")

    recs = fit_simple_recommendations(records)
    print("\n=== 离线网格拟合推荐参考值 (不自动覆盖源码) ===")
    print(json.dumps(recs, ensure_ascii=False, indent=2))

    # 仅保存汇总统计，不存储任何高德路线几何
    os.makedirs(CAL_DIR, exist_ok=True)
    out_path = os.path.join(CAL_DIR, f"{args.city}_summary.json")
    summary = {
        "city": args.city,
        "count": len(records),
        "recommendations": recs,
        "stats": {
            mode: stats([(r["amapMin"], r["ours"]["durMin"]) for r in records if r["mode"] == mode and r["ours"]["reachable"]])
            for mode in ("walk", "bike", "metro")
        },
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(f"\nSaved summary (no route geometries) to {out_path}")


if __name__ == "__main__":
    main()
