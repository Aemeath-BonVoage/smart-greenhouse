/** 根据测量偏差判断湿度传感器状态 */
import type { ZoneState } from '../types'
import { fmt } from './format'

export const WATCH = 3, REPLACE = 5                              // 需关注与建议更换的偏差阈值，%RH

export type Level = 'good' | 'watch' | 'old' | 'lost'
export const LEVELS: Record<Level, { name: string; say: string; tone: string }> = {
  good: { name: '正常', say: '偏差在允许范围内', tone: 'fine' },
  watch: { name: '需关注', say: '偏差较大，控制器已校正', tone: 'mild' },
  old: { name: '建议更换', say: '偏差过大，建议更换传感器', tone: '' },
  lost: { name: '通信中断', say: '无法读取，请检查接线与供电', tone: 'lost' },
}

/** rh、co2 为读数减去校正值，即控制器采用的校正量 */
export function offBy(z: ZoneState): { rh: number; co2: number; level: Level } {
  const rh = z.RH - z.RHfix, far = Math.abs(rh)
  return { rh, co2: z.CO2 - z.CO2fix, level: z.lost ? 'lost' : far > REPLACE ? 'old' : far > WATCH ? 'watch' : 'good' }
}
/** 偏高 4.2 %RH */
export const offText = (rh: number) => (Math.abs(rh) < 0.05 ? '无明显偏差' : `偏${rh > 0 ? '高' : '低'} ${fmt.RH(Math.abs(rh))}`)
