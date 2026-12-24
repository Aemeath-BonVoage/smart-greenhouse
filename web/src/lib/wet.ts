/** 湿度配色，三维场景、平面图与图例共用 */
export const WET_FROM = 70                                       // 低于该值时统一使用最浅色
export const WET_RAMP = ['#f1f3ef', '#c3dad8', '#7fb1b8']        // 湿度越高颜色越深，单一色相
export const WET_OVER = '#e58a73'

const rgb = (hex: string) => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16))
/** 两种颜色的线性插值，k 由 0 到 1 */
export function mix(a: string, b: string, k: number): string {
  const p = rgb(a), q = rgb(b)
  return '#' + p.map((v, i) => Math.round(v + (q[i] - v) * k).toString(16).padStart(2, '0')).join('')
}

/** limit 为报警阈值 */
export function wetColor(rh: number, limit: number): string {
  if (rh > limit) return WET_OVER
  const k = Math.min(1, Math.max(0, (rh - WET_FROM) / Math.max(1, limit - WET_FROM))) * 2
  return k < 1 ? mix(WET_RAMP[0], WET_RAMP[1], k) : mix(WET_RAMP[1], WET_RAMP[2], k - 1)
}
