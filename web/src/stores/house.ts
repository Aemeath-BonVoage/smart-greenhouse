/** 大棚状态。数据来源由 Source 决定，页面仅读取此处 */
import { defineStore } from 'pinia'
import { computed, ref, shallowRef } from 'vue'
import { forget, keep, keepHouses, recall, recallHouses } from '../data/cache'
import { Outbox, type Progress } from '../data/outbox'
import type { Link, Source } from '../data/source'
import { paceOf, type Mark } from '../lib/acts'
import { pending } from '../lib/alarms'
import { usePages } from '../lib/pages'
import { offBy } from '../lib/sensor'
import { storyOf } from '../lib/story'
import type { Act, Alarm, CarState, Command, CommandRecord, HouseEvent, HouseItem, Info, Message, Note, Online, Settings, SimCommand, State } from '../types'

const PICKED = 'gh-house'
const GONE: Online = { esp32: false, car: false, sim: false }
const SAVE_EVERY = 10_000                                        // 写入本机缓存的最小间隔

export const useHouse = defineStore('house', () => {
  const source = shallowRef<Source | null>(null)
  const link = ref<Link>({ up: false, retryAt: null })
  const id = ref('')                                             // 当前大棚的编号，未确定时为空
  const houses = shallowRef<HouseItem[] | null>(null)
  const online = ref<Online>(GONE)
  const state = shallowRef<State | null>(null)
  const car = shallowRef<CarState | null>(null)
  const info = shallowRef<Info | null>(null)
  const settings = shallowRef<Settings | null>(null)
  const at = ref(0)                                              // 最近一次收到数据的时间，毫秒；0 表示从未收到
  const ready = ref(false)                                       // 首次查询已完成，此后无数据即为确实无数据
  const zone = ref(1)                                            // 所选分区，各页面共用
  const speed = ref<number | null>(null)                         // 仿真速度。后端不提供，由小车上报的时间估计，初始为未知
  const done = shallowRef<(Act & { house: string })[]>([])       // 本次会话中触发的扰动
  const rang = shallowRef<Alarm | null>(null)                    // 最近推送的报警，不含补传的历史报警

  const events = usePages<HouseEvent>(e => e.n, b => source.value!.events(b))
  const alarms = usePages<Alarm>(a => a.id, b => source.value!.alarms(b))
  const commands = usePages<CommandRecord>(r => r.id, b => source.value!.commands(b))
  const notes = usePages<Note>(n => n.id, b => source.value!.notes(b))
  const lists = [events, alarms, commands, notes]

  const now = computed(() => state.value?.t ?? null)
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
    events.list.value, acts.value, online.value.car ? car.value : null, now.value, name, z => !!state.value?.zones[z - 1]?.doubt, settings.value?.alarms.bias.limit)))

  let stop = () => {}, saved = 0, mark: Mark | null = null
  let outbox = new Outbox(() => Promise.reject())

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
    info.value = old?.info ?? null
    settings.value = old?.settings ?? null
    online.value = old?.online ?? GONE
    at.value = old?.at ?? 0
    car.value = null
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

  function receive(m: Message) {
    if (m.house && !id.value) {                                  // 首个控制器接入
      if (ready.value) { ready.value = false; resync() }
      return
    }
    if (m.topic !== 'alarm' && m.house && m.house !== id.value) return                       // 切换大棚后仍可能收到原大棚的消息
    switch (m.topic) {
      case 'state': {
        const rewound = state.value && m.data.t < state.value.t  // 录像回退或仿真重新启动
        state.value = m.data
        at.value = Date.now()
        if (rewound) { lists.forEach(l => l.clear()); done.value = []; resync() }
        save()
        break
      }
      case 'car': {
        car.value = m.data
        const p = film.value ? null : paceOf(mark, m.data.t, performance.now())
        if (!p) break
        mark = p.mark
        if (p.speed !== null) speed.value = p.speed
        break
      }
      case 'online': online.value = m.data; break
      case 'info': info.value = m.data; break
      case 'settings': settings.value = { ...m.data, notify: m.data.notify ?? settings.value?.notify }; break
      case 'event': events.put(m.data); break
      case 'alarm': {
        const a = m.data, mine = !id.value || a.house === id.value, known = alarms.list.value.some(x => x.id === a.id)
        if (mine) alarms.put(a)
        else refreshHouses()
        if (!known && a.end === null && !a.seen) rang.value = a
        break
      }
      case 'command': commands.put(m.data); outbox.hear(m.data); break
      case 'truth': break                                        // 真值仅用于仿真控制台，从历史数据中读取
    }
  }

  async function refreshHouses() {
    const list = await source.value?.houses().catch(() => null)
    if (!list) return
    houses.value = list
    if (!film.value) keepHouses(list)
  }

  /** 首次连接、重连、切换大棚或时间回退后，补齐缺失的数据 */
  async function resync() {
    const s = source.value
    if (!s) return
    await refreshHouses()
    if (source.value !== s || !houses.value) return              // 连接再次中断，待下次重连后补齐
    if (!houses.value.some(h => h.id === id.value)) {            // 尚未选定大棚，或原大棚已不存在
      if (!houses.value.length) return void (ready.value = true)
      show(houses.value[0].id)
    }
    const mine = id.value, old = { state: state.value, car: car.value }
    lists.slice(0, 3).forEach(l => l.reload())
    const [snap, book] = await Promise.all([s.state(), s.settings()]).catch(() => [])
    if (!snap || !book || source.value !== s || id.value !== mine) return
    online.value = snap.online
    info.value = snap.info
    settings.value = book
    if (state.value === old.state) state.value = snap.state      // 获取期间已有更新的推送，以推送为准
    if (car.value === old.car) car.value = snap.car
    if (snap.state) at.value = Date.now()
    alarms.put(...snap.alarms)
    ready.value = true
    save(true)
  }

  const send = (c: Command, show: (p: Progress) => void) => outbox.send(c, show)

  async function change(patch: Partial<Settings>) { settings.value = await source.value!.change(patch) }
  /** 删除当前大棚，完成后切换到剩余的第一个 */
  async function dropHouse() {
    await source.value!.dropHouse()
    forget(id.value)
    localStorage.removeItem(PICKED)
    show('')
    await resync()
  }
  /** 标记为已处理，不指定编号时标记全部。先更新界面，失败时恢复 */
  async function seen(who: string, alarm?: number) {
    const some = unseen.value.filter(a => alarm === undefined || a.id === alarm)
    alarms.put(...some.map(a => ({ ...a, seen: who })))
    await source.value!.seen(alarm).catch(e => { alarms.put(...some); throw e })
    refreshHouses()
  }

  async function sim(c: SimCommand) {
    await source.value!.sim(c)
    if (c.type === 'speed') { speed.value = c.value; mark = null }
    else {
      const from = now.value ?? 0
      done.value = [...done.value, { house: id.value, type: c.type, zone: c.zone, from, to: from + ('minutes' in c ? c.minutes : 0), value: 'value' in c ? c.value : undefined }]
    }
  }

  return {
    source, link, id, houses, none, online, state, car, info, settings, at, ready, zone, speed, acts, film, story, rang, now, wetLimit, name,
    events, alarms, commands, notes, active, unseen, mild, sensors, start, close, pick, refreshHouses, save, send, change, dropHouse, seen, sim, resync,
  }
})
