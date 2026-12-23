"""抓取并解析上海地铁官方首末班时刻表与16号线大站车时刻表，生成站间耗时源表。

数据源:
  - 线路列表: https://m.shmetro.com/interface/metromap/metromap.aspx?func=lines
  - 首末班时刻: https://m.shmetro.com/interface/metromap/metromap.aspx?func=fltime&line=<line_no>
  - 16号线大站车时刻: https://service.shmetro.com/hcskb/index.htm

输出:
  data/metro_timetables/shanghai.json  (供 scripts/build_metro_tables.py 优先查表)

用法:
  python scripts/fetch_shmetro_timetable.py
  python scripts/fetch_shmetro_timetable.py --input-dir <cache_dir> --hcskb-html <hcskb.html>
"""
import argparse
import datetime as dt
import json
import os
import re
import time
import urllib.request
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_PATH = os.path.join(ROOT, "data", "metro_timetables", "shanghai.json")

API_BASE = "https://m.shmetro.com/interface/metromap/metromap.aspx"
HCSKB_URL = "https://service.shmetro.com/hcskb/index.htm"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Where2Go/1.0",
    "Referer": HCSKB_URL,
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


def parse_hm(s):
    if not s or not re.match(r"^\d{1,2}:\d{2}$", s.strip()):
        return None
    h, m = map(int, s.strip().split(":"))
    if h < 4:
        h += 24
    return h * 60 + m


