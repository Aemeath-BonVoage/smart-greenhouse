import { expect, test } from 'vitest'
import { Follow, Glide } from '../src/scene/motion'

test('小车在两次上报之间匀速插值，无新消息时停在最后位置', () => {
  const g = new Glide(0)
  g.aim(1, 1000)
  g.aim(2, 1200)                                                 // 消息间隔 0.2 s，移动时长 0.2 s
  const a = g.at(1200), b = g.at(1300), c = g.at(1400)
  expect(b - a).toBeCloseTo(c - b)
  expect(c).toBe(2)
  expect(g.at(9999)).toBe(2)
})

test('平滑跟随无超调，且与帧率无关', () => {
  const run = (fps: number) => {
    const f = new Follow(0, 1), path = [0]
    for (let i = 0; i < fps * 6; i++) path.push(f.step(1, 1 / fps))
    return path
  }
  const path = run(60)
  expect(path[1] - path[0]).toBeLessThan(path[20] - path[19])    // 起始速度低于后续速度
  expect(Math.max(...path)).toBeLessThan(1.001)
  expect(path.at(-1)).toBeCloseTo(1, 2)
  expect(run(30)[30]).toBeCloseTo(path[60], 1)
})
