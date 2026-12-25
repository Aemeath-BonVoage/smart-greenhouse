/** 演示模式：播放录像，操作仅保存在内存中 */
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { DemoSource, NOT_KEPT } from '../src/data/demo'
import { Recording } from '../src/data/replay'
import type { Message } from '../src/types'
import { film, TODAY } from './film'

const d = film(), day = TODAY * 1440
let got: Message[], source: DemoSource, stop: () => void
const last = <T extends Message['topic']>(topic: T) => got.findLast(m => m.topic === topic)!.data as Extract<Message, { topic: T }>['data']

beforeEach(() => {
  vi.useFakeTimers()
  got = []
  source = new DemoSource(new Recording(d))
  stop = source.open({ message: m => got.push(m), link: () => {} })
})
afterEach(() => { stop(); vi.useRealTimers() })

test('录像未提供作物信息时使用示例数据，已提供时保持不变', async () => {
  const bare = { ...d, settings: { ...d.settings, zones: d.settings.zones.map((z, i) => ({ ...z, crop: i ? '' : '番茄', since: '' })) } }
  const { zones } = await new DemoSource(new Recording(bare)).settings()
  expect(zones.map(z => z.crop)).toEqual(['番茄', '生菜', '油麦菜', '生菜'])
  expect(Date.parse(zones[1].since) / 86_400_000).toBe(TODAY - 26)
})

test('默认速度为 1 分钟/秒，支持变速、暂停与循环播放', async () => {
  vi.advanceTimersByTime(3200)                                   // 增加微小步长，避免 0.2 累加产生的舍入误差
  expect(last('state').t).toBe(d.play + 3)
  await source.sim({ type: 'speed', value: 10 })
  vi.advanceTimersByTime(1000)
  expect(last('state').t).toBe(d.play + 13)
  await source.sim({ type: 'speed', value: 0 })
  vi.advanceTimersByTime(5000)
  expect(last('state').t).toBe(d.play + 13)
  source.film.seek(source.film.to)
  await source.sim({ type: 'speed', value: 1 })
  vi.advanceTimersByTime(2000)
  expect(last('state').t).toBeLessThan(d.play + 5)
})

test('手动控制覆盖录像数据，剩余时间递减，到时恢复自动', async () => {
  const id = await source.send({ type: 'device', zone: 3, device: 'mist', value: 1, minutes: 5 })
  expect(last('command')).toMatchObject({ id, ok: true, why: NOT_KEPT, command: { minutes: 5 } })
  expect(last('state').zones[2]).toMatchObject({ manual: 1 << 5 })
  expect([last('state').zones[2].u[5], last('state').zones[2].left[5]]).toEqual([1, 5])
  vi.advanceTimersByTime(2200)
  expect(last('state').zones[2].left[5]).toBe(3)
  vi.advanceTimersByTime(4000)
  expect(last('state').zones[2]).toMatchObject({ manual: 0 })
  expect(d.zones[2].u[5].every(v => v === 0)).toBe(true)         // 录像数据未被修改
})

test('设置逐层合并，可传入响应式对象；其余报警规则不变', async () => {
  const { reactive } = await import('vue'), before = (await source.settings()).alarms
  await source.change(reactive({ zones: d.settings.zones.map(z => ({ ...z, crop: '番茄' })) }))
  await source.change({ alarms: { wet: { on: false } } })
  const now = await source.settings()
  expect(now.zones.map(z => z.crop)).toEqual(['番茄', '番茄', '番茄', '番茄'])
  expect(now.alarms).toEqual({ ...before, wet: { ...before.wet, on: false } })
  expect(last('command')).toMatchObject({ command: { type: 'settings', alarms: { wet: { on: false } } } })
})

test('通信中断的分区不能手动控制，可恢复自动', async () => {
  source.film.seek(day + 1210)
  await source.send({ type: 'device', zone: 1, device: 'fan', value: 1 })
  expect(last('command')).toMatchObject({ ok: false, why: '该分区通信中断，设备无法控制' })
  await source.send({ type: 'device', zone: 1, device: 'fan', value: null })
  expect(last('command')).toMatchObject({ ok: true })
})

