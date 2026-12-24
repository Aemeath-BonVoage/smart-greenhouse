import type { Column, History } from '../types'

/** 对每一列应用 f，时间列不变 */
function eachColumn(h: History, f: (c: Column) => Column): History {
  const group = <G extends object>(g: G) => Object.fromEntries(Object.entries(g).map(([k, c]) => [k, f(c as Column)])) as G
  const { t, u, out, set, truth, ...own } = h
  return { t, ...group(own), u: u.map(f), out: group(out), set: group(set), truth: group(truth) }
}

/** 数据点过多时按时间合并：每 k 点取平均，忽略缺失值，全部缺失时仍为空 */
export function thin(h: History, most = 1500): History {
  const n = h.t.length, k = Math.ceil(n / most)
  if (k < 2) return h
  const starts = Array.from({ length: Math.ceil(n / k) }, (_, i) => i * k)
  const mean = (c: Column) => starts.map(a => {
    const some = c.slice(a, a + k).filter(v => v != null)
    return some.length ? some.reduce((s, v) => s + v, 0) / some.length : null
  })
  return { ...eachColumn(h, mean), t: starts.map(a => h.t[a]) }
}

/** 与 at 最接近的数据点序号，t 为升序 */
export function nearest(t: number[], at: number): number {
  let a = 0, b = t.length - 1
  while (b - a > 1) {
    const m = (a + b) >> 1
    if (t[m] <= at) a = m
    else b = m
  }
  return b >= 0 && t[b] - at < at - t[a] ? b : a
}

/** 去除开头无数据的部分 */
export function trimBlank(h: History): History {
  const from = h.t.findIndex((_, i) => h.RHfix[i] != null || h.T[i] != null)
  return from > 0 ? { ...eachColumn(h, c => c.slice(from)), t: h.t.slice(from) } : h
}
