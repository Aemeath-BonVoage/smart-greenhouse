/** 坐标轴刻度，取整齐的数值 */
import type { Column } from '../types'
import { DAY, dayName, dayOf, hm } from './format'

export function ticks(lo: number, hi: number, about = 4): number[] {
  const p = 10 ** Math.floor(Math.log10((hi - lo) / about)), far = (s: number) => Math.abs((hi - lo) / s - about)
  const step = [1, 2, 5, 10].map(k => k * p).reduce((a, b) => (far(b) < far(a) ? b : a))      // 选择刻度数最接近目标的间隔
  const from = Math.ceil(lo / step - 1e-9)
  return Array.from({ length: Math.floor(hi / step + 1e-9) - from + 1 }, (_, i) => Number(((from + i) * step).toPrecision(8)))
}

/** 纵轴范围：包含全部数据并留出余量。least 为最小跨度，避免放大微小波动 */
export function span(columns: Column[], least: number, also: number[] = []): [number, number] {
  let lo = Infinity, hi = -Infinity
  for (const c of [...columns, also]) for (const v of c) if (v != null) { if (v < lo) lo = v; if (v > hi) hi = v }
  if (lo > hi) return [0, least]
  const extra = Math.max((hi - lo) * 0.08, (least - (hi - lo)) / 2)
  return [lo - extra, hi + extra]
}

/** 时间轴刻度：整点或整天，零点处显示日期（不含年份），最多 most 个 */
export function timeTicks(from: number, to: number, most: number, now = to): { t: number; text: string }[] {
  const step = [10, 15, 30, 60, 120, 180, 240, 360, 720, DAY, 2 * DAY, 3 * DAY, 5 * DAY, 10 * DAY].find(s => (to - from) / s <= most) ?? 30 * DAY
  const first = Math.ceil(from / step)
  return Array.from({ length: Math.max(0, Math.floor(to / step) - first + 1) }, (_, i) => (first + i) * step)
    .map(t => ({ t, text: t % DAY === 0 ? dayName(dayOf(t), dayOf(now), dayOf(t)) : hm(t) }))
}
