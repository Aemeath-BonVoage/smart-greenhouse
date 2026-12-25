/** 日报、统计与导出表格 */
import { expect, test } from 'vitest'
import { BOM, toCsv } from '../src/data/csv'
import { Recording } from '../src/data/replay'
import { minutesOf, minutesOn, summary } from '../src/lib/summary'
import { daySum } from '../src/lib/usage'
import type { DayReport, DayZone } from '../src/types'
import { film, TODAY } from './film'

const d = film(), tape = new Recording(d), book = d.settings
const zone = (own: Partial<DayZone> = {}): DayZone => ({ minutes: 1440, T: [12, 16, 22], RH: [70, 80, 88], CO2: [400, 600, 900], wet: 0, light: 14, hours: [0, 0, 0, 0, 0, 0, 0, 0], ...own })

test('用量等于运行小时数 × 额定值 × 分区面积，整棚为各分区之和', () => {
  const day: DayReport = { day: 1, zones: [zone({ hours: [2, 0, 0, 5, 0, 1, 3, 0.5] }), zone({ hours: [1, 0, 0, 0, 0, 0, 0, 0] }), zone(), zone()] }
  const one = daySum(day, 1, book)!, all = daySum(day, 0, book)!                             // 单个分区面积 96 m²
  expect(one.power).toBeCloseTo((2 * 220 + 3 * 60) * 96 / 1000)
  expect(one.water).toBeCloseTo((0.5 * 3 + 1 * 0.25) * 96)
  expect(one.gas).toBeCloseTo(5 * 10.8 * 96 / 1000)
  expect(all.power - one.power).toBeCloseTo(220 * 96 / 1000)
})

test('整棚平均按分钟数加权，超限取最长的分区，全天无数据的分区不计入', () => {
  const lost = zone({ minutes: 0, T: null, RH: null, CO2: null, light: 0 })
  const day: DayReport = { day: 1, zones: [zone({ T: [10, 14, 20], minutes: 360 }), zone({ T: [11, 18, 26], minutes: 1080, wet: 45 }), lost, lost] }
  expect(daySum(day, 0, book)).toMatchObject({ T: [10, 17, 26], wet: 45, worst: 2, light: 14 })
  expect(daySum(day, 3, book)).toBeNull()
})

test('由录像计算日报：统计截至当前时刻，不含通信中断时段', () => {
  const [before, today] = tape.days(TODAY - 1, TODAY, TODAY * 1440 + 1300, 90)
  expect([before.day, today.day]).toEqual([TODAY - 1, TODAY])
  expect(before.zones[0].minutes).toBe(1440)
  expect(today.zones.map(z => z.minutes)).toEqual([1301 - 22, 1301 - 2, 1301, 1301])
  expect(today.zones[3].wet).toBeGreaterThan(15)                 // 洒水期间湿度超限
  const z = today.zones[2], a = TODAY * 1440 - d.t, T = d.zones[2].T.slice(a, a + 1301)
  expect(z.T).toEqual([Math.min(...T), expect.closeTo(T.reduce((s, v) => s + v, 0) / 1301, 6), Math.max(...T)])
  expect(z.hours[1]).toBeCloseTo(d.zones[2].u[1].slice(a, a + 1301).reduce((s, v) => s + v, 0) / 60)
  expect(tape.days(TODAY - 30, TODAY - 10, TODAY * 1440, 90)).toEqual([])
})

test('平均、最低与最高值忽略缺失数据', () => {
  expect(summary([null, 10, 20, null, 30])).toEqual([10, 20, 30])
  expect(summary([null, null])).toBeNull()
})

test('合并后的历史数据仍按实际时间计算运行时长', () => {
  expect(minutesOn([0, 1, 2, 3], [0, 0.3, 1, 0])).toBe(2)
  expect(minutesOn([0, 3, 6, 9], [0, 0.3, 1, null])).toBe(6)
  expect(minutesOf([0, 1, 2], [84, 85.6, null], v => v > 85.5)).toBe(1)
  expect(minutesOn([0, 1, 2, 500, 501], [1, 1, 1, 1, 0])).toBe(4)                           // 中间缺失的时段不计入
})

test('全天通信中断的分区计入用量，不计入温湿度', () => {
  const lost = zone({ minutes: 0, T: null, RH: null, CO2: null, light: 0, hours: [3, 0, 0, 0, 0, 0, 0, 0] })
  const s = daySum({ day: 1, zones: [zone({ hours: [2, 0, 0, 0, 0, 0, 0, 0] }), lost, zone(), zone()] }, 0, book)!
  expect(s.power).toBeCloseTo(5 * 220 * 96 / 1000)
  expect(s.T).toEqual([12, 16, 22])
})

test('导出表格：带 BOM，各行列数一致，通信中断处为空，名称含逗号或引号时正确转义', () => {
  const from = TODAY * 1440 + 1200, text = toCsv([1, 2].map(z => ({ name: z === 1 ? '东"侧,1 区' : '2 区', h: tape.history(z, from, from + 3, Infinity), light: tape.light(z, from) })))
  expect(text.startsWith(BOM)).toBe(true)
  const rows = text.slice(1).split('\r\n')
  expect(rows).toHaveLength(1 + 4 * 2)
  expect(rows[1].startsWith('2026-12-24 20:00,1,"东""侧,1 区",')).toBe(true)
  const cells = rows.map(r => r.replace(/"([^"]|"")*"/, '名字').split(','))
  expect(new Set(cells.map(r => r.length))).toEqual(new Set([23]))
  expect(cells[7].slice(0, 10)).toEqual(['2026-12-24 20:03', '1', '名字', '', '', '', '', '', '', expect.stringMatching(/^\d/)])
  expect(Number(cells[2][4])).toBe(d.zones[1].RHfix[from - d.t])
  expect(toCsv([{ name: '=1+1', h: tape.history(1, from, from), light: [0] }])).toContain(`,"'=1+1",`)              // 避免被 Excel 识别为公式
})