def post_json(url):
    req = urllib.request.Request(url, method="POST", data=b"", headers=HEADERS)
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_html(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", errors="replace")


def line_key(line_no):
    s = str(line_no)
    if s == "41":
        return "浦江"
    if s == "51":
        return "市域机场线"
    return s


def infer_line_edges(rows):
    """从单线所有方向的首末班记录推断无向相邻区间耗时（秒）。

    处理策略:
      1. 优先使用 last_time 差值（末班车普遍贯通全程，较少中途待发）。
      2. 若同一方向上该区间的 first_time 差值 <= 0，视为支线并线时刻复用/中途折返异常，打标降权。
      3. 若干净的双向观测存在 >1 分钟差异，取干净观测平均值，保留原始观测值用于核查。
    """
    by_desc = defaultdict(list)
    for r in rows:
        by_desc[(r.get("direction"), r.get("description") or "")].append(r)

    raw_obs = defaultdict(list)  # (u, v) sorted -> list of dicts
    raw_names = {}

    for (_d, desc), grp in by_desc.items():
        # 按末班车时刻排序（同分时按 stat_id 兜底）
        rs = [r for r in grp if parse_hm(r.get("last_time")) is not None]
        if len(rs) < 2:
            continue
        rs.sort(key=lambda r: (
            parse_hm(r["last_time"]),
            int(r["stat_id"]) if str(r.get("stat_id", "")).isdigit() else 0,
        ))
        for a, b in zip(rs, rs[1:]):
            dl = parse_hm(b["last_time"]) - parse_hm(a["last_time"])
            if not (0 < dl <= 15):
                continue
            fa, fb = parse_hm(a.get("first_time")), parse_hm(b.get("first_time"))
            df = (fb - fa) if (fa is not None and fb is not None) else None
            na, nb = norm_name(a["name"]), norm_name(b["name"])
            if na == nb:
                continue
            raw_names.setdefault(na, re.sub(r"站$", "", a["name"].strip()))
            raw_names.setdefault(nb, re.sub(r"站$", "", b["name"].strip()))
            k = tuple(sorted([na, nb]))
            # 标记异常: first_time 差值 <= 0（典型如 10 号线航中路支线复用主线龙溪路时刻）
            suspect = (df is not None and df <= 0)
            raw_obs[k].append({
                "dir": desc,
                "from": na,
                "to": nb,
                "dLast": dl,
                "dFirst": df,
                "suspect": suspect,
            })

    edges = {}
    anomalies = []
    for (u, v), items in sorted(raw_obs.items()):
        # 按 (dir_direction_sign, dLast) 去重，避免多条共用主线的支线把某一侧权重放大（如 10/11 号线）
        clean = [x for x in items if not x["suspect"]]
        pool = clean if clean else items

        # 先按无向方向归组（u->v 与 v->u 各取干净中位数），再求平均，防止 4 条支线压倒 1 条反向
        by_oriented = defaultdict(list)
        for x in pool:
            by_oriented[(x["from"], x["to"])].append(x["dLast"])
        oriented_vals = []
        for orient_vals in by_oriented.values():
            svals = sorted(orient_vals)
            mid = len(svals) // 2
            med = svals[mid] if len(svals) % 2 == 1 else (svals[mid - 1] + svals[mid]) / 2.0
            oriented_vals.append(med)

        avg_min = sum(oriented_vals) / len(oriented_vals)
        sec = round(avg_min * 60.0, 1)

        all_dls = sorted(set(x["dLast"] for x in items))
        if len(all_dls) >= 2 and (max(all_dls) - min(all_dls) >= 2):
            anomalies.append({
                "u": raw_names[u],
                "v": raw_names[v],
                "rawLastMin": [x["dLast"] for x in items],
                "chosenMin": round(avg_min, 2),
                "droppedSuspect": len(items) - len(clean),
            })

        edges[f"{u}|{v}"] = {
            "u": raw_names[u],
            "v": raw_names[v],
            "sec": sec,
            "min": round(avg_min, 2),
            "obs": sorted(x["dLast"] for x in pool),
            "dropped": len(items) - len(clean),
        }

    return edges, anomalies


def parse_l16_express(html):
    """解析上海地铁官网 hcskb 页面中的 16 号线大站车时刻表（工作日/双休日）。"""
    tables = re.findall(r"<table[^>]*>.*?</table>", html, re.S | re.I)
    raw_obs = defaultdict(list)
    names = {}

    for t in tables:
        if "惠南站" not in t or "新场站" not in t or "07:00" not in t:
            continue
        rows = re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I)
        parsed = []
        for r in rows:
            cells = [
                " ".join(re.sub(r"<[^>]+>", " ", c).split())
                for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", r, re.S | re.I)
            ]
            if cells:
                parsed.append(cells)
        if len(parsed) < 5:
            continue
        ncols = max(len(r) for r in parsed)
        for col in range(1, ncols):
            pts = []
            for r in parsed[1:]:
                if col >= len(r):
                    continue
                st_raw = r[0].strip()
                tm_m = re.search(r"(\d{1,2}:\d{2})", r[col])
                if not tm_m:
                    continue
                tm = parse_hm(tm_m.group(1))
                if tm is None:
                    continue
                nm = norm_name(st_raw)
                names.setdefault(nm, re.sub(r"站$", "", st_raw))
                pts.append((tm, nm))
            if len(pts) < 4:
                continue
            pts.sort(key=lambda x: x[0])
            for (t1, u), (t2, v) in zip(pts, pts[1:]):
                dt_min = t2 - t1
                if 0 < dt_min <= 30:
                    k = tuple(sorted([u, v]))
                    raw_obs[k].append(dt_min)

    edges = {}
    for (u, v), vals in sorted(raw_obs.items()):
        avg_min = sum(vals) / len(vals)
        edges[f"{u}|{v}"] = {
            "u": names[u],
            "v": names[v],
            "sec": round(avg_min * 60.0, 1),
            "min": round(avg_min, 2),
            "obs": sorted(set(vals)),
        }
    return edges


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input-dir", help="本地缓存的 lines.json / line_<no>.json 目录（离线模式）")
    ap.add_argument("--hcskb-html", help="本地缓存的 hcskb/index.htm 路径（用于解析 16 号线大站车）")
    ap.add_argument("--out", default=OUT_PATH)
    args = ap.parse_args()

    if args.input_dir:
        lines = json.load(open(os.path.join(args.input_dir, "lines.json"), encoding="utf-8"))
    else:
        lines = post_json(f"{API_BASE}?func=lines")

    out_lines = {}
    all_anomalies = []
    total_edges = 0
    for ln in lines:
        no = ln["line_no"]
        if args.input_dir:
            rows = json.load(open(os.path.join(args.input_dir, f"line_{no}.json"), encoding="utf-8"))
        else:
            rows = post_json(f"{API_BASE}?func=fltime&line={no}")
            time.sleep(0.1)
        lk = line_key(no)
        edges, anoms = infer_line_edges(rows)
        out_lines[lk] = {
            "lineNo": no,
            "color": ln.get("color", ""),
            "edgeCount": len(edges),
            "edges": edges,
        }
        total_edges += len(edges)
        for a in anoms:
            a["line"] = lk
            all_anomalies.append(a)

    # 解析 16 号线大站车
    if args.hcskb_html and os.path.exists(args.hcskb_html):
        html = open(args.hcskb_html, encoding="utf-8", errors="replace").read()
    else:
        try:
            html = fetch_html(HCSKB_URL)
        except Exception as e:
            print(f"[warn] 跳过 16 号线大站车抓取: {e}")
            html = ""
    express_edges = {"16号线大站车": parse_l16_express(html)} if html else {}

    payload = {
        "city": "shanghai",
        "source": "上海地铁官方首末班时刻表 (m.shmetro.com/interface/metromap/metromap.aspx) + 16号线大站车时刻表 (service.shmetro.com/hcskb/)",
        "fetchedAt": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "lineCount": len(out_lines),
        "totalEdges": total_edges,
        "anomalies": all_anomalies,
        "lines": out_lines,
        "express": express_edges,
    }

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print(f"Saved {args.out} ({os.path.getsize(args.out)/1024:.1f} KB)")
    print(f"  lines={len(out_lines)}, undirected edges={total_edges}, express edges={ {k: len(v) for k, v in express_edges.items()} }")
    if all_anomalies:
        print(f"  outlier/asymmetry edges audited ({len(all_anomalies)}):")
        for a in all_anomalies:
            print(f"    L{a['line']} {a['u']} <-> {a['v']}: raw={a['rawLastMin']} dropped={a['droppedSuspect']} -> {a['chosenMin']}m")


if __name__ == "__main__":
    main()
