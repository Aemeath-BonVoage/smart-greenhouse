import { describe, expect, test } from 'vitest'
import { DemoSource } from '../src/data/demo'
import { carAt, Recording } from '../src/data/replay'
import { storyOf } from '../src/lib/story'
import type { Act, CarState, HouseEvent } from '../src/types'
import { film, TODAY } from './film'

const d = film(), tape = new Recording(d), { acts } = new DemoSource(tape).film
const day = TODAY * 1440, name = (z: number) => `${z} 区`
const at = (h: number, m: number, known = acts) => {
  const now = day + h * 60 + m
  return storyOf([...tape.events].reverse(), known, carAt(d.car, now), now, name, z => tape.state(now).zones[z - 1])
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
  expect(storyOf(old, acts, null, day + 13 * 60 + 10, name, () => undefined)!.end).toBe('偏差未变，为湿度实际变化')
})

test('通信中断：设备保持开度，恢复后由小车核实传感器', () => {
  expect(doing(20, 10)).toBe('通信中断，设备保持原开度')
  expect(doing(20, 25)).toBe('小车前往测点')
  expect(at(20, 31)!.end).toBe('传感器仍偏高 3.4\u00a0%RH，已校正')
})

test('结论与传感器页采用同一阈值', () => {
  const t = day + 13 * 60 + 10, end = (rh: number, limit: number) =>
    storyOf(tape.events.map(e => (e.type === 'check' && e.zone === 3 ? { ...e, rh, before: rh } : e)).reverse(), acts, null, t, name, () => undefined, limit)!.end
  expect([end(2.6, 2), end(2.6, 5), end(4, 8)]).toEqual(['偏差未变，为湿度实际变化', '传感器正常，为湿度实际变化', '传感器正常，为湿度实际变化'])
})

test('小车离线时，等待恢复连接', () => {
  const s = storyOf([...tape.events].reverse(), acts, null, day + 9 * 60 + 33.5, name, () => ({ doubt: 1, lost: 0, RH: 90 }))!
  expect(s.steps.find(x => x.state === 'now')!.text).toBe('小车离线，恢复连接后前往测点')
})

test('小车尚未派出时，显示等待', () => {
  const dock = { t: 0, x: 0, v: 0, state: 'dock' as const, zone: 0, id: 0 }
  const s = storyOf([...tape.events].reverse(), acts, dock, day + 9 * 60 + 33.5, name, () => ({ doubt: 1, lost: 0, RH: 90 }))!
  expect(s.steps.find(x => x.state === 'now')!.text).toBe('等待小车前往测点')
})

test('短时中断不派车，随通信恢复结束', () => {
  const t = day + 600, events: HouseEvent[] = [{ t: t + 1, n: 2, type: 'found', zone: 1 }, { t, n: 1, type: 'lost', zone: 1 }]
  expect(storyOf(events, [], null, t + 2, name, () => undefined)!.end).toBe('恢复正常')
})

test('处理进度不倒退：小车测量完成、结果尚未返回时，停留在判定原因', () => {
  const seen = new Set<string>()
  let last = { key: '', done: 0 }
  for (let m = 7 * 60; m < 22 * 60; m += 0.1) {
    const s = at(0, m)
    if (!s) continue
    const key = `${s.title} ${s.steps[0].at}`, done = s.steps.filter(x => x.state === 'done').length
    if (key === last.key) expect(done, `${key} 第 ${m.toFixed(1)} 分钟`).toBeGreaterThanOrEqual(last.done)
    if (s.steps.find(x => x.state === 'now')?.text === '判定原因') seen.add(key)
    last = { key, done }
  }
  expect(seen.size).toBe(5)                                      // 突变、更换、开门、洒水、通信中断各一次
})

