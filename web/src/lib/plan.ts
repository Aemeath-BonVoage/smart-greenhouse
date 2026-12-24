/** 设定计划：将一天划分为若干时段，各时段设定温度和湿度 */
import type { Slot } from '../types'
import { DAY, hm } from './format'

export const T_RANGE = [10, 25] as const, RH_RANGE = [60, 90] as const, MOST = 6

export type PlanMode = 'same' | 'daynight' | 'custom'
export const MODES: { value: PlanMode; text: string }[] = [{ value: 'same', text: '全天' }, { value: 'daynight', text: '昼夜' }, { value: 'custom', text: '自定义' }]
export const modeOf = (plan: Slot[]): PlanMode => (plan.length < 2 ? 'same' : plan.length === 2 ? 'daynight' : 'custom')

export const sorted = (plan: Slot[]) => [...plan].sort((a, b) => a[0] - b[0])
/** minute 所在的时段。首个时段之前沿用最后一个时段 */
export function slotAt(plan: Slot[], minute: number): number {
  const i = plan.findLastIndex(s => s[0] <= minute)
  return i < 0 ? plan.length - 1 : i
}
/** 第 i 个时段的起止时间，例如“08:00～18:00” */
export const spanText = (plan: Slot[], i: number) => (plan.length < 2 ? '全天' : `${hm(plan[i][0])}～${hm(plan[(i + 1) % plan.length][0])}`)

/** 切换划分方式，尽量保留原设定值 */
export function recast(plan: Slot[], mode: PlanMode): Slot[] {
  const at = (h: number) => plan[slotAt(plan, h * 60)]
  if (mode === 'same') return [[0, at(12)[1], at(12)[2]]]
  if (mode === 'daynight') return [[8 * 60, at(12)[1], at(12)[2]], [18 * 60, at(0)[1], at(0)[2]]]
  return plan.length > 2 ? plan : sorted([...recast(plan, 'daynight'), [12 * 60, at(12)[1], at(12)[2]]])
}
/** 增加时段：将最长的时段从中间拆分 */
export function split(plan: Slot[]): Slot[] {
  const long = plan.map((s, i) => { const next = plan[(i + 1) % plan.length][0]; return (next - s[0] + DAY) % DAY || DAY })
  const i = long.indexOf(Math.max(...long)), from = Math.round((plan[i][0] + long[i] / 2) / 30) * 30 % DAY
  return sorted([...plan, [from, plan[i][1], plan[i][2]]])
}
/** 检查计划是否有效，有效时返回空字符串 */
export function wrongWith(plan: Slot[]): string {
  if (new Set(plan.map(s => s[0])).size < plan.length) return '时段的起始时间不能重复'
  if (plan.some(s => !(s[1] >= T_RANGE[0] && s[1] <= T_RANGE[1]))) return `温度设定须在 ${T_RANGE[0]}～${T_RANGE[1]} ℃ 之间`
  if (plan.some(s => !(s[2] >= RH_RANGE[0] && s[2] <= RH_RANGE[1]))) return `湿度设定须在 ${RH_RANGE[0]}～${RH_RANGE[1]} % 之间`
  return ''
}
export const samePlan = (a: Slot[], b: Slot[]) => a.length === b.length && a.every((s, i) => s.every((v, k) => Math.abs(v - b[i][k]) < 0.04))
