/* Web Worker: 在后台线程加载上海路网并执行多模式等时圈计算 */
importScripts("./coords.js", "./metro_config.js", "./marching_squares.js", "./engine.js");

let engine = null;

self.onmessage = async (ev) => {
  const { id, type, payload } = ev.data || {};
  try {
    if (type === "init") {
      self.postMessage({ type: "status", message: "正在下载上海路网 (11.7 MB)..." });
      const [gRes, mRes] = await Promise.all([
        fetch("../data/graph.bin"),
        fetch("../data/metro.json"),
      ]);
      if (!gRes.ok || !mRes.ok) throw new Error("数据加载失败，请确认本地服务已启动");
      const [gBuf, metro] = await Promise.all([gRes.arrayBuffer(), mRes.json()]);
      self.postMessage({ type: "status", message: "正在构建空间索引..." });
      engine = new W2GEngine.IsochroneEngine(gBuf, metro);
      self.postMessage({
        id,
        type: "ready",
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
      self.postMessage({ id, type: "result", data: res });
    } else if (type === "contours") {
      const res = engine.extractAllContours(payload.durationMin, payload.contours);
      self.postMessage({ id, type: "contours", data: res });
    } else if (type === "explain") {
      const res = engine.explainPoint(payload.lon, payload.lat);
      self.postMessage({ id, type: "explain", data: res });
    }
  } catch (err) {
    self.postMessage({ id, type: "error", error: err && err.message ? err.message : String(err) });
  }
};
