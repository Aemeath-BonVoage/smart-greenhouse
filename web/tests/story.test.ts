import { expect, test } from 'vitest'
import { DemoSource } from '../src/data/demo'
import { carAt, Recording } from '../src/data/replay'
import { storyOf } from '../src/lib/story'
import type { HouseEvent } from '../src/types'
import { film, TODAY } from './film'

const d = film(), tape = new Recording(d), { acts } = new DemoSource(tape).film
const day = TODAY * 1440, name = (z: number) => `${z} 区`
const at = (h: number, m: number, known = acts) => {
  const now = day + h * 60 + m
  return storyOf([...tape.events].reverse(), known, carAt(d.car, now), now, name, z => !!d.zones[z - 1].doubt[Math.floor(now - d.t)])
}
const doing = (h: number, m: number) => at(h, m)?.steps.find(s => s.state === 'now')?.text

test('偏差突变：检测、派车、测量，判定为传感器偏差', () => {
  expect(at(9, 29)).toBeNull()
  expect(doing(9, 31)).toBe('等待控制器检测')
  expect(doing(9, 33.5)).toBe('小车前往测点')
  expect(doing(9, 36)).toContain('现场测量')
  const s = at(9, 38)!
  expect(s.title).toBe('2 区，传感器偏差突变')
  expect(s.end).toBe('传感器偏高 6.5\u00a0%RH，已校正')
  expect(s.steps.every(x => x.state === 'done')).toBe(true)
  expect(at(10, 0)).toBeNull()                                   // 处理结束后关闭
})

test('开门与洒水：现场测量后判定为湿度实际变化', () => {
  expect(at(13, 2)!.steps[0].text).toContain('侧门开启')
  expect(at(13, 10)!.end).toBe('传感器正常，为湿度实际变化')
  expect(at(16, 31)).toMatchObject({ zone: 4, title: '4 区，地面洒水', end: '传感器正常，为湿度实际变化' })
})

test('传感器已有偏差时，不判定为正常', () => {
  const old = tape.events.map(e => (e.type === 'check' && e.zone === 3 ? { ...e, rh: 6.2, before: 6.5 } : e)).reverse()
  expect(storyOf(old, acts, null, day + 13 * 60 + 10, name, () => false)!.end).toBe('偏差未变，为湿度实际变化')
})

test('通信中断：设备保持开度，恢复后由小车核实传感器', () => {
  expect(doing(20, 10)).toBe('通信中断，设备保持原开度')
  expect(doing(20, 25)).toBe('小车前往测点')
  expect(at(20, 31)!.end).toBe('传感器仍偏高 3.4\u00a0%RH，已校正')
})

test('结论与传感器页采用同一阈值', () => {
  const t = day + 13 * 60 + 10, end = (rh: number, limit: number) =>
    storyOf(tape.events.map(e => (e.type === 'check' && e.zone === 3 ? { ...e, rh, before: rh } : e)).reverse(), acts, null, t, name, () => false, limit)!.end
  expect([end(2.6, 2), end(2.6, 5), end(4, 8)]).toEqual(['偏差未变，为湿度实际变化', '传感器正常，为湿度实际变化', '传感器正常，为湿度实际变化'])
})

test('小车离线时，等待恢复连接', () => {
  const s = storyOf([...tape.events].reverse(), acts, null, day + 9 * 60 + 33.5, name, () => true)!
  expect(s.steps.find(x => x.state === 'now')!.text).toBe('小车离线，恢复连接后前往测点')
})

test('小车尚未派出时，显示等待', () => {
  const dock = { t: 0, x: 0, v: 0, state: 'dock' as const, zone: 0, id: 0 }
  const s = storyOf([...tape.events].reverse(), acts, dock, day + 9 * 60 + 33.5, name, () => true)!
  expect(s.steps.find(x => x.state === 'now')!.text).toBe('等待小车前往测点')
})

test('短时中断不派车，随通信恢复结束', () => {
  const t = day + 600, events: HouseEvent[] = [{ t: t + 1, n: 2, type: 'found', zone: 1 }, { t, n: 1, type: 'lost', zone: 1 }]
  expect(storyOf(events, [], null, t + 2, name, () => false)!.end).toBe('恢复正常')
})

test('非主动触发的事件同样给出步骤', () => {
  const s = at(9, 38, [])!
  expect(s.title).toBe('2 区，湿度读数突变')
  expect(s.steps[0].text).toBe('检测到读数突增 4.0\u00a0%RH')
})

test('更换传感器：恢复通信后现场校准，偏差消除', () => {
  expect(doing(12, 1)).toBe('通信中断，设备保持原开度')
  expect(doing(12, 5.5)).toBe('小车前往测点')
  expect(doing(12, 7)).toContain('现场测量')
  expect(at(12, 11)).toMatchObject({ title: '2 区，更换传感器', end: '偏差已消除，校正值已更新' })
  expect(at(12, 40)).toBeNull()
})
