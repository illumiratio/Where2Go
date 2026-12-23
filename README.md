# Where2Go · 多城市多模式等时圈（Web v2）

在线体验：**[https://illumiratio.github.io/Where2Go/](https://illumiratio.github.io/Where2Go/)**（直达：[上海](https://illumiratio.github.io/Where2Go/?city=shanghai) · [北京](https://illumiratio.github.io/Where2Go/?city=beijing) · [武汉](https://illumiratio.github.io/Where2Go/?city=wuhan) · [无锡](https://illumiratio.github.io/Where2Go/?city=wuxi)）

Created by Gemini Helium 氦基米😭

从指定起点出发，计算在 **T 分钟内** 能够到达的地理区域边界（保留河流、湖泊、未连通地块等内部孔洞）。

支持交通方式：**步行**、**骑行**、**轨道交通**以及所有混搭组合（`步→地铁→步` / `骑→地铁→步` / `步→地铁→骑` / `骑→地铁→骑` / `智能最优混搭`）。不含地面公交与定位功能。

目前已内置 **上海、武汉、北京、无锡** 4 个城市，引擎与前端已完全与具体城市解耦，可按配置快速扩展新城市。

---

## 快速启动

1. **双击启动**：运行根目录 [start.bat](start.bat)，自动打开 `http://127.0.0.1:8000`
2. **命令行启动**：
   ```powershell
   python -m http.server 8000 --directory web
   ```
   支持通过 URL 参数直接打开指定城市，例如 `http://127.0.0.1:8000/?city=wuhan`。

---

## 目录结构

```text
Where2Go/
├── scripts/
│   ├── cities_spec.json        # 各城市元数据、OSM 边界、线路发车间隔、速度、枢纽加时与起点
│   ├── fetch_osm.py            # 通用 Overpass 下载工具 (--city <id> | --all)
│   ├── extract_pbf.py          # Geofabrik .osm.pbf 离线提取工具 (推荐，无限流)
│   ├── build_graph.py          # 通用预处理脚本 -> 生成 cities/<id>/ 与 cities.json
│   └── check_city.py           # 自动化数据体检脚本 (重复站/出入口/交路对称/信号灯/起点检查)
├── data/raw/                   # 原始 OSM 数据与 PBF 省包 (已在 .gitignore 中排除)
├── web/
│   ├── index.html
│   ├── css/style.css
│   ├── vendor/leaflet/         # 本地化 Leaflet 1.9.4
│   ├── data/
│   │   ├── cities.json         # 前端城市清单 (按需懒加载)
│   │   └── cities/<city_id>/
│   │       ├── graph.bin       # 二进制路网 (含步行/骑行/单行/台阶/信号灯区域)
│   │       ├── metro.json      # 轨交站点、出入口挂接、运营交路
│   │       └── config.json     # 城市级发车间隔、速度、换乘加时与预设起点
│   └── js/
│       ├── coords.js           # WGS84 ↔ GCJ-02 ↔ 平面米投影
│       ├── metro_config.js     # 全局默认算法参数 (与城市解耦)
│       ├── marching_squares.js # 闭合等值线提取 (保留孔洞)
│       ├── engine.js           # 多模式 Dijkstra + 栅格化 + 单点时间拆解 (兼容 Node.js)
│       ├── worker.js           # Web Worker 后台按城市加载与计算
│       └── app.js              # Leaflet 交互、城市切换器与参数面板
└── start.bat
```

---

## 新增一个城市的步骤

1. 在 `scripts/cities_spec.json` 中新增一条城市配置（边界 `bbox`、`osmRelationId`、`center`、`zoom`、`presets`、`lineConfig` 等）。
2. 获取原始数据（任选一种）：
   - **推荐（Geofabrik `.osm.pbf`，无 Overpass 限流）**：
     ```powershell
     python -m pip install --user osmium
     python scripts/extract_pbf.py --city <id> --pbf data/raw/pbf/<province>-latest.osm.pbf --replace
     python scripts/fetch_osm.py --city <id> --only metro
     ```
   - **Overpass 直接下载**：
     ```powershell
     python scripts/fetch_osm.py --city <id>
     ```
3. 构建图文件并执行自动体检：
   ```powershell
   python scripts/build_graph.py --city <id>
   python scripts/check_city.py --city <id>
   ```
4. 刷新网页，顶部城市下拉框会自动出现新城市（无需修改任何前端代码）。

---

## 已内置城市数据概况（实测）

| 城市 | 路网节点 | 有向边 | `graph.bin` | 标注路口灯 / 推断交叉口 | 轨交站数 | 交路数 | 缺真实出入口 |
|---|---|---|---|---|---|---|---|
| 上海 (`shanghai`) | 332,952 | 855,667 | 11.70 MB | 3,758 / 5,906 | 424 | 54 | 13% |
| 北京 (`beijing`) | 569,958 | 1,454,497 | 19.93 MB | 4,299 / 7,773 | 405 | 56 | 32% |
| 武汉 (`wuhan`) | 237,664 | 591,942 | 8.18 MB | 468 / 4,329 | 298 | 26 | 69% |
| 无锡 (`wuxi`) | 101,669 | 262,328 | 3.58 MB | 88 / 2,401 | 94 | 10 | 41% |

> **观察**：武汉和无锡在 OSM 中标注的 `traffic_signals` 明显少于上海/北京（武汉 468 vs 上海 3,758；无锡仅 88），但我们内置的「推断主干交叉口」自动补齐了 4,329 / 2,401 个路口，避免了信号灯等待时间被严重低估；同样，武汉 69%、无锡 41% 的车站缺真实出入口标注，已自动通过附近道路做虚拟挂接。

---

## 基准计算结果（工作日高峰，智能混搭默认参数）

- **上海（人民广场）**：陆家嘴 `13.5m` · 静安寺 `14.2m` · 徐家汇 `21.4m` · 张江高科 `30.6m` · 单次计算 `96ms`
- **武汉（江汉路）**：汉口火车站 `21.5m` · 武昌火车站 `27.5m` · 光谷广场 `35.9m` · 武汉站 `51.9m` · 单次计算 `55ms`
- **北京（天安门东）**：国贸 `24.5m` · 中关村 `43.3m` · 望京 `49.3m` · 西二旗 `57.3m` · 单次计算 `101ms`
- **无锡（三阳广场）**：无锡火车站 `13.2m` · 太湖广场 `16.0m` · 市民中心 `32.3m` · 无锡东站 `40.6m` · 单次计算 `29ms`

---

## 核心建模细节

- **骑行速度范围**：支持 `8–35 km/h`（最高 35 km/h 可拟合电动自行车或部分允许携车进站城市的多模式场景；若自有车辆可将“找车/取车等待”调至 `0s`）。
- **红绿灯期望等待（红/绿灯独立可调）**：标注信号灯路口、推断主干交叉口、路中信号斑马线三类各自独立设置红灯时长 `R`（`0–180s`）与绿灯时长 `G`（`5–180s`），按随机到达期望公式 `E = p × R² / [2(R+G)]` 计算（推断路口额外可调有灯概率 `p`，默认 `65%`）；默认值分别对应约 `21.1s` / `12.3s` / `10.2s`，骑行等待系数 `0.9×`。同一路口多根灯杆自动归并避免重复扣秒。
- **骑行取车与停车等待**：首程骑行或地铁出站转骑行均加取车/找车等待（默认 90s / 1.5 分，自有车辆可调至 0s），骑行到地铁口加停车时间（20s）。
- **频率型轨道交通 + 站间用时表**：按「早晚高峰 / 平峰 / 双休节假日」发车间隔估算期望等车时间（`间隔 × 0.5`），自动合并同线共线干段频率；支持通过 `scripts/build_metro_tables.py` 预制 `metro_segments.json` 与 `docs/metro_tables/<city>.csv` 站间用时表（网页端可点「站间用时表」直接查阅并导出 CSV），计算引擎优先直接查表。
- **合并末程搜索优化**：`smart` 混搭模式将 4 种地铁组合的末程路网搜索合并为 2 次（出站步行 / 出站骑行），在结果和单点路径拆解完全精确的前提下减少一半末程搜索开销。
- **坐标系与底图**：支持高德（GCJ-02）、天地图矢量（WGS84，需填免费 `tk`）、Carto/OSM（WGS84），切换底图或导出 GeoJSON 时自动转换坐标并完整保留孔洞。
- **已知局限**：武汉 12 号线等 OSM 已收录的在建/新开线路按 OSM 现状导入；部分跨省市边界站（如上海 11 号线花桥/光明路）不在本市路网裁切范围内。

---

## 开源数据、工具与算法声明

本项目使用并致谢以下开源数据、工具与经典算法：

### 开源数据与底图服务
- **[OpenStreetMap](https://www.openstreetmap.org/copyright)**（ODbL 1.0）：路网拓扑、道路等级与单行/非机动车道属性、红绿灯与斑马线标注、轨道交通线路与站点及出入口位置。© OpenStreetMap contributors.
- **[Geofabrik](https://download.geofabrik.de/)**：中国分省 `.osm.pbf` 原始数据提取服务（用于北京、湖北离线提取）。
- **[Overpass API](https://overpass-api.de/)**：区域 OSM 数据查询接口（用于上海、无锡及各城轨交关系提取）。
- **底图瓦片**：高德地图（GCJ-02）、天地图（WGS84，需自备 `tk` Key）、[CARTO](https://carto.com/basemaps/) / OpenStreetMap（WGS84）。

### 开源库与工具
- **[Leaflet](https://leafletjs.com/) v1.9.4**（BSD-2-Clause）：前端交互式地图渲染与矢量图层。
- **[osmium / pyosmium](https://osmcode.org/pyosmium/)**（BSD-2-Clause）：Python 离线 `.osm.pbf` 高速解析。

### 核心算法与参考思路
- **Dijkstra 最短路径算法**（E. W. Dijkstra, 1959）：配合二叉小根堆与时间上限 `maxTime` 早停剪枝，构成步行、骑行与地铁的精确波前扩张核心。
- **频率型公交配流与共线频率合并**（参考 Spiess & Florian, 1989 最优策略模型思路）：针对国内公开数据缺乏逐班 GTFS 时刻表的现状，按常态发车间隔估算随机到达期望候车时间，并自动识别大小交路/支线共线干段合并发车频率；同时将 `smart` 模式的末程出站搜索按步行/骑行合并以降低冗余计算。
- **空间聚类与路口推断（Union-Find / DSU）**：将同一大路口内多个信号灯节点按半径合并为单一“路口区域”避免重复计等待，并对缺少 OSM 信号灯标注但有 ≥2 条命名主干/次干/支路相交的路口推断为加权信号路口。
- **Marching Squares 等值线提取**（Lorensen & Cline, 1987）：将道路边插值与离路外扩后的时间栅格提取为闭合等值线，并按带符号面积区分外环与内部孔洞，构建完整保留河流/未连通区域的 `MultiPolygon`。
- **坐标转换与局部等角投影**：采用公开的 WGS84 ↔ GCJ-02 近似偏移公式与以城市中心纬度 `cos(lat0)` 缩放的局部 Web 墨卡托平面米坐标。
- **概念参考**：交互式等时圈体验与多模式栅格可达性分析思路参考了 [Mapnificent](https://www.mapnificent.net/)、[OpenTripPlanner](https://www.opentripplanner.org/) 与 Conveyal [R5](https://github.com/conveyal/r5)。
