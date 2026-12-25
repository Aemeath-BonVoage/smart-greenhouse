import { describe, expect, test } from 'vitest'
import { carAt, moveTo, Recording, unpack } from '../src/data/replay'
import type { CarRow, FilmFile } from '../src/types'
import { film, TODAY } from './film'

const d = film(), tape = new Recording(d), day = TODAY * 1440

describe('录像还原为消息', () => {
  test('每分钟一条 state，内容与录像一致', () => {
    const m = tape.between(day + 480, day + 482).flatMap(m => (m.topic === 'state' ? [m.data] : []))
    expect(m.map(s => s.t)).toEqual([day + 481, day + 482])
    const i = day + 482 - d.t
    expect(m[1].out.G).toBe(d.out.G[i])
    expect(m[1].set).toEqual({ T: 16.1, RH: 84 })
    expect(m[1].zones[2]).toMatchObject({ RHfix: d.zones[2].RHfix[i], light: d.zones[2].light[i], doubt: 0, guard: 0 })
    expect(m[1].zones[3].u).toEqual(d.zones[3].u.map(c => c[i]))
  })

  test('事件位于同一分钟的 state 之后，并带有序号', () => {
    expect(tape.between(day + 572, day + 573).map(m => m.topic)).toEqual(['state', 'truth', 'event'])
    expect(tape.events.map(e => e.n)).toEqual(tape.events.map((_, i) => i + 1))
  })

  test('报警在触发与恢复时各推送一次，不提前给出恢复时间', () => {
    const wet = (a: number, b: number) => tape.between(day + a, day + b).flatMap(m => (m.topic === 'alarm' ? [m.data] : []))
    expect(wet(989, 990)).toMatchObject([{ kind: 'wet', zone: 4, end: null }])
    expect(wet(1021, 1022)).toMatchObject([{ kind: 'wet', zone: 4, end: day + 1022 }])
    const first = (at: number) => tape.alarms(day + at)[0]
    expect([first(1000).end, first(1100).end]).toEqual([null, day + 1022])
  })

  test('连续播放时不遗漏、不重复', () => {
    const times = [[0, 0.4], [0.4, 1.2], [1.2, 3]].flatMap(([a, b]) => tape.between(day + a, day + b)).flatMap(m => (m.topic === 'state' ? [m.data.t - day] : []))
    expect(times).toEqual([1, 2, 3])
  })

  test('还原整列相同的数据，并为报警补充棚号', () => {
    const file = { ...d, zones: d.zones.map(z => ({ ...z, guard: 0, u: z.u.map((c, i) => (i === 5 ? 0 : c)) })), alarms: d.alarms.map(({ house, ...a }) => a) } as FilmFile
    const back = unpack(file)
    expect([back.zones[2].guard, back.zones[2].u[5]].map(c => [c.length, c.every(v => v === 0)])).toEqual([[d.out.T.length, true], [d.out.T.length, true]])
    expect(back.zones[2].u[0]).toEqual(d.zones[2].u[0])
    expect(back.alarms).toEqual(d.alarms)
  })

  test('播放日期平移至今天', () => {
    const m = moveTo(d, TODAY + 40), by = 40 * 1440
    expect([m.t, m.play, m.events[0].t, m.car[3][0]]).toEqual([d.t, d.play, d.events[0].t, d.car[3][0]].map(t => t + by))
    expect(m.acts[1]).toMatchObject({ type: 'door', from: d.acts[1].from + by, to: d.acts[1].to + by })
    expect(m.alarms.map(a => a.end)).toEqual(d.alarms.map(a => (a.end === null ? null : a.end + by)))
  })

  test('历史数据与时间对齐，通信中断期间为空', () => {
    const h = tape.history(1, day - 100, day)
    expect([h.t[0], h.t.at(-1), h.t.length]).toEqual([day - 100, day, 101])
    expect(h.soil[50]).toBe(d.zones[0].soil[day - 50 - d.t])
    expect(tape.history(1, 0, d.t + 10).t[0]).toBe(d.t)          // 录像起始时刻之前无数据
    expect(tape.history(1, d.t - 500, d.t - 1).t).toEqual([])
    const lost = tape.history(1, day + 1200, day + 1230)
    expect(lost.RHfix.map(v => v === null)).toEqual(lost.t.map(t => t >= day + 1203 && t < day + 1225))
    expect(lost.truth.RH.every(v => v !== null)).toBe(true)
  })

  test('统计值按逐分钟数据计算，不受合并影响', () => {
    const all = tape.history(4, 0, day + 1439, 100).stats!, z = d.zones[3]
    expect(all.RH).toEqual([Math.min(...z.RHfix), expect.closeTo(z.RHfix.reduce((s, v) => s + v, 0) / z.RHfix.length, 6), Math.max(...z.RHfix)])
    expect(all.wet).toBe(z.RHfix.filter(v => v > 90).length)
    expect(all.on).toEqual(z.u.map(u => u.filter(v => v >= 0.005).length))
    expect(tape.history(4, 0, day + 1439, 100, 85).stats!.wet).toBe(z.RHfix.filter(v => v > 85).length)
  })
})

describe('小车位置', () => {
  const rows: CarRow[] = [[0, 0, 0, 'dock', 0, 0], [10, 0, 0.3, 'drive', 2, 7], [10.5, 9, 0, 'wait', 2, 7], [11.5, 10.8, 0.3, 'drive', 2, 7],
    [11.9, 18, 0, 'align', 2, 7]]

  test('行驶时按时间插值', () => {
    expect(carAt(rows, 10.25)).toMatchObject({ x: 4.5, state: 'drive', zone: 2 })
    expect(carAt(rows, 11.7).x).toBeCloseTo(14.4)
  })

  test('停止时位置不变，到达下一位置前才开始移动', () => {
    expect(carAt(rows, 5).x).toBe(0)
    expect(carAt(rows, 11.3).x).toBe(9)                          // 1.8 m 需 0.1 分钟，11.4 时开始移动
    expect(carAt(rows, 11.45).x).toBeCloseTo(9.9)
  })

  test('超出录像范围时保持首尾位置', () => {
    expect(carAt(rows, -5).x).toBe(0)
    expect(carAt(rows, 99)).toMatchObject({ x: 18, state: 'align' })
  })
})
