/** 可触发的扰动，以及更换传感器 */
import type { Act, SimCommand } from '../types'

export const ACTS: { type: Act['type']; name: string; title: string; text: string; minutes: number }[] = [
  { type: 'jump', name: '偏差突变', title: '传感器偏差突变', text: '湿度读数 +6 %RH', minutes: 0 },
  { type: 'door', name: '开门', title: '侧门开启', text: '持续 30 分钟', minutes: 30 },
  { type: 'splash', name: '洒水', title: '地面洒水', text: '持续 20 分钟', minutes: 20 },
  { type: 'mute', name: '通信中断', title: '传感器通信中断', text: '持续 25 分钟', minutes: 25 },
  { type: 'swap', name: '更换', title: '更换传感器', text: '通信中断 5 分钟，恢复后自动校准', minutes: 5 },
]
export const actOf = (type: Act['type']) => ACTS.find(a => a.type === type)!
export const simOf = (type: Act['type'], zone: number): SimCommand =>
  type === 'jump' ? { type, zone, value: 6 } : { type, zone, minutes: actOf(type).minutes }

/** 仿真速度，仿真分钟/秒 */
export const SPEEDS = [0.1, 0.25, 0.5, 1, 2, 5, 10, 20]

/** 某一仿真时刻及其对应的本机时间（毫秒） */
export type Mark = { t: number; at: number }
/** 由上报时间估计仿真速度：取间隔不小于 2 s 的两次上报。与常用档位偏差过大时视为未知 */
export function paceOf(mark: Mark | null, t: number, at: number): { mark: Mark; speed: number | null } {
  if (!mark || t < mark.t) return { mark: { t, at }, speed: null }
  if (at - mark.at < 2000) return { mark, speed: null }
  const v = (t - mark.t) / (at - mark.at) * 1000, near = [0, ...SPEEDS].reduce((a, b) => (Math.abs(b - v) < Math.abs(a - v) ? b : a))
  return { mark: { t, at }, speed: Math.abs(near - v) <= near * 0.2 + 0.02 ? near : null }
}
