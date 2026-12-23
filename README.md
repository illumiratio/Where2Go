# Where2Go · 多城市多模式等时圈（Web v2）

在线体验：**[https://illumiratio.github.io/Where2Go/](https://illumiratio.github.io/Where2Go/)**

直达：[上海](https://illumiratio.github.io/Where2Go/?city=shanghai) · [北京](https://illumiratio.github.io/Where2Go/?city=beijing) · [广州](https://illumiratio.github.io/Where2Go/?city=guangzhou) · [深圳](https://illumiratio.github.io/Where2Go/?city=shenzhen) · [杭州](https://illumiratio.github.io/Where2Go/?city=hangzhou) · [南京](https://illumiratio.github.io/Where2Go/?city=nanjing) · [苏州](https://illumiratio.github.io/Where2Go/?city=suzhou) · [无锡](https://illumiratio.github.io/Where2Go/?city=wuxi) · [武汉](https://illumiratio.github.io/Where2Go/?city=wuhan) · [长沙](https://illumiratio.github.io/Where2Go/?city=changsha)

Created by Gemini Helium 氦基米😭

从指定起点出发，计算在 **T 分钟内** 能够到达的地理区域边界（保留河流、湖泊、未连通地块等内部孔洞）。

支持交通方式：**步行**、**骑行**、**轨道交通**以及所有混搭组合（`步→地铁→步` / `骑→地铁→步` / `步→地铁→骑` / `骑→地铁→骑` / `智能最优混搭`）。不含地面公交与定位功能。

目前已内置 **10 个城市**（上海、北京、广州、深圳、杭州、南京、苏州、无锡、武汉、长沙），全部配备：
- **`60m` 3 档分类地形掩膜**（水域/河道 `waterway=river`/机场飞行区/军事禁区禁入，航站楼/站厅/步行广场仅步行可入）
- **离路外扩隔水阻断**（禁止跨水面涂到无桥孤岛或对岸）与含步行模式下的站厅补入（避免地铁站四周出现白洞）
- **真实地铁时刻表查表**（10 城 `metro_segments.json` + CSV，覆盖率 `81.1%–100.0%`）
- **免 API 本地地点查询栏**（预设 + 全部地铁站 + `20,944` 处主要地标 + 经纬度直跳）

---

## 本地运行指南（Windows / macOS / Linux）

为保持 Git 仓库轻盈，10 城二进制路网与掩膜（`graph.bin` / `mask.bin`，原始 `101.1 MB`、打包 **`58.0 MB`**）通过 **GitHub Releases** 分发，源码仓库只保留轻量的文本与 JSON 数据。

### 1. 克隆仓库

```bash
git clone https://github.com/illumiratio/Where2Go.git
cd Where2Go
```

需要 **Python 3**（仅使用标准库，运行网页本身无需安装任何第三方包）。

### 2. 获取二进制数据包（二选一）

- **自动下载（推荐）**：启动脚本检测到缺少 `graph.bin` 时会自动调用下载脚本；也可以手动运行：
  ```bash
  # macOS / Linux
  python3 scripts/download_data.py

  # Windows
  python scripts/download_data.py
  ```
- **手动下载**：前往仓库 [Releases](https://github.com/illumiratio/Where2Go/releases/latest) 下载 `where2go-data.tar.gz`，在仓库根目录解压：
  ```bash
  tar -xzf where2go-data.tar.gz
  ```

### 3. 启动本地服务

- **Windows**：双击根目录 [start.bat](start.bat)（或在终端执行 `start.bat`），会自动打开 `http://127.0.0.1:8000`
- **macOS / Linux**：
  ```bash
  chmod +x start.sh   # 首次运行赋权
  ./start.sh
  ```
  如需更换端口，可传 `PORT=8080 ./start.sh`。
- **通用命令（全平台）**：
  ```bash
  python3 -m http.server 8000 --directory web   # Windows 可用 python
  ```
  打开 `http://127.0.0.1:8000`，也支持直接指定城市，例如 `http://127.0.0.1:8000/?city=wuhan`。

---

## 目录结构

```text
Where2Go/
├── .github/workflows/
│   └── pages.yml               # GitHub Pages 部署（自动从 Release 拉取 *.bin）
├── scripts/
│   ├── cities_spec.json        # 各城市元数据、OSM 边界、线路发车间隔、速度与预设起点
│   ├── fetch_osm.py            # 通用 Overpass 下载工具 (--city <id> | --all)
│   ├── extract_pbf.py          # Geofabrik .osm.pbf 离线提取工具 (推荐，无限流)
│   ├── build_graph.py          # 通用预处理脚本 -> 生成 graph.bin / metro.json / config.json
│   ├── build_mask.py           # 生成 60m 3 档分类地形掩膜 (支持 --waterways 补提 river)
│   ├── build_places.py         # 从 PBF 提取主要地标索引 (places.json)
│   ├── fetch_shmetro_timetable.py  # 上海地铁官方首末班 + 16 号线大站车时刻抓取
│   ├── build_nanjing_timetable.py  # 南京地铁官网 15 线时刻表图片提取源表
│   ├── build_metro_tables.py   # 预计算单线站间用时表 (优先查 data/metro_timetables/)
│   ├── calibrate.py            # 可选：用高德 Web 服务 Key 校准步行/骑行/地铁耗时
│   ├── package_release_data.py # 打包 10 城 *.bin -> dist/where2go-data.tar.gz
│   ├── download_data.py        # 跨平台从 GitHub Release 下载并解压 *.bin
│   └── check_city.py           # 自动化数据体检脚本
├── data/
│   ├── metro_timetables/       # 10 城官方/权威时刻表源 JSON（已入库）
│   ├── raw/                    # 原始 OSM / PBF 省包 (.gitignore 排除)
│   └── calibration/            # 校准汇总结果 (.gitignore 排除)
├── docs/
│   └── metro_tables/           # 各城市单线站间用时 Excel 核对表 (*.csv)
├── web/
│   ├── index.html
│   ├── css/style.css
│   ├── vendor/leaflet/         # 本地化 Leaflet 1.9.4
│   ├── data/
│   │   ├── cities.json         # 前端城市清单 (按需懒加载)
│   │   └── cities/<city_id>/
│   │       ├── graph.bin       # 二进制路网 (Release 分发，.gitignore 排除)
│   │       ├── mask.bin        # 60m 分类地形掩膜 (Release 分发，.gitignore 排除)
│   │       ├── metro.json      # 轨交站点、出入口挂接、运营交路
│   │       ├── metro_segments.json # 预计算单线站间用时表 (引擎直接查表)
│   │       ├── places.json     # 免 API 本地地标检索索引
│   │       └── config.json     # 城市级发车间隔、速度、换乘加时与预设起点
│   └── js/
│       ├── coords.js           # WGS84 ↔ GCJ-02 ↔ 平面米投影
│       ├── metro_config.js     # 全局默认算法参数 (与城市解耦)
│       ├── marching_squares.js # 闭合等值线提取 (保留孔洞 + 碎点过滤)
│       ├── engine.js           # 多模式 Dijkstra + 隔水阻断栅格化 + 单点时间拆解
│       ├── worker.js           # Web Worker 后台按城市加载与计算
│       └── app.js              # Leaflet 交互、地点搜索栏、城市切换与参数面板
├── start.bat                   # Windows 一键启动
└── start.sh                    # macOS / Linux 一键启动
```

---

## 近期主要更新

- **10 城全部接入地铁时刻表查表**（`metro_segments.json` + CSV，合计仅 `1.20 MB`）：官方/权威区间直接查表（不受 `trackFactor` 影响），支持跨站汇总（如上海 9 号线缺站）、未开通站拆分（如上海 14 号线龙居路）和大站车（上海 16 号线、苏州 3/11 号线）。
- **线状河道掩膜全城同步**：10 城 `mask.bin` 均已按方案 A 补提 `waterway=river`（默认宽 `15m`，排除窄 `canal` 与地下涵洞/暗河），10 城 45 分钟实测 **`0 / 60,528` 顶点溢水**。
- **修复「隔水瞬移」与地铁站白洞**：离路外扩 `splat()` 加入 `kParent` 径向隔水阻断（10 城共消除 `10.63 km²` 假隔水外溢）；含步行模式（`smart` 等）允许骑行节点加停车时间进入 `mv=2` 站厅/站台，消除站周白色空洞。
- **免 API 本地地点查询栏**：支持同时检索快捷预设、全部轨交站、`20,944` 处主要地标（火车站/机场、高校、医院、商场、公园/景区、场馆）与经纬度直跳。
- **可视化与交互优化**：多层等时圈改为 `evenodd` 异或互不叠色色带；支持「按到达时间 / 按到达方式」着色切换；修复 Y 型支线同线换乘并新增 `sameLineTransferSec` 滑块；过滤 Marching Squares 栅格碎点（上海 45 分钟多边形数量下降约 76%）；滑块调整自动重算；移除哈尔滨。
- **二进制数据迁至 GitHub Releases**：`web/data/cities/*/*.bin` 移出 Git 跟踪，由 `package_release_data.py` 打包（`58.01 MB`）、`download_data.py` 与 GitHub Pages 工作流自动拉取。

---

## 已内置 10 城数据概况

| 城市 | 路网节点 | `graph.bin` | `mask.bin` (禁入占比) | 时刻表实表覆盖 | 地标数 |
|---|---:|---:|---:|---:|---:|
| 上海 (`shanghai`) | 332,952 | 11.2 MB | 456 KB (5.1%) | 1,190/1,208 (98.5%) | 2,348 |
| 北京 (`beijing`) | 569,958 | 19.0 MB | 405 KB (2.4%) | 1,029/1,037 (99.2%) | 5,009 |
| 广州 (`guangzhou`) | 538,841 | 18.2 MB | 870 KB (6.6%) | 1,161/1,186 (97.9%) | 3,642 |
| 深圳 (`shenzhen`) | 275,332 | 9.3 MB | 172 KB (4.2%) | 943/946 (99.7%) | 1,754 |
| 杭州 (`hangzhou`) | 275,359 | 9.2 MB | 573 KB (5.1%) | 680/706 (96.3%) | 1,754 |
| 苏州 (`suzhou`) | 268,485 | 9.0 MB | 489 KB (17.4%) | 588/618 (95.1%) | 1,342 |
| 无锡 (`wuxi`) | 101,669 | 3.4 MB | 414 KB (23.8%) | 196/196 (100.0%) | 1,366 |
| 南京 (`nanjing`) | 145,182 | 4.8 MB | 405 KB (5.7%) | 573/573 (100.0%) | 1,191 |
| 武汉 (`wuhan`) | 237,664 | 7.8 MB | 935 KB (8.5%) | 548/676 (81.1%) | 1,543 |
| 长沙 (`changsha`) | 133,057 | 4.4 MB | 257 KB (3.5%) | 334/338 (98.8%) | 995 |

> **跨城边界与数据说明**：所有城市的邻市地铁（如杭州剔除绍兴、苏州剔除无锡/南通/上海、广州剔除佛山/东莞、深圳剔除港铁/东莞）均已通过 `includeNetworks` 隔离；深圳南缘靠近香港已开启 `forceGcj02` 避免坐标跳变。

---

## 更新数据与发布 Release（维护者）

```bash
# 1. 重建指定城市的路网 / 掩膜 / 地标 / 站间表
python scripts/build_graph.py --city <id>
python scripts/build_mask.py --city <id> --pbf data/raw/pbf/<province>-latest.osm.pbf --cell 60 --waterways --default-width 15
python scripts/build_places.py --city <id>
python scripts/build_metro_tables.py --city <id>

# 2. 打包全部 *.bin 为 dist/where2go-data.tar.gz
python scripts/package_release_data.py

# 3. 上传到 GitHub Release（GitHub Pages 会自动读取 latest release）
gh release create data-v1 dist/where2go-data.tar.gz --title "City Binary Data v1" --notes "10 cities graph.bin + mask.bin"
```

> **提示**：推送更新了 `.github/workflows/pages.yml` 的提交之前，请**先上传好包含 `where2go-data.tar.gz` 的 Release**，以免 Pages 构建时找不到数据包。

---

## 核心建模细节

- **骑行速度范围**：支持 `8–35 km/h`（最高 35 km/h 可拟合电动自行车或部分允许携车进站城市的多模式场景；若自有车辆可将“找车/取车等待”调至 `0s`）。
- **红绿灯期望等待（红/绿灯独立可调）**：标注信号灯路口、推断主干交叉口、路中信号斑马线三类各自独立设置红灯时长 `R`（`0–180s`）与绿灯时长 `G`（`5–180s`），按随机到达期望公式 `E = p × R² / [2(R+G)]` 计算（推断路口额外可调有灯概率 `p`，默认 `65%`）；默认值分别对应约 `21.1s` / `12.3s` / `10.2s`，骑行等待系数 `0.9×`。
- **骑行取车与停车等待**：首程骑行或地铁出站转骑行均加取车/找车等待（默认 90s / 1.5 分），骑行到地铁口加停车时间（20s）。
- **频率型轨道交通 + 站间用时查表**：按「早晚高峰 / 平峰 / 双休节假日」发车间隔估算期望等车时间（`间隔 × 0.5`），自动合并同线共线干段频率；Y 型支线支持同线换乘并独立可调 `sameLineTransferSec`（默认 `60s`）。
- **合并末程搜索优化**：`smart` 混搭模式将 4 种地铁组合的末程路网搜索合并为 2 次（出站步行 / 出站骑行），结果完全精确且显著降低计算耗时。
- **坐标系与底图**：支持高德（GCJ-02）、天地图矢量（WGS84，需自备免费 `tk`）、Carto/OSM（WGS84），切换底图或导出 GeoJSON 时自动转换坐标并完整保留孔洞。

---

## 开源数据、工具与算法声明

### 开源数据与底图服务
- **[OpenStreetMap](https://www.openstreetmap.org/copyright)**（ODbL 1.0）：路网拓扑、道路等级与属性、红绿灯与斑马线、轨道交通站点及出入口、地形掩膜与主要地标。© OpenStreetMap contributors.
- **[Geofabrik](https://download.geofabrik.de/)**：中国分省 `.osm.pbf` 原始数据提取服务。
- **轨道交通时刻表数据源**：
  - 上海（[上海地铁官方 `fltime` 接口](https://service.shmetro.com/hcskb/index.htm) & 16 号线大站车表）
  - 北京（[BoyInTheSun/beijing-subway-routemap](https://github.com/BoyInTheSun/beijing-subway-routemap) `schedule.json`，CC-BY-SA 4.0）
  - 广州（广州地铁官方接口 `apis.gzmtr.com`，接口路径参考 [Chiyoshic/gzmtr-data-sdk-go](https://github.com/Chiyoshic/gzmtr-data-sdk-go)）
  - 苏州（[苏州地铁官方时刻表接口](https://www.sz-mtr.com/service/guide/time/)）
  - 长沙（[长沙地铁官网运营时刻表](https://www.hncsmtr.com/webapp/dt/yyskb.jsp)）
  - 武汉（武汉地铁官方路径接口 `advh5.whrtmpay.com/lmap/route`）
  - 南京（[南京地铁官网运营时刻表](https://www.njmetro.com.cn/njdtweb/home/go-operate-center.do?tag=yxskb)）
  - 深圳 / 杭州 / 无锡（[地铁通 MetroMan](https://www.metroman.cn/) 首末班时刻表）
- **底图瓦片**：高德地图（GCJ-02）、天地图（WGS84，需自备 `tk` Key）、[CARTO](https://carto.com/basemaps/) / OpenStreetMap（WGS84）。

### 开源库与工具
- **[Leaflet](https://leafletjs.com/) v1.9.4**（BSD-2-Clause）：前端交互式地图渲染与矢量图层。
- **[osmium / pyosmium](https://osmcode.org/pyosmium/)**（BSD-2-Clause）：Python 离线 `.osm.pbf` 高速解析。

### 核心算法与参考思路
- **Dijkstra 最短路径算法**（E. W. Dijkstra, 1959）：二叉小根堆 + 时间上限 `maxTime` 早停剪枝。
- **频率型公交配流与共线频率合并**（参考 Spiess & Florian, 1989）：按常态发车间隔估算候车时间，并合并共线干段频率。
- **空间聚类与路口推断（Union-Find / DSU）**：归并同一大路口内的多根灯杆，并对缺少标注的主干交叉口推断为加权信号路口。
- **Marching Squares 等值线提取**（Lorensen & Cline, 1987）：提取闭合等值线，区分外环与内部孔洞，过滤微小栅格噪声，配合 `kParent` 径向隔水阻断与 `evenodd` 异或色带渲染。
- **坐标转换与局部等角投影**：公开的 WGS84 ↔ GCJ-02 偏移公式与局部 Web 墨卡托平面米坐标。
- **概念参考**：[Mapnificent](https://www.mapnificent.net/)、[OpenTripPlanner](https://www.opentripplanner.org/) 与 Conveyal [R5](https://github.com/conveyal/r5)。
