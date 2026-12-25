/** 历史数据统计 */
import type { Column, History, Range, Stats } from '../types'
import { isOn } from './devices'

export function summary(c: Column): Range | null {
  let n = 0, sum = 0, low = Infinity, high = -Infinity
  for (const v of c) {
    if (v == null) continue
    n++
    sum += v
    if (v < low) low = v
    if (v > high) high = v
  }
  return n ? [low, sum / n, high] : null
}

/** 相邻数据点的间隔，分钟。取中位数，不受中间缺失数据的影响 */
export function stepOf(t: number[]): number {
  const all = t.slice(1).map((x, i) => x - t[i]).sort((a, b) => a - b)
  return all[all.length >> 1] ?? 1
}
/** 满足条件的累计分钟数。数据可能已合并，每点按实际间隔计 */
export function minutesOf(t: number[], c: Column, test: (v: number) => boolean): number {
  return Math.round(c.filter(v => v != null && test(v)).length * stepOf(t))
}
export const minutesOn = (t: number[], u: Column) => minutesOf(t, u, isOn)

/** 统计一段数据。数据已合并时，极值与时长为近似值 */
export const statsOf = (h: History, wet: number): Stats => ({
  T: summary(h.T), RH: summary(h.RHfix), CO2: summary(h.CO2fix), soil: summary(h.soil),
  wet: minutesOf(h.t, h.RHfix, v => v > wet), on: h.u.map(u => minutesOn(h.t, u)),
})
