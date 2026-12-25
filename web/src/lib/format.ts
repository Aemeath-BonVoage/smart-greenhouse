/** 数值与时间的格式化。数值与单位之间留一个空格，无数据时显示“—” */
export const NONE = '—'
/** 不换行空格，避免单位单独换行 */
export const GAP = '\u00a0'
export const DAY = 1440

type Maybe = number | null | undefined

export function num(v: Maybe, digits = 0): string {
  if (v == null || !Number.isFinite(v)) return NONE
  const s = Math.abs(v).toFixed(digits)
  return v < 0 && Number(s) !== 0 ? '−' + s : s                 // 四舍五入为 0 的负数不显示负号
}

const unit = (digits: number, name: string, k = 1) => (v: Maybe) => {
  const s = num(v == null ? v : v * k, digits)
  return s === NONE ? s : s + GAP + name
}
export const fmt = {
  T: unit(1, '℃'), RH: unit(1, '%RH'), CO2: unit(0, 'ppm'), soil: unit(0, '%'), G: unit(0, 'W/m²'), light: unit(1, 'mol/m²'),
  open: unit(0, '%', 100),                                       // 开度 0～1 显示为百分数
}

// ---- 大棚时间：自 1970 年起的分钟数，本身即当地时间，只能用 UTC 系列方法读取 ----
export const dayOf = (t: number) => Math.floor(t / DAY)
const two = (n: number) => String(n).padStart(2, '0')

export function hm(t: number): string {
  const m = ((Math.floor(t) % DAY) + DAY) % DAY
  return `${two(Math.floor(m / 60))}:${two(m % 60)}`
}
/** 日序号 → 12月24日。与 near 不同年时附加年份 */
export function md(day: number, near = day): string {
  const d = new Date(day * 86_400_000), year = d.getUTCFullYear()
  return `${year === new Date(near * 86_400_000).getUTCFullYear() ? '' : `${year}年`}${d.getUTCMonth() + 1}月${d.getUTCDate()}日`
}
export const weekday = (day: number) => `周${'四五六日一二三'[((day % 7) + 7) % 7]}`                  // 1970-01-01 为星期四
/** 日序号 → 今天、昨天、12月22日。与 near 不在同一年时附加年份 */
export const dayName = (day: number, today: number, near = today) => ({ '-1': '明天', 0: '今天', 1: '昨天' })[today - day] ?? md(day, near)
export const when = (t: Maybe, now: Maybe) => (t == null ? NONE : `${dayName(dayOf(t), dayOf(now ?? t))} ${hm(t)}`)

/** 时长：35 分钟、1.5 小时、2 天 */
export function long(minutes: number): string {
  const m = Math.max(0, Math.round(minutes))
  if (m < 60) return `${m}${GAP}分钟`
  if (m < 2 * DAY - 30) return `${num(m / 60, m % 60 && m < 600 ? 1 : 0)}${GAP}小时`
  return `${Math.round(m / DAY)}${GAP}天`
}
export const ago = (minutes: number) => (minutes < 1 ? '刚刚' : `${long(minutes)}前`)

/** 日期输入框的值与 t 互相转换 */
export const toInput = (t: number) => new Date(Math.floor(t) * 60_000).toISOString().slice(0, 16)
export const fromInput = (s: string) => Math.floor(Date.parse(`${s.slice(0, 16)}Z`) / 60_000)

/** 将本机时间转换为相同的表示，用于显示“今天”“昨天” */
export const localMinutes = (d = new Date()) => Math.floor((d.getTime() / 60_000) - d.getTimezoneOffset())
export function wall(iso: string | null): string {
  const d = new Date(iso ?? NaN)
  return Number.isNaN(d.getTime()) ? NONE : when(localMinutes(d), localMinutes())
}
