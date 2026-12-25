/** 逐项合并编辑中的内容：mine 中与 old 相同的项更新为 now，已编辑的项保留 */
export function merge<T>(mine: T, old: T, now: T): T {
  if (typeof mine !== 'object' || mine === null) return mine === old ? now : mine
  const one = (k: string) => [k, merge(mine[k as keyof T], old[k as keyof T], now[k as keyof T])] as const
  const all = Object.keys(mine).map(one)
  return (Array.isArray(mine) ? all.map(([, v]) => v) : Object.fromEntries(all)) as T
}
