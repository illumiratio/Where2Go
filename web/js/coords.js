/* 坐标转换工具：WGS84 <-> GCJ-02 <-> 工程平面米坐标 (以 LON0, LAT0 为原点) */
(function (root) {
  const PI = Math.PI;
  const A = 6378245.0;
  const EE = 0.00669342162296594323;
  const R_EARTH = 6378137.0;

  function tlat(x, y) {
    let r = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * Math.sqrt(Math.abs(x));
    r += ((20.0 * Math.sin(6.0 * x * PI) + 20.0 * Math.sin(2.0 * x * PI)) * 2.0) / 3.0;
    r += ((20.0 * Math.sin(y * PI) + 40.0 * Math.sin((y / 3.0) * PI)) * 2.0) / 3.0;
    r += ((160.0 * Math.sin((y / 12.0) * PI) + 320.0 * Math.sin((y * PI) / 30.0)) * 2.0) / 3.0;
    return r;
  }

  function tlng(x, y) {
    let r = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * Math.sqrt(Math.abs(x));
    r += ((20.0 * Math.sin(6.0 * x * PI) + 20.0 * Math.sin(2.0 * x * PI)) * 2.0) / 3.0;
    r += ((20.0 * Math.sin(x * PI) + 40.0 * Math.sin((x / 3.0) * PI)) * 2.0) / 3.0;
    r += ((150.0 * Math.sin((x / 12.0) * PI) + 300.0 * Math.sin((x / 30.0) * PI)) * 2.0) / 3.0;
    return r;
  }

  function delta(lon, lat) {
    const dlat = tlat(lon - 105.0, lat - 35.0);
    const dlng = tlng(lon - 105.0, lat - 35.0);
    const rad = (lat / 180.0) * PI;
    let magic = Math.sin(rad);
    magic = 1 - EE * magic * magic;
    const sm = Math.sqrt(magic);
    return [
      (dlng * 180.0) / ((A / sm) * Math.cos(rad) * PI),
      (dlat * 180.0) / (((A * (1 - EE)) / (magic * sm)) * PI),
    ];
  }

  function wgs84ToGcj02(lon, lat) {
    const [dl, da] = delta(lon, lat);
    return [lon + dl, lat + da];
  }

  function gcj02ToWgs84(lon, lat) {
    // 一次迭代可将误差压到 < 0.01 m
    let wl = lon, wa = lat;
    for (let i = 0; i < 2; i++) {
      const [gl, ga] = wgs84ToGcj02(wl, wa);
      wl += lon - gl;
      wa += lat - ga;
    }
    return [wl, wa];
  }

  function makeProjector(lon0, lat0) {
    const k0 = Math.cos((lat0 * PI) / 180.0);
    const merc0 = Math.log(Math.tan(PI / 4.0 + (lat0 * PI) / 360.0));
    const scale = R_EARTH * k0;
    return {
      lon0,
      lat0,
      project(lonGcj, latGcj) {
        const x = scale * (((lonGcj - lon0) * PI) / 180.0);
        const y = scale * (Math.log(Math.tan(PI / 4.0 + (latGcj * PI) / 360.0)) - merc0);
        return [x, y];
      },
      unproject(x, y) {
        const lon = lon0 + (x / scale) * (180.0 / PI);
        const lat = (2.0 * Math.atan(Math.exp(merc0 + y / scale)) - PI / 2.0) * (180.0 / PI);
        return [lon, lat];
      },
    };
  }

  const api = { wgs84ToGcj02, gcj02ToWgs84, makeProjector };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.W2GCoords = api;
  }
})(typeof self !== "undefined" ? self : globalThis);
