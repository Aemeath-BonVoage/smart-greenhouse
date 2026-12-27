/** 大棚状态管理：重连补数、切换大棚、离线缓存、升级进度 */
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { nextTick } from 'vue'
import { Refused, type Listener, type Source } from '../src/data/source'
import { useHouse } from '../src/stores/house'
import { useUpgrade } from '../src/stores/upgrade'
import type { Alarm, CarState, CommandRecord, HouseEvent, HouseItem, Info, Message, Note, SimCommand, Snapshot, State } from '../src/types'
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
    settings: async () => film(1).settings, events: async () => [], alarms: async () => [], commands: async () => [], seen: async () => {}, sim: async () => {}, ...own,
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

  test('时间回退表示重新开始，清除原有事件与报警；已打开的农事记录重新获取', async () => {
    const notes = vi.fn(async () => [{ id: 4, t: 10 } as Note])
    const { house } = start({ notes })
    up()
    await settle()
    push({ house: '1', topic: 'event', data: { t: 99, n: 8, type: 'lost', zone: 1 } })
    push({ house: '1', topic: 'state', data: at(20) })
    expect(house.events.list).toEqual([])
    await settle()
    expect(notes).not.toHaveBeenCalled()

    house.notes.reload()
    await settle()
    push({ house: '1', topic: 'state', data: at(5) })
    await settle()
    expect([house.notes.list.map(n => n.id), house.notes.loaded, notes.mock.calls.length]).toEqual([[4], true, 2])
  })

  test('离线期间已处理、已恢复或已清除的报警，连接后不再列为未处理', async () => {
    const old = [alarm(3), { ...alarm(5), end: 95 }, { ...alarm(7), seen: '他人', end: 95 }]
    box.local.setItem('gh-houses', JSON.stringify([item('1')]))
    box.local.setItem('gh-last-1', JSON.stringify({ at: 5000, state: at(50), info: null, settings: null, alarms: old, online }))
    const { house } = start({ state: async () => snap(100, [alarm(11)]), alarms: async () => [alarm(11), { ...alarm(9), end: 60, seen: '他人' }] })
    expect(house.unseen.map(a => a.id)).toEqual([5, 3])
    up()
    await settle()
    expect([house.unseen.map(a => a.id), house.active.map(a => a.id), house.alarms.list.map(a => a.id)]).toEqual([[11], [11], [11, 9]])
    expect(JSON.parse(box.local.getItem('gh-last-1') as string).alarms.map((a: Alarm) => a.id)).toEqual([11])
  })

  test('较早的报警不在最新一页内时，以快照判断是否仍未处理', async () => {
    const page = Array.from({ length: 50 }, (_, i) => ({ ...alarm(200 - i), end: 95, seen: '他人' }))
    let live = [alarm(20), alarm(30)], answer: () => void = () => {}
    const { house } = start({ state: async () => { await new Promise<void>(r => { answer = r }); return snap(100, live) }, alarms: async () => page })
    up(); await settle(); answer(); await settle()
    expect(house.unseen.map(a => a.id)).toEqual([30, 20])
    live = [alarm(20)]
    up(false); up(); await settle()
    push({ house: '1', topic: 'alarm', data: alarm(201) })                                  // 获取快照期间触发的报警予以保留
    answer(); await settle()
    expect(house.unseen.map(a => a.id)).toEqual([201, 20])
  })

  test('仿真在断线期间重新启动：无论新的时间早晚，均不保留上一次运行的记录', async () => {
    let t = 500, first = 100
    const events = async () => Array.from({ length: 50 }, (_, i) => ({ t, n: first - i, type: 'lost', zone: 1 }) as HouseEvent)
    const { house } = start({ state: async () => snap(t), events })
    up(); await settle()
    await house.sim({ type: 'jump', zone: 2, value: 6 } as SimCommand)
    expect([house.events.list[0].n, house.acts.length]).toEqual([100, 1])
    for (const [now, n] of [[300, 200], [900, 300]]) {
      t = now; first = n
      up(false); up(); await settle()
      expect([house.now, house.events.list.length, house.events.list[0].n, house.acts.length]).toEqual([now, 50, n, 0])
    }
  })

  test('后端已启动而控制器尚未上报时，收到首条状态后仍能识别时间回退', async () => {
    const { house } = start({ state: async () => ({ ...snap(0), state: null }) })
    up(); await settle()
    push({ house: '1', topic: 'state', data: at(500) })
    push({ house: '1', topic: 'event', data: { t: 499, n: 8, type: 'lost', zone: 1 } })
    up(false); up(); await settle()
    expect(house.state).toBeNull()
    push({ house: '1', topic: 'event', data: { t: 20, n: 90, type: 'lost', zone: 1 } })
    push({ house: '1', topic: 'state', data: at(21) })
    expect([house.now, house.events.list.some(e => e.n === 8)]).toEqual([21, false])
  })
})

