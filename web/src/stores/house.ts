/** 大棚状态。数据来源由 Source 决定，页面仅读取此处 */
import { defineStore } from 'pinia'
import { computed, ref, shallowRef } from 'vue'
import { forget, keep, keepHouses, recall, recallHouses } from '../data/cache'
import { Outbox, type Progress } from '../data/outbox'
import type { Link, Source } from '../data/source'
import { paceOf, type Mark } from '../lib/acts'
import { pending } from '../lib/alarms'
import { minute } from '../lib/clock'
import { usePages } from '../lib/pages'
import { offBy } from '../lib/sensor'
import { storyOf } from '../lib/story'
import type { Act, Alarm, CarState, Command, CommandRecord, HouseEvent, HouseItem, Info, Message, Note, Online, Patch, Settings, SimCommand, State } from '../types'

const PICKED = 'gh-house'
const GONE: Online = { esp32: false, car: false, sim: false }
const SAVE_EVERY = 10_000                                        // 写入本机缓存的最小间隔
const RETRY = 3000                                               // 连接正常而查询失败时，重新获取的间隔

export const useHouse = defineStore('house', () => {
  const source = shallowRef<Source | null>(null)
  const link = ref<Link>({ up: false, retryAt: null })
  const id = ref('')                                             // 当前大棚的编号，未确定时为空
  const houses = shallowRef<HouseItem[] | null>(null)
  const online = ref<Online>(GONE)
  const state = shallowRef<State | null>(null)
  const car = shallowRef<CarState | null>(null)
  const probe = shallowRef<CarState | null>(null)                // 小车最近一次测量时的状态
  const info = shallowRef<Info | null>(null)
  const settings = shallowRef<Settings | null>(null)
  const at = ref(0)                                              // 最近一次收到数据的时间，毫秒；0 表示从未收到
  const ready = ref(false)                                       // 首次查询已完成，此后无数据即为确实无数据
  const zone = ref(1)                                            // 所选分区，各页面共用
  const speed = ref<number | null>(null)                         // 仿真速度。后端不提供，由小车上报的时间估计，初始为未知
  const done = shallowRef<(Act & { house: string })[]>([])       // 本次会话中触发的扰动
  const rang = shallowRef<Alarm | null>(null)                    // 最近推送的新报警，不含历史报警

  const events = usePages<HouseEvent>(e => e.n, b => source.value!.events(b))
  const alarms = usePages<Alarm>(a => a.id, b => source.value!.alarms(b))
  const commands = usePages<CommandRecord>(r => r.id, b => source.value!.commands(b))
  const notes = usePages<Note>(n => n.id, b => source.value!.notes(b), n => n.t)              // 按作业时间排序，补录的记录归入实际日期
  const lists = [events, alarms, commands, notes]

  const now = computed(() => state.value?.t ?? null)
  /** 当前时间，用于显示日期和持续时长。控制器在线或连接仿真时为大棚时间，与本机的时钟和时区无关；离线后采用本机时间，不停留在最近一次上报的时间 */
  const time = computed(() => {
    const live = online.value.sim || (link.value.up && online.value.esp32)
    return live && now.value !== null ? now.value : Math.max(now.value ?? 0, minute.value)
  })
  const film = computed(() => source.value?.film)
  const acts = computed<Act[]>(() => film.value?.acts ?? done.value.filter(a => a.house === id.value))
  const active = computed(() => alarms.list.value.filter(a => a.end === null))               // 未恢复的报警
  const unseen = computed(() => alarms.list.value.filter(pending))
  const mild = computed(() => unseen.value.every(a => !a.level))                             // 待处理的报警均为提示级
  /** 各分区湿度传感器的状态 */
  const sensors = computed(() => (state.value?.zones ?? []).map((z, i) =>
    offBy(z, settings.value?.alarms.bias.limit, active.value.some(a => a.kind === 'bias' && a.zone === i + 1))))
  const none = computed(() => ready.value && !houses.value?.length)                          // 尚未接入大棚
  /** 湿度报警阈值，报警关闭时为 null */
  const wetLimit = computed(() => { const r = settings.value?.alarms.wet; return r ? (r.on ? r.limit ?? 90 : null) : 90 })
  const name = (z: number) => (z ? settings.value?.zones[z - 1]?.name || `${z} 区` : '整棚')
  const story = computed(() => (now.value === null ? null : storyOf(
    events.list.value, acts.value, online.value.car ? car.value : null, now.value, name, z => state.value?.zones[z - 1], settings.value?.alarms.bias.limit, probe.value)))

  let stop = () => {}, saved = 0, mark: Mark | null = null, clock = 0                        // clock：当前大棚最近一次的时间
  let outbox = new Outbox(() => Promise.reject()), retry: ReturnType<typeof setTimeout> | undefined
  const told = new Set<number>()                                 // 已推送过的报警编号，同一报警仅提醒一次

  function start(s: Source) {
    close()
    source.value = s
    if (s.film) speed.value = 1
    else {
      houses.value = recallHouses()
      show(localStorage.getItem(PICKED) ?? houses.value?.[0]?.id ?? '')
    }
    outbox = new Outbox(c => s.send(c))
    stop = s.open({
      message: receive,
      link(l) {
        const back = l.up && !link.value.up
        link.value = l
        if (back) resync()
      },
    })
  }

  function close() {
    stop()
    stop = () => {}
    clearTimeout(retry)
    told.clear()
    source.value = houses.value = null
    show('')
    link.value = { up: false, retryAt: null }
    done.value = []
    speed.value = null
  }

  /** 切换大棚：先显示缓存，再获取最新数据 */
  function show(house: string) {
    id.value = house
    source.value?.enter(house)
    const old = house && !film.value ? recall(house) : null
    state.value = old?.state ?? null
    clock = old?.state?.t ?? 0
    info.value = old?.info ?? null
    settings.value = old?.settings ?? null
    online.value = old?.online ?? GONE
    at.value = old?.at ?? 0
    car.value = probe.value = null
    ready.value = false
    lists.forEach(l => l.clear())
    if (old) alarms.put(...old.alarms)
  }
  function pick(house: string) {
    if (house === id.value) return
    localStorage.setItem(PICKED, house)
    show(house)
    if (link.value.up) resync()
  }

  /** 定时写入本机缓存；now 表示立即写入 */
  function save(soon = false) {
    if (film.value || !id.value || (!soon && Date.now() - saved < SAVE_EVERY)) return
    saved = Date.now()
    keep(id.value, { at: at.value, state: state.value, info: info.value, settings: settings.value, alarms: active.value.concat(unseen.value.filter(a => a.end !== null)).slice(0, 50), online: online.value })
  }

  /** 更新大棚状态。时间回退表示录像回退或仿真重新启动，原有记录作废，返回 true */
  function turn(s: State) {
    const back = s.t < clock
    clock = s.t
    state.value = s
    if (back) {
      const opened = notes.loaded.value || notes.busy.value
      lists.forEach(l => l.clear())
      told.clear()
      done.value = []
      probe.value = null
      if (opened) notes.reload()                                 // 其余列表由 resync 获取，农事记录在打开页面时获取
    }
    return back
  }

  function receive(m: Message) {
    if (m.house && !id.value) {                                  // 首个控制器接入
      if (ready.value) { ready.value = false; resync() }
      return
    }
    if (m.topic === 'house') return void refreshHouses()         // 有大棚接入或删除
    if (m.topic !== 'alarm' && m.house && m.house !== id.value) return                       // 切换大棚后仍可能收到原大棚的消息
    switch (m.topic) {
      case 'state': {
        at.value = Date.now()
        if (turn(m.data)) resync()
        save()
        break
      }
      case 'car': {
        car.value = m.data
        if (m.data.state === 'measure') probe.value = m.data
        const p = film.value ? null : paceOf(mark, m.data.t, performance.now())
        if (!p) break
        mark = p.mark
        if (p.speed !== null) speed.value = p.speed
        break
      }
      case 'online': online.value = m.data; break
      case 'info': info.value = m.data; break
      case 'settings': {
        const old = settings.value?.notify
        settings.value = { ...m.data, notify: m.data.notify ?? old }
        if (old && !m.data.notify) renewBook()                   // 推送不含群机器人配置，管理员需另行获取
        break
      }
      case 'event': events.put(m.data); break
      case 'alarm': {
        const a = m.data, mine = !id.value || a.house === id.value, over = a.end !== null || !!a.seen
        const known = told.has(a.id) || alarms.list.value.some(x => x.id === a.id)
        told.add(a.id)
        if (mine) alarms.put(a)
        else if (!known || over) refreshHouses()
        if (!known && !over && !a.past && !a.worse) rang.value = a
        break
      }
      case 'command': commands.put(m.data); outbox.hear(m.data); break
      case 'note':
        if ('gone' in m.data) notes.drop(m.data.id)
        else if (notes.loaded.value || notes.busy.value) notes.put(m.data)                    // 尚未打开农事页时，待打开时获取
        break
      case 'truth': break                                        // 真值仅用于仿真控制台，从历史数据中读取
    }
  }

  /** 重新获取完整设置 */
  async function renewBook() {
    const s = source.value, mine = id.value, book = await s?.settings().catch(() => null)
    if (book && source.value === s && id.value === mine) settings.value = book
  }

  /** 获取大棚列表，失败时返回 false */
  async function listHouses(): Promise<boolean> {
    const s = source.value, list = await s?.houses().catch(() => null)
    if (!list || source.value !== s) return false
    houses.value = list
    if (!film.value) keepHouses(list)
    return true
  }
  const exists = () => !!houses.value?.some(h => h.id === id.value)
  /** 更新大棚列表。当前大棚已在其他设备上删除时，切换至剩余的大棚 */
  async function refreshHouses() {
    if (await listHouses() && id.value && !exists()) await resync()
  }

  /** 首次连接、重连、切换大棚或时间回退后，补齐缺失的数据。连接正常而查询失败时，稍后重新获取 */
  let round = 0                                                  // 同步的次数，仅最近一次的结果有效
  async function resync() {
    const s = source.value, turnNo = ++round, stale = () => source.value !== s || round !== turnNo
    clearTimeout(retry)
    if (!s) return
    const again = () => {
      clearTimeout(retry)
      if (source.value === s) retry = setTimeout(() => { if (link.value.up) resync() }, RETRY)              // 连接中断时，重连后会重新同步
    }
    const listed = await listHouses()
    if (stale()) return
    if (!listed) return again()
    if (!exists()) {                                             // 尚未选定大棚，或原大棚已删除
      if (id.value) {
        forget(id.value)
        localStorage.removeItem(PICKED)
      }
      show(houses.value![0]?.id ?? '')
      if (!id.value) return void (ready.value = true)
    }
    const mine = id.value, old = { state: state.value, car: car.value, online: online.value, info: info.value, settings: settings.value, alarms: new Set(alarms.list.value) }
    const reload = () => {
      events.reload().then(gone => { if (gone) { done.value = []; probe.value = null } })    // 原有事件已清除，说明仿真已重新启动
      alarms.reload()
      commands.reload().then(() => commands.list.value.forEach(r => outbox.hear(r)))         // 断线期间到达的执行结果
    }
    reload()
    const [snap, book] = await Promise.all([s.state(), s.settings()]).catch(() => [])
    if (stale() || id.value !== mine) return
    if (!snap || !book) return again()
    // 获取期间已有更新的推送时，以推送为准
    if (online.value === old.online) online.value = snap.online
    if (info.value === old.info) info.value = snap.info
    settings.value = settings.value === old.settings ? book : { ...settings.value!, notify: book.notify }
    if (state.value === old.state) {
      if (!snap.state) state.value = null
      else if (turn(snap.state)) reload()
    }
    if (car.value === old.car) car.value = snap.car
    if (snap.state) at.value = Date.now()
    const live = new Set(snap.alarms.map(a => a.id)), pushed = new Set(alarms.list.value.filter(a => !old.alarms.has(a)).map(a => a.id))
    alarms.only(a => !old.alarms.has(a) || live.has(a.id) || (a.end !== null && !pending(a)))                // 离线期间已恢复、已处理或已清除的报警不再列为当前报警
    alarms.put(...snap.alarms.filter(a => !pushed.has(a.id)))
    ready.value = true
    save(true)
  }

  const send = (c: Command, show: (p: Progress) => void) => outbox.send(c, show)

  async function change(patch: Patch) {
    const s = source.value!, mine = id.value, book = await s.change(patch)
    if (source.value === s && id.value === mine) settings.value = book                       // 保存期间可能已切换大棚
  }
  /** 删除当前大棚，完成后切换到剩余的第一个 */
  async function dropHouse() {
    await source.value!.dropHouse()
    await resync()
  }
  /** 标记为已处理，不指定编号时标记全部。先更新界面，失败时恢复 */
  async function seen(who: string, alarm?: number) {
    const mine = id.value, some = unseen.value.filter(a => alarm === undefined || a.id === alarm)
    alarms.put(...some.map(a => ({ ...a, seen: who })))
    await source.value!.seen(alarm).catch(e => { if (id.value === mine) alarms.put(...some); throw e })
    refreshHouses()
  }

  async function sim(c: SimCommand) {
    const mine = id.value
    await source.value!.sim(c)
    if (id.value !== mine) return
    if (c.type === 'speed') { speed.value = c.value; mark = null }
    else {
      const from = now.value ?? 0
      done.value = [...done.value, { house: mine, type: c.type, zone: c.zone, from, to: from + ('minutes' in c ? c.minutes : 0), value: 'value' in c ? c.value : undefined }]
    }
  }

  return {
    source, link, id, houses, none, online, state, car, info, settings, at, ready, zone, speed, acts, film, story, rang, now, time, wetLimit, name,
    events, alarms, commands, notes, active, unseen, mild, sensors, start, close, pick, refreshHouses, save, send, change, dropHouse, seen, sim, resync,
  }
})
