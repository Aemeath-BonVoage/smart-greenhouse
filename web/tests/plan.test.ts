import { expect, test } from 'vitest'
import { modeOf, recast, samePlan, slotAt, spanText, split, wrongWith } from '../src/lib/plan'
import type { Slot } from '../src/types'

const two: Slot[] = [[480, 18, 75], [1080, 12, 80]]

test('首个时段之前沿用最后一个时段', () => {
  expect([0, 479, 480, 1079, 1080, 1439].map(m => slotAt(two, m))).toEqual([1, 1, 0, 0, 1, 1])
  expect(spanText(two, 1)).toBe('18:00～08:00')
  expect(spanText([[0, 16, 84]], 0)).toBe('全天')
})

test('切换划分方式时保留原设定值', () => {
  expect(recast([[0, 16, 84]], 'daynight')).toEqual([[480, 16, 84], [1080, 16, 84]])
  expect(recast(two, 'same')).toEqual([[0, 18, 75]])             // 采用正午时段的设定值
  const three = recast(two, 'custom')
  expect(three).toEqual([[480, 18, 75], [720, 18, 75], [1080, 12, 80]])
  expect([two, three].map(modeOf)).toEqual(['daynight', 'custom'])
})

test('增加时段时拆分最长时段，支持跨零点', () => {
  expect(split(two)).toEqual([[60, 12, 80], [480, 18, 75], [1080, 12, 80]])
  expect(split([[0, 16, 84]])).toEqual([[0, 16, 84], [720, 16, 84]])
})

test('无效计划给出具体原因', () => {
  expect(wrongWith(two)).toBe('')
  expect(wrongWith([[480, 18, 75], [480, 12, 80]])).toContain('起始时间')
  expect(wrongWith([[0, 26, 75]])).toContain('10～25')
  expect(wrongWith([[0, NaN, 75]])).toContain('10～25')
  expect(wrongWith([[0, 18, 95]])).toContain('60～90')
})

test('忽略控制器浮点数存储产生的微小差异', () => {
  expect(samePlan([[0, 16.1, 84]], [[0, 16.10000038, 84]])).toBe(true)
  expect(samePlan([[0, 16.1, 84]], [[0, 16.2, 84]])).toBe(false)
  expect(samePlan(two, [[0, 16.1, 84]])).toBe(false)
})
