/** 天色随时间的变化。日出、日落时刻与 greenhouse/house.py 的冬季一致：6:30～18:00 */
import { mix } from './wet'

const RISE = 6.5, SET = 18
/** [时刻, 天顶色, 地平线色] */
const KEYS: [number, string, string][] = [
  [0, '#141230', '#37325c'], [5.4, '#161434', '#3d3664'], [6.4, '#4b4c7c', '#c79a98'], [7.2, '#8aa4ca', '#f5d9ba'],
  [8.8, '#a5c9df', '#eef1ec'], [15.3, '#9dc3db', '#f1efe3'], [16.8, '#8189b8', '#f6cb98'], [17.8, '#52447c', '#dc9079'],
  [18.7, '#251f47', '#57456f'], [19.8, '#141230', '#37325c'], [24, '#141230', '#37325c'],
]

export interface Sky {
  top: string; low: string
  up: number                                                     // 太阳高度：0 为地平线，1 为正午
  angle: number                                                  // 太阳方位：0 为日出，π 为日落
  light: number                                                  // 日照强度 0～1
  night: number                                                  // 1 为全黑
  dark: boolean                                                  // 天色较深，其上的文字使用白色
}

export function skyAt(minute: number, G: number): Sky {
  const h = (minute % 1440 + 1440) % 1440 / 60
  const i = KEYS.findLastIndex(k => k[0] <= h), [h0, a0, b0] = KEYS[i], [h1, a1, b1] = KEYS[i + 1]
  const k = (h - h0) / (h1 - h0), angle = Math.min(Math.PI, Math.max(0, Math.PI * (h - RISE) / (SET - RISE))), up = Math.sin(angle)
  const light = Math.min(1, G / 420), grey = up > 0.3 ? 0.55 * Math.max(0, 1 - light / up) : 0      // 白天日照弱时按阴天处理，天色偏灰
  const night = 1 - Math.min(1, Math.max(0, h < 12 ? (h - 5.8) / 1.5 : (19 - h) / 1.6))
  return {
    top: mix(mix(a0, a1, k), '#aeb8c2', grey), low: mix(mix(b0, b1, k), '#dfe2e3', grey),
    up, angle, light, night, dark: h < 6.9 || h > 16.9,
  }
}
export const skyCss = (s: Sky) => `linear-gradient(180deg, ${s.top}, ${s.low} 68%)`
