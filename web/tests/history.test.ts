import { expect, test } from 'vitest'
import { breakGaps, nearest, thin, trimBlank } from '../src/data/history'
import type { Column, History } from '../src/types'

function make(n: number, own: Partial<History> = {}): History {
  const c = (): Column => Array.from({ length: n }, (_, i) => i)
  return {
    t: Array.from({ length: n }, (_, i) => 100 + i), T: c(), RH: c(), CO2: c(), soil: c(), RHfix: c(), CO2fix: c(),
    u: Array.from({ length: 8 }, c), out: { T: c(), RH: c(), G: c() }, set: { T: c(), RH: c() },
    truth: { T: c(), RH: c(), CO2: c(), soil: c() }, ...own,
  }
}

test('未超过上限时原样返回', () => {
  const h = make(1500)
  expect(thin(h)).toBe(h)
})

test('超过上限时按时间合并并取平均，各列等长', () => {
  const h = thin(make(3001))
  expect(h.t.length).toBeLessThanOrEqual(1500)
  expect(h.t.slice(0, 3)).toEqual([100, 103, 106])
  expect(h.RH.slice(0, 2)).toEqual([1, 4])                       // 分别为 0、1、2 与 3、4、5 的平均值
  expect(h.RH.at(-1)).toBe(3000)                                 // 末尾剩余单点保持原值
  for (const c of [h.T, h.u[7], h.out.G, h.set.T, h.truth.soil]) expect(c.length).toBe(h.t.length)
})

test('平均值忽略缺失数据，全部缺失时为空', () => {
  const h = thin(make(6, { RH: [1, null, 3, null, null, null] }), 2)
  expect(h.RH).toEqual([2, null])
})

test('查找与指定时刻最接近的数据点', () => {
  const t = [0, 3, 6, 9]
  expect([-5, 1, 2, 4.4, 4.6, 99].map(at => nearest(t, at))).toEqual([0, 0, 1, 1, 2, 3])
  expect(nearest([7], 100)).toBe(0)
})

test('整段时间无数据时在两端断开，零星缺失不断开', () => {
  const t = [0, 5, 10, 15, 100, 105, 110], h = breakGaps(make(7, { t }))
  expect(h.t).toEqual([0, 5, 10, 15, 20, 95, 100, 105, 110])
  expect(h.T).toEqual([0, 1, 2, 3, null, null, 4, 5, 6])
  for (const c of [h.u[7], h.out.G, h.set.T, h.truth.soil]) expect(c.length).toBe(h.t.length)
  const few = make(5, { t: [0, 1, 4, 5, 6] })
  expect(breakGaps(few)).toBe(few)
  expect(breakGaps(make(0)).t).toEqual([])
})

test('去除开头无数据的部分', () => {
  const gap = [null, null, 5, 6]
  const h = trimBlank(make(4, { T: gap, RHfix: gap }))
  expect(h.t).toEqual([102, 103])
  expect(h.u[0]).toEqual([2, 3])
})
