/** 日报统计：各分区汇总及电、水、CO₂ 用量 */
import { type DayReport, type DayZone, DEVICES, type Settings } from '../types'

export const LIGHT_GOAL = 15                                     // 生菜每日光照需求 mol/m²，与控制器补光目标一致

export interface DaySum {
  T: number[]; RH: number[]; CO2: number[]                       // 最低、平均、最高
  wet: number; worst: number                                     // 湿度超限最长的分区：时长（分钟）与区号
  light: number
  power: number; water: number; gas: number                      // kWh、L、kg
  minutes: number
}

const area = (s: Settings) => s.area / s.zones.length
function used(z: DayZone, s: Settings) {
  const h = (d: (typeof DEVICES)[number]) => z.hours[DEVICES.indexOf(d)] ?? 0, m2 = area(s), r = s.rated
  return { power: (h('heat') * r.heat + h('lamp') * r.lamp) * m2 / 1000, water: (h('drip') * r.drip + h('mist') * r.mist) * m2, gas: h('co2') * r.co2 * m2 / 1000 }
}

/** zone 为 0 时统计整棚：温湿度按分钟数加权平均，用量求和。全天通信中断的分区无温湿度数据，设备仍可能运行，计入用量 */
export function daySum(d: DayReport, zone: number, s: Settings): DaySum | null {
  const mine = d.zones.map((z, i) => ({ z, n: i + 1 })).filter(x => !zone || x.n === zone), some = mine.filter(x => x.z.minutes > 0)
  if (!some.length) return null
  const minutes = some.reduce((a, x) => a + x.z.minutes, 0)
  const range = (k: 'T' | 'RH' | 'CO2') => [Math.min(...some.map(x => x.z[k]![0])), some.reduce((a, x) => a + x.z[k]![1] * x.z.minutes, 0) / minutes, Math.max(...some.map(x => x.z[k]![2]))]
  const top = some.reduce((a, b) => (b.z.wet > a.z.wet ? b : a)), all = mine.map(x => used(x.z, s))
  const total = (k: 'power' | 'water' | 'gas') => all.reduce((a, u) => a + u[k], 0)
  return {
    T: range('T'), RH: range('RH'), CO2: range('CO2'), wet: top.z.wet, worst: top.n, light: some.reduce((a, x) => a + x.z.light, 0) / some.length,
    power: total('power'), water: total('water'), gas: total('gas'), minutes: minutes / some.length,
  }
}
