"""根据各城市现有 metro.json 与 config.json 预计算「单线每站间用时表」。

若存在 data/metro_timetables/<city_id>.json 官方时刻表源数据，则优先查官方表:
  1. 直连区间匹配（如官方首末班时刻表推导的相邻站耗时）
  2. 大站车/快车匹配（如 16 号线大站车官方时刻表）
  3. 缺失中间站时的多跳求和（如 OSM 缺站导致的跨站连接）
  4. 未开通中间站时的官方区间按距离拆分（如 14 号线龙居路）
  其余线路/区间（如无时刻表的城市、磁浮/市郊铁路）自动回退到距离估算公式。

输出:
  web/data/cities/<city_id>/metro_segments.json   (供计算引擎快速查表 & 前端弹框查阅)
  docs/metro_tables/<city_id>.csv                 (UTF-8 BOM，可用 Excel 直接打开核对校准)

用法:
  python scripts/build_metro_tables.py --city shanghai
  python scripts/build_metro_tables.py --all
"""
import argparse
import collections
import csv
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CITIES_DIR = os.path.join(ROOT, "web", "data", "cities")
TIMETABLES_DIR = os.path.join(ROOT, "data", "metro_timetables")
DOCS_OUT = os.path.join(ROOT, "docs", "metro_tables")

DEFAULT_TRACK_FACTOR = 1.08

SOURCE_LABELS = {
    "official_fltime": "官方首末班",
    "official_express": "官方大站车",
    "official_multihop": "官方跨站汇总",
    "official_split": "官方区间拆分",
    "estimated": "距离估算",
}


def norm_name(s):
    s = re.sub(r"站$", "", (s or "").strip())
    return (
        s.replace("·", "")
        .replace("・", "")
        .replace(" ", "")
        .replace("（", "(")
        .replace("）", ")")
    )


def build_adj(edge_map):
    adj = collections.defaultdict(list)
    for k, info in edge_map.items():
        u, v = k.split("|", 1)
        sec = float(info["sec"])
        adj[u].append((v, sec))
        adj[v].append((u, sec))
    return adj


def lookup_edge_sec(edge_map, adj, u_raw, v_raw, max_hops=3):
    """查找无向站间耗时，支持直连与不超过 max_hops 跳的官方路径汇总。"""
    u, v = norm_name(u_raw), norm_name(v_raw)
    if u == v or not edge_map:
        return None, None
    key = "|".join(sorted([u, v]))
    if key in edge_map:
        return float(edge_map[key]["sec"]), "direct"
    # BFS 最少跳数（仅允许短距离 2~max_hops 跳，防止环线绕远）
    if u not in adj or v not in adj:
        return None, None
    q = collections.deque([(u, 0, 0.0)])
    visited = {u: 0}
    while q:
        cur, hops, acc = q.popleft()
        if hops >= max_hops:
            continue
        for nxt, sec in adj[cur]:
            if nxt == v:
                return round(acc + sec, 1), "multihop"
            if nxt not in visited or hops + 1 < visited[nxt]:
                visited[nxt] = hops + 1
                q.append((nxt, hops + 1, acc + sec))
    return None, None


def resolve_pattern_official(p, S, official):
    """为单条交路的每个区间解析官方耗时，返回 [(sec_or_None, source), ...]。"""
    n_seg = len(p["dist"])
    res = [(None, "estimated")] * n_seg
    if not official:
        return res

    pname = p.get("name", "")
    # 1. 优先匹配大站车/快车表
    for kw, exp_edges in (official.get("express") or {}).items():
        if kw and kw in pname and exp_edges:
            adj = build_adj(exp_edges)
            for k in range(n_seg):
                u_name = S[p["stations"][k]]["name"]
                v_name = S[p["stations"][k + 1]]["name"]
                sec, kind = lookup_edge_sec(exp_edges, adj, u_name, v_name, max_hops=1)
                if sec is not None:
                    res[k] = (sec, "official_express")
            return res

    # 2. 常规线路首末班表
    line_entry = (official.get("lines") or {}).get(p["line"])
    if not line_entry:
        return res
    edge_map = line_entry.get("edges") or {}
    adj = build_adj(edge_map)

    for k in range(n_seg):
        u_name = S[p["stations"][k]]["name"]
        v_name = S[p["stations"][k + 1]]["name"]
        sec, kind = lookup_edge_sec(edge_map, adj, u_name, v_name, max_hops=3)
        if sec is not None:
            src = "official_fltime" if kind == "direct" else "official_multihop"
            res[k] = (sec, src)

    # 3. 连续未匹配段：若两端站点均在官方图中且直连存在（例如未开通中间站 14号线龙居路），按距离比例拆分官方耗时
    i = 0
    while i < n_seg:
        if res[i][0] is not None:
            i += 1
            continue
        j = i
        while j < n_seg and res[j][0] is None:
            j += 1
        span_len = j - i
        if 2 <= span_len <= 3:
            u_name = S[p["stations"][i]]["name"]
            v_name = S[p["stations"][j]]["name"]
            span_sec, _ = lookup_edge_sec(edge_map, adj, u_name, v_name, max_hops=1)
            if span_sec is not None:
                dists = [max(1.0, float(p["dist"][t])) for t in range(i, j)]
                dsum = sum(dists)
                for t in range(i, j):
                    res[t] = (round(span_sec * dists[t - i] / dsum, 1), "official_split")
        i = j

    return res


