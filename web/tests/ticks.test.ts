import { expect, test } from 'vitest'
import { span, ticks, timeTicks } from '../src/lib/ticks'
import { TODAY } from './film'

test('纵轴刻度取整齐数值，数量接近目标', () => {
  expect(ticks(15.2, 22.9, 3)).toEqual([16, 18, 20, 22])
  expect(ticks(400, 1050, 3)).toEqual([400, 600, 800, 1000])
  expect(ticks(-1.1, 1.1, 4)).toEqual([-1, -0.5, 0, 0.5, 1])
})

test('纵轴范围包含数据与参考线，无数据时不报错', () => {
  const [lo, hi] = span([[70, null, 80]], 10, [85])
  expect(lo).toBeLessThan(70)
  expect(hi).toBeGreaterThan(85)
  const [a, b] = span([[16, 16.2]], 4)
  expect(b - a).toBeCloseTo(4)                                   // 近似恒定的数据不放大波动
  expect(span([[null]], 4)).toEqual([0, 4])
})

test('时间轴取整点，零点处显示日期', () => {
  const now = TODAY * 1440 + 560, text = (from: number, most: number) => timeTicks(from, now, most).map(m => m.text)
  expect(text(now - 1440, 8)).toEqual(['12:00', '15:00', '18:00', '21:00', '今天', '03:00', '06:00', '09:00'])
  expect(text(now - 3 * 1440, 8)).toEqual(['12:00', '12月22日', '12:00', '昨天', '12:00', '今天'])
  expect(timeTicks((TODAY + 5) * 1440, (TODAY + 12) * 1440, 4).map(m => m.text)).toEqual(['12月29日', '12月31日', '1月2日', '昨天'])              // 跨年时不附加年份
})
