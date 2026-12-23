/* Marching Squares 等值线提取器 (输出带孔洞的 GeoJSON MultiPolygon 坐标，使用平面米坐标)。
 *
 * 输入:
 *   grid: Float32Array (rows * cols)，行 0 对应 y0 (南)，行递增 y 递增 (北)，值为到达时间 (秒)，不可达为 Infinity
 *   cols, rows, x0, y0, cell: 格心坐标 = (x0 + c * cell, y0 + r * cell)
 *   threshold: 等值线阈值 (秒)
 *
 * 输出:
 *   Array<Array<Array<[x, y]>>>  —— MultiPolygon 坐标数组: [polygon][ring][point]
 *   每个 polygon 的 ring[0] 为外环，ring[1..] 为孔洞环。
 */
(function (root) {
  function extractContours(grid, cols, rows, x0, y0, cell, threshold, cellMask) {
    // 周围补一圈 Infinity，保证等值线一定闭合且不碰边界
    const W = cols + 2;
    const H = rows + 2;
    const val = (c, r) => {
      if (c <= 0 || r <= 0 || c > cols || r > rows) return Infinity;
      return grid[(r - 1) * cols + (c - 1)];
    };
    const mval = (c, r) => {
      if (!cellMask || c <= 0 || r <= 0 || c > cols || r > rows) return 0;
      return cellMask[(r - 1) * cols + (c - 1)];
    };

    const vx = [];
    const vy = [];
    const edgeVert = new Map();

    // 边标识: 水平边 (c, r) 连接 (c, r)-(c+1, r)；垂直边 (c, r) 连接 (c, r)-(c, r+1)
    function interpEdge(isHoriz, c, r, v1, v2, m1, m2) {
      const key = (isHoriz ? 0 : 1) + r * 2 + c * 2 * (H + 2);
      const hit = edgeVert.get(key);
      if (hit !== undefined) return hit;
      let t = 0.5;
      if (isFinite(v1) && isFinite(v2)) {
        const d = v2 - v1;
        t = Math.abs(d) > 1e-6 ? (threshold - v1) / d : 0.5;
      } else if (isFinite(v1)) {
        // 若另一侧是水域/飞行区掩膜 (m2===1)，紧贴陆地边缘收口，避免边界外溢进水里
        t = m2 === 1 ? 0.15 : 0.5;
      } else if (isFinite(v2)) {
        t = m1 === 1 ? 0.85 : 0.5;
      }
      if (t < 0.01) t = 0.01;
      if (t > 0.99) t = 0.99;
      const px = isHoriz ? x0 + (c - 1 + t) * cell : x0 + (c - 1) * cell;
      const py = isHoriz ? y0 + (r - 1) * cell : y0 + (r - 1 + t) * cell;
      const id = vx.length;
      vx.push(px);
      vy.push(py);
      edgeVert.set(key, id);
      return id;
    }

    // 邻接表: 有向边，保持"可达区域"在左侧 (CCW 为外环，CW 为孔洞)
    // 每个 cell 左下角 (c,r) -> bl=0, br=1, tr=2, tl=3
    // 边: B(bottom) = (h, c, r), R(right) = (v, c+1, r), T(top) = (h, c, r+1), L(left) = (v, c, r)
    const next = new Map();
    const multi = new Map();

    function addSeg(a, b) {
      if (a === b) return;
      if (!next.has(a)) {
        next.set(a, b);
      } else {
        let arr = multi.get(a);
        if (!arr) {
          arr = [];
          multi.set(a, arr);
        }
        arr.push(b);
      }
    }

    // 按 case 输出有向线段，使 inside (val <= threshold) 位于线段左侧 (标准数学 y 向上坐标系)
    for (let r = 0; r < H - 1; r++) {
      for (let c = 0; c < W - 1; c++) {
        const vbl = val(c, r);
        const vbr = val(c + 1, r);
        const vtr = val(c + 1, r + 1);
        const vtl = val(c, r + 1);
        const b0 = vbl <= threshold ? 1 : 0;
        const b1 = vbr <= threshold ? 2 : 0;
        const b2 = vtr <= threshold ? 4 : 0;
        const b3 = vtl <= threshold ? 8 : 0;
        const mask = b0 | b1 | b2 | b3;
        if (mask === 0 || mask === 15) continue;

        const B = () => interpEdge(true, c, r, vbl, vbr, mval(c, r), mval(c + 1, r));
        const R = () => interpEdge(false, c + 1, r, vbr, vtr, mval(c + 1, r), mval(c + 1, r + 1));
        const T = () => interpEdge(true, c, r + 1, vtl, vtr, mval(c, r + 1), mval(c + 1, r + 1));
        const L = () => interpEdge(false, c, r, vbl, vtl, mval(c, r), mval(c, r + 1));

        switch (mask) {
          case 1: addSeg(B(), L()); break;             // bl inside -> left of B->L is bl
          case 2: addSeg(R(), B()); break;             // br inside -> left of R->B is br
          case 3: addSeg(R(), L()); break;             // bottom inside
          case 4: addSeg(T(), R()); break;             // tr inside
          case 5: {                                    // bl & tr inside (saddle)
            const avg = (isFinite(vbl) && isFinite(vbr) && isFinite(vtr) && isFinite(vtl))
              ? (vbl + vbr + vtr + vtl) * 0.25 : Infinity;
            if (avg <= threshold) {
              addSeg(T(), L()); addSeg(B(), R());
            } else {
              addSeg(B(), L()); addSeg(T(), R());
            }
            break;
          }
          case 6: addSeg(T(), B()); break;             // right inside
          case 7: addSeg(T(), L()); break;             // tl outside
          case 8: addSeg(L(), T()); break;             // tl inside
          case 9: addSeg(B(), T()); break;             // left inside
          case 10: {                                   // br & tl inside (saddle)
            const avg = (isFinite(vbl) && isFinite(vbr) && isFinite(vtr) && isFinite(vtl))
              ? (vbl + vbr + vtr + vtl) * 0.25 : Infinity;
            if (avg <= threshold) {
              addSeg(R(), T()); addSeg(L(), B());
            } else {
              addSeg(R(), B()); addSeg(L(), T());
            }
            break;
          }
          case 11: addSeg(R(), T()); break;            // tr outside
          case 12: addSeg(L(), R()); break;            // top inside
          case 13: addSeg(B(), R()); break;            // br outside
          case 14: addSeg(L(), B()); break;            // bl outside
        }
      }
    }

    // 缝合闭合环
    const rings = [];
    const takeNext = (u) => {
      const m = multi.get(u);
      if (m && m.length > 0) return m.pop();
      const v = next.get(u);
      if (v !== undefined) {
        next.delete(u);
        return v;
      }
      return undefined;
    };

    const starts = Array.from(next.keys());
    for (const s of starts) {
      while (next.has(s) || (multi.get(s) && multi.get(s).length > 0)) {
        const cur0 = takeNext(s);
        if (cur0 === undefined) break;
        const pts = [[vx[s], vy[s]]];
        let cur = cur0;
        let guard = 0;
        while (cur !== s && cur !== undefined && guard++ < 200000) {
          pts.push([vx[cur], vy[cur]]);
          cur = takeNext(cur);
        }
        if (cur === s && pts.length >= 3) {
          pts.push([vx[s], vy[s]]);
          rings.push(pts);
        }
      }
    }

    // 计算带符号面积、包围盒，分离外环 (area > 0) 与孔洞 (area < 0)
    // 过滤栅格噪声碎点：外环 < 0.02 km² (~5-6格@60m)、孔洞 < 0.015 km² (~4格@60m)
    // (地铁远郊单站可达圈约 π*220² ≈ 0.15 km²，不会被误删)
    const outers = [];
    const holes = [];
    const minOuterArea = Math.max(cell * cell * 0.5, 20000);
    const minHoleArea = Math.max(cell * cell * 0.5, 15000);
    for (const ring of rings) {
      let area = 0;
      let minx = Infinity, miny = Infinity, maxx = -Infinity, maxy = -Infinity;
      for (let i = 0; i < ring.length - 1; i++) {
        const [ax, ay] = ring[i];
        const [bx, by] = ring[i + 1];
        area += ax * by - bx * ay;
        if (ax < minx) minx = ax;
        if (ax > maxx) maxx = ax;
        if (ay < miny) miny = ay;
        if (ay > maxy) maxy = ay;
      }
      area *= 0.5;
      if (area > 0) {
        if (area < minOuterArea) continue;
        outers.push({ ring: simplifyRing(ring, cell * 0.03), area, minx, miny, maxx, maxy, holes: [] });
      } else {
        if (Math.abs(area) < minHoleArea) continue;
        holes.push({ ring: simplifyRing(ring, cell * 0.03), area, minx, miny, maxx, maxy, holes: [] });
      }
    }

    // 外环按面积从小到大排序，为每个孔洞找最小的包含外环
    outers.sort((a, b) => a.area - b.area);
    for (const h of holes) {
      const [px, py] = h.ring[0];
      for (const o of outers) {
        if (Math.abs(h.area) >= o.area) continue;
        if (px < o.minx || px > o.maxx || py < o.miny || py > o.maxy) continue;
        if (pointInRing(px, py, o.ring)) {
          o.holes.push(h.ring);
          break;
        }
      }
    }

    // 按面积从大到小输出 MultiPolygon
    outers.sort((a, b) => b.area - a.area);
    return outers.map((o) => [o.ring, ...o.holes]);
  }

  function pointInRing(px, py, ring) {
    let inside = false;
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const xi = ring[i][0], yi = ring[i][1];
      const xj = ring[j][0], yj = ring[j][1];
      if ((yi > py) !== (yj > py) && px < ((xj - xi) * (py - yi)) / (yj - yi + 1e-18) + xi) {
        inside = !inside;
      }
    }
    return inside;
  }

  function simplifyRing(ring, tol) {
    if (ring.length <= 5) return ring;
    const tol2 = tol * tol;
    const keep = [ring[0]];
    for (let i = 1; i < ring.length - 1; i++) {
      const a = keep[keep.length - 1];
      const b = ring[i];
      const c = ring[i + 1];
      const dx = c[0] - a[0], dy = c[1] - a[1];
      const len2 = dx * dx + dy * dy;
      let d2;
      if (len2 < 1e-12) {
        d2 = (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2;
      } else {
        const cross = (b[0] - a[0]) * dy - (b[1] - a[1]) * dx;
        d2 = (cross * cross) / len2;
      }
      if (d2 > tol2) keep.push(b);
    }
    keep.push(ring[0]);
    return keep.length >= 4 ? keep : ring;
  }

  const api = { extractContours };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.W2GContours = api;
  }
})(typeof self !== "undefined" ? self : globalThis);
