import { expect, test } from 'vitest'
import { ago, dayOf, fmt, fromInput, hm, long, num, toInput, wall, weekday, when } from '../src/lib/format'

const at = (s: string) => Date.parse(`${s}Z`) / 60_000

test('数值与单位之间为不换行空格，无数据时显示横线', () => {
  expect(fmt.T(16.12)).toBe('16.1\u00a0℃')
  expect(fmt.RH(84)).toBe('84.0\u00a0%RH')
  expect(fmt.CO2(812.4)).toBe('812\u00a0ppm')
  expect(fmt.open(0.424)).toBe('42\u00a0%')
  expect(fmt.G(120)).toBe('120\u00a0W/m²')
  expect([null, undefined, NaN].map(fmt.T)).toEqual(['—', '—', '—'])
})

test('负数使用减号，四舍五入为 0 时不带符号', () => {
  expect(fmt.T(-3.25)).toBe('−3.3\u00a0℃')
  expect(num(-0.04, 1)).toBe('0.0')
})

test('时间显示为今天、昨天或日期，不做时区换算', () => {
  const now = at('2026-12-24T13:12')
  expect(when(at('2026-12-24T08:00'), now)).toBe('今天 08:00')
  expect(when(at('2026-12-23T23:59'), now)).toBe('昨天 23:59')
  expect(when(at('2026-12-22T00:05'), now)).toBe('12月22日 00:05')
  expect(when(at('2025-12-31T09:00'), now)).toBe('2025年12月31日 09:00')
  expect(when(null, now)).toBe('—')
  expect(weekday(dayOf(now))).toBe('周四')
  expect(hm(now + 0.9)).toBe('13:12')
})

test('时长与距今时间', () => {
  expect([12, 90, 120, 47.9 * 60, 72 * 60].map(m => long(m).replace('\u00a0', ' '))).toEqual(['12 分钟', '1.5 小时', '2 小时', '2 天', '3 天'])
  expect(ago(0.4)).toBe('刚刚')
})

test('日期输入值与分钟数互相转换', () => {
  expect(fromInput('2026-12-24T08:05')).toBe(at('2026-12-24T08:05'))
  expect(toInput(fromInput('2026-12-24T08:05:30'))).toBe('2026-12-24T08:05')
})

test('无效时间显示为横线', () => {
  expect([wall('无效时间'), wall(null)]).toEqual(['—', '—'])
})
