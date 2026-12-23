/* Where2Go 前端交互控制 */
(function () {
  const { DEFAULT_PARAMS, PRESET_ORIGINS, LINE_CONFIG } = window.W2GMetroConfig;
  const { gcj02ToWgs84, wgs84ToGcj02 } = window.W2GCoords;

  const MODE_META = {
    0: { label: "纯步行", color: "#2563eb" },
    1: { label: "纯骑行", color: "#059669" },
    2: { label: "步→地铁→步", color: "#7c3aed" },
    3: { label: "骑→地铁→步", color: "#d97706" },
    4: { label: "步→地铁→骑", color: "#db2777" },
    5: { label: "骑→地铁→骑", color: "#dc2626" },
  };

  // 等时圈分级配色 (小圈醒目暖色 -> 大圈冷色)
  function ringColor(minutes, maxMin) {
    const r = Math.min(1, minutes / Math.max(15, maxMin));
    if (minutes <= 15) return { fill: "#ef4444", stroke: "#b91c1c" };
    if (minutes <= 30) return { fill: "#f59e0b", stroke: "#b45309" };
    if (minutes <= 45) return { fill: "#10b981", stroke: "#047857" };
    if (minutes <= 60) return { fill: "#3b82f6", stroke: "#1d4ed8" };
    if (minutes <= 75) return { fill: "#6366f1", stroke: "#4338ca" };
    return { fill: "#8b5cf6", stroke: "#6d28d9" };
  }

  // 全局状态 (起点内部统一存 GCJ-02，与路网/地铁/高德一致)
  let state = {
    origin: { ...PRESET_ORIGINS[0] },
    params: { ...DEFAULT_PARAMS },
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
    center: [state.origin.lat, state.origin.lon],
    zoom: 12,
    zoomControl: false,
  });
  L.control.zoom({ position: "topright" }).addTo(map);
  L.control.scale({ imperial: false, position: "bottomright" }).addTo(map);

  const isoGroup = L.layerGroup().addTo(map);
  const stationGroup = L.layerGroup().addTo(map);
  let tileLayer = null;
  let originMarker = null;
  let probeMarker = null;

  // 当前底图是否为 WGS84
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
    const mapEl = document.getElementById("map");
    mapEl.classList.toggle("amap-gray", name === "amap_gray");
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

    // 切换坐标系时重绘等时圈、起点与站点
    if (prevWgs !== isWgsBasemap() || state.lastResult) {
      updateOriginMarker();
      if (state.lastResult) renderResult(state.lastResult, false);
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

  // ------------------------------------------------------------ Toast / Status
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
  const worker = new Worker("./js/worker.js");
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
      setStatus("ready", "就绪");
      toast(`已加载 ${(msg.stats.nodes / 10000).toFixed(1)}万路口 · ${msg.stats.stations}座地铁站`, 2800);
      runCompute(true);
      if (p) { pending.delete(msg.id); p.resolve(msg.stats); }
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

  worker.postMessage({ id: 0, type: "init" });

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
    const mySeq = ++state.computeSeq;
    state.computing = true;
    setStatus("busy", "计算中…");
    document.getElementById("btn-apply").disabled = true;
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
      if (res.error) {
        toast(res.error, 4000);
        setStatus("ready", "就绪");
        return;
      }
      state.cachedMaxMin = computeMax;
      state.lastResult = res;
      renderResult(res, fit);
      setStatus("ready", "就绪");
    } finally {
      state.computing = false;
      document.getElementById("btn-apply").disabled = false;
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
    state.lastResult = { ...state.lastResult, layers: res.layers, reachableStations: res.reachableStations };
    renderResult(state.lastResult, false);
  }

  function renderResult(res, fit) {
    isoGroup.clearLayers();
    stationGroup.clearLayers();

    const maxMin = state.params.durationMin;
    let totalHoles = 0;
    const allBounds = [];

    for (const layer of res.layers) {
      const { fill, stroke } = ringColor(layer.minutes, maxMin);
      const multiLatLng = layer.polygons.map((poly) => {
        totalHoles += Math.max(0, poly.length - 1);
        return poly.map((ring) => ring.map(([lon, lat]) => gcjToMapLatLng(lon, lat)));
      });
      if (multiLatLng.length === 0) continue;
      const lyr = L.polygon(multiLatLng, {
        color: stroke,
        weight: layer.minutes === maxMin ? 1.8 : 1.1,
        opacity: 0.85,
        fillColor: fill,
        fillOpacity: layer.minutes === maxMin ? 0.2 : 0.24,
        interactive: false,
      }).addTo(isoGroup);
      allBounds.push(lyr.getBounds());
    }

    // 地铁站覆盖层
    if (state.showStations && res.reachableStations) {
      for (const st of res.reachableStations) {
        const ll = gcjToMapLatLng(st.lon, st.lat);
        const col = (LINE_CONFIG[st.lines[0]] && LINE_CONFIG[st.lines[0]].color) || "#334155";
        const cm = L.circleMarker(ll, {
          radius: 3.5,
          color: "#fff",
          weight: 1,
          fillColor: col,
          fillOpacity: 0.9,
        });
        cm.bindTooltip(`<b>${st.name}</b> (${st.lines.map((l) => l.length <= 2 ? l + "号线" : l).join("/")}) · 约 ${st.min} 分钟`, {
          direction: "top",
          offset: [0, -4],
        });
        cm.addTo(stationGroup);
      }
    }

    // 更新摘要卡
    const topLayer = res.layers.find((l) => l.minutes === maxMin) || res.layers[0];
    document.getElementById("compute-time").textContent =
      `计算 ${res.computeMs}ms (栅格 ${res.rasterMs}ms)`;
    document.getElementById("stat-area").textContent = topLayer ? `${topLayer.areaKm2} km²` : "0";
    document.getElementById("stat-stations").textContent = `${res.reachableStations.length} 站`;
    document.getElementById("stat-grid").textContent =
      res.gridInfo ? `${res.gridInfo.cell}m / ${totalHoles}洞` : "—";

    // 最优模式占比条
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

    // 更新右下角图例
    const mapLeg = document.getElementById("map-legend");
    if (res.layers.length === 0) {
      mapLeg.classList.add("hidden");
    } else {
      mapLeg.classList.remove("hidden");
      const asc = [...res.layers].sort((a, b) => a.minutes - b.minutes);
      mapLeg.innerHTML =
        `<div class="legend-title">到达时间边界</div>` +
        asc
          .map((l) => {
            const { fill, stroke } = ringColor(l.minutes, maxMin);
            return `<div class="legend-item"><span><i class="legend-swatch" style="background:${fill};border:1px solid ${stroke};opacity:0.75"></i>≤ ${l.minutes} 分钟</span><span>${l.areaKm2} km²</span></div>`;
          })
          .join("");
    }

    if (fit && allBounds.length > 0) {
      let combined = allBounds[0];
      for (let i = 1; i < allBounds.length; i++) combined.extend(allBounds[i]);
      map.fitBounds(combined, { padding: [36, 36] });
    }
  }

  // ------------------------------------------------------------ 单点路径时间拆解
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
          const lineName = ml.line.length <= 2 ? ml.line + "号线" : ml.line;
          const xfer = ml.transferSec ? `换乘 ${(ml.transferSec / 60).toFixed(1)}分 + ` : "";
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
  // 预设起点
  const chipsEl = document.getElementById("preset-chips");
  PRESET_ORIGINS.forEach((p, idx) => {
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

  // 探测路径开关
  document.getElementById("btn-inspect").onclick = (ev) => {
    state.inspectMode = !state.inspectMode;
    ev.target.classList.toggle("active", state.inspectMode);
    ev.target.textContent = state.inspectMode ? "探测中…" : "探测路径";
    map.getContainer().style.cursor = state.inspectMode ? "help" : "";
    toast(state.inspectMode ? "现在点击地图任意位置查看时间拆解" : "已切回点击设置起点模式");
  };

  // 时长滑块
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

  // 模式按钮
  document.querySelectorAll(".mode-btn").forEach((b) => {
    b.onclick = () => {
      document.querySelectorAll(".mode-btn").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      state.params.mode = b.dataset.mode;
      runCompute(false);
    };
  });

  // 时段
  document.getElementById("period-select").onchange = (ev) => {
    state.params.period = ev.target.value;
    runCompute(false);
  };

  // 参数滑块数值显示
  const fmtVal = (k, v) => {
    if (["bikePickupSec", "metroEntrySec", "metroExitSec", "metroTransferSec"].includes(k)) {
      return `${v}s (${(v / 60).toFixed(1)}分)`;
    }
    if (k.endsWith("Sec")) return `${v}s`;
    if (k.endsWith("Kmh")) return `${v} km/h`;
    if (k.endsWith("M")) return `${v}m`;
    if (k === "signalBikeFactor") return `${Number(v).toFixed(1)}×`;
    if (k === "headwayWaitFactor") return Number(v).toFixed(2);
    if (k === "maxTransfers") return `${v} 次`;
    return v;
  };

  document.querySelectorAll("[data-param]").forEach((el) => {
    const k = el.dataset.param;
    el.oninput = () => {
      const v = Number(el.value);
      state.params[k] = v;
      const lbl = document.getElementById("val-" + k);
      if (lbl) lbl.textContent = fmtVal(k, v);
    };
  });

  document.getElementById("chk-hub-extra").onchange = (ev) => { state.params.useHubExtra = ev.target.checked; };
  document.getElementById("chk-suburban").onchange = (ev) => { state.params.includeSuburban = ev.target.checked; };
  document.getElementById("chk-maglev").onchange = (ev) => { state.params.includeMaglev = ev.target.checked; };
  document.getElementById("grid-cell-select").onchange = (ev) => { state.params.gridCellM = Number(ev.target.value); };
  document.getElementById("chk-stations").onchange = (ev) => {
    state.showStations = ev.target.checked;
    if (state.lastResult) renderResult(state.lastResult, false);
  };

  document.getElementById("btn-apply").onclick = () => runCompute(false);

  document.getElementById("btn-reset-params").onclick = (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    const keepMode = state.params.mode;
    const keepPeriod = state.params.period;
    const keepDur = state.params.durationMin;
    state.params = { ...DEFAULT_PARAMS, mode: keepMode, period: keepPeriod, durationMin: keepDur };
    document.querySelectorAll("[data-param]").forEach((el) => {
      const k = el.dataset.param;
      el.value = state.params[k];
      const lbl = document.getElementById("val-" + k);
      if (lbl) lbl.textContent = fmtVal(k, state.params[k]);
    });
    document.getElementById("chk-hub-extra").checked = state.params.useHubExtra;
    document.getElementById("chk-suburban").checked = state.params.includeSuburban;
    document.getElementById("chk-maglev").checked = state.params.includeMaglev;
    document.getElementById("grid-cell-select").value = String(state.params.gridCellM);
    runCompute(false);
    toast("已恢复默认参数");
  };

  // 底图切换
  document.getElementById("basemap-select").onchange = (ev) => setBasemap(ev.target.value);
  document.getElementById("tdt-key-save").onclick = () => {
    const tk = document.getElementById("tdt-key-input").value.trim();
    localStorage.setItem("w2g_tdt_tk", tk);
    setBasemap("tdt_vec");
  };

  // 导出 GeoJSON (完整保留孔洞 MultiPolygon，无需重新请求接口)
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
    a.download = `shanghai_isochrone_${state.params.mode}_${state.params.durationMin}m_${crs}.geojson`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    toast(`已导出 ${crs} 格式 GeoJSON（含孔洞）`);
  };

  // 移动端折叠
  document.getElementById("mobile-toggle").onclick = () => {
    document.getElementById("sidebar").classList.toggle("collapsed");
  };

  // 初始启动
  setBasemap("amap_vec");
  updateOriginMarker();
})();
