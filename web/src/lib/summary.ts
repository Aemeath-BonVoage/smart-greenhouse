/** 历史数据统计 */
import type { Column } from '../types'
import { isOn } from './devices'

export function summary(c: Column) {
  let n = 0, sum = 0, low = Infinity, high = -Infinity
  for (const v of c) {
    if (v == null) continue
    n++
    sum += v
    if (v < low) low = v
    if (v > high) high = v
  }
  return n ? { mean: sum / n, low, high } : null
}

/** 满足条件的累计分钟数。数据可能已合并，每点按实际间隔计 */
export function minutesOf(t: number[], c: Column, test: (v: number) => boolean): number {
  const each = t.length > 1 ? (t[t.length - 1] - t[0]) / (t.length - 1) : 1
  return Math.round(c.filter(v => v != null && test(v)).length * each)
}
export const minutesOn = (t: number[], u: Column) => minutesOf(t, u, isOn)
