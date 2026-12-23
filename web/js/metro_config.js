/* 全局默认算法参数 (与具体城市解耦)。
 * 各城市的线路发车间隔、巡航速度、停站、特殊换乘枢纽加时与默认起点均存储在:
 *   web/data/cities/<city_id>/config.json
 */
(function (root) {
  const PERIOD_LABELS = {
    peak: "工作日高峰 (7:00-9:30 / 17:00-19:30)",
    offpeak: "工作日平峰",
    weekend: "双休日 / 节假日",
  };

  const DEFAULT_PARAMS = {
    period: "peak",
    mode: "smart",         // walk | bike | walk-metro-walk | bike-metro-walk | walk-metro-bike | bike-metro-bike | smart
    durationMin: 45,       // 当前显示时长 (分钟)
    maxComputeMin: 60,     // 一次计算上限 (至少 >= durationMin)
    contours: [15, 30, 45, 60],
    multiRing: true,
    // 步行 & 骑行速度
    walkSpeedKmh: 4.5,
    bikeSpeedKmh: 13.5,
    bikePushSpeedKmh: 3.8,
    stepsFactor: 1.35,
    // 共享单车
    bikePickupSec: 90,     // 查找与扫码取车等待时间 (1~2 分钟)
    bikeParkSec: 20,       // 地铁口停放共享单车时间
    // 过马路红绿灯加权平均等待
    signalJunctionSec: 20, // 已标注信号灯路口平均等待 (秒)
    signalInferredSec: 12, // 推断主干交叉口加权平均等待 (秒)
    signalMidblockSec: 10, // 路段信号人行横道平均等待 (秒)
    signalBikeFactor: 0.9, // 骑行遭遇信号灯等待系数
    // 地铁参数
    metroEntrySec: 180,    // 进站 (安检 + 闸机 + 步行至站台)
    metroExitSec: 150,     // 出站 (站台至出站口 + 出闸)
    metroTransferSec: 210, // 基础站内换乘步行时间
    useHubExtra: true,     // 是否叠加长通道/出站换乘站额外时间
    headwayWaitFactor: 0.5,// 平均候车 = 发车间隔 × 系数 (0.5 为随机到达期望值，调至 0.75~1.0 偏保守)
    trackFactor: 1.08,     // 直线距→实际轨道长度折算系数
    maxTransfers: 4,       // 最大换乘次数
    includeSuburban: true, // 是否包含市域线 / 机场线
    includeMaglev: false,  // 是否包含磁浮线 (默认关闭)
    // 栅格化
    gridCellM: 120,        // 栅格边长 (米)
    offRoadRadiusM: 220,   // 离开道路后的外扩半径 (米)
    offRoadSpeedKmh: 4.0,  // 离路步行速度 (穿透小区/地块折减)
    edgeSampleStepM: 80,   // 沿路网边插值采样步长
  };

  const DEFAULT_LINE_CONFIG = {
    headway: { peak: 240, offpeak: 420, weekend: 450 },
    speedKmh: 46,
    dwellSec: 30,
    color: "#64748b",
  };

  const api = {
    PERIOD_LABELS,
    DEFAULT_PARAMS,
    DEFAULT_LINE_CONFIG,
  };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.W2GMetroConfig = api;
  }
})(typeof self !== "undefined" ? self : globalThis);
