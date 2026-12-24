/** 大棚状态管理：重连补数、切换大棚、离线缓存、升级进度 */
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { nextTick } from 'vue'
import { Refused, type Listener, type Source } from '../src/data/source'
import { useHouse } from '../src/stores/house'
import { useUpgrade } from '../src/stores/upgrade'
import type { Alarm, CommandRecord, HouseItem, Info, Message, Snapshot, State } from '../src/types'
import { fakeBrowser } from './browser'
import { film } from './film'

const online = { esp32: true, car: true, sim: false }, at = (t: number) => ({ t }) as State
const item = (id: string): HouseItem => ({ id, name: `${id} 号大棚`, online, state: null, alarms: 0 })
const snap = (t: number, alarms: Alarm[] = []): Snapshot => ({ state: at(t), car: null, online, info: null, alarms })
const alarm = (id: number, house = '1'): Alarm => ({ id, house, kind: 'wet', zone: 1, level: 1, t: 90, end: null, seen: null })
const settle = () => vi.advanceTimersByTimeAsync(0)

let on: Listener, box: ReturnType<typeof fakeBrowser>
function start(own: Partial<Source> = {}) {
  const source = {
    open: (l: Listener) => { on = l; return () => {} }, enter: vi.fn(), houses: async () => [item('1'), item('2')], state: async () => snap(100),
    settings: async () => film(1).settings, events: async () => [], alarms: async () => [], commands: async () => [], seen: async () => {}, ...own,
  } as unknown as Source
  const house = useHouse()
  house.start(source)
  return { house, source }
}
const push = (m: Message) => on.message(m), up = (on1 = true) => on.link({ up: on1, retryAt: on1 ? null : 1 })

beforeEach(() => { vi.useFakeTimers(); box = fakeBrowser(); setActivePinia(createPinia()) })
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })

describe('数据补齐', () => {
  test('每次连接后获取快照，期间到达的推送优先', async () => {
    let answer!: (s: Snapshot) => void
    const state = vi.fn(() => new Promise<Snapshot>(r => { answer = r }))
    const { house } = start({ state })
    up()
    await settle()
    answer(snap(100))
    await settle()
    expect([house.id, house.now, house.ready]).toEqual(['1', 100, true])

    up(false)
    up()
    await settle()
    expect(state).toHaveBeenCalledTimes(2)
    push({ house: '1', topic: 'state', data: at(131) })
    answer(snap(130))
    await settle()
    expect(house.now).toBe(131)
  })

  test('离线启动时显示缓存及其时间，连接后更新并重新缓存', async () => {
    box.local.setItem('gh-houses', JSON.stringify([item('1')]))
    box.local.setItem('gh-last-1', JSON.stringify({ at: 5000, state: at(50), info: null, settings: null, alarms: [alarm(3)], online }))
    const { house } = start({ state: async () => snap(100, [alarm(4)]) })
    expect([house.id, house.now, house.at, house.link.up]).toEqual(['1', 50, 5000, false])
    expect(house.unseen.map(a => a.id)).toEqual([3])
    up()
    await settle()
    expect([house.now, house.at]).toEqual([100, Date.now()])
    expect(JSON.parse(box.local.getItem('gh-last-1') as string)).toMatchObject({ state: { t: 100 }, settings: { name: '1 号大棚' } })
  })

  test('删除当前大棚后切换至剩余大棚，并清除本机缓存', async () => {
    const list = [item('1'), item('2')], dropHouse = vi.fn(async () => { list.splice(0, 1) })
    box.local.setItem('gh-house', '1')
    const { house } = start({ houses: async () => [...list], dropHouse })
    up()
    await settle()
    expect(house.id).toBe('1')
    await house.dropHouse()
    await settle()
    expect([house.id, box.local.getItem('gh-last-1'), box.local.getItem('gh-house'), dropHouse.mock.calls.length]).toEqual(['2', null, null, 1])
    await house.dropHouse()
    await settle()
    expect([house.none, house.state]).toEqual([true, null])
  })

  test('缓存损坏时视为无缓存', () => {
    box.local.setItem('gh-houses', '{损坏')
    expect([start().house.houses, useHouse().state]).toEqual([null, null])
  })

  test('时间回退表示重新开始，清除原有事件与报警', async () => {
    const { house } = start()
    up()
    await settle()
    push({ house: '1', topic: 'event', data: { t: 99, n: 8, type: 'lost', zone: 1 } })
    push({ house: '1', topic: 'state', data: at(20) })
    expect(house.events.list).toEqual([])
  })
})

