/** 根据测量偏差判断湿度传感器状态 */
import type { ZoneState } from '../types'
import { fmt } from './format'

/** 需关注与建议更换的偏差阈值，%RH。limit 为报警阈值，默认 5 */
export const marksOf = (limit = 5) => ({ watch: 0.6 * limit, replace: limit })

export type Level = 'good' | 'watch' | 'check' | 'old' | 'lost'
export const LEVELS: Record<Level, { name: string; say: string; tone: string }> = {
  good: { name: '正常', say: '偏差在允许范围内', tone: 'fine' },
  watch: { name: '需关注', say: '偏差较大，控制器已校正', tone: 'mild' },
  check: { name: '待校准', say: '等待小车现场校准', tone: 'mild' },
  old: { name: '建议更换', say: '控制器已校正。校准不能消除传感器自身的偏差，建议更换传感器', tone: 'mild' },
  lost: { name: '通信中断', say: '无法读取，请检查接线与供电', tone: 'lost' },
}

/** rh、co2 为读数减去校正值，即控制器采用的校正量。alarmed 表示该分区的偏差报警尚未结束：报警在偏差低于阈值 1 %RH 后结束，状态与其保持一致 */
export function offBy(z: ZoneState, limit?: number, alarmed = false): { rh: number; co2: number; level: Level } {
  const rh = z.RH - z.RHfix, far = Math.abs(rh), { watch, replace } = marksOf(limit)
  return { rh, co2: z.CO2 - z.CO2fix, level: z.lost ? 'lost' : z.doubt ? 'check' : far > replace - (alarmed ? 1 : 0) ? 'old' : far > watch ? 'watch' : 'good' }
}
/** 偏差估计的误差。小车的测量仪表另有不超过 ±0.5 %RH 的固定误差（均匀分布，标准差 0.29），滤波的标准差不含该项，显示时一并计入 */
export const errorOf = (sd: number) => Math.hypot(sd, 0.29)
/** 偏高 4.2 %RH */
export const offText = (rh: number) => (Math.abs(rh) < 0.05 ? '无明显偏差' : `偏${rh > 0 ? '高' : '低'} ${fmt.RH(Math.abs(rh))}`)
