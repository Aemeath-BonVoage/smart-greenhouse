import { expect, test } from 'vitest'
import { type Mark, paceOf } from '../src/lib/acts'

/** 小车每 0.2 s 上报一次时间，仿真速度为 speed，返回 seconds 秒后的估计结果 */
function seen(speed: (s: number) => number, seconds: number) {
  let mark: Mark | null = null, t = 1000, last: number | null = null
  for (let k = 0; k <= seconds * 5; k++) {
    const p = paceOf(mark, t, k * 200)
    mark = p.mark
    last = p.speed ?? last
    t += speed(k / 5) / 5
  }
  return last
}

test('由小车上报的时间估计仿真速度', () => {
  expect([0, 0.1, 0.5, 1, 2, 5, 10].map(v => seen(() => v, 3))).toEqual([0, 0.1, 0.5, 1, 2, 5, 10])
  expect(seen(s => (s < 10 ? 1 : 5), 16)).toBe(5)               // 中途变速后，数秒内更新
  expect(seen(() => 1.5, 6)).toBe(null)                         // 不属于常用档位时返回未知
})

test('时间回退时重新估计', () => {
  const p = paceOf({ t: 1000, at: 0 }, 500, 5000)
  expect(p).toEqual({ mark: { t: 500, at: 5000 }, speed: null })
})
