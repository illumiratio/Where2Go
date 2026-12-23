/* Web Worker: 按城市按需加载路网与轨交配置，并在后台线程执行多模式等时圈计算 */
importScripts("./coords.js?v=20261224b", "./metro_config.js?v=20261224b", "./marching_squares.js?v=20261224b", "./engine.js?v=20261224b");

let engine = null;
let currentCityId = null;

self.onmessage = async (ev) => {
  const { id, type, payload } = ev.data || {};
  try {
    if (type === "init" || type === "loadCity") {
      const cityId = (payload && payload.cityId) || "shanghai";
      const cityLabel = (payload && payload.label) || cityId;
      self.postMessage({ type: "status", message: `正在下载 ${cityLabel} 路网...` });
      const base = `../data/cities/${encodeURIComponent(cityId)}`;
      const [gRes, mRes, cRes, sRes, mkRes, pRes] = await Promise.all([
        fetch(`${base}/graph.bin`),
        fetch(`${base}/metro.json`),
        fetch(`${base}/config.json`),
        fetch(`${base}/metro_segments.json`).catch(() => null),
        fetch(`${base}/mask.bin`).catch(() => null),
        fetch(`${base}/places.json`).catch(() => null),
      ]);
      if (!gRes.ok || !mRes.ok || !cRes.ok) {
        throw new Error(`加载城市数据失败 (${cityId})，请确认已运行 build_graph.py`);
      }
      const [gBuf, metro, cityConfig, metroSegments, maskBuf, placesJson] = await Promise.all([
        gRes.arrayBuffer(),
        mRes.json(),
        cRes.json(),
        sRes && sRes.ok ? sRes.json() : Promise.resolve(null),
        mkRes && mkRes.ok ? mkRes.arrayBuffer() : Promise.resolve(null),
        pRes && pRes.ok ? pRes.json() : Promise.resolve(null),
      ]);
      self.postMessage({ type: "status", message: `正在构建 ${cityConfig.shortName || cityLabel} 索引...` });
      engine = new W2GEngine.IsochroneEngine(gBuf, metro, cityConfig, metroSegments, maskBuf);
      currentCityId = cityId;
      const proj = engine.graph.projector;
      const stationsIndex = (metro.stations || []).map((st) => {
        const [lon, lat] = proj.unproject(st.x, st.y);
        return { name: st.name, lon: +lon.toFixed(5), lat: +lat.toFixed(5), lines: st.lines || [] };
      });
      self.postMessage({
        id,
        type: "ready",
        cityId,
        config: cityConfig,
        metroSegments,
        stations: stationsIndex,
        places: (placesJson && placesJson.places) || [],
        hasMask: !!engine.mask,
        stats: {
          nodes: engine.graph.N,
          edges: engine.graph.M,
          stations: metro.stations.length,
          patterns: metro.patterns.length,
          places: placesJson && placesJson.places ? placesJson.places.length : 0,
        },
      });
      return;
    }

    if (!engine) throw new Error("引擎尚未就绪");

    if (type === "compute") {
      const res = engine.compute(payload.lon, payload.lat, payload.params);
      self.postMessage({ id, type: "result", data: res, cityId: currentCityId });
    } else if (type === "contours") {
      const res = engine.extractAllContours(payload.durationMin, payload.contours);
      self.postMessage({ id, type: "contours", data: res, cityId: currentCityId });
    } else if (type === "explain") {
      const res = engine.explainPoint(payload.lon, payload.lat);
      self.postMessage({ id, type: "explain", data: res, cityId: currentCityId });
    } else if (type === "maskPreview") {
      const res = engine.buildMaskPreview((payload && payload.width) || 1000);
      if (res) {
        self.postMessage({ id, type: "maskPreview", data: res, cityId: currentCityId }, [res.rgba]);
      } else {
        self.postMessage({ id, type: "maskPreview", data: null, cityId: currentCityId });
      }
    } else if (type === "modeLayer") {
      const res = engine.buildModeLayer(payload.durationMin);
      if (res) {
        self.postMessage({ id, type: "modeLayer", data: res, cityId: currentCityId }, [res.rgba]);
      } else {
        self.postMessage({ id, type: "modeLayer", data: null, cityId: currentCityId });
      }
    }
  } catch (err) {
    self.postMessage({ id, type: "error", error: err && err.message ? err.message : String(err) });
  }
};
