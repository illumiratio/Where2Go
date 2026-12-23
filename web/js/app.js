/* Where2Go 多城市前端交互控制 */
(function () {
  const { DEFAULT_PARAMS, DEFAULT_LINE_CONFIG } = window.W2GMetroConfig;
  const { gcj02ToWgs84, wgs84ToGcj02 } = window.W2GCoords;

  const MODE_META = {
    0: { label: "纯步行", color: "#2563eb" },
    1: { label: "纯骑行", color: "#059669" },
    2: { label: "步→地铁→步", color: "#7c3aed" },
    3: { label: "骑→地铁→步", color: "#d97706" },
    4: { label: "步→地铁→骑", color: "#db2777" },
    5: { label: "骑→地铁→骑", color: "#dc2626" },
  };

  function ringColor(minutes) {
    if (minutes <= 15) return { fill: "#ef4444", stroke: "#b91c1c" };
    if (minutes <= 30) return { fill: "#f59e0b", stroke: "#b45309" };
    if (minutes <= 45) return { fill: "#10b981", stroke: "#047857" };
    if (minutes <= 60) return { fill: "#3b82f6", stroke: "#1d4ed8" };
    if (minutes <= 75) return { fill: "#6366f1", stroke: "#4338ca" };
    return { fill: "#8b5cf6", stroke: "#6d28d9" };
  }

  // 全局状态 (起点内部统一存 GCJ-02)
  const state = {
    manifest: null,
    cityId: null,
    cityConfig: null,
    metroSegments: null,
    stations: [],
    places: [],
    origin: { name: "—", lon: 121.47519, lat: 31.23285 },
    params: { ...DEFAULT_PARAMS },
    colorBy: "time", // time | mode
    basemap: "amap_vec",
    inspectMode: false,
    showStations: true,
    ready: false,
    computing: false,
    cachedMaxMin: 0,
    computeSeq: 0,
    lastResult: null,
  };

  // 初始化地图
  const map = L.map("map", {
    center: [31.23, 121.47],
    zoom: 12,
    zoomControl: false,
  });
  L.control.zoom({ position: "topright" }).addTo(map);
  L.control.scale({ imperial: false, position: "bottomright" }).addTo(map);

  const isoGroup = L.layerGroup().addTo(map);
  const stationGroup = L.layerGroup().addTo(map);
  let tileLayer = null;
  let maskOverlay = null;
  let maskPreviewData = null;
  let modeOverlay = null;
  let lastModeData = null;
  let originMarker = null;
  let probeMarker = null;

  function isWgsBasemap() {
    return state.basemap === "tdt_vec" || state.basemap === "carto_light";
  }
  function gcjToMapLatLng(lonGcj, latGcj) {
    if (isWgsBasemap()) {
      const [wlon, wlat] = gcj02ToWgs84(lonGcj, latGcj);
      return [wlat, wlon];
    }
    return [latGcj, lonGcj];
  }
  function mapLatLngToGcj(lat, lon) {
    if (isWgsBasemap()) {
      const [glon, glat] = wgs84ToGcj02(lon, lat);
      return [glon, glat];
    }
    return [lon, lat];
  }

  function setBasemap(name) {
    const prevWgs = isWgsBasemap();
    state.basemap = name;
    if (tileLayer) map.removeLayer(tileLayer);
    document.getElementById("map").classList.toggle("amap-gray", name === "amap_gray");
    document.getElementById("tdt-key-row").classList.toggle("hidden", name !== "tdt_vec");

    if (name === "amap_vec" || name === "amap_gray") {
      tileLayer = L.tileLayer(
        "https://webrd0{s}.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}",
        { subdomains: "1234", maxZoom: 18, attribution: "© 高德地图" }
      );
    } else if (name === "tdt_vec") {
      const tk = localStorage.getItem("w2g_tdt_tk") || "";
      document.getElementById("tdt-key-input").value = tk;
      if (!tk) {
        toast("请填入天地图 tk Key 后点击“应用”，暂回退 Carto 底图", 4000);
        tileLayer = L.tileLayer("https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png", {
          subdomains: "abcd", maxZoom: 19, attribution: "© OSM © CARTO",
        });
      } else {
        tileLayer = L.layerGroup([
          L.tileLayer(
            `https://t{s}.tianditu.gov.cn/vec_w/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&LAYER=vec&STYLE=default&TILEMATRIXSET=w&FORMAT=tiles&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}&tk=${encodeURIComponent(tk)}`,
            { subdomains: "01234567", maxZoom: 18, attribution: "© 天地图" }
          ),
          L.tileLayer(
            `https://t{s}.tianditu.gov.cn/cva_w/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&LAYER=cva&STYLE=default&TILEMATRIXSET=w&FORMAT=tiles&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}&tk=${encodeURIComponent(tk)}`,
            { subdomains: "01234567", maxZoom: 18 }
          ),
        ]);
      }
    } else {
      tileLayer = L.tileLayer("https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png", {
        subdomains: "abcd", maxZoom: 19, attribution: "© OpenStreetMap © CARTO",
      });
    }
    tileLayer.addTo(map);
    if (tileLayer.bringToBack) tileLayer.bringToBack();

    if (prevWgs !== isWgsBasemap() || state.lastResult) {
      updateOriginMarker();
      if (state.lastResult) renderResult(state.lastResult, false);
      if (maskOverlay && maskPreviewData) renderMaskOverlay(maskPreviewData);
      if (state.colorBy === "mode" && lastModeData) renderModeOverlay(lastModeData);
    }
  }

  function updateOriginMarker() {
    const ll = gcjToMapLatLng(state.origin.lon, state.origin.lat);
    if (!originMarker) {
      originMarker = L.marker(ll, {
        icon: L.divIcon({ className: "", html: '<div class="origin-marker"></div>', iconSize: [16, 16], iconAnchor: [8, 8] }),
        zIndexOffset: 1000,
      }).addTo(map);
    } else {
      originMarker.setLatLng(ll);
    }
    document.getElementById("origin-coord").textContent =
      `GCJ-02: ${state.origin.lon.toFixed(5)}, ${state.origin.lat.toFixed(5)}`;
  }

  let toastTimer = null;
  function toast(msg, ms = 2600) {
    const el = document.getElementById("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), ms);
  }

  function setStatus(kind, text) {
    const el = document.getElementById("engine-status");
    el.className = "status-pill status-" + kind;
    el.textContent = text;
  }

  // ------------------------------------------------------------ Worker 通信
  const worker = new Worker("./js/worker.js?v=20261223n");
  let reqSeq = 0;
  const pending = new Map();

  function callWorker(type, payload) {
    const id = ++reqSeq;
    return new Promise((resolve, reject) => {
      pending.set(id, { resolve, reject });
      worker.postMessage({ id, type, payload });
    });
  }

  worker.onmessage = (ev) => {
    const msg = ev.data;
    if (msg.type === "status") {
      setStatus("loading", msg.message.slice(0, 12) + "…");
      toast(msg.message, 6000);
      return;
    }
    const p = pending.get(msg.id);
    if (msg.type === "ready") {
      state.ready = true;
      state.cityId = msg.cityId;
      state.cityConfig = msg.config;
      state.metroSegments = msg.metroSegments || null;
      state.stations = msg.stations || [];
      state.places = msg.places || [];
      state.hasMask = !!msg.hasMask;
      maskPreviewData = null;
      lastModeData = null;
      if (maskOverlay) { map.removeLayer(maskOverlay); maskOverlay = null; }
      if (modeOverlay) { map.removeLayer(modeOverlay); modeOverlay = null; }
      document.getElementById("row-use-mask").classList.toggle("hidden", !state.hasMask);
      document.getElementById("row-show-mask").classList.toggle("hidden", !state.hasMask);
      if (state.hasMask && document.getElementById("chk-show-mask").checked) {
        loadAndShowMaskOverlay();
      }
      applyCityConfigToUI(msg.config, msg.stats);
      setStatus("ready", "就绪");
      const plTxt = msg.stats.places ? ` · ${msg.stats.places}处地标` : "";
      toast(`已加载${msg.config.shortName}：${(msg.stats.nodes / 10000).toFixed(1)}万路口 · ${msg.stats.stations}座轨交站${plTxt}`, 2800);
      runCompute(false);
      if (p) { pending.delete(msg.id); p.resolve(msg); }
      return;
    }
    if (msg.type === "error") {
      setStatus("error", "出错");
      toast("错误: " + msg.error, 4500);
      if (p) { pending.delete(msg.id); p.reject(new Error(msg.error)); }
      return;
    }
    if (p) {
      pending.delete(msg.id);
      p.resolve(msg.data);
    }
  };

  // ------------------------------------------------------------ 城市加载与切换
  function applyCityConfigToUI(cfg, stats) {
    document.getElementById("city-badge").textContent = cfg.shortName || cfg.name;
    document.title = `Where2Go · ${cfg.shortName || cfg.name}等时圈`;

    // 特性开关可见性
    const feats = cfg.features || {};
    document.getElementById("row-suburban").classList.toggle("hidden", !feats.suburban);
    document.getElementById("row-maglev").classList.toggle("hidden", !feats.maglev);
    const hubNames = Object.keys(cfg.stationTransferExtra || {}).slice(0, 2);
    document.getElementById("lbl-hub-extra").textContent = hubNames.length
      ? `叠加长通道/出站换乘站加时 (如${hubNames.join("/")})`
      : "叠加长通道/出站换乘站加时";

    // 重建预设起点
    const chipsEl = document.getElementById("preset-chips");
    chipsEl.innerHTML = "";
    const presets = cfg.presets && cfg.presets.length ? cfg.presets : [{ name: "市中心", lon: cfg.center[0], lat: cfg.center[1] }];
    presets.forEach((p, idx) => {
      const b = document.createElement("button");
      b.className = "chip" + (idx === 0 ? " active" : "");
      b.textContent = p.name;
      b.onclick = () => {
        document.querySelectorAll(".chip").forEach((c) => c.classList.remove("active"));
        b.classList.add("active");
        state.origin = { ...p };
        updateOriginMarker();
        map.panTo(gcjToMapLatLng(p.lon, p.lat));
        runCompute(false);
      };
      chipsEl.appendChild(b);
    });

    state.origin = { ...presets[0] };
    updateOriginMarker();
    map.setView(gcjToMapLatLng(presets[0].lon, presets[0].lat), cfg.zoom || 12);

    // 切换城市时清空搜索框与下拉列表
    const searchEl = document.getElementById("place-search");
    const clearEl = document.getElementById("place-search-clear");
    const resEl = document.getElementById("place-search-results");
    if (searchEl) searchEl.value = "";
    if (clearEl) clearEl.classList.add("hidden");
    if (resEl) resEl.classList.add("hidden");

    // 清空上次探测点
    if (probeMarker) {
      map.removeLayer(probeMarker);
      probeMarker = null;
    }
    if (!stats || stats.stations === 0) {
      toast(`${cfg.shortName} 无轨交数据，仅步行/骑行有效`);
    }
  }

  async function switchCity(cityId) {
    if (!state.manifest) return;
    const item = state.manifest.cities.find((c) => c.id === cityId);
    if (!item) return;
    state.ready = false;
    state.lastResult = null;
    state.cachedMaxMin = 0;
    isoGroup.clearLayers();
    stationGroup.clearLayers();
    document.getElementById("map-legend").classList.add("hidden");
    localStorage.setItem("w2g_city", cityId);
    try {
      const u = new URL(location.href);
      u.searchParams.set("city", cityId);
      history.replaceState(null, "", u.toString());
    } catch (_) {}
    setStatus("loading", `切换${item.shortName}…`);
    callWorker("loadCity", { cityId, label: `${item.shortName} (${item.graphMB} MB)` });
  }

  async function boot() {
    try {
      const res = await fetch("./data/cities.json");
      if (!res.ok) throw new Error("未找到 data/cities.json，请先运行 build_graph.py");
      const manifest = await res.json();
      state.manifest = manifest;
      const sel = document.getElementById("city-select");
      sel.innerHTML = "";
      manifest.cities.forEach((c) => {
        const opt = document.createElement("option");
        opt.value = c.id;
        opt.textContent = `${c.shortName} (${c.stations}站 · ${c.graphMB}MB)`;
        sel.appendChild(opt);
      });
      const qs = new URLSearchParams(location.search).get("city");
      const saved = localStorage.getItem("w2g_city");
      const validIds = new Set(manifest.cities.map((c) => c.id));
      const initial = validIds.has(qs) ? qs : (validIds.has(saved) ? saved : manifest.defaultCity);
      sel.value = initial;
      sel.onchange = () => switchCity(sel.value);
      switchCity(initial);
    } catch (err) {
      setStatus("error", "初始化失败");
      toast(err.message || String(err), 6000);
    }
  }

  // ------------------------------------------------------------ 计算与渲染
  function activeContours() {
    const d = state.params.durationMin;
    if (!state.params.multiRing) return [d];
    const base = [15, 30, 45, 60, 75, 90].filter((m) => m <= d);
    if (!base.includes(d)) base.push(d);
    return base;
  }

  async function runCompute(fit = false) {
    if (!state.ready) return;
    const seq = ++state.computeSeq;
    state.computing = true;
    setStatus("busy", "计算中…");
    try {
      const computeMax = Math.max(state.params.durationMin, 60);
      const params = {
        ...state.params,
        maxComputeMin: computeMax,
        contours: activeContours(),
      };
      const res = await callWorker("compute", {
        lon: state.origin.lon,
        lat: state.origin.lat,
        params,
      });
      if (seq !== state.computeSeq) return;
      if (res.error) {
        toast(res.error, 4000);
        setStatus("ready", "就绪");
        return;
      }
      state.cachedMaxMin = computeMax;
      state.lastResult = res;
      if (state.colorBy === "mode") {
        lastModeData = await callWorker("modeLayer", { durationMin: state.params.durationMin });
        if (seq !== state.computeSeq) return;
      } else {
        lastModeData = null;
      }
      renderResult(res, fit);
      setStatus("ready", "就绪");
    } finally {
      state.computing = false;
    }
  }

  let sliderDebounce = null;
  async function updateDurationOnly() {
    if (!state.ready || !state.lastResult) return;
    if (state.params.durationMin > state.cachedMaxMin) {
      clearTimeout(sliderDebounce);
      sliderDebounce = setTimeout(() => runCompute(false), 180);
      return;
    }
    const res = await callWorker("contours", {
      durationMin: state.params.durationMin,
      contours: activeContours(),
    });
    if (state.colorBy === "mode") {
      lastModeData = await callWorker("modeLayer", { durationMin: state.params.durationMin });
    }
    state.lastResult = { ...state.lastResult, layers: res.layers, reachableStations: res.reachableStations };
    renderResult(state.lastResult, false);
  }

  function formatLineLabel(l) {
    return /^\d+$/.test(l) ? `${l}号线` : l;
  }

  function renderModeOverlay(data) {
    if (modeOverlay) { map.removeLayer(modeOverlay); modeOverlay = null; }
    if (!data) return;
    const canvas = document.createElement("canvas");
    canvas.width = data.width;
    canvas.height = data.height;
    const ctx = canvas.getContext("2d");
    const img = new ImageData(new Uint8ClampedArray(data.rgba), data.width, data.height);
    ctx.putImageData(img, 0, 0);
    const [[latS, lonW], [latN, lonE]] = data.bounds;
    const sw = gcjToMapLatLng(lonW, latS);
    const ne = gcjToMapLatLng(lonE, latN);
    modeOverlay = L.imageOverlay(canvas.toDataURL("image/png"), [sw, ne], { opacity: 1.0, interactive: false }).addTo(map);
  }

  function renderResult(res, fit) {
    isoGroup.clearLayers();
    stationGroup.clearLayers();
    if (modeOverlay) { map.removeLayer(modeOverlay); modeOverlay = null; }

    const maxMin = state.params.durationMin;
    const lineCfgMap = (state.cityConfig && state.cityConfig.lineConfig) || {};
    let totalHoles = 0;
    const allBounds = [];

    // 升序排列: [15, 30, 45, 60]
    const ascLayers = [...res.layers].sort((a, b) => a.minutes - b.minutes);
    const convertedLayers = ascLayers.map((layer) => {
      const multiLatLng = layer.polygons.map((poly) => {
        totalHoles += Math.max(0, poly.length - 1);
        return poly.map((ring) => ring.map(([lon, lat]) => gcjToMapLatLng(lon, lat)));
      });
      // 扁平化为所有环 (外环 + 孔洞)，用于 evenodd 精确对称差形成无混叠圆环
      const allRings = [];
      for (const poly of multiLatLng) for (const ring of poly) allRings.push(ring);
      return { layer, multiLatLng, allRings };
    });

    if (state.colorBy === "time") {
      // 互不重叠的色带填充 (evenodd 异或: 当前层 ⊕ 上一层)，内圈颜色不再被外圈叠加变脏！
      for (let i = 0; i < convertedLayers.length; i++) {
        const cur = convertedLayers[i];
        if (cur.allRings.length === 0) continue;
        const bandRings = i === 0 ? cur.allRings : cur.allRings.concat(convertedLayers[i - 1].allRings);
        const { fill } = ringColor(cur.layer.minutes);
        const bandPoly = L.polygon(bandRings, {
          fillRule: "evenodd",
          stroke: false,
          fillColor: fill,
          fillOpacity: 0.36,
          interactive: false,
        }).addTo(isoGroup);
        allBounds.push(bandPoly.getBounds());
      }
      // 顶层绘制清晰的等时边界线
      for (const cur of convertedLayers) {
        if (cur.multiLatLng.length === 0) continue;
        const { stroke } = ringColor(cur.layer.minutes);
        L.polygon(cur.multiLatLng, {
          fill: false,
          color: stroke,
          weight: cur.layer.minutes === maxMin ? 1.8 : 1.0,
          opacity: 0.85,
          interactive: false,
        }).addTo(isoGroup);
      }
    } else {
      // 按到达方式着色 (含深色方式切换分界线) + 顶层叠等时边界线
      if (lastModeData) renderModeOverlay(lastModeData);
      for (const cur of convertedLayers) {
        if (cur.multiLatLng.length === 0) continue;
        const p = L.polygon(cur.multiLatLng, {
          fill: false,
          color: cur.layer.minutes === maxMin ? "#0f172a" : "#334155",
          weight: cur.layer.minutes === maxMin ? 1.8 : 1.0,
          opacity: cur.layer.minutes === maxMin ? 0.8 : 0.55,
          dashArray: cur.layer.minutes === maxMin ? null : "4,3",
          interactive: false,
        }).addTo(isoGroup);
        allBounds.push(p.getBounds());
      }
    }

    if (state.showStations && res.reachableStations) {
      for (const st of res.reachableStations) {
        const ll = gcjToMapLatLng(st.lon, st.lat);
        const lc = lineCfgMap[st.lines[0]] || lineCfgMap._default || DEFAULT_LINE_CONFIG;
        const cm = L.circleMarker(ll, {
          radius: 3.5,
          color: "#fff",
          weight: 1,
          fillColor: lc.color || "#334155",
          fillOpacity: 0.9,
        });
        cm.bindTooltip(`<b>${st.name}</b> (${st.lines.map(formatLineLabel).join("/")}) · 约 ${st.min} 分钟`, {
          direction: "top",
          offset: [0, -4],
        });
        cm.addTo(stationGroup);
      }
    }

    const topLayer = res.layers.find((l) => l.minutes === maxMin) || res.layers[0];
    document.getElementById("compute-time").textContent =
      `计算 ${res.computeMs}ms (栅格 ${res.rasterMs}ms)`;
    document.getElementById("stat-area").textContent = topLayer ? `${topLayer.areaKm2} km²` : "0";
    document.getElementById("stat-stations").textContent = `${res.reachableStations.length} 站`;
    document.getElementById("stat-grid").textContent =
      res.gridInfo ? `${res.gridInfo.cell}m / ${totalHoles}洞` : "—";

    const mc = res.modeCounts || {};
    const total = Object.values(mc).reduce((a, b) => a + b, 0);
    const bar = document.getElementById("mode-bar");
    const leg = document.getElementById("mode-legend");
    bar.innerHTML = "";
    leg.innerHTML = "";
    if (total > 0) {
      Object.entries(mc)
        .sort((a, b) => b[1] - a[1])
        .forEach(([code, cnt]) => {
          const pct = (cnt / total) * 100;
          if (pct < 0.3) return;
          const m = MODE_META[code];
          const seg = document.createElement("div");
          seg.style.width = pct + "%";
          seg.style.background = m.color;
          seg.title = `${m.label}: ${pct.toFixed(1)}%`;
          bar.appendChild(seg);
          const item = document.createElement("span");
          item.innerHTML = `<i style="background:${m.color}"></i>${m.label} ${pct.toFixed(0)}%`;
          leg.appendChild(item);
        });
    }

    const mapLeg = document.getElementById("map-legend");
    if (res.layers.length === 0) {
      mapLeg.classList.add("hidden");
    } else if (state.colorBy === "mode") {
      mapLeg.classList.remove("hidden");
      const activeCodes = Object.entries(res.modeCounts || {})
        .filter(([, cnt]) => cnt > 0)
        .sort((a, b) => Number(a[0]) - Number(b[0]));
      mapLeg.innerHTML =
        `<div class="legend-title">最优到达方式 (≤ ${maxMin} 分钟)</div>` +
        activeCodes
          .map(([code]) => {
            const m = MODE_META[code];
            return `<div class="legend-item"><span><i class="legend-swatch" style="background:${m.color};border:1px solid ${m.color};opacity:0.75"></i>${m.label}</span></div>`;
          })
          .join("") +
        `<div class="hint" style="margin-top:4px;font-size:10px;">虚线为内圈时间边界</div>`;
    } else {
      mapLeg.classList.remove("hidden");
      const asc = [...res.layers].sort((a, b) => a.minutes - b.minutes);
      mapLeg.innerHTML =
        `<div class="legend-title">到达时间分层</div>` +
        asc
          .map((l, idx) => {
            const { fill, stroke } = ringColor(l.minutes);
            const label = idx === 0 ? `≤ ${l.minutes} 分钟` : `${asc[idx - 1].minutes}–${l.minutes} 分钟`;
            return `<div class="legend-item"><span><i class="legend-swatch" style="background:${fill};border:1px solid ${stroke};opacity:0.7"></i>${label}</span><span>${l.areaKm2} km²</span></div>`;
          })
          .join("");
    }

    if (fit && allBounds.length > 0) {
      let combined = allBounds[0];
      for (let i = 1; i < allBounds.length; i++) combined.extend(allBounds[i]);
      map.fitBounds(combined, { padding: [36, 36] });
    }
  }

  // ------------------------------------------------------------ 单点路径拆解
  async function inspectAt(lat, lng) {
    if (!state.ready || !state.lastResult) return;
    const [glon, glat] = mapLatLngToGcj(lat, lng);
    const ex = await callWorker("explain", { lon: glon, lat: glat });
    const ll = [lat, lng];
    if (!probeMarker) {
      probeMarker = L.circleMarker(ll, { radius: 6, color: "#fff", weight: 2, fillColor: "#dc2626", fillOpacity: 1 }).addTo(map);
    } else {
      probeMarker.setLatLng(ll);
    }
    if (!ex.reachable) {
      probeMarker.bindPopup(`<div class="explain-popup"><b>不可达</b><div class="explain-sub">${ex.reason}</div></div>`).openPopup();
      return;
    }
    const fmtRoad = (l) => {
      const name = l.type === "bike" ? "骑行" : "步行";
      const icon = l.type === "bike" ? "🚲" : "🚶";
      const sigTotal = l.signalJunctions + l.signalInferred + l.signalMidblock;
      const extras = [];
      if (l.pickupSec) extras.push(`找车 ${(l.pickupSec / 60).toFixed(1)}分`);
      if (l.parkSec) extras.push(`停车 ${l.parkSec}s`);
      if (sigTotal > 0) extras.push(`红绿灯 ${sigTotal}处(等${l.signalWaitSec}s)`);
      if (l.pushDistM > 0) extras.push(`推行 ${l.pushDistM}m`);
      const title = l.phase ? `${icon} ${l.phase}(${name})` : `${icon} ${name}直达`;
      const dur = ((l.durationSec + (l.pickupSec || 0) + (l.parkSec || 0)) / 60).toFixed(1);
      return `<div class="explain-leg"><b>${title}</b> · ${dur} 分<div class="explain-sub">${l.distanceM}m${extras.length ? " · " + extras.join(" · ") : ""}</div></div>`;
    };
    const fmtMetro = (l) => {
      const sub = l.legs
        .map((ml) => {
          const lineName = formatLineLabel(ml.line);
          const xfer = ml.transferSec
            ? `${ml.sameLineTransfer ? "同线换乘" : "换乘"} ${(ml.transferSec / 60).toFixed(1)}分 + `
            : "";
          return `<div><span class="line-tag" style="background:${ml.color}">${lineName}</span>${ml.from} → ${ml.to} (${ml.stops}站)
            <div class="explain-sub">${xfer}等车 ${(ml.waitSec / 60).toFixed(1)}分(间隔${(ml.headwaySec / 60).toFixed(1)}分) · 乘车 ${(ml.rideSec / 60).toFixed(1)}分</div></div>`;
        })
        .join("");
      return `<div class="explain-leg"><b>🚇 轨道交通</b><div class="explain-sub">进站 ${(l.entrySec / 60).toFixed(1)}分 · 出站 ${(l.exitSec / 60).toFixed(1)}分</div>${sub}</div>`;
    };
    const legsHtml = ex.legs.map((l) => (l.type === "metro" ? fmtMetro(l) : fmtRoad(l))).join("");
    const offHtml = ex.offRoadDistM > 15 ? `<div class="explain-sub">离路步行至目标点: ${ex.offRoadDistM}m (${(ex.offRoadSec / 60).toFixed(1)}分)</div>` : "";
    const html = `<div class="explain-popup">
      <div class="explain-head"><span class="explain-total">${ex.totalMin} 分钟</span><span class="explain-mode">${ex.modeLabel}</span></div>
      ${legsHtml}
      ${offHtml}
    </div>`;
    probeMarker.bindPopup(html, { maxWidth: 330 }).openPopup();
  }

  map.on("click", (e) => {
    if (state.inspectMode) {
      inspectAt(e.latlng.lat, e.latlng.lng);
      return;
    }
    const [glon, glat] = mapLatLngToGcj(e.latlng.lat, e.latlng.lng);
    state.origin = { name: "自定义点", lon: glon, lat: glat };
    document.querySelectorAll(".chip").forEach((c) => c.classList.remove("active"));
    updateOriginMarker();
    runCompute(false);
  });

  map.on("contextmenu", (e) => {
    inspectAt(e.latlng.lat, e.latlng.lng);
  });

  // ------------------------------------------------------------ UI 绑定
  document.getElementById("btn-inspect").onclick = (ev) => {
    state.inspectMode = !state.inspectMode;
    ev.target.classList.toggle("active", state.inspectMode);
    ev.target.textContent = state.inspectMode ? "探测中…" : "探测路径";
    map.getContainer().style.cursor = state.inspectMode ? "help" : "";
    toast(state.inspectMode ? "现在点击地图任意位置查看时间拆解" : "已切回点击设置起点模式");
  };

  const durSlider = document.getElementById("duration-slider");
  durSlider.oninput = () => {
    state.params.durationMin = Number(durSlider.value);
    document.getElementById("duration-label").textContent = `${state.params.durationMin} 分钟`;
    updateDurationOnly();
  };

  document.getElementById("multi-ring").onchange = (ev) => {
    state.params.multiRing = ev.target.checked;
    updateDurationOnly();
  };

  document.querySelectorAll(".mode-btn").forEach((b) => {
    b.onclick = () => {
      document.querySelectorAll(".mode-btn").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      state.params.mode = b.dataset.mode;
      runCompute(false);
    };
  });

  document.getElementById("period-select").onchange = (ev) => {
    state.params.period = ev.target.value;
    runCompute(false);
  };

  document.querySelectorAll("#color-by-toggle .seg-btn").forEach((btn) => {
    btn.onclick = async () => {
      document.querySelectorAll("#color-by-toggle .seg-btn").forEach((x) => x.classList.remove("active"));
      btn.classList.add("active");
      state.colorBy = btn.dataset.colorby;
      if (!state.ready || !state.lastResult) return;
      if (state.colorBy === "mode") {
        lastModeData = await callWorker("modeLayer", { durationMin: state.params.durationMin });
      }
      renderResult(state.lastResult, false);
    };
  });

  const fmtVal = (k, v) => {
    if (["bikePickupSec", "metroEntrySec", "metroExitSec", "metroTransferSec", "sameLineTransferSec"].includes(k)) {
      return `${v}s (${(v / 60).toFixed(1)}分)`;
    }
    if (k === "sigIProb") return `${Math.round(Number(v) * 100)}%`;
    if (k.endsWith("Sec")) return `${v}s`;
    if (k.endsWith("Kmh")) return `${v} km/h`;
    if (k.endsWith("M")) return `${v}m`;
    if (k === "signalBikeFactor") return `${Number(v).toFixed(1)}×`;
    if (k === "headwayWaitFactor") return Number(v).toFixed(2);
    if (k === "maxTransfers") return `${v} 次`;
    return v;
  };

  function expWait(r, g, p = 1) {
    if (r <= 0 || r + g <= 0 || p <= 0) return 0;
    return p * ((r * r) / (2 * (r + g)));
  }

  function refreshSignalExpectedLabels() {
    const p = state.params;
    const jEl = document.getElementById("exp-sigJ");
    const iEl = document.getElementById("exp-sigI");
    const mEl = document.getElementById("exp-sigM");
    if (jEl) jEl.textContent = `期望 ${expWait(p.sigJRedSec, p.sigJGreenSec, 1).toFixed(1)}s`;
    if (iEl) iEl.textContent = `期望 ${expWait(p.sigIRedSec, p.sigIGreenSec, p.sigIProb).toFixed(1)}s`;
    if (mEl) mEl.textContent = `期望 ${expWait(p.sigMRedSec, p.sigMGreenSec, 1).toFixed(1)}s`;
  }

  let paramDebounce = null;
  function scheduleCompute(delay = 160) {
    clearTimeout(paramDebounce);
    paramDebounce = setTimeout(() => runCompute(false), delay);
  }

  document.querySelectorAll("[data-param]").forEach((el) => {
    const k = el.dataset.param;
    el.oninput = () => {
      const v = Number(el.value);
      state.params[k] = v;
      const lbl = document.getElementById("val-" + k);
      if (lbl) lbl.textContent = fmtVal(k, v);
      if (k.startsWith("sig")) refreshSignalExpectedLabels();
      scheduleCompute(180);
    };
    el.onchange = () => {
      clearTimeout(paramDebounce);
      runCompute(false);
    };
  });
  refreshSignalExpectedLabels();

  document.getElementById("chk-hub-extra").onchange = (ev) => { state.params.useHubExtra = ev.target.checked; runCompute(false); };
  document.getElementById("chk-suburban").onchange = (ev) => { state.params.includeSuburban = ev.target.checked; runCompute(false); };
  document.getElementById("chk-maglev").onchange = (ev) => { state.params.includeMaglev = ev.target.checked; runCompute(false); };
  document.getElementById("grid-cell-select").onchange = (ev) => { state.params.gridCellM = Number(ev.target.value); runCompute(false); };
  function renderMaskOverlay(data) {
    if (maskOverlay) { map.removeLayer(maskOverlay); maskOverlay = null; }
    if (!data) return;
    const canvas = document.createElement("canvas");
    canvas.width = data.width;
    canvas.height = data.height;
    const ctx = canvas.getContext("2d");
    const img = new ImageData(new Uint8ClampedArray(data.rgba), data.width, data.height);
    ctx.putImageData(img, 0, 0);
    const [[latS, lonW], [latN, lonE]] = data.bounds;
    const sw = gcjToMapLatLng(lonW, latS);
    const ne = gcjToMapLatLng(lonE, latN);
    maskOverlay = L.imageOverlay(canvas.toDataURL("image/png"), [sw, ne], { opacity: 0.55, interactive: false }).addTo(map);
  }

  async function loadAndShowMaskOverlay() {
    if (!state.ready || !state.hasMask) return;
    if (!maskPreviewData) {
      maskPreviewData = await callWorker("maskPreview", { width: 1000 });
    }
    if (maskPreviewData) renderMaskOverlay(maskPreviewData);
  }

  document.getElementById("chk-use-mask").onchange = (ev) => { state.params.useTerrainMask = ev.target.checked; runCompute(false); };
  document.getElementById("chk-show-mask").onchange = (ev) => {
    if (ev.target.checked) {
      loadAndShowMaskOverlay();
    } else if (maskOverlay) {
      map.removeLayer(maskOverlay);
      maskOverlay = null;
    }
  };
  document.getElementById("chk-stations").onchange = (ev) => {
    state.showStations = ev.target.checked;
    if (state.lastResult) renderResult(state.lastResult, false);
  };

  document.getElementById("btn-reset-params").onclick = (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    const { mode, period, durationMin } = state.params;
    state.params = { ...DEFAULT_PARAMS, mode, period, durationMin };
    document.querySelectorAll("[data-param]").forEach((el) => {
      const k = el.dataset.param;
      el.value = state.params[k];
      const lbl = document.getElementById("val-" + k);
      if (lbl) lbl.textContent = fmtVal(k, state.params[k]);
    });
    document.getElementById("chk-hub-extra").checked = state.params.useHubExtra;
    document.getElementById("chk-suburban").checked = state.params.includeSuburban;
    document.getElementById("chk-maglev").checked = state.params.includeMaglev;
    document.getElementById("chk-use-mask").checked = state.params.useTerrainMask;
    document.getElementById("grid-cell-select").value = String(state.params.gridCellM);
    refreshSignalExpectedLabels();
    runCompute(false);
    toast("已恢复默认参数");
  };

  document.getElementById("basemap-select").onchange = (ev) => setBasemap(ev.target.value);
  document.getElementById("tdt-key-save").onclick = () => {
    const tk = document.getElementById("tdt-key-input").value.trim();
    localStorage.setItem("w2g_tdt_tk", tk);
    setBasemap("tdt_vec");
  };

  document.getElementById("btn-export").onclick = () => {
    if (!state.lastResult || !state.lastResult.layers.length) {
      toast("还没有可导出的等时圈");
      return;
    }
    const crs = document.getElementById("export-coord").value;
    const conv = (ll) => (crs === "WGS84" ? gcj02ToWgs84(ll[0], ll[1]) : ll);
    const originOut = crs === "WGS84" ? gcj02ToWgs84(state.origin.lon, state.origin.lat) : [state.origin.lon, state.origin.lat];
    const features = state.lastResult.layers.map((l) => ({
      type: "Feature",
      properties: {
        city: state.cityId,
        minutes: l.minutes,
        areaKm2: l.areaKm2,
        mode: state.params.mode,
        period: state.params.period,
        coordSys: crs,
        origin: originOut,
        params: state.params,
      },
      geometry: {
        type: "MultiPolygon",
        coordinates: l.polygons.map((poly) =>
          poly.map((ring) => ring.map((pt) => {
            const [x, y] = conv(pt);
            return [+x.toFixed(6), +y.toFixed(6)];
          }))
        ),
      },
    }));
    const fc = { type: "FeatureCollection", features };
    const blob = new Blob([JSON.stringify(fc)], { type: "application/geo+json;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${state.cityId}_isochrone_${state.params.mode}_${state.params.durationMin}m_${crs}.geojson`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    toast(`已导出 ${crs} 格式 GeoJSON（含孔洞）`);
  };

  // ------------------------------------------------------------ 单线站间用时表弹窗
  const metroModal = document.getElementById("metro-modal");
  const patternSelect = document.getElementById("metro-pattern-select");
  const tableBody = document.getElementById("metro-table-body");

  const SOURCE_LABELS = {
    official_fltime: "官方首末班",
    official_express: "官方大站车",
    official_multihop: "官方跨站汇总",
    official_split: "官方区间拆分",
    estimated: "距离估算",
  };

  function renderMetroPattern(idx) {
    const ms = state.metroSegments;
    if (!ms || !ms.patterns || !ms.patterns[idx]) return;
    const p = ms.patterns[idx];
    const hw = p.headway || {};
    const hasOfficial = (p.officialMatched || 0) > 0;
    const srcNote = hasOfficial
      ? ` · 官方表 ${p.officialMatched}/${p.totalSegments || p.segments.length}`
      : ` · 巡航 ${p.speedKmh} km/h · 折算 ×${p.trackFactor} · 停站 ${p.dwellSec}s`;
    document.getElementById("metro-modal-meta").textContent =
      `全程 ${(p.totalDistM / 1000).toFixed(1)} km · 约 ${p.totalMin} 分${srcNote} · 单交路间隔 高峰${(hw.peak / 60).toFixed(1)}/平峰${(hw.offpeak / 60).toFixed(1)}/周末${(hw.weekend / 60).toFixed(1)} 分`;
    tableBody.innerHTML = p.segments
      .map((s, k) => {
        const isOff = s.source && s.source.startsWith("official");
        const detail = isOff
          ? `${SOURCE_LABELS[s.source] || "官方"}（含停站）`
          : `${s.runSec}s + ${s.dwellSec}s`;
        return `<tr>
        <td>${k + 1}</td>
        <td>${s.from} → ${s.to}</td>
        <td>${s.distM} m</td>
        <td>${s.trackM} m</td>
        <td>${detail}</td>
        <td><b>${s.totalSec}s</b> (${(s.totalSec / 60).toFixed(2)}分)</td>
        <td>${s.cumMin} 分</td>
      </tr>`;
      })
      .join("");
  }

  document.getElementById("btn-metro-table").onclick = () => {
    const ms = state.metroSegments;
    if (!ms || !ms.patterns || ms.patterns.length === 0) {
      toast("当前城市暂无站间用时表数据");
      return;
    }
    const ts = ms.timetableSource;
    document.getElementById("metro-modal-title").textContent =
      ts ? `${ms.name} · 单线站间用时表（含官方时刻表 ${ts.officialSegments}/${ts.totalSegments}）` : `${ms.name} · 单线站间用时表`;
    patternSelect.innerHTML = ms.patterns
      .map((p, idx) => {
        const tag = (p.officialMatched || 0) > 0 ? " [官方]" : "";
        return `<option value="${idx}">${p.name}${tag} (${p.segments.length}区间 · 约${p.totalMin}分)</option>`;
      })
      .join("");
    patternSelect.onchange = () => renderMetroPattern(Number(patternSelect.value));
    renderMetroPattern(0);
    metroModal.classList.remove("hidden");
  };

  document.getElementById("metro-modal-close").onclick = () => metroModal.classList.add("hidden");
  document.getElementById("metro-modal-close-bg").onclick = () => metroModal.classList.add("hidden");

  document.getElementById("btn-export-metro-csv").onclick = () => {
    const ms = state.metroSegments;
    if (!ms || !ms.patterns) return;
    const rows = [["线路", "交路", "序号", "起点站", "终点站", "直线距(m)", "折算轨长(m)", "巡航速度(km/h)", "运行(s)", "停站(s)", "区间用时(s)", "累计(分)", "高峰间隔(分)", "平峰间隔(分)", "周末间隔(分)", "数据来源"]];
    for (const p of ms.patterns) {
      const hw = p.headway || {};
      p.segments.forEach((s, k) => {
        rows.push([
          p.line, p.name, k + 1, s.from, s.to, s.distM, s.trackM, p.speedKmh,
          s.runSec == null ? "" : s.runSec, s.dwellSec == null ? "" : s.dwellSec, s.totalSec, s.cumMin,
          ((hw.peak || 0) / 60).toFixed(1), ((hw.offpeak || 0) / 60).toFixed(1), ((hw.weekend || 0) / 60).toFixed(1),
          SOURCE_LABELS[s.source] || "距离估算",
        ]);
      });
    }
    const esc = (v) => `"${String(v).replace(/"/g, '""')}"`;
    const csv = "\uFEFF" + rows.map((r) => r.map(esc).join(",")).join("\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${state.cityId}_metro_segments.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    toast(`已导出 ${state.cityId}_metro_segments.csv`);
  };

  // ------------------------------------------------------------ 本地地点查询栏 (预设 + 地铁站 + 主要地标 + 经纬度)
  const PLACE_CAT_META = {
    preset: { label: "预设", prio: 0 },
    coord: { label: "坐标", prio: 0 },
    metro: { label: "地铁", prio: 1 },
    hub: { label: "枢纽", prio: 2 },
    edu: { label: "高校", prio: 3 },
    hosp: { label: "医院", prio: 4 },
    mall: { label: "商圈", prio: 5 },
    civic: { label: "地标", prio: 6 },
    park: { label: "公园", prio: 7 },
  };
  const searchInput = document.getElementById("place-search");
  const searchClear = document.getElementById("place-search-clear");
  const searchResults = document.getElementById("place-search-results");
  let searchItems = [];
  let searchActiveIdx = -1;

  function parseCoordQuery(q) {
    const m = q.match(/^\s*(-?\d+(?:\.\d+)?)\s*[,，\s]\s*(-?\d+(?:\.\d+)?)\s*$/);
    if (!m) return null;
    let a = parseFloat(m[1]), b = parseFloat(m[2]);
    if (!isFinite(a) || !isFinite(b)) return null;
    // 自动判断 lon/lat 顺序 (中国范围: lon 73..136, lat 18..54)
    if (a >= 18 && a <= 54 && b >= 73 && b <= 136) [a, b] = [b, a];
    if (a < -180 || a > 180 || b < -90 || b > 90) return null;
    return { name: `坐标 (${a.toFixed(5)}, ${b.toFixed(5)})`, lon: a, lat: b, cat: "coord", sub: "GCJ-02 直跳" };
  }

  function runPlaceSearch(rawQ) {
    const q = (rawQ || "").trim();
    searchClear.classList.toggle("hidden", q.length === 0);
    if (!q) {
      searchItems = [];
      searchActiveIdx = -1;
      searchResults.classList.add("hidden");
      return;
    }
    const coord = parseCoordQuery(q);
    if (coord) {
      searchItems = [coord];
      searchActiveIdx = 0;
      renderSearchResults();
      return;
    }
    const ql = q.toLowerCase();
    const hits = [];

    const scoreAndPush = (name, lon, lat, cat, sub) => {
      const nl = name.toLowerCase();
      const idx = nl.indexOf(ql);
      if (idx < 0) return;
      const matchRank = idx === 0 ? (nl.length === ql.length ? 0 : 1) : 2;
      const prio = (PLACE_CAT_META[cat] && PLACE_CAT_META[cat].prio) ?? 9;
      hits.push({ name, lon, lat, cat, sub, score: matchRank * 100 + prio * 10 + Math.min(9, nl.length / 6) });
    };

    const presets = (state.cityConfig && state.cityConfig.presets) || [];
    for (const p of presets) scoreAndPush(p.name, p.lon, p.lat, "preset", "快捷起点");
    for (const s of state.stations) {
      const lnTxt = s.lines && s.lines.length ? s.lines.map(formatLineLabel).join(" / ") : "轨交站";
      scoreAndPush(s.name, s.lon, s.lat, "metro", lnTxt);
    }
    for (const arr of state.places) {
      scoreAndPush(arr[0], arr[1], arr[2], arr[3], "");
    }

    hits.sort((a, b) => a.score - b.score || a.name.length - b.name.length);
    // 简单去重（同名同坐标 < 50m 只留优先级更高的）
    const dedup = [];
    for (const h of hits) {
      if (dedup.some((d) => d.name === h.name && Math.abs(d.lon - h.lon) < 0.001 && Math.abs(d.lat - h.lat) < 0.001)) continue;
      dedup.push(h);
      if (dedup.length >= 12) break;
    }
    searchItems = dedup;
    searchActiveIdx = dedup.length > 0 ? 0 : -1;
    renderSearchResults();
  }

  function renderSearchResults() {
    if (searchItems.length === 0) {
      searchResults.innerHTML = `<div class="search-empty">未找到匹配地点（可试站名、学校、医院或经纬度）</div>`;
      searchResults.classList.remove("hidden");
      return;
    }
    searchResults.innerHTML = searchItems
      .map((it, idx) => {
        const meta = PLACE_CAT_META[it.cat] || { label: "地标" };
        const subHtml = it.sub ? `<span class="search-item-sub">${it.sub}</span>` : "";
        return `<div class="search-item${idx === searchActiveIdx ? " active" : ""}" data-idx="${idx}">
          <div class="search-item-main">
            <span class="search-item-name">${it.name}</span>
            ${subHtml}
          </div>
          <span class="search-cat cat-${it.cat}">${meta.label}</span>
        </div>`;
      })
      .join("");
    searchResults.classList.remove("hidden");
    searchResults.querySelectorAll(".search-item").forEach((el) => {
      el.onmousedown = (ev) => {
        ev.preventDefault();
        selectSearchItem(Number(el.dataset.idx));
      };
    });
  }

  function selectSearchItem(idx) {
    const it = searchItems[idx];
    if (!it) return;
    document.querySelectorAll(".chip").forEach((c) => c.classList.remove("active"));
    state.origin = { name: it.name, lon: it.lon, lat: it.lat };
    searchInput.value = it.name;
    searchClear.classList.remove("hidden");
    searchResults.classList.add("hidden");
    updateOriginMarker();
    map.setView(gcjToMapLatLng(it.lon, it.lat), Math.max(map.getZoom(), 13));
    runCompute(false);
  }

  if (searchInput) {
    let sTimer = null;
    searchInput.addEventListener("input", () => {
      clearTimeout(sTimer);
      sTimer = setTimeout(() => runPlaceSearch(searchInput.value), 60);
    });
    searchInput.addEventListener("focus", () => {
      if (searchInput.value.trim()) runPlaceSearch(searchInput.value);
    });
    searchInput.addEventListener("keydown", (ev) => {
      if (ev.key === "ArrowDown" && searchItems.length) {
        ev.preventDefault();
        searchActiveIdx = (searchActiveIdx + 1) % searchItems.length;
        renderSearchResults();
      } else if (ev.key === "ArrowUp" && searchItems.length) {
        ev.preventDefault();
        searchActiveIdx = (searchActiveIdx - 1 + searchItems.length) % searchItems.length;
        renderSearchResults();
      } else if (ev.key === "Enter" && searchActiveIdx >= 0 && searchItems[searchActiveIdx]) {
        ev.preventDefault();
        selectSearchItem(searchActiveIdx);
      } else if (ev.key === "Escape") {
        searchResults.classList.add("hidden");
      }
    });
    searchClear.onclick = () => {
      searchInput.value = "";
      searchClear.classList.add("hidden");
      searchResults.classList.add("hidden");
      searchItems = [];
      searchActiveIdx = -1;
      searchInput.focus();
    };
    document.addEventListener("click", (ev) => {
      if (!ev.target.closest(".search-wrap")) {
        searchResults.classList.add("hidden");
      }
    });
  }

  document.getElementById("mobile-toggle").onclick = () => {
    document.getElementById("sidebar").classList.toggle("collapsed");
  };

  setBasemap("amap_vec");
  boot();
})();
