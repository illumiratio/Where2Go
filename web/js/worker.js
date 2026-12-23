/* Web Worker: 按城市按需加载路网与轨交配置，并在后台线程执行多模式等时圈计算 */
importScripts("./coords.js?v=20261223b", "./metro_config.js?v=20261223b", "./marching_squares.js?v=20261223b", "./engine.js?v=20261223b");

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
      const [gRes, mRes, cRes, sRes] = await Promise.all([
        fetch(`${base}/graph.bin`),
        fetch(`${base}/metro.json`),
        fetch(`${base}/config.json`),
        fetch(`${base}/metro_segments.json`).catch(() => null),
      ]);
      if (!gRes.ok || !mRes.ok || !cRes.ok) {
        throw new Error(`加载城市数据失败 (${cityId})，请确认已运行 build_graph.py`);
      }
      const [gBuf, metro, cityConfig, metroSegments] = await Promise.all([
        gRes.arrayBuffer(),
        mRes.json(),
        cRes.json(),
        sRes && sRes.ok ? sRes.json() : Promise.resolve(null),
      ]);
      self.postMessage({ type: "status", message: `正在构建 ${cityConfig.shortName || cityLabel} 索引...` });
      engine = new W2GEngine.IsochroneEngine(gBuf, metro, cityConfig, metroSegments);
      currentCityId = cityId;
      self.postMessage({
        id,
        type: "ready",
        cityId,
        config: cityConfig,
        metroSegments,
        stats: {
          nodes: engine.graph.N,
          edges: engine.graph.M,
          stations: metro.stations.length,
          patterns: metro.patterns.length,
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
    }
  } catch (err) {
    self.postMessage({ id, type: "error", error: err && err.message ? err.message : String(err) });
  }
};
