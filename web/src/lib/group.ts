import { dayOf } from './format'

/** 按天分组，保持顺序 */
export function byDay<T>(list: T[], t: (x: T) => number): { day: number; list: T[] }[] {
  const groups: { day: number; list: T[] }[] = []
  for (const x of list) {
    const day = dayOf(t(x)), last = groups.at(-1)
    if (last?.day === day) last.list.push(x)
    else groups.push({ day, list: [x] })
  }
  return groups
}
