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
    // 骑行
    bikePickupSec: 90,     // 查找与取车等待时间 (1~2 分钟，自有车可调至 0)
    bikeParkSec: 20,       // 地铁口停放车辆时间
    // 过马路红绿灯 (独立设置红灯 R / 绿灯 G 时长，按期望等待 E = R² / (2(R+G)) 计算；上限 180s)
    sigJRedSec: 65,        // 标注信号灯路口红灯时长 (秒)
    sigJGreenSec: 35,      // 标注信号灯路口绿灯时长 (秒)
    sigIRedSec: 60,        // 推断主干交叉口红灯时长 (秒)
    sigIGreenSec: 35,      // 推断主干交叉口绿灯时长 (秒)
    sigIProb: 0.65,        // 推断主干交叉口实际有红绿灯的概率 (0~1)
    sigMRedSec: 35,        // 路中信号斑马线红灯时长 (秒)
    sigMGreenSec: 25,      // 路中信号斑马线绿灯时长 (秒)
    signalBikeFactor: 0.9, // 骑行遭遇信号灯等待系数
    // 地铁参数
    metroEntrySec: 180,    // 进站 (安检 + 闸机 + 步行至站台)
    metroExitSec: 150,     // 出站 (站台至出站口 + 出闸)
    metroTransferSec: 210, // 跨线基础站内换乘步行时间
    sameLineTransferSec: 60, // 同线支线/大小交路换乘步行时间 (多为同站台或相邻站台换乘)
    useHubExtra: true,     // 是否叠加长通道/出站换乘站额外时间
    headwayWaitFactor: 0.5,// 平均候车 = 发车间隔 × 系数 (0.5 为随机到达期望值，调至 0.75~1.0 偏保守)
    trackFactor: 1.08,     // 直线距→实际轨道长度折算系数
    maxTransfers: 4,       // 最大换乘次数
    includeSuburban: true, // 是否包含市域线 / 机场线
    includeMaglev: false,  // 是否包含磁浮线 (默认关闭)
    // 栅格化
    gridCellM: 60,         // 栅格边长 (米，与 mask.bin 1:1 对齐实现 0 溢水)
    offRoadRadiusM: 220,   // 离开道路后的外扩半径 (米)
    offRoadSpeedKmh: 4.0,  // 离路步行速度 (穿透小区/地块折减)
    edgeSampleStepM: 80,   // 沿路网边插值采样步长
    useTerrainMask: true,  // 是否启用水域/飞行区/航站楼分类掩膜 (若该城市已生成 mask.bin)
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
