"""根据各城市现有 metro.json 与 config.json 预计算「单线每站间用时表」。

输出:
  web/data/cities/<city_id>/metro_segments.json   (供计算引擎快速查表 & 前端弹框查阅)
  docs/metro_tables/<city_id>.csv                 (UTF-8 BOM，可用 Excel 直接打开核对校准)

用法:
  python scripts/build_metro_tables.py --city shanghai
  python scripts/build_metro_tables.py --all
"""
import argparse
import csv
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CITIES_DIR = os.path.join(ROOT, "web", "data", "cities")
DOCS_OUT = os.path.join(ROOT, "docs", "metro_tables")

DEFAULT_TRACK_FACTOR = 1.08


def build_city_table(cid):
    cdir = os.path.join(CITIES_DIR, cid)
    mpath = os.path.join(cdir, "metro.json")
    cfgpath = os.path.join(cdir, "config.json")
    if not os.path.exists(mpath) or not os.path.exists(cfgpath):
        print(f"[{cid}] skip: missing metro.json or config.json")
        return

    metro = json.load(open(mpath, encoding="utf-8"))
    cfg = json.load(open(cfgpath, encoding="utf-8"))
    S = metro["stations"]
    lmap = cfg.get("lineConfig", {})
    default_lcfg = lmap.get("_default", {"headway": {"peak": 240, "offpeak": 420, "weekend": 450}, "speedKmh": 46, "dwellSec": 30, "color": "#64748b"})
    overrides = cfg.get("patternHeadwayOverride", {})

    os.makedirs(DOCS_OUT, exist_ok=True)
    csv_path = os.path.join(DOCS_OUT, f"{cid}.csv")
    json_path = os.path.join(cdir, "metro_segments.json")

    out_patterns = []
    csv_rows = []
    for idx, p in enumerate(metro["patterns"]):
        line = p["line"]
        lcfg = lmap.get(line, default_lcfg)
        is_ov = False
        hw = dict(lcfg.get("headway", default_lcfg["headway"]))
        for kw, ohw in overrides.items():
            if p.get("name") and kw in p["name"]:
                hw = dict(ohw)
                is_ov = True
                break
        share = 1.0 if (lcfg.get("regularOverrideIndependent") and not is_ov) else float(p.get("share", 1.0))
        eff_hw = {
            per: round(hw.get(per, hw.get("offpeak", 360)) if is_ov else hw.get(per, hw.get("offpeak", 360)) / min(1.0, share))
            for per in ("peak", "offpeak", "weekend")
        }

        tf = float(lcfg.get("trackFactor", DEFAULT_TRACK_FACTOR))
        speed_kmh = float(lcfg.get("speedKmh", 46))
        speed_ms = speed_kmh / 3.6
        dwell_sec = float(lcfg.get("dwellSec", 30))
        color = p.get("colour") or lcfg.get("color") or "#64748b"

        segs = []
        cum_sec = 0.0
        for k, d in enumerate(p["dist"]):
            u_name = S[p["stations"][k]]["name"]
            v_name = S[p["stations"][k + 1]]["name"]
            track_m = round(d * tf)
            run_sec = round((d * tf) / speed_ms, 1)
            total_sec = round(run_sec + dwell_sec, 1)
            cum_sec += total_sec
            segs.append({
                "from": u_name,
                "to": v_name,
                "distM": d,
                "trackM": track_m,
                "runSec": run_sec,
                "dwellSec": dwell_sec,
                "totalSec": total_sec,
                "cumMin": round(cum_sec / 60.0, 1),
            })
            csv_rows.append([
                line,
                p.get("name", ""),
                k + 1,
                u_name,
                v_name,
                d,
                track_m,
                speed_kmh,
                run_sec,
                dwell_sec,
                total_sec,
                round(total_sec / 60.0, 2),
                round(cum_sec / 60.0, 1),
                round(eff_hw["peak"] / 60.0, 1),
                round(eff_hw["offpeak"] / 60.0, 1),
                round(eff_hw["weekend"] / 60.0, 1),
            ])

        out_patterns.append({
            "index": idx,
            "line": line,
            "name": p.get("name", f"{line}号线"),
            "color": color,
            "speedKmh": speed_kmh,
            "trackFactor": tf,
            "dwellSec": dwell_sec,
            "share": share,
            "headway": eff_hw,
            "totalDistM": sum(p["dist"]),
            "totalMin": round(cum_sec / 60.0, 1),
            "segments": segs,
        })

    payload = {
        "city": cid,
        "name": cfg.get("name", cid),
        "defaultTrackFactor": DEFAULT_TRACK_FACTOR,
        "patterns": out_patterns,
    }
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))

    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow([
            "线路", "交路", "区间序号", "起点站", "终点站",
            "直线距离(m)", "折算轨长(m)", "巡航速度(km/h)",
            "运行(s)", "停站(s)", "区间用时(s)", "区间用时(分)",
            "累计用时(分)", "高峰单交路间隔(分)", "平峰单交路间隔(分)", "周末单交路间隔(分)",
        ])
        w.writerows(csv_rows)

    print(f"[{cid}] metro_segments.json ({os.path.getsize(json_path)/1024:.1f} KB, {len(out_patterns)} patterns) + docs/metro_tables/{cid}.csv ({len(csv_rows)} rows)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--city")
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()
    if args.all:
        ids = sorted(d for d in os.listdir(CITIES_DIR) if os.path.isdir(os.path.join(CITIES_DIR, d)))
    elif args.city:
        ids = [args.city]
    else:
        raise SystemExit("请指定 --city <id> 或 --all")
    for cid in ids:
        build_city_table(cid)


if __name__ == "__main__":
    main()
