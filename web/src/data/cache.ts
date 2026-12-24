/** 离线缓存：在本机保存各大棚最近一次的数据，启动时优先显示 */
import type { Alarm, HouseItem, Info, Online, Settings, State } from '../types'

export interface Kept { at: number; state: State | null; info: Info | null; settings: Settings | null; alarms: Alarm[]; online: Online }      // at：本机时间，毫秒
const HOUSES = 'gh-houses', LAST = 'gh-last-'

function read<T>(key: string): T | null {
  try {
    return JSON.parse(localStorage.getItem(key) ?? 'null') as T | null
  } catch {
    return null                                                  // 内容损坏时视为无缓存
  }
}
const write = (key: string, v: unknown) => {
  try { localStorage.setItem(key, JSON.stringify(v)) } catch { /* 存储空间不足时跳过，不影响显示 */ }
}

export const recall = (house: string) => read<Kept>(LAST + house)
export const recallHouses = () => read<HouseItem[]>(HOUSES)
export const keep = (house: string, k: Kept) => write(LAST + house, k)
export const keepHouses = (list: HouseItem[]) => write(HOUSES, list)
export const forget = (house: string) => localStorage.removeItem(LAST + house)
/** 退出登录时清除本机缓存 */
export function forgetAll() {
  for (const k of Object.keys(localStorage)) if (k.startsWith(LAST) || k === HOUSES) localStorage.removeItem(k)
}