def build_city_table(cid):
    cdir = os.path.join(CITIES_DIR, cid)
    mpath = os.path.join(cdir, "metro.json")
    cfgpath = os.path.join(cdir, "config.json")
    if not os.path.exists(mpath) or not os.path.exists(cfgpath):
        print(f"[{cid}] skip: missing metro.json or config.json")
        return

    metro = json.load(open(mpath, encoding="utf-8"))
    cfg = json.load(open(cfgpath, encoding="utf-8"))
    tt_path = os.path.join(TIMETABLES_DIR, f"{cid}.json")
    official = json.load(open(tt_path, encoding="utf-8")) if os.path.exists(tt_path) else None

    S = metro["stations"]
    lmap = cfg.get("lineConfig", {})
    default_lcfg = lmap.get("_default", {"headway": {"peak": 240, "offpeak": 420, "weekend": 450}, "speedKmh": 46, "dwellSec": 30, "color": "#64748b"})
    overrides = cfg.get("patternHeadwayOverride", {})

    os.makedirs(DOCS_OUT, exist_ok=True)
    csv_path = os.path.join(DOCS_OUT, f"{cid}.csv")
    json_path = os.path.join(cdir, "metro_segments.json")

    out_patterns = []
    csv_rows = []
    total_segs_all = 0
    official_segs_all = 0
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

        off_res = resolve_pattern_official(p, S, official)
        off_matched = 0

        segs = []
        cum_sec = 0.0
        for k, d in enumerate(p["dist"]):
            u_name = S[p["stations"][k]]["name"]
            v_name = S[p["stations"][k + 1]]["name"]
            track_m = round(d * tf)
            off_sec, src = off_res[k]
            total_segs_all += 1
            if off_sec is not None:
                total_sec = round(off_sec, 1)
                run_sec = None
                dwell_out = None
                off_matched += 1
                official_segs_all += 1
            else:
                run_sec = round((d * tf) / speed_ms, 1)
                dwell_out = dwell_sec
                total_sec = round(run_sec + dwell_sec, 1)
            cum_sec += total_sec
            seg_obj = {
                "from": u_name,
                "to": v_name,
                "distM": d,
                "trackM": track_m,
                "runSec": run_sec,
                "dwellSec": dwell_out,
                "totalSec": total_sec,
                "cumMin": round(cum_sec / 60.0, 1),
                "source": src,
            }
            segs.append(seg_obj)
            csv_rows.append([
                line,
                p.get("name", ""),
                k + 1,
                u_name,
                v_name,
                d,
                track_m,
                speed_kmh,
                "" if run_sec is None else run_sec,
                "" if dwell_out is None else dwell_out,
                total_sec,
                round(total_sec / 60.0, 2),
                round(cum_sec / 60.0, 1),
                round(eff_hw["peak"] / 60.0, 1),
                round(eff_hw["offpeak"] / 60.0, 1),
                round(eff_hw["weekend"] / 60.0, 1),
                SOURCE_LABELS.get(src, src),
            ])

        if off_matched == len(p["dist"]) and off_matched > 0:
            srcs = set(s["source"] for s in segs)
            pat_source = next(iter(srcs)) if len(srcs) == 1 else "official_mixed"
        elif off_matched > 0:
            pat_source = "official_partial"
        else:
            pat_source = "estimated"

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
            "source": pat_source,
            "officialMatched": off_matched,
            "totalSegments": len(p["dist"]),
            "segments": segs,
        })

    payload = {
        "city": cid,
        "name": cfg.get("name", cid),
        "defaultTrackFactor": DEFAULT_TRACK_FACTOR,
        "timetableSource": (
            {
                "source": official.get("source", ""),
                "fetchedAt": official.get("fetchedAt", ""),
                "officialSegments": official_segs_all,
                "totalSegments": total_segs_all,
            }
            if official
            else None
        ),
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
            "数据来源",
        ])
        w.writerows(csv_rows)

    tag = f"official {official_segs_all}/{total_segs_all}" if official else "estimated"
    print(f"[{cid}] metro_segments.json ({os.path.getsize(json_path)/1024:.1f} KB, {len(out_patterns)} patterns, {tag}) + docs/metro_tables/{cid}.csv ({len(csv_rows)} rows)")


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