describe('弱网与多设备', () => {
  test('连接正常而查询失败时，稍后重新获取；连接中断时不重试', async () => {
    const state = vi.fn(async () => snap(100)).mockRejectedValueOnce(new Refused('无法连接服务器'))
    const { house } = start({ state })
    up(); await settle()
    expect([house.ready, house.now]).toEqual([false, null])
    await vi.advanceTimersByTimeAsync(3000)
    expect([house.ready, house.now]).toEqual([true, 100])
    state.mockRejectedValueOnce(new Refused('无法连接服务器'))
    up(false); up(); await settle(); up(false)
    await vi.advanceTimersByTimeAsync(60_000)
    expect(state).toHaveBeenCalledTimes(3)
  })

  test('获取快照期间推送的状态不被快照覆盖，管理员仍可得到群机器人配置', async () => {
    let answer: () => void = () => {}
    const book = { ...film(1).settings, notify: { to: 'wecom' as const, url: 'https://x' } }
    const { house } = start({ state: async () => { await new Promise<void>(r => { answer = r }); return snap(100, [alarm(3)]) }, settings: async () => book })
    up(); await settle()
    push({ house: '1', topic: 'online', data: { ...online, car: false } })
    push({ house: '1', topic: 'info', data: { version: '1.2.0' } as Info })
    push({ house: '1', topic: 'alarm', data: { ...alarm(3), end: 99 } })
    push({ house: '1', topic: 'settings', data: { ...film(1).settings, area: 500 } })
    answer(); await settle()
    expect([house.online.car, house.info?.version, house.active, house.settings?.area, house.settings?.notify?.to]).toEqual([false, '1.2.0', [], 500, 'wecom'])
  })

  test('其他设备修改设置后，管理员重新获取群机器人配置', async () => {
    let notify = { to: 'none' as 'none' | 'wecom', url: '' }
    const settings = vi.fn(async () => ({ ...film(1).settings, notify }))
    const { house } = start({ settings })
    up(); await settle()
    notify = { to: 'wecom', url: 'https://x' }
    push({ house: '1', topic: 'settings', data: film(1).settings })
    await settle()
    expect([house.settings?.notify?.to, settings.mock.calls.length]).toEqual(['wecom', 2])
  })

  test('当前大棚在其他设备上删除后，切换至剩余的大棚；全部删除后等待接入', async () => {
    let list = [item('1'), item('2')]
    box.local.setItem('gh-house', '2')
    const { house } = start({ houses: async () => list })
    up(); await settle()
    expect(house.id).toBe('2')
    list = [item('1')]
    push({ house: '2', topic: 'house', data: { id: '2', gone: true } }); await settle()
    expect([house.id, house.now, box.local.getItem('gh-house')]).toEqual(['1', 100, null])
    list = [item('1'), item('3')]
    push({ house: '3', topic: 'house', data: { id: '3' } }); await settle()
    expect([house.id, house.houses?.length]).toEqual(['1', 2])
    list = []
    push({ house: '1', topic: 'house', data: { id: '1', gone: true } }); await settle()
    expect([house.none, house.id, house.state]).toEqual([true, '', null])
    list = [item('1')]
    push({ house: '1', topic: 'state', data: at(200) }); await settle()
    expect([house.none, house.id]).toEqual([false, '1'])
  })

  test('其他设备新增、删除的农事记录即时更新；尚未打开农事页时不处理', async () => {
    const note = (id: number) => ({ id, t: 10, zone: 1, kind: 'water', text: '', who: '' }) as Note
    let answer: () => void = () => {}
    const { house } = start({ notes: async () => { await new Promise<void>(r => { answer = r }); return [note(4), note(3)] } })
    const ids = () => house.notes.list.map(n => n.id)
    up(); await settle()
    push({ house: '1', topic: 'note', data: note(5) })
    expect(ids()).toEqual([])
    const job = house.notes.reload()
    push({ house: '1', topic: 'note', data: note(5) })
    push({ house: '1', topic: 'note', data: { id: 3, gone: true } })           // 获取期间删除，返回结果中仍包含该记录
    answer(); await job
    expect(ids()).toEqual([5, 4])
    push({ house: '1', topic: 'note', data: { id: 4, gone: true } })
    push({ house: '2', topic: 'note', data: note(9) })                         // 其他大棚的记录
    expect(ids()).toEqual([5])
  })

  test('断线期间到达的指令响应，重新连接后仍能显示结果', async () => {
    const r = (ok: boolean | null) => ({ id: 7, t: 100, time: '', who: '', command: { type: 'auto' }, ok, why: null }) as CommandRecord
    let done: boolean | null = null
    const { house } = start({ send: async () => 7, commands: async () => [r(done)] }), steps: string[] = []
    up(); await settle()
    house.send({ type: 'auto' }, p => steps.push(p.step)); await settle()
    done = true
    up(false); up(); await settle()
    expect(steps).toEqual(['sending', 'waiting', 'ok'])
  })

  test('报警数值更新时不重复提醒，其他大棚的报警同样如此', async () => {
    const houses = vi.fn(async () => [item('1'), item('2')]), { house } = start({ houses })
    up(); await settle()
    for (const h of ['1', '2']) {
      const a = { ...alarm(Number(h), h), worst: 91 }
      push({ house: h, topic: 'alarm', data: a })
      const { rang } = house, asked = houses.mock.calls.length
      expect(rang).toEqual(a)
      push({ house: h, topic: 'alarm', data: { ...a, worst: 97 } })
      expect([house.rang, houses.mock.calls.length]).toEqual([rang, asked])
    }
    expect(house.active[0].worst).toBe(97)
  })

  test('首次获取报警列表之前收到已有报警的极值更新，不作为新报警提醒', async () => {
    const { house } = start()
    up(); await settle()
    push({ house: '1', topic: 'alarm', data: { ...alarm(5), worst: 95, worse: true } })
    expect([house.rang, house.active.map(a => a.id)]).toEqual([null, [5]])
  })

  test('连续两次同步的应答先后到达时，以最近一次的结果为准', async () => {
    const wait: (() => void)[] = [], book = film(1).settings
    const slow = <T>(v: T) => new Promise<T>(r => { wait.push(() => r(v)) })
    let area = 384, live = online
    const { house } = start({ settings: () => slow({ ...book, area }), state: () => slow({ ...snap(100), online: live }) })
    const all = async () => { wait.splice(0).forEach(f => f()); await settle() }
    up(); await settle(); await all()
    expect([house.settings!.area, house.online.esp32]).toEqual([384, true])
    up(false); up(); await settle()                              // 第一次重连，应答在途
    up(false)
    area = 500                                                   // 连接再次断开期间，其他设备修改了设置，控制器离线
    live = { ...online, esp32: false }
    up(); await settle(); await all()
    expect([house.settings!.area, house.online.esp32]).toEqual([500, false])
  })

  test('断线时切换大棚，原大棚的查询结果不写入', async () => {
    let answer!: (s: Snapshot) => void
    const { house } = start({ state: () => new Promise(r => { answer = r }) })
    up(); await settle()
    up(false)
    house.pick('2')
    answer(snap(100)); await settle()
    expect([house.id, house.state, house.settings]).toEqual(['2', null, null])
  })

  test('保存设置、标为已处理期间切换大棚，原大棚的内容不写入新大棚', async () => {
    let at = '1', saved!: () => void, failed!: () => void
    const book = film(1).settings
    const { house } = start({
      enter: h => { at = h }, settings: async () => ({ ...book, name: `${at} 号大棚` }), alarms: async () => (at === '1' ? [alarm(3)] : []),
      change: () => new Promise(r => { saved = () => r({ ...book, name: '1 号大棚', area: 400 }) }),
      seen: () => new Promise((_, no) => { failed = () => no(new Refused('无法连接服务器')) }),
    })
    up(); await settle()
    const job = house.change({ area: 400 }), mark = house.seen('管理员').catch(e => e.message)
    house.pick('2'); await settle()
    saved(); failed()
    await job
    expect(await mark).toBe('无法连接服务器')
    expect([house.settings!.name, house.settings!.area, house.alarms.list]).toEqual(['2 号大棚', book.area, []])
  })

  test('当前时间：控制器在线或连接仿真时为大棚时间，离线后不早于本机时间', async () => {
    const real = Math.floor(Date.now() / 60_000 - new Date().getTimezoneOffset())
    const { house } = start()
    up(); await settle()
    expect(house.time).toBe(100)                                 // 本机的时钟或时区可能与大棚不同
    push({ house: '1', topic: 'online', data: { ...online, esp32: false } })
    expect(Math.abs(house.time - real)).toBeLessThan(5)
    push({ house: '1', topic: 'online', data: { ...online, esp32: false, sim: true } })
    expect(house.time).toBe(100)
    push({ house: '1', topic: 'online', data: { ...online, esp32: false } })
    push({ house: '1', topic: 'state', data: at(real + 900) })   // 仿真结束后，时间可能晚于本机时间
    expect(house.time).toBe(real + 900)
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

describe('事件卡片与小车的测量记录', () => {
  const state = (t: number) => ({ t, zones: Array(4).fill({ doubt: 1, lost: 0, RH: 90 }) }) as unknown as State
  const doubt = (t: number) => push({ house: '1', topic: 'event', data: { t, n: t, type: 'doubt', zone: 1, jump: 6 } })
  async function begin(own: Partial<Source> = {}) {
    const { house } = start({ state: async () => ({ ...snap(100), state: state(100) }), ...own })
    up()
    await settle()
    /** 收到 t 时刻的大棚状态和小车位置后，返回卡片当前的步骤 */
    return (t: number, mode: CarState['state'], zone: number) => {
      push({ house: '1', topic: 'state', data: state(Math.floor(t)) })
      push({ house: '1', topic: 'car', data: { t, x: 7, v: 0, state: mode, zone, id: 100 } })
      return house.story?.steps.find(x => x.state === 'now')?.text
    }
  }

  test('小车测量后离开、结果尚未到达时，停留在判定原因', async () => {
    const see = await begin()
    doubt(100)
    expect([see(104.9, 'measure', 1), see(105.1, 'wait', 0), see(105.4, 'drive', 2)]).toEqual(['现场测量 3 分钟', '判定原因', '判定原因'])
  })

  test('仿真重新启动后，不采用上一次运行的测量记录', async () => {
    const see = await begin()
    see(110.9, 'measure', 1)
    see(100, 'dock', 0)
    await settle()
    see(105, 'drive', 2)
    doubt(105)
    expect(see(108.5, 'drive', 2)).toBe('等待小车前往测点')
  })

  test('仿真在断线期间重新启动，重新连接后不采用上一次运行的测量记录', async () => {
    let t = 100, events: HouseEvent[] = [{ t: 90, n: 5, type: 'check', zone: 2, rh: 0, co2: 0, before: 0, after: 0 }]
    const see = await begin({ state: async () => ({ ...snap(t), state: state(t) }), events: async () => events })
    see(110.9, 'measure', 1)
    up(false)
    t = 112                                                      // 新的一次运行已推进到 112，1 区于 107 突变
    events = [{ t: 107, n: 9, type: 'doubt', zone: 1, jump: 6 }]
    up()
    await settle()
    expect(see(112.4, 'drive', 2)).toBe('等待小车前往测点')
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

test('仿真回放历史数据期间产生的报警仅列入列表，不提醒', async () => {
  const { house } = start()
  up()
  await settle()
  push({ house: '1', topic: 'alarm', data: { ...alarm(5), past: true } })
  expect([house.rang, house.unseen.map(a => a.id)]).toEqual([null, [5]])
  push({ house: '1', topic: 'alarm', data: alarm(6) })
  expect(house.rang?.id).toBe(6)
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
    push({ house: '1', topic: 'info', data: info('1.2.0') })     // 判为失败后，新版本上线并上报成功时更正
    await nextTick()
    expect([u.stage, u.why]).toEqual(['trial', ''])
    push({ house: '1', topic: 'event', data: { t: 101, n: 6, type: 'update', ok: true, version: '1.2.0' } })
    await nextTick()
    expect(u.stage).toBe('ok')
  })

  test('下载期间控制器断电或异常复位，仍使用原版本；升级后的正常重启不受影响', async () => {
    const boot = (n: number, reason: string) => push({ house: '1', topic: 'event', data: { t: 100 + n, n, type: 'boot', reason } as HouseEvent })
    let u = await begin()
    reply(true)
    boot(5, 'watchdog'); await nextTick()
    expect([u.stage, u.why]).toEqual(['bad', '控制器在升级过程中重启，仍使用原版本'])

    setActivePinia(createPinia())
    u = await begin()
    reply(true)
    boot(5, 'update'); await nextTick()
    expect(u.stage).toBe('load')
    push({ house: '1', topic: 'info', data: info('1.2.0') }); await nextTick()
    expect(u.stage).toBe('trial')
  })

  test('断网期间的重启事件在升级开始后才补传，不影响结果', async () => {
    const u = await begin(), boot = (n: number, t: number) => push({ house: '1', topic: 'event', data: { t, n, type: 'boot', reason: 'power' } })
    reply(true)
    boot(41, 60); await nextTick()                               // 早于开始升级的时间
    expect(u.stage).toBe('load')
    boot(42, 100); await nextTick()
    expect([u.stage, u.why]).toEqual(['bad', '控制器在升级过程中重启，仍使用原版本'])
  })

  test('与服务器的连接中断期间不判为失败；升级已在进行时继续跟踪', async () => {
    const u = await begin()
    reply(true)
    up(false)
    await vi.advanceTimersByTimeAsync(20 * 60_000)
    expect(u.stage).toBe('load')
    up(); await settle()
    await vi.advanceTimersByTimeAsync(30_000)
    expect(u.stage).toBe('bad')

    u.start('1.2.0'); await settle()
    reply(false, '正在升级，请稍后重试')
    expect(u.stage).toBe('load')
  })
})
