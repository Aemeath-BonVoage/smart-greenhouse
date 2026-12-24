/** 大棚横截面，单位 m。三维场景、登录页背景与湿度表共用 */
export const HALF = 4, WALL = 1.7, TOP = 4.1                     // 半跨、侧墙高、顶高
export const EAVE = 0.125                                        // 侧墙顶端在轮廓线上的位置

/** k 由 0 到 1 沿轮廓从一侧地面到另一侧，返回 [横向, 高度] */
export function profile(k: number): [number, number] {
  if (k < EAVE) return [-HALF, WALL * k / EAVE]
  if (k > 1 - EAVE) return [HALF, WALL * (1 - k) / EAVE]
  const q = Math.PI * (1 - (k - EAVE) / (1 - 2 * EAVE))
  return [HALF * Math.cos(q), WALL + (TOP - WALL) * Math.sin(q)]
}

/** 由 a 到 b 的轮廓段，输出 SVG 路径。s 为比例尺 */
export function archPath(s: number, a = 0, b = 1): string {
  const n = Math.max(2, Math.ceil((b - a) * 64))
  return 'M' + Array.from({ length: n + 1 }, (_, i) => {
    const [z, y] = profile(a + (b - a) * i / n)
    return `${(z * s).toFixed(2)},${(-y * s).toFixed(2)}`
  }).join('L')
}