describe('多个大棚', () => {
  test('切换后不再接收原大棚的数据，其报警仍然提醒', async () => {
    const { house, source } = start()
    up()
    await settle()
    house.pick('2')
    expect(house.state).toBeNull()
    expect(source.enter).toHaveBeenLastCalledWith('2')
    await settle()
    push({ house: '1', topic: 'state', data: at(500) })
    expect(house.now).toBe(100)
    push({ house: '1', topic: 'alarm', data: alarm(9, '1') })
    expect(house.rang?.id).toBe(9)
    expect(house.unseen).toEqual([])                             // 不与当前大棚的数据混合
    expect(box.local.getItem('gh-house')).toBe('2')              // 下次启动时仍选中该大棚
  })

  test('无大棚时给出提示，控制器接入后自动显示', async () => {
    let list: HouseItem[] = []
    const { house } = start({ houses: async () => list })
    up()
    await settle()
    expect([house.none, house.state]).toEqual([true, null])
    list = [item('7')]
    push({ house: '7', topic: 'online', data: online })
    await settle()
    expect([house.none, house.id, house.now]).toEqual([false, '7', 100])
  })
})

test('标为已处理时先更新界面，失败则恢复；已处理的报警不重复提醒', async () => {
  const { house } = start({ alarms: async () => [alarm(1), alarm(2)], seen: async () => { throw new Refused('无法连接服务器') } })
  up()
  await settle()
  const done = house.seen('演示账号', 1).catch((e: Error) => e.message)
  expect(house.unseen.map(a => a.id)).toEqual([2])
  expect(await done).toBe('无法连接服务器')
  expect(house.unseen.map(a => a.id)).toEqual([2, 1])
  push({ house: '1', topic: 'alarm', data: { ...alarm(1), end: 95 } })
  expect(house.rang).toBeNull()
  expect(house.active.map(a => a.id)).toEqual([2])
})

test('湿度报警阈值取自设置，报警关闭时为空', async () => {
  const { house } = start(), book = film(1).settings
  expect(house.wetLimit).toBe(90)                                // 尚未获取设置
  up()
  await settle()
  push({ house: '1', topic: 'settings', data: { ...book, alarms: { ...book.alarms, wet: { on: true, limit: 85, minutes: 30 } } } })
  expect(house.wetLimit).toBe(85)
  push({ house: '1', topic: 'settings', data: { ...book, alarms: { ...book.alarms, wet: { on: false, limit: 85 } } } })
  expect(house.wetLimit).toBeNull()
})

describe('固件升级', () => {
  const info = (version: string): Info => ({ version, chip: '', ip: '', boot: 'update' })
  const reply = (ok: boolean, why: string | null = null) => push({ house: '1', topic: 'command', data: { id: 7, t: 100, time: '', who: '', command: { type: 'update' }, ok, why } as CommandRecord })
  async function begin(own: Partial<Source> = {}) {
    start({ send: async () => 7, ...own })
    up()
    await settle()
    const u = useUpgrade()
    u.start('1.2.0')
    await settle()
    return u
  }

  test('依次经历：接受指令、离线、以新版本上线、上报成功', async () => {
    const u = await begin({ events: async () => [{ t: 10, n: 4, type: 'update', ok: true }] })                 // 上一次升级留下的记录
    expect(u.stage).toBe('send')
    reply(true)
    expect(u.stage).toBe('load')
    push({ house: '1', topic: 'online', data: { ...online, esp32: false } })
    await nextTick()
    expect(u.stage).toBe('boot')
    push({ house: '1', topic: 'event', data: { t: 100, n: 5, type: 'boot', reason: 'update' } })
    push({ house: '1', topic: 'info', data: info('1.2.0') })
    await nextTick()
    expect([u.stage, u.busy]).toEqual(['trial', true])
    push({ house: '1', topic: 'event', data: { t: 101, n: 6, type: 'update', ok: true, version: '1.2.0' } })
    await nextTick()
    expect([u.stage, u.busy]).toEqual(['ok', false])
  })

  test('版本回滚、指令被拒绝、长时间无响应时均给出原因', async () => {
    let u = await begin()
    reply(true)
    push({ house: '1', topic: 'event', data: { t: 101, n: 5, type: 'update', ok: false, why: '1.2.0 版运行异常，已回滚至 1.1.0 版' } })
    await nextTick()
    expect([u.stage, u.why]).toEqual(['bad', '1.2.0 版运行异常，已回滚至 1.1.0 版'])

    setActivePinia(createPinia())
    u = await begin({ send: async () => { throw new Refused('控制器离线，无法下发指令') } })
    expect([u.stage, u.why]).toEqual(['bad', '控制器离线，无法下发指令'])

    setActivePinia(createPinia())
    u = await begin()
    reply(true)
    await vi.advanceTimersByTimeAsync(6 * 60_000)
    expect([u.stage, u.why]).toEqual(['bad', expect.stringContaining('无响应')])
  })
})
