/* Where2Go 核心计算引擎 (兼容浏览器 Web Worker 与 Node.js)
 * 支持：步行、骑行 (含共享单车取车/停车时间)、红绿灯加权等待、频率型地铁 (含发车间隔/进出站/换乘/干线合并频率)、
 *       多模式最优混搭、栅格化等值线提取与单点路径时间拆解。
 */
(function (root) {
  const Coords = typeof module !== "undefined" && module.exports ? require("./coords.js") : root.W2GCoords;
  const MetroCfg = typeof module !== "undefined" && module.exports ? require("./metro_config.js") : root.W2GMetroConfig;
  const Contours = typeof module !== "undefined" && module.exports ? require("./marching_squares.js") : root.W2GContours;

  // ------------------------------------------------------------ 高效二叉小根堆
  class MinHeap {
    constructor(cap = 4096) {
      this.keys = new Float64Array(cap);
      this.vals = new Int32Array(cap);
      this.size = 0;
    }
    clear() {
      this.size = 0;
    }
    _grow() {
      const nc = this.keys.length * 2;
      const nk = new Float64Array(nc);
      const nv = new Int32Array(nc);
      nk.set(this.keys);
      nv.set(this.vals);
      this.keys = nk;
      this.vals = nv;
    }
    push(k, v) {
      if (this.size >= this.keys.length) this._grow();
      let i = this.size++;
      const keys = this.keys;
      const vals = this.vals;
      while (i > 0) {
        const p = (i - 1) >> 1;
        if (keys[p] <= k) break;
        keys[i] = keys[p];
        vals[i] = vals[p];
        i = p;
      }
      keys[i] = k;
      vals[i] = v;
    }
    pop() {
      const keys = this.keys;
      const vals = this.vals;
      const k = keys[0];
      const v = vals[0];
      const n = --this.size;
      if (n > 0) {
        const lk = keys[n];
        const lv = vals[n];
        let i = 0;
        const half = n >> 1;
        while (i < half) {
          let c = (i << 1) + 1;
          const r = c + 1;
          if (r < n && keys[r] < keys[c]) c = r;
          if (lk <= keys[c]) break;
          keys[i] = keys[c];
          vals[i] = vals[c];
          i = c;
        }
        keys[i] = lk;
        vals[i] = lv;
      }
      return [k, v];
    }
  }

  // 模式编码
  const MODE_CODES = {
    0: { key: "walk", label: "纯步行", color: "#2563eb" },
    1: { key: "bike", label: "纯骑行", color: "#059669" },
    2: { key: "walk-metro-walk", label: "步行 → 地铁 → 步行", color: "#7c3aed" },
    3: { key: "bike-metro-walk", label: "骑行 → 地铁 → 步行", color: "#d97706" },
    4: { key: "walk-metro-bike", label: "步行 → 地铁 → 骑行", color: "#db2777" },
    5: { key: "bike-metro-bike", label: "骑行 → 地铁 → 骑行", color: "#dc2626" },
  };

  // 解析 W2G1 二进制路网
  function parseGraph(buffer) {
    const dv = new DataView(buffer);
    const magic = String.fromCharCode(dv.getUint8(0), dv.getUint8(1), dv.getUint8(2), dv.getUint8(3));
    if (magic !== "W2G1") throw new Error("Invalid graph.bin magic: " + magic);
    const N = dv.getUint32(4, true);
    const M = dv.getUint32(8, true);
    const lon0 = dv.getFloat64(16, true);
    const lat0 = dv.getFloat64(24, true);
    let off = 32;
    const x = new Float32Array(buffer, off, N); off += N * 4;
    const y = new Float32Array(buffer, off, N); off += N * 4;
    const offsets = new Uint32Array(buffer, off, N + 1); off += (N + 1) * 4;
    const target = new Uint32Array(buffer, off, M); off += M * 4;
    const length = new Float32Array(buffer, off, M); off += M * 4;
    const flags = new Uint8Array(buffer, off, M);

    // 建 250m 空间哈希用于快速把点击坐标挂接到最近路网节点
    const cell = 250;
    const buckets = new Map();
    for (let i = 0; i < N; i++) {
      const cx = Math.floor(x[i] / cell);
      const cy = Math.floor(y[i] / cell);
      const key = (cx + 10000) * 20001 + (cy + 10000);
      let arr = buckets.get(key);
      if (!arr) { arr = []; buckets.set(key, arr); }
      arr.push(i);
    }

    const projector = Coords.makeProjector(lon0, lat0);
    return { N, M, lon0, lat0, x, y, offsets, target, length, flags, cell, buckets, projector };
  }

  function snapNode(graph, px, py, maxR = 1200) {
    const cell = graph.cell;
    const cx0 = Math.floor(px / cell);
    const cy0 = Math.floor(py / cell);
    const maxRing = Math.ceil(maxR / cell);
    let best = -1;
    let bestD2 = maxR * maxR;
    const gx = graph.x, gy = graph.y;
    for (let ring = 0; ring <= maxRing; ring++) {
      for (let dx = -ring; dx <= ring; dx++) {
        for (let dy = -ring; dy <= ring; dy++) {
          if (Math.abs(dx) !== ring && Math.abs(dy) !== ring) continue;
          const key = (cx0 + dx + 10000) * 20001 + (cy0 + dy + 10000);
          const arr = graph.buckets.get(key);
          if (!arr) continue;
          for (let k = 0; k < arr.length; k++) {
            const ni = arr[k];
            const d2 = (gx[ni] - px) ** 2 + (gy[ni] - py) ** 2;
            if (d2 < bestD2) {
              bestD2 = d2;
              best = ni;
            }
          }
        }
      }
      if (best >= 0 && bestD2 <= (ring * cell) ** 2) break;
    }
    return best >= 0 ? { node: best, dist: Math.sqrt(bestD2) } : null;
  }

  function signalWaitSec(flag, isBike, params) {
    const sig = (flag >> 4) & 3;
    if (sig === 0) return 0;
    let w = 0;
    if (sig === 1) w = params.signalJunctionSec;
    else if (sig === 2) w = params.signalInferredSec;
    else w = params.signalMidblockSec;
    return isBike ? w * params.signalBikeFactor : w;
  }

  // ------------------------------------------------------------ 路网 Dijkstra
  function runRoadDijkstra(graph, seeds, isBike, params, maxTime, keepParent) {
    const N = graph.N;
    const offsets = graph.offsets;
    const target = graph.target;
    const length = graph.length;
    const flags = graph.flags;
    const dist = new Float32Array(N);
    dist.fill(Infinity);
    const parent = keepParent ? new Int32Array(N).fill(-1) : null;
    const pEdge = keepParent ? new Int32Array(N).fill(-1) : null;
    const pSeed = keepParent ? new Int32Array(N).fill(-1) : null;
    const heap = new MinHeap(Math.max(4096, seeds.length * 4));

    for (let i = 0; i < seeds.length; i++) {
      const s = seeds[i];
      if (s.node < 0 || s.node >= N || s.time > maxTime) continue;
      if (s.time < dist[s.node]) {
        dist[s.node] = s.time;
        if (keepParent) pSeed[s.node] = s.ref !== undefined ? s.ref : -1;
        heap.push(dist[s.node], s.node);
      }
    }

    const walkMs = params.walkSpeedKmh / 3.6;
    const bikeMs = params.bikeSpeedKmh / 3.6;
    const pushMs = params.bikePushSpeedKmh / 3.6;
    const stepsF = params.stepsFactor;

    while (heap.size > 0) {
      const [d, u] = heap.pop();
      if (d > dist[u]) continue;
      if (d > maxTime) break;
      const eStart = offsets[u];
      const eEnd = offsets[u + 1];
      for (let e = eStart; e < eEnd; e++) {
        const f = flags[e];
        let edgeT;
        if (!isBike) {
          if ((f & 1) === 0) continue;
          const sp = (f & 8) ? walkMs / stepsF : walkMs;
          edgeT = length[e] / sp + signalWaitSec(f, false, params);
        } else {
          const bm = (f >> 1) & 3;
          if (bm === 0) continue;
          if (bm === 2) {
            edgeT = length[e] / bikeMs + signalWaitSec(f, true, params);
          } else {
            const sp = (f & 8) ? pushMs / stepsF : pushMs;
            edgeT = length[e] / sp + signalWaitSec(f, true, params);
          }
        }
        const nd = d + edgeT;
        if (nd > maxTime) continue;
        const v = target[e];
        if (nd < dist[v]) {
          dist[v] = nd;
          if (keepParent) {
            parent[v] = u;
            pEdge[v] = e;
            pSeed[v] = pSeed[u];
          }
          heap.push(dist[v], v);
        }
      }
    }
    return { dist, parent, pEdge, pSeed };
  }

  // ------------------------------------------------------------ 地铁网络构建 (含干线合并频率)
  function buildTransitPatterns(metro, params) {
    const period = params.period || "peak";
    const patterns = [];

    for (let i = 0; i < metro.patterns.length; i++) {
      const raw = metro.patterns[i];
      const cfg = MetroCfg.LINE_CONFIG[raw.line];
      if (!cfg) continue;
      if (cfg.special === "suburban" && !params.includeSuburban) continue;
      if (cfg.special === "maglev" && !params.includeMaglev) continue;

      let baseHw = cfg.headway[period] || cfg.headway.offpeak;
      let isOverride = false;
      for (const kw of Object.keys(MetroCfg.PATTERN_HEADWAY_OVERRIDE)) {
        if (raw.name && raw.name.includes(kw)) {
          baseHw = MetroCfg.PATTERN_HEADWAY_OVERRIDE[kw][period] || baseHw;
          isOverride = true;
        }
      }
      // 常规交路按 share 计算单交路发车间隔；大站车等特殊覆盖直接使用自身发车间隔
      // 16 号线常规普通车不应被大站车摊薄 share
      const share = (raw.line === "16" && !isOverride) ? 1.0 : (raw.share || 1.0);
      const effHw = isOverride ? baseHw : baseHw / Math.min(1.0, share);
      const tf = cfg.trackFactor || params.trackFactor;
      const speedMs = cfg.speedKmh / 3.6;
      const dwell = cfg.dwellSec;

      const segTime = new Float32Array(raw.dist.length);
      for (let k = 0; k < raw.dist.length; k++) {
        segTime[k] = (raw.dist[k] * tf) / speedMs + dwell;
      }

      patterns.push({
        id: patterns.length,
        line: raw.line,
        name: raw.name,
        color: raw.colour || cfg.color || "#555",
        stations: raw.stations,
        segTime,
        headwaySec: effHw,
        waitSec: effHw * params.headwayWaitFactor,
        share,
        isVirtualTrunk: false,
        isOverride,
      });
    }

    // 检测同线路同向共线段 (如 1/5/10/11 号线大小交路或支线共线段)，生成合并频率的虚拟干线交路
    const segFreq = new Map(); // "line|u|v" -> sum(share)
    const segCfg = new Map();  // "line|u|v" -> { baseHw, color, segTime }
    for (const p of patterns) {
      if (p.isOverride) continue;
      const cfg = MetroCfg.LINE_CONFIG[p.line];
      const baseHw = cfg.headway[period] || cfg.headway.offpeak;
      for (let k = 0; k < p.stations.length - 1; k++) {
        const key = p.line + "|" + p.stations[k] + "|" + p.stations[k + 1];
        segFreq.set(key, (segFreq.get(key) || 0) + p.share);
        if (!segCfg.has(key)) segCfg.set(key, { baseHw, color: p.color, segTime: p.segTime[k] });
      }
    }

    const baseCount = patterns.length;
    const seenTrunk = new Set();
    for (let i = 0; i < baseCount; i++) {
      const p = patterns[i];
      if (p.isOverride) continue;
      let start = 0;
      while (start < p.stations.length - 1) {
        const key = p.line + "|" + p.stations[start] + "|" + p.stations[start + 1];
        const sumShare = segFreq.get(key) || p.share;
        if (sumShare > p.share + 0.05) {
          let end = start + 1;
          while (end < p.stations.length - 1) {
            const k2 = p.line + "|" + p.stations[end] + "|" + p.stations[end + 1];
            const s2 = segFreq.get(k2) || p.share;
            if (Math.abs(s2 - sumShare) > 0.05) break;
            end++;
          }
          const stSlice = p.stations.slice(start, end + 1);
          const trunkKey = p.line + "|" + stSlice.join(",");
          if (!seenTrunk.has(trunkKey)) {
            seenTrunk.add(trunkKey);
            const effHw = segCfg.get(key).baseHw / Math.min(1.0, sumShare);
            patterns.push({
              id: patterns.length,
              line: p.line,
              name: p.line + "号线 (共线干段)",
              color: p.color,
              stations: stSlice,
              segTime: p.segTime.slice(start, end),
              headwaySec: effHw,
              waitSec: effHw * params.headwayWaitFactor,
              share: Math.min(1.0, sumShare),
              isVirtualTrunk: true,
              isOverride: false,
            });
          }
          start = end;
        } else {
          start++;
        }
      }
    }

    // 建站 -> 途经交路列表
    const atStation = Array.from({ length: metro.stations.length }, () => []);
    let totalPS = 0;
    const psOffset = new Int32Array(patterns.length);
    const psPattern = [];
    const psStopIdx = [];
    for (let pi = 0; pi < patterns.length; pi++) {
      const p = patterns[pi];
      psOffset[pi] = totalPS;
      for (let k = 0; k < p.stations.length; k++) {
        const psId = totalPS++;
        psPattern.push(pi);
        psStopIdx.push(k);
        if (k < p.stations.length - 1) {
          atStation[p.stations[k]].push(psId);
        }
      }
    }
    return {
      patterns,
      atStation,
      totalPS,
      psOffset,
      psPattern: Int32Array.from(psPattern),
      psStopIdx: Int32Array.from(psStopIdx),
    };
  }

  // ------------------------------------------------------------ 频率型地铁 Dijkstra
  function runMetroDijkstra(metro, transit, stationAccess, params, maxTime) {
    const S = metro.stations.length;
    const T = Math.max(0, Math.min(6, params.maxTransfers | 0));
    const L = T + 1;
    const totalPS = transit.totalPS;
    const stride = totalPS;
    const stateCount = stride * L;

    const psDist = new Float32Array(stateCount);
    psDist.fill(Infinity);
    const psPrev = new Int32Array(stateCount).fill(-1);
    const psKind = new Uint8Array(stateCount); // 1=board, 2=ride, 3=transfer

    const stExit = new Float32Array(S);
    stExit.fill(Infinity);
    const stExitState = new Int32Array(S).fill(-1);

    const heap = new MinHeap(8192);
    const { patterns, atStation, psOffset, psPattern, psStopIdx } = transit;

    // 从各可达站点进站上车 (layer 0)
    for (let s = 0; s < S; s++) {
      const accT = stationAccess[s];
      if (!isFinite(accT) || accT > maxTime) continue;
      const list = atStation[s];
      for (let i = 0; i < list.length; i++) {
        const psId = list[i];
        const p = patterns[psPattern[psId]];
        const arr = accT + p.waitSec;
        if (arr <= maxTime && arr < psDist[psId]) {
          psDist[psId] = arr;
          psPrev[psId] = s; // board 时 prev 记录起始车站 id
          psKind[psId] = 1;
          heap.push(psDist[psId], psId);
        }
      }
    }

    while (heap.size > 0) {
      const [d, stIdx] = heap.pop();
      if (d > psDist[stIdx]) continue;
      if (d > maxTime) break;

      const tr = (stIdx / stride) | 0;
      const psId = stIdx - tr * stride;
      const pi = psPattern[psId];
      const k = psStopIdx[psId];
      const p = patterns[pi];
      const curStation = p.stations[k];

      // 1. 允许在本站下车 (仅乘车到达后的站点，避免刚上车就下车)
      if (psKind[stIdx] === 2) {
        if (d < stExit[curStation]) {
          stExit[curStation] = d;
          stExitState[curStation] = stIdx;
        }
        // 2. 允许在本站换乘其他线路
        if (tr < T) {
          const extra = params.useHubExtra ? (MetroCfg.STATION_TRANSFER_EXTRA[metro.stations[curStation].name] || 0) : 0;
          const xferBase = params.metroTransferSec + extra;
          const nextBase = (tr + 1) * stride;
          const list = atStation[curStation];
          for (let i = 0; i < list.length; i++) {
            const ps2 = list[i];
            const p2 = patterns[psPattern[ps2]];
            // 不原地换回同线路的同一方向虚拟干线/相同交路
            if (p2.line === p.line && !p2.isOverride && !p.isOverride) continue;
            if (p2.id === p.id) continue;
            const ns = nextBase + ps2;
            const nd = d + xferBase + p2.waitSec;
            if (nd <= maxTime && nd < psDist[ns]) {
              psDist[ns] = nd;
              psPrev[ns] = stIdx;
              psKind[ns] = 3;
              heap.push(psDist[ns], ns);
            }
          }
        }
      }

      // 3. 继续乘车前往下一站
      if (k < p.stations.length - 1) {
        const nextSt = tr * stride + (psOffset[pi] + k + 1);
        const nd = d + p.segTime[k];
        if (nd <= maxTime && nd < psDist[nextSt]) {
          psDist[nextSt] = nd;
          psPrev[nextSt] = stIdx;
          psKind[nextSt] = 2;
          heap.push(psDist[nextSt], nextSt);
        }
      }
    }

    return { stExit, stExitState, psDist, psPrev, psKind, stride };
  }

  // ------------------------------------------------------------ 栅格化
  function rasterize(graph, bestTime, maxTime, params) {
    const N = graph.N;
    const gx = graph.x, gy = graph.y;
    const offsets = graph.offsets;
    const target = graph.target;
    const length = graph.length;

    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    let reachableCount = 0;
    for (let i = 0; i < N; i++) {
      if (bestTime[i] <= maxTime) {
        reachableCount++;
        const px = gx[i], py = gy[i];
        if (px < minX) minX = px;
        if (px > maxX) maxX = px;
        if (py < minY) minY = py;
        if (py > maxY) maxY = py;
      }
    }
    if (reachableCount === 0) return null;

    const r = params.offRoadRadiusM;
    minX -= r; minY -= r; maxX += r; maxY += r;

    let cell = params.gridCellM;
    let cols = Math.ceil((maxX - minX) / cell) + 1;
    let rows = Math.ceil((maxY - minY) / cell) + 1;
    const MAX_CELLS = 360000;
    if (cols * rows > MAX_CELLS) {
      cell = Math.ceil(Math.sqrt(((maxX - minX) * (maxY - minY)) / MAX_CELLS) / 10) * 10;
      cols = Math.ceil((maxX - minX) / cell) + 1;
      rows = Math.ceil((maxY - minY) / cell) + 1;
    }

    const grid = new Float32Array(cols * rows);
    grid.fill(Infinity);
    const offMs = params.offRoadSpeedKmh / 3.6;
    const rCells = Math.ceil(r / cell);
    const r2 = r * r;

    // 预计算圆形核偏移与离路时间
    const kdx = [], kdy = [], kt = [];
    for (let dy = -rCells; dy <= rCells; dy++) {
      for (let dx = -rCells; dx <= rCells; dx++) {
        const d2 = (dx * cell) ** 2 + (dy * cell) ** 2;
        if (d2 <= r2) {
          kdx.push(dx);
          kdy.push(dy);
          kt.push(Math.sqrt(d2) / offMs);
        }
      }
    }

    function splat(px, py, tp) {
      if (tp > maxTime) return;
      const c0 = Math.round((px - minX) / cell);
      const r0 = Math.round((py - minY) / cell);
      for (let k = 0; k < kdx.length; k++) {
        const cc = c0 + kdx[k];
        const rr = r0 + kdy[k];
        if (cc < 0 || cc >= cols || rr < 0 || rr >= rows) continue;
        const cand = tp + kt[k];
        if (cand > maxTime) continue;
        const idx = rr * cols + cc;
        if (cand < grid[idx]) grid[idx] = cand;
      }
    }

    const step = params.edgeSampleStepM;
    for (let u = 0; u < N; u++) {
      const tu = bestTime[u];
      if (tu > maxTime) continue;
      const ux = gx[u], uy = gy[u];
      splat(ux, uy, tu);
      const eStart = offsets[u];
      const eEnd = offsets[u + 1];
      for (let e = eStart; e < eEnd; e++) {
        const v = target[e];
        const len = length[e];
        if (len <= step || u > v && bestTime[v] <= maxTime) continue;
        const nSteps = Math.floor(len / step);
        const vx = gx[v], vy = gy[v];
        const tv = bestTime[v];
        for (let s = 1; s < nSteps; s++) {
          const frac = s / nSteps;
          const sx = ux + (vx - ux) * frac;
          const sy = uy + (vy - uy) * frac;
          // 从两端按较保守速度向外扩散时间
          let ts = tu + (len * frac) / offMs;
          if (tv <= maxTime) {
            const ts2 = tv + (len * (1 - frac)) / offMs;
            if (ts2 < ts) ts = ts2;
          }
          splat(sx, sy, ts);
        }
      }
    }

    return { grid, cols, rows, x0: minX, y0: minY, cell, reachableCount };
  }

  // ------------------------------------------------------------ 主引擎类
  class IsochroneEngine {
    constructor(graphBuffer, metro) {
      this.graph = parseGraph(graphBuffer);
      this.metro = metro;
      this.cache = null;
    }

    compute(originLonGcj, originLatGcj, userParams) {
      const t0 = Date.now();
      const params = Object.assign({}, MetroCfg.DEFAULT_PARAMS, userParams || {});
      const maxTime = Math.max(params.durationMin, params.maxComputeMin) * 60;
      const [ox, oy] = this.graph.projector.project(originLonGcj, originLatGcj);
      const snapped = snapNode(this.graph, ox, oy, 1500);
      if (!snapped) {
        return { error: "起点附近 1.5km 内未找到可用路网，请在上海城区道路附近点击。" };
      }

      const mode = params.mode;
      const walkMs = params.walkSpeedKmh / 3.6;
      const startWalkT = snapped.dist / walkMs;

      // 哪些组合被启用
      const allowWalkDirect = mode === "walk" || mode === "smart";
      const allowBikeDirect = mode === "bike" || mode === "smart";
      const allowWMW = mode === "walk-metro-walk" || mode === "smart";
      const allowBMW = mode === "bike-metro-walk" || mode === "smart";
      const allowWMB = mode === "walk-metro-bike" || mode === "smart";
      const allowBMB = mode === "bike-metro-bike" || mode === "smart";
      const needWalkAccess = allowWalkDirect || allowWMW || allowWMB;
      const needBikeAccess = allowBikeDirect || allowBMW || allowBMB;
      const needWalkMetro = allowWMW || allowWMB;
      const needBikeMetro = allowBMW || allowBMB;
      const needAnyMetro = needWalkMetro || needBikeMetro;

      const N = this.graph.N;
      const S = this.metro.stations.length;

      // 阶段 1: 首程道路搜索
      const walkAccess = needWalkAccess
        ? runRoadDijkstra(this.graph, [{ node: snapped.node, time: startWalkT }], false, params, maxTime, true)
        : null;
      const bikeAccess = needBikeAccess
        ? runRoadDijkstra(
            this.graph,
            [{ node: snapped.node, time: startWalkT + params.bikePickupSec }],
            true,
            params,
            maxTime,
            true
          )
        : null;

      // 收集到各站台时间
      const computeStationAccess = (roadRes, extraBikePark) => {
        const arr = new Float32Array(S);
        arr.fill(Infinity);
        const entNode = new Int32Array(S).fill(-1);
        const entRef = new Array(S).fill("");
        const dist = roadRes.dist;
        for (let s = 0; s < S; s++) {
          const ents = this.metro.stations[s].entrances;
          for (let i = 0; i < ents.length; i++) {
            const e = ents[i];
            const nd = dist[e.node];
            if (nd > maxTime) continue;
            const cand = nd + extraBikePark + e.d / walkMs + params.metroEntrySec;
            if (cand < arr[s]) {
              arr[s] = cand;
              entNode[s] = e.node;
              entRef[s] = e.ref || "";
            }
          }
        }
        return { arr, entNode, entRef };
      };

      const transit = needAnyMetro ? buildTransitPatterns(this.metro, params) : null;
      const stAccW = needWalkMetro ? computeStationAccess(walkAccess, 0) : null;
      const stAccB = needBikeMetro ? computeStationAccess(bikeAccess, params.bikeParkSec) : null;

      // 阶段 2 & 3: 地铁 + 末程出站搜索 (分别保留每种组合以便最优合并与路径拆解)
      const results = {}; // code -> { roadRes, metroRes, stAcc, isBikeFirst, isBikeLast }
      const runCombo = (code, stAcc, isBikeFirst, isBikeLast) => {
        const metroRes = runMetroDijkstra(this.metro, transit, stAcc.arr, params, maxTime);
        const seeds = [];
        for (let s = 0; s < S; s++) {
          if (!isFinite(metroRes.stExit[s])) continue;
          const base = metroRes.stExit[s] + params.metroExitSec + (isBikeLast ? params.bikePickupSec : 0);
          const ents = this.metro.stations[s].entrances;
          for (let i = 0; i < ents.length; i++) {
            const e = ents[i];
            const t = base + e.d / walkMs;
            if (t <= maxTime) seeds.push({ node: e.node, time: t, ref: s });
          }
        }
        const roadRes = runRoadDijkstra(this.graph, seeds, isBikeLast, params, maxTime, true);
        results[code] = { roadRes, metroRes, stAcc, isBikeFirst, isBikeLast };
      };

      if (allowWMW) runCombo(2, stAccW, false, false);
      if (allowBMW) runCombo(3, stAccB, true, false);
      if (allowWMB) runCombo(4, stAccW, false, true);
      if (allowBMB) runCombo(5, stAccB, true, true);

      // 合并所有启用模式
      const bestTime = new Float32Array(N);
      bestTime.fill(Infinity);
      const bestMode = new Uint8Array(N);
      bestMode.fill(255);

      const mergeDist = (code, dist) => {
        for (let i = 0; i < N; i++) {
          if (dist[i] < bestTime[i]) {
            bestTime[i] = dist[i];
            bestMode[i] = code;
          }
        }
      };
      if (allowWalkDirect) mergeDist(0, walkAccess.dist);
      if (allowBikeDirect) mergeDist(1, bikeAccess.dist);
      for (const k of Object.keys(results)) {
        mergeDist(Number(k), results[k].roadRes.dist);
      }

      // 统计可达模式分布与地铁站可达数
      const modeCounts = {};
      for (let i = 0; i < N; i++) {
        if (bestTime[i] <= params.durationMin * 60 && bestMode[i] !== 255) {
          modeCounts[bestMode[i]] = (modeCounts[bestMode[i]] || 0) + 1;
        }
      }

      // 阶段 4: 栅格化
      const tRast = Date.now();
      const raster = rasterize(this.graph, bestTime, maxTime, params);
      const computeMs = Date.now() - t0;
      const rasterMs = Date.now() - tRast;

      this.cache = {
        originLonGcj,
        originLatGcj,
        snapped,
        params,
        maxTime,
        walkAccess,
        bikeAccess,
        transit,
        results,
        bestTime,
        bestMode,
        raster,
        computeMs,
        rasterMs,
      };

      const contourBundle = this.extractAllContours(params.durationMin, params.multiRing ? params.contours : [params.durationMin]);
      return {
        snappedDistM: Math.round(snapped.dist),
        computeMs,
        rasterMs,
        gridInfo: raster ? { cols: raster.cols, rows: raster.rows, cell: raster.cell, reachableNodes: raster.reachableCount } : null,
        modeCounts,
        reachableStations: this._getReachableStations(params.durationMin * 60),
        ...contourBundle,
      };
    }

    _getReachableStations(thresholdSec) {
      const c = this.cache;
      if (!c || !c.transit) return [];
      const S = this.metro.stations.length;
      const out = [];
      for (let s = 0; s < S; s++) {
        let best = Infinity;
        for (const k of Object.keys(c.results)) {
          const t = c.results[k].metroRes.stExit[s];
          if (t < best) best = t;
        }
        if (best <= thresholdSec) {
          const st = this.metro.stations[s];
          const [lon, lat] = this.graph.projector.unproject(st.x, st.y);
          out.push({ id: s, name: st.name, lon, lat, lines: st.lines, min: +(best / 60).toFixed(1) });
        }
      }
      return out;
    }

    extractAllContours(durationMin, contoursList) {
      const c = this.cache;
      if (!c || !c.raster) return { layers: [] };
      const { grid, cols, rows, x0, y0, cell } = c.raster;
      const proj = this.graph.projector;
      const mins = Array.from(new Set(contoursList.filter((m) => m > 0 && m <= durationMin))).sort((a, b) => a - b);
      if (!mins.includes(durationMin) && durationMin > 0) mins.push(durationMin);
      mins.sort((a, b) => b - a); // 从大到小绘制，小圈盖在大圈上面

      const layers = mins.map((m) => {
        const th = m * 60;
        const polysXY = Contours.extractContours(grid, cols, rows, x0, y0, cell, th);
        let areaKm2 = 0;
        const polygons = polysXY.map((poly) =>
          poly.map((ring, rIdx) => {
            let a = 0;
            const ll = ring.map(([px, py]) => proj.unproject(px, py));
            for (let i = 0; i < ring.length - 1; i++) {
              a += ring[i][0] * ring[i + 1][1] - ring[i + 1][0] * ring[i][1];
            }
            areaKm2 += (rIdx === 0 ? 1 : -1) * Math.abs(a * 0.5) / 1e6;
            return ll;
          })
        );
        return { minutes: m, areaKm2: +areaKm2.toFixed(2), polygons };
      });
      return {
        layers,
        reachableStations: this._getReachableStations(durationMin * 60),
      };
    }

    // ------------------------------------------------------------ 单点路径时间拆解
    _traceRoad(roadRes, endNode, isBike, params) {
      const { parent, pEdge, dist } = roadRes;
      const length = this.graph.length;
      const flags = this.graph.flags;
      let cur = endNode;
      let totalDist = 0;
      let sigJ = 0, sigI = 0, sigM = 0;
      let sigWait = 0;
      let pushDist = 0;
      let guard = 0;
      while (parent[cur] >= 0 && guard++ < 50000) {
        const e = pEdge[cur];
        const f = flags[e];
        const len = length[e];
        totalDist += len;
        if (isBike && ((f >> 1) & 3) === 1) pushDist += len;
        const sig = (f >> 4) & 3;
        if (sig > 0) {
          if (sig === 1) sigJ++;
          else if (sig === 2) sigI++;
          else sigM++;
          sigWait += signalWaitSec(f, isBike, params);
        }
        cur = parent[cur];
      }
      return {
        startNode: cur,
        endTime: dist[endNode],
        distanceM: Math.round(totalDist),
        pushDistM: Math.round(pushDist),
        signalJunctions: sigJ,
        signalInferred: sigI,
        signalMidblock: sigM,
        signalWaitSec: Math.round(sigWait),
      };
    }

    _traceMetro(metroRes, endStation) {
      const { stExitState, psPrev, psKind, stride } = metroRes;
      const { patterns, psPattern, psStopIdx } = this.cache.transit;
      const S = this.metro.stations;
      let cur = stExitState[endStation];
      if (cur < 0) return null;

      // 回溯得到状态序列
      const seq = [];
      let guard = 0;
      while (cur >= 0 && guard++ < 500) {
        const kind = psKind[cur];
        const tr = (cur / stride) | 0;
        const psId = cur - tr * stride;
        const pi = psPattern[psId];
        const k = psStopIdx[psId];
        seq.push({ kind, pi, k, station: patterns[pi].stations[k] });
        if (kind === 1) {
          const boardStation = psPrev[cur];
          seq.push({ kind: 0, station: boardStation });
          break;
        }
        cur = psPrev[cur];
      }
      seq.reverse();

      const legs = [];
      let curLeg = null;
      for (const item of seq) {
        if (item.kind === 1) {
          const p = patterns[item.pi];
          curLeg = {
            line: p.line,
            name: p.name,
            color: p.color,
            from: S[item.station].name,
            to: S[item.station].name,
            stops: 0,
            rideSec: 0,
            waitSec: p.waitSec,
            headwaySec: p.headwaySec,
            transferSec: 0,
          };
          legs.push(curLeg);
        } else if (item.kind === 2 && curLeg) {
          const p = patterns[item.pi];
          curLeg.rideSec += p.segTime[item.k - 1];
          curLeg.stops += 1;
          curLeg.to = S[item.station].name;
        } else if (item.kind === 3) {
          const p = patterns[item.pi];
          const extra = this.cache.params.useHubExtra ? (MetroCfg.STATION_TRANSFER_EXTRA[S[item.station].name] || 0) : 0;
          curLeg = {
            line: p.line,
            name: p.name,
            color: p.color,
            from: S[item.station].name,
            to: S[item.station].name,
            stops: 0,
            rideSec: 0,
            waitSec: p.waitSec,
            headwaySec: p.headwaySec,
            transferSec: this.cache.params.metroTransferSec + extra,
            transferStation: S[item.station].name,
          };
          legs.push(curLeg);
        }
      }
      return {
        boardStation: legs.length ? legs[0].from : "",
        alightStation: legs.length ? legs[legs.length - 1].to : "",
        legs: legs.map((l) => ({
          ...l,
          rideSec: Math.round(l.rideSec),
          waitSec: Math.round(l.waitSec),
          headwaySec: Math.round(l.headwaySec),
          transferSec: Math.round(l.transferSec),
        })),
      };
    }

    explainPoint(lonGcj, latGcj) {
      const c = this.cache;
      if (!c) return { error: "请先计算一次等时圈" };
      const [px, py] = this.graph.projector.project(lonGcj, latGcj);
      const snap = snapNode(this.graph, px, py, 600);
      if (!snap) return { reachable: false, reason: "该点附近 600m 内无可用道路" };

      const v = snap.node;
      const walkMs = c.params.walkSpeedKmh / 3.6;
      const offWalkSec = snap.dist / (c.params.offRoadSpeedKmh / 3.6);
      const nodeT = c.bestTime[v];
      if (!isFinite(nodeT)) {
        return { reachable: false, reason: `在 ${c.params.maxComputeMin} 分钟上限内不可达` };
      }

      const code = c.bestMode[v];
      const info = MODE_CODES[code];
      const totalSec = nodeT + offWalkSec;
      const out = {
        reachable: true,
        modeCode: code,
        modeLabel: info.label,
        totalSec: Math.round(totalSec),
        totalMin: +(totalSec / 60).toFixed(1),
        offRoadDistM: Math.round(snap.dist),
        offRoadSec: Math.round(offWalkSec),
        originSnapDistM: Math.round(c.snapped.dist),
        legs: [],
      };

      if (code === 0 || code === 1) {
        const isBike = code === 1;
        const r = this._traceRoad(isBike ? c.bikeAccess : c.walkAccess, v, isBike, c.params);
        out.legs.push({
          type: isBike ? "bike" : "walk",
          pickupSec: isBike ? c.params.bikePickupSec : 0,
          durationSec: Math.round(r.endTime - (isBike ? c.params.bikePickupSec : 0) - c.snapped.dist / walkMs),
          ...r,
        });
        return out;
      }

      // 地铁混搭
      const combo = c.results[code];
      const egressRoad = this._traceRoad(combo.roadRes, v, combo.isBikeLast, c.params);
      const alightSt = combo.roadRes.pSeed[v];
      const metroTrace = this._traceMetro(combo.metroRes, alightSt);
      const boardStName = metroTrace.boardStation;
      const boardStId = this.metro.stations.findIndex((s) => s.name === boardStName);
      const firstEntNode = boardStId >= 0 ? combo.stAcc.entNode[boardStId] : -1;
      const ingressRoad = firstEntNode >= 0
        ? this._traceRoad(combo.isBikeFirst ? c.bikeAccess : c.walkAccess, firstEntNode, combo.isBikeFirst, c.params)
        : null;

      if (ingressRoad) {
        const firstPickup = combo.isBikeFirst ? c.params.bikePickupSec : 0;
        const firstPark = combo.isBikeFirst ? c.params.bikeParkSec : 0;
        out.legs.push({
          type: combo.isBikeFirst ? "bike" : "walk",
          phase: "首程接驳",
          pickupSec: firstPickup,
          parkSec: firstPark,
          durationSec: Math.max(0, Math.round(ingressRoad.endTime - firstPickup - c.snapped.dist / walkMs)),
          ...ingressRoad,
        });
      }
      out.legs.push({
        type: "metro",
        entrySec: c.params.metroEntrySec,
        exitSec: c.params.metroExitSec,
        ...metroTrace,
      });
      const lastPickup = combo.isBikeLast ? c.params.bikePickupSec : 0;
      const egressStartT = combo.metroRes.stExit[alightSt] + c.params.metroExitSec + lastPickup;
      // 补上地铁口节点到最近路网节点的连接距离 (e.d)
      const entConn = this.metro.stations[alightSt].entrances.find((e) => e.node === egressRoad.startNode);
      const entConnD = entConn ? Math.round(entConn.d) : 0;
      out.legs.push({
        type: combo.isBikeLast ? "bike" : "walk",
        phase: "末程疏散",
        pickupSec: lastPickup,
        durationSec: Math.max(0, Math.round(egressRoad.endTime - egressStartT)),
        ...egressRoad,
        distanceM: egressRoad.distanceM + entConnD,
      });
      return out;
    }
  }

  const api = { IsochroneEngine, MODE_CODES };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.W2GEngine = api;
  }
})(typeof self !== "undefined" ? self : globalThis);
