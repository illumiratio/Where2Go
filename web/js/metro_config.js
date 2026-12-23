/* 上海轨道交通各线路常态发车间隔 (秒)、运行速度与特殊换乘枢纽配置。
 * 说明：
 *   - headways 为各线路核心区段的全线合并发车间隔 (秒)。
 *     如 1 号线早高峰核心区段(莘庄-上海火车站)约 2分44秒 (164s)，北段外环区段自动按交路 share=0.5 翻倍至 328s。
 *   - speedKmh 为站间巡航速度 (不含停站)，dwellSec 为每站停站时间。
 *     因为 OSM 站间距离为直线距离，这里乘以 trackFactor=1.08 补偿线路弯曲。
 *   - 所有数值均为常态研判默认值，用户可在网页端调整或直接修改本文件。
 */
(function (root) {
  const PERIOD_LABELS = {
    peak: "工作日高峰 (7:00-9:30 / 17:00-19:30)",
    offpeak: "工作日平峰",
    weekend: "双休日 / 节假日",
  };

  // line -> { headway: {peak, offpeak, weekend}, speedKmh, dwellSec, color, trackFactor?, special? }
  const LINE_CONFIG = {
    "1": { headway: { peak: 165, offpeak: 240, weekend: 300 }, speedKmh: 46, dwellSec: 32, color: "#E4002B" },
    "2": { headway: { peak: 155, offpeak: 270, weekend: 300 }, speedKmh: 48, dwellSec: 32, color: "#97D700" },
    "3": { headway: { peak: 210, offpeak: 360, weekend: 390 }, speedKmh: 45, dwellSec: 30, color: "#FFD100" },
    "4": { headway: { peak: 210, offpeak: 360, weekend: 390 }, speedKmh: 45, dwellSec: 30, color: "#5F259F" },
    "5": { headway: { peak: 210, offpeak: 390, weekend: 420 }, speedKmh: 48, dwellSec: 28, color: "#AC4FC6" },
    "6": { headway: { peak: 160, offpeak: 330, weekend: 360 }, speedKmh: 43, dwellSec: 28, color: "#D9017A" },
    "7": { headway: { peak: 180, offpeak: 330, weekend: 360 }, speedKmh: 46, dwellSec: 30, color: "#FF6900" },
    "8": { headway: { peak: 150, offpeak: 330, weekend: 360 }, speedKmh: 45, dwellSec: 30, color: "#009FDF" },
    "9": { headway: { peak: 180, offpeak: 330, weekend: 360 }, speedKmh: 48, dwellSec: 30, color: "#71C5E8" },
    "10": { headway: { peak: 155, offpeak: 300, weekend: 330 }, speedKmh: 46, dwellSec: 30, color: "#C1A7E2" },
    "11": { headway: { peak: 195, offpeak: 360, weekend: 390 }, speedKmh: 52, dwellSec: 30, color: "#76232F" },
    "12": { headway: { peak: 200, offpeak: 360, weekend: 390 }, speedKmh: 46, dwellSec: 28, color: "#007B5F" },
    "13": { headway: { peak: 200, offpeak: 360, weekend: 390 }, speedKmh: 46, dwellSec: 28, color: "#EF95CF" },
    "14": { headway: { peak: 195, offpeak: 360, weekend: 390 }, speedKmh: 48, dwellSec: 28, color: "#827A04" },
    "15": { headway: { peak: 240, offpeak: 420, weekend: 450 }, speedKmh: 50, dwellSec: 28, color: "#BBA786" },
    "16": { headway: { peak: 240, offpeak: 450, weekend: 480 }, speedKmh: 68, dwellSec: 32, color: "#2CD5C4", trackFactor: 1.07 },
    "17": { headway: { peak: 270, offpeak: 450, weekend: 480 }, speedKmh: 58, dwellSec: 30, color: "#C09C83" },
    "18": { headway: { peak: 240, offpeak: 420, weekend: 450 }, speedKmh: 48, dwellSec: 28, color: "#D6A461" },
    "浦江": { headway: { peak: 270, offpeak: 450, weekend: 480 }, speedKmh: 38, dwellSec: 25, color: "#999999" },
    "市域机场线": {
      headway: { peak: 900, offpeak: 900, weekend: 900 },
      speedKmh: 120,
      dwellSec: 60,
      color: "#0057B8",
      trackFactor: 1.08,
      special: "suburban",
    },
    "金山铁路": {
      headway: { peak: 1800, offpeak: 2400, weekend: 2400 },
      speedKmh: 92,
      dwellSec: 60,
      color: "#444444",
      trackFactor: 1.06,
      special: "suburban",
    },
    "磁浮": {
      headway: { peak: 1200, offpeak: 1200, weekend: 1200 },
      speedKmh: 215,
      dwellSec: 0,
      color: "#009090",
      trackFactor: 1.04,
      special: "maglev",
    },
  };

  // 16 号线大站车发车间隔较长，单独覆盖
  const PATTERN_HEADWAY_OVERRIDE = {
    "大站车": { peak: 1800, offpeak: 2400, weekend: 2400 },
  };

  // 上海典型“长通道 / 出站换乘 / 大枢纽”额外换乘步行时间 (秒)，叠加在全局默认换乘时间之上
  const STATION_TRANSFER_EXTRA = {
    "南京西路": 360,       // 2/12/13 需出站虚拟换乘
    "上海火车站": 240,     // 1 号线与 3/4 号线需出站换乘
    "虹桥2号航站楼": 240,  // 2/10 与市域机场线通道较长
    "国家会展中心": 240,   // 2 号线与 17 号线通道较长
    "宜山路": 120,         // 3/4/9 换乘步行较长
    "中山公园": 90,        // 2 号线与 3/4 号线
    "虹口足球场": 90,      // 3 号线与 8 号线
    "龙阳路": 90,          // 多线枢纽
    "曹杨路": 90,          // 3/4/11/14 换乘通道
    "陕西南路": 60,
    "静安寺": 60,          // 2/7/14 通道较长
    "世纪大道": 60,
    "人民广场": 60,
    "徐家汇": 60,
    "上海南站": 60,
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
    includeSuburban: true, // 是否包含金山铁路与市域机场线
    includeMaglev: false,  // 是否包含磁浮线 (票价高且仅 1 站，默认关闭)
    // 栅格化
    gridCellM: 120,        // 栅格边长 (米)
    offRoadRadiusM: 220,   // 离开道路后的外扩半径 (米)
    offRoadSpeedKmh: 4.0,  // 离路步行速度 (穿透小区/地块折减)
    edgeSampleStepM: 80,   // 沿路网边插值采样步长
  };

  // 默认测试起点 (GCJ-02)
  const PRESET_ORIGINS = [
    { name: "人民广场", lon: 121.47519, lat: 31.23285 },
    { name: "陆家嘴", lon: 121.5015, lat: 31.2389 },
    { name: "徐家汇", lon: 121.4368, lat: 31.1955 },
    { name: "静安寺", lon: 121.4461, lat: 31.2236 },
    { name: "张江高科", lon: 121.5877, lat: 31.2018 },
    { name: "虹桥火车站", lon: 121.3208, lat: 31.1942 },
    { name: "五角场", lon: 121.5146, lat: 31.3002 },
    { name: "漕河泾", lon: 121.3976, lat: 31.1691 },
    { name: "世纪大道", lon: 121.5272, lat: 31.2286 },
  ];

  const api = {
    PERIOD_LABELS,
    LINE_CONFIG,
    PATTERN_HEADWAY_OVERRIDE,
    STATION_TRANSFER_EXTRA,
    DEFAULT_PARAMS,
    PRESET_ORIGINS,
  };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.W2GMetroConfig = api;
  }
})(typeof self !== "undefined" ? self : globalThis);
