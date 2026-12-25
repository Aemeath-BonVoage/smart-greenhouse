/** 检查 public/demo.json 是否有效，重新录制后应首先运行 */
import { expect, test } from 'vitest'
import text from '../public/demo.json?raw'
import { DemoSource } from '../src/data/demo'
import { Recording, unpack } from '../src/data/replay'
import { KINDS } from '../src/lib/alarms'
import { DEVICES, type FilmFile } from '../src/types'

const d = unpack(JSON.parse(text) as FilmFile), end = d.t + d.out.T.length - 1

test('各列等长且均为数值', () => {
  const n = d.out.T.length, bad: string[] = []
  const look = (name: string, c?: number[]) => { if (c?.length !== n || !c.every(Number.isFinite)) bad.push(name) }
  for (const k of ['T', 'RH', 'G'] as const) look(`out.${k}`, d.out[k])
  expect([d.zones.length, d.truth.length]).toEqual([4, 4])
  d.zones.forEach((z, i) => {
    for (const k of ['T', 'RH', 'CO2', 'soil', 'RHfix', 'CO2fix', 'sd', 'light', 'doubt', 'lost', 'guard', 'manual'] as const) look(`zones[${i}].${k}`, z[k])
    for (const k of ['T', 'RH', 'CO2', 'soil'] as const) look(`truth[${i}].${k}`, d.truth[i][k])
    DEVICES.forEach((name, k) => look(`zones[${i}].u ${name}`, z.u[k]))
    z.left?.forEach((c, k) => look(`zones[${i}].left[${k}]`, c))
  })
  expect(bad).toEqual([])
})

test('时间为 1970 年起的分钟数，事件位于录像范围内并按时间排序', () => {
  expect(d.t).toBeGreaterThan(20_000_000)
  expect(d.play).toBeGreaterThanOrEqual(d.t)
  expect(end - d.play).toBeGreaterThan(600)
  for (const list of [d.events.map(e => e.t), d.car.map(r => r[0])]) {
    expect(list).toEqual([...list].sort((a, b) => a - b))
    expect([list[0] >= d.t - 1440, list.at(-1)! <= end + 1]).toEqual([true, true])
  }
  expect(new Set(d.alarms.map(a => a.id)).size).toBe(d.alarms.length)
  expect(d.alarms.every(a => KINDS.includes(a.kind) && (a.end === null || a.end >= a.t))).toBe(true)
})

test('包含大棚资料、报警阈值与控制器信息', () => {
  expect(d.settings.zones).toHaveLength(4)
  expect(Object.keys(d.settings.alarms).sort()).toEqual([...KINDS].sort())
  expect(Object.values(d.settings.rated).every(Number.isFinite)).toBe(true)
  expect(d.info.version).toMatch(/^\d+\.\d+/)
})

test('包含仿真控制台的全部操作', () => {
  expect(d.acts.map(a => a.type).sort()).toEqual(['door', 'jump', 'mute', 'splash', 'swap'])
  const missing = new DemoSource(new Recording(d)).film.acts.filter(a => !d.events.some(e =>
    'zone' in e && e.zone === a.zone && e.type === (a.type === 'mute' || a.type === 'swap' ? 'lost' : 'doubt') && e.t >= a.from && e.t <= a.from + 30))
  expect(missing).toEqual([])
})