test('未设置时长时保持手动，直至全部恢复自动', async () => {
  await source.send({ type: 'device', zone: 1, device: 'fan', value: 0.6 })
  vi.advanceTimersByTime(60_000)
  expect(last('state').zones[0]).toMatchObject({ manual: 1 << 1 })
  expect(last('state').zones[0].left[1]).toBe(0)
  await source.send({ type: 'auto' })
  expect(last('state').zones[0].manual).toBe(0)
})

test('修改计划后，当前设定值随所在时段更新', async () => {
  await source.send({ type: 'plan', plan: [[0, 12, 80], [d.play % 1440 + 2, 18, 75]] })
  expect(last('state').set).toEqual({ T: 12, RH: 80 })
  vi.advanceTimersByTime(2200)
  expect(last('state').set).toEqual({ T: 18, RH: 75 })
})

test('派车流程：前往、测量、返回；录像中小车有任务时拒绝', async () => {
  await source.send({ type: 'car', zone: 2 })
  vi.advanceTimersByTime(3000)
  expect(last('car')).toMatchObject({ x: 18, state: 'measure', zone: 2 })
  vi.advanceTimersByTime(5000)
  expect(last('car')).toMatchObject({ x: 0, state: 'dock' })
  source.film.seek(day + 572)                                    // 录像在 1 分钟后将派车
  await source.send({ type: 'car', zone: 2 })
  expect(last('command')).toMatchObject({ ok: false, why: expect.stringContaining('正在执行任务') })
})

test('报警标为已处理后记录处理人，恢复推送时保留', async () => {
  source.film.seek(day + 995)
  const open = (await source.alarms()).filter(a => !a.seen)
  expect(open.map(a => a.kind)).toEqual(['wet', 'bias'])
  await source.seen(open[0].id)
  expect((await source.alarms()).filter(a => !a.seen).map(a => a.kind)).toEqual(['bias'])
  source.film.seek(day + 1022)
  expect(last('alarm')).toMatchObject({ kind: 'wet', end: day + 1022, seen: '演示账号' })
  await source.seen()
  expect((await source.houses())[0].alarms).toBe(0)
})

test('农事记录、成员与资料的修改均写入操作记录', async () => {
  const note = await source.addNote({ zone: 2, kind: 'spray', text: '测试', t: d.play })
  expect((await source.notes())[0]).toEqual(note)
  await source.dropNote(note.id)
  expect((await source.notes()).some(n => n.id === note.id)).toBe(false)

  await source.addMember('测试用户', '', 'viewer')
  await expect(source.addMember('测试用户', '', 'viewer')).rejects.toThrow('用户名已存在')
  await source.editMember('测试用户', { role: 'operator' })
  expect((await source.members()).at(-1)).toEqual({ name: '测试用户', role: 'operator', last: null })
  await source.dropMember('测试用户')
  await source.change({ name: '东区大棚' })
  expect(last('settings').name).toBe('东区大棚')
  expect((await source.commands()).slice(0, 4).map(r => r.command.type)).toEqual(['settings', 'member', 'member', 'member'])
  expect(d.settings.name).toBe('1 号大棚')
})

test('升级流程：离线、以新版本上线、上报成功', async () => {
  const { version } = await source.firmware()
  await source.send({ type: 'update' })
  expect(last('command').command).toEqual({ type: 'update', version })
  vi.advanceTimersByTime(4500)
  expect(last('online').esp32).toBe(false)
  const { t } = last('state')
  vi.advanceTimersByTime(3000)
  expect(last('state').t).toBe(t)                                // 重启期间无新数据
  vi.advanceTimersByTime(1000)
  expect([last('online').esp32, last('info').version, last('info').boot]).toEqual([true, version, 'update'])
  vi.advanceTimersByTime(5000)
  expect((await source.events()).slice(0, 2)).toMatchObject([{ type: 'update', ok: true, version }, { type: 'boot', reason: 'update' }])
})