describe('特殊情形', () => {
  /** events 按时间先后给出，时间相对于 t0；z 为分区的最新数据 */
  const t0 = day + 600, dock: CarState = { t: 0, x: 0, v: 0, state: 'dock', zone: 0, id: 0 }
  type Bare = HouseEvent extends infer E ? E extends HouseEvent ? Omit<E, 'n'> : never : never
  const tell = (now: number, events: Bare[], acts: Act[], z = { doubt: 0, lost: 0, RH: 85 }, car: CarState | null = dock, probe?: { zone: number; t: number }) =>
    storyOf(events.map((e, n) => ({ ...e, t: t0 + e.t, n }) as HouseEvent).reverse(), acts.map(a => ({ ...a, from: t0 + a.from, to: t0 + a.to })), car && { ...car }, t0 + now, name, () => z, undefined, probe && { ...probe, t: t0 + probe.t })
  const now = (s: ReturnType<typeof tell>) => s?.steps.find(x => x.state === 'now')?.text
  const check = (t: number): Bare => ({ t, type: 'check', zone: 1, rh: 0.4, co2: 5, before: 0.5, after: 0.4 })

  test('控制器在通信中断期间重启，恢复后不再上报通信恢复，以重启时间为准', () => {
    const events: Bare[] = [{ t: 0, type: 'lost', zone: 1 }, { t: 20, type: 'boot', reason: 'power' }]
    expect(now(tell(21, events, [], { doubt: 0, lost: 1, RH: 85 }))).toBe('通信中断，设备保持原开度')
    expect(now(tell(24, events, [], { doubt: 1, lost: 0, RH: 85 }))).toBe('等待小车前往测点')
    const s = tell(30, [...events, check(29)], [])!
    expect([s.steps[1], s.end]).toEqual([{ text: '通信恢复', at: t0 + 20, state: 'done' }, '传感器正常'])
    expect(tell(60, [...events, check(29)], [])).toBeNull()
  })

  test('抑制期内不检测突变：说明原因，派车后给出结论', () => {
    const door: Act[] = [{ type: 'door', zone: 1, from: 0, to: 30 }], boot: Bare[] = [{ t: -20, type: 'boot', reason: 'power' }]
    expect(now(tell(5, [], door))).toBe('等待控制器检测')
    expect(now(tell(5, boot, door))).toBe('抑制期内，暂不检测突变')
    expect(now(tell(5, [{ t: -5, type: 'lost', zone: 1 }], door, { doubt: 0, lost: 1, RH: 85 }))).toBe('通信中断，暂不检测突变')
    const s = tell(26, boot, door, { doubt: 1, lost: 0, RH: 80 })!
    expect(s.steps.slice(0, 2).map(x => x.text)).toEqual(['侧门开启，冷空气进入', '抑制期内不检测突变，直接安排校准'])
    expect(now(s)).toBe('等待小车前往测点')
    expect(tell(32, [...boot, check(31)], door)!.end).toBe('传感器正常，为湿度实际变化')
    expect(tell(32, [{ t: -10, type: 'doubt', zone: 2, jump: 6 }], door)!.steps[1].text).toBe('等待控制器检测')            // 其他分区的抑制期不影响本分区
  })

  test('扰动结束后才检测到突变时，说明为扰动结束引起', () => {
    const first = (type: 'door' | 'splash', jump: number) => { const s = tell(25, [{ t: 24, type: 'doubt', zone: 1, jump }], [{ type, zone: 1, from: 0, to: 20 }])!; return [s.steps[0].text, s.steps[0].at! - t0] }
    expect(first('splash', -7.8)).toEqual(['洒水结束，湿度回落', 20])
    expect(first('splash', 6)).toEqual(['地面洒水，湿度上升', 0])
    expect(first('door', 5)).toEqual(['侧门关闭，湿度回升', 20])
  })

  test('小车测量完成后先行离开，结果尚未到达时，停留在判定原因', () => {
    const events: Bare[] = [{ t: 0, type: 'doubt', zone: 1, jump: 6 }], z = { doubt: 1, lost: 0, RH: 90 }, probe = { zone: 1, t: 4.9 }
    const car = (state: CarState['state'], zone = 0) => now(tell(5, events, [], z, { ...dock, x: 6, state, zone }, probe))
    expect([car('measure', 1), car('idle'), car('back'), car('wait'), car('dock'), car('drive', 2)]).toEqual(['现场测量 3 分钟', '判定原因', '判定原因', '判定原因', '判定原因', '判定原因'])
    expect(now(tell(5, events, [], z, { ...dock, x: 6, state: 'idle' }))).toBe('判定原因')                            // 刷新页面后没有测量时的记录
    expect(now(tell(5, [...events, check(5)], [], z, { ...dock, x: 6, state: 'back' }, probe))).toBeUndefined()
    expect(now(tell(5, events, [], z, null, probe))).toBe('小车离线，恢复连接后前往测点')
  })

  test('小车从其他分区返回，或测量在通信恢复之前已开始，不视为已测量', () => {
    const events: Bare[] = [{ t: 0, type: 'lost', zone: 1 }, { t: 1, type: 'found', zone: 1 }], z = { doubt: 1, lost: 0, RH: 85 }, back: CarState = { ...dock, x: 5, state: 'back' }
    expect(now(tell(16, events, [], z, back, { zone: 4, t: 14.9 }))).toBe('等待小车前往测点')
    expect(now(tell(5, events, [], z, back, { zone: 1, t: 2.5 }))).toBe('等待小车前往测点')
  })

  test('小车未返回结果后，依次显示重新派车、离线、前往与测量', () => {
    const events: Bare[] = [{ t: 0, type: 'doubt', zone: 1, jump: 6 }, { t: 41, type: 'late', zone: 1 }], z = { doubt: 1, lost: 0, RH: 90 }
    expect(now(tell(45, events, [], z))).toBe('小车未返回结果，15 分钟后重新派车')
    expect(now(tell(45, events, [], z, null))).toBe('小车离线，恢复连接后前往测点')
    expect(now(tell(58, events, [], z, { ...dock, x: 3, state: 'drive', zone: 1 }))).toBe('小车前往测点')
    expect(now(tell(60, events, [], z, { ...dock, x: 6, state: 'measure', zone: 1 }))).toContain('现场测量')
    expect(now(tell(70, events, [], z))).toBe('等待小车前往测点')
  })

  test('读数处于上限、测量结果无法使用时说明原因', () => {
    const events: Bare[] = [{ t: 0, type: 'doubt', zone: 1, jump: 6 }], full = { doubt: 1, lost: 0, RH: 100 }
    expect(now(tell(1, events, [], full))).toBe('等待小车前往测点')
    expect(now(tell(12, events, [], full))).toBe('读数已达上限，湿度下降后重新测量')
    expect(now(tell(12, events, [], { ...full, RH: 97 }))).toBe('等待小车前往测点')
  })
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
