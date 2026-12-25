/** 演示模式的数据源：播放录像。操作只影响当前显示，不修改录像 */
import { pending } from '../lib/alarms'
import { DAY, dayOf, localMinutes } from '../lib/format'
import { slotAt } from '../lib/plan'
import { type AlarmKind, type BootReason, type CarRow, type Command, DEVICES, type FilmFile, type Info, type Patch, type SimCommand, type Slot, type State } from '../types'
import { toCsv } from './csv'
import { DemoDesk } from './desk'
import { carAt, HOUSE, moveTo, Recording, unpack } from './replay'
import { Refused, type Listener, type Source } from './source'

const STEP = 200                                                 // 每 0.2 s 推进一次，与小车状态的上报周期一致
const SPOT = [6, 18, 30, 42]                                     // 四个测点与充电点的距离，m
export const NOT_KEPT = '演示模式，修改不会保存'

export async function loadDemo(): Promise<Source> {
  const r = await fetch(`${import.meta.env.BASE_URL}demo.json`).catch(() => null)
  if (!r?.ok) throw new Refused('演示数据加载失败，请刷新后重试')
  return new DemoSource(new Recording(moveTo(unpack(await r.json() as FilmFile), dayOf(localMinutes()))))
}

export class DemoSource extends DemoDesk implements Source {
  readonly film
  private speed = 1
  private plan: Slot[] | null = null
  private hands = new Map<string, { value: number; until: number }>()      // 手动控制的设备，键为“分区/设备序号”
  private trip: CarRow[] = []                                    // 人工派车任务
  private info: Info
  private rebooting = false

  constructor(tape: Recording) {
    super(tape)
    this.info = { ...tape.d.info }
    this.film = { from: tape.d.play, to: tape.last, acts: tape.d.acts, seek: (t: number) => this.seek(t) }
  }

  open(on: Listener) {
    this.on = on
    on.link({ up: true, retryAt: null })
    let last = performance.now()
    const timer = setInterval(() => {
      const now = performance.now()
      if (!this.rebooting) this.play(this.speed * (now - last) / 1000)
      last = now
    }, STEP)
    return () => { clearInterval(timer); this.on = null }
  }
  hurry() { /* 录像不存在连接中断 */ }
  enter() { /* 录像仅包含一个大棚 */ }

  /** 推进若干分钟，到末尾后从头播放 */
  private play(minutes: number) {
    if (!minutes) return
    if (this.now + minutes > this.tape.last) this.seek(this.tape.d.play)
    else this.move(this.now + minutes)
  }

  private seek(t: number) {
    this.trip = []
    this.hands.clear()                                           // 跳转后恢复录制时的状态
    if (t < this.now) this.now = t - 1                           // 回退时只重放当前时刻
    this.move(t)
  }

  private move(to: number) {
    const from = this.now
    this.now = to                                                // 先更新时间：消息的接收方可能立即读取快照
    for (const m of this.tape.between(from, to)) {
      this.on?.message(m.topic === 'state' ? { ...m, data: this.dress(m.data) } : m.topic === 'alarm' ? { ...m, data: this.mark(m.data) } : m)
    }
    this.on?.message({ topic: 'car', data: this.car() })
  }

  private car() {
    return carAt(this.trip.length && this.now < this.trip[this.trip.length - 1][0] ? this.trip : this.tape.d.car, this.now)
  }

  /** 将手动修改的设定值与开度叠加到录像数据上 */
  private dress(s: State): State {
    const plan = this.plan ?? s.plan, [, T, RH] = plan[slotAt(plan, s.t % DAY)]
    const zones = s.zones.map(z => ({ ...z, u: [...z.u], left: [...z.left] }))
    for (const [key, { value, until }] of this.hands) {
      if (until <= s.t) { this.hands.delete(key); continue }
      const [z, i] = key.split('/').map(Number)
      zones[z].u[i] = value
      zones[z].manual |= 1 << i
      zones[z].left[i] = Number.isFinite(until) ? until - s.t : 0
    }
    return { ...s, plan, set: { T, RH }, zones }
  }
  private show() { this.on?.message({ topic: 'state', data: this.dress(this.tape.state(this.now)) }) }

  async houses() {
    const { state, online } = await this.state()
    return [{ id: HOUSE, name: this.book.name, online, state, alarms: (await this.alarms()).filter(pending).length }]
  }
  async state() {
    return {
      state: this.dress(this.tape.state(this.now)), car: this.car(), info: { ...this.info }, online: { esp32: !this.rebooting, car: true, sim: true },
      alarms: (await this.alarms()).filter(a => a.end === null || !a.seen),
    }
  }
  async history(zone: number, from: number, to: number) { return this.tape.history(zone, from, Math.min(to, this.now), undefined, this.book.alarms.wet.limit) }
  async days(from: number, to: number) { return this.tape.days(from, to, this.now, this.book.alarms.wet.limit ?? 90) }
  async csv(from: number, to: number) {
    const till = Math.min(to, this.now)
    return toCsv(this.book.zones.map((z, i) => ({ name: z.name, h: this.tape.history(i + 1, from, till, Infinity), light: this.tape.light(i + 1, from) })))
  }
  async events(before = Infinity) {
    return [...this.tape.events, ...this.more].filter(e => e.t <= this.now && e.n < before).sort((a, b) => b.n - a.n).slice(0, 50)
  }
  async alarms(before = Infinity) { return this.tape.alarms(this.now).filter(a => a.id < before).slice(0, 50).map(a => this.mark(a)) }
  async seen(id?: number) {
    const some = (await this.alarms()).filter(a => pending(a) && (id === undefined || a.id === id))
    this.handle(some.map(a => a.id))
    for (const a of some) this.on?.message({ topic: 'alarm', data: this.mark(a) })
  }
  async change(s: Patch) {
    const c = JSON.parse(JSON.stringify(s)) as Patch, { alarms = {}, ...rest } = c             // 传入的可能是响应式对象，不能使用 structuredClone
    Object.assign(this.book, rest)
    for (const [k, r] of Object.entries(alarms)) Object.assign(this.book.alarms[k as AlarmKind], r)
    this.record({ type: 'settings', ...c })
    this.on?.message({ topic: 'settings', data: structuredClone(this.book) })
    return this.settings()
  }

  async send(command: Command) {
    const why = this.act(command, this.log.length + 1), version = command.type === 'update' ? { version: this.fresh.version } : {}
    this.show()                                                  // 暂停时立即生效
    return this.record({ ...command, ...version }, why ?? NOT_KEPT, !why)
  }

  /** 按指令更新显示，无法执行时返回原因 */
  private act(c: Command, id: number): string | null {
    if (c.type === 'plan') this.plan = c.plan
    else if (c.type === 'auto') this.hands.clear()
    else if (c.type === 'device') {
      const key = `${c.zone - 1}/${DEVICES.indexOf(c.device)}`
      if (c.value != null && this.tape.state(this.now).zones[c.zone - 1].lost) return '该分区通信中断，设备无法控制'
      if (c.value == null) this.hands.delete(key)
      else this.hands.set(key, { value: c.value, until: c.minutes ? Math.floor(this.now) + c.minutes : Infinity })
    } else if (c.type === 'update') this.upgrade()
    else {
      const x = SPOT[c.zone - 1], t1 = this.now + x / 18, back = t1 + 4 + x / 18
      const busy = this.car().state !== 'dock' || this.tape.d.car.some(r => r[0] >= this.now && r[0] <= back)
      if (busy) return '小车正在执行任务，请稍后重试'
      this.trip = [[this.now, 0, 0.3, 'drive', c.zone, id], [t1, x, 0, 'align', c.zone, id], [t1 + 1, x, 0, 'measure', c.zone, id],
        [t1 + 4, x, -0.3, 'back', 0, 0], [back, 0, 0, 'dock', 0, 0]]
    }
    return null
  }

  /** 模拟升级过程：下载、重启、试运行，顺序与实际控制器一致 */
  private more: Awaited<ReturnType<Source['events']>> = []
  private upgrade() {
    const { version } = this.fresh, online = (esp32: boolean) => this.on?.message({ topic: 'online', data: { esp32, car: true, sim: true } })
    setTimeout(() => { this.rebooting = true; online(false) }, 4000)
    setTimeout(() => {
      this.rebooting = false
      this.info = { ...this.info, version, boot: 'update' }
      online(true)
      this.on?.message({ topic: 'info', data: { ...this.info } })
      this.happen({ type: 'boot', reason: 'update' })
    }, 8000)
    setTimeout(() => this.happen({ type: 'update', ok: true, version }), 13_000)
  }
  /** 录像中没有的事件，编号取相邻两条之间 */
  private happen(e: { type: 'boot'; reason: BootReason } | { type: 'update'; ok: boolean; version: string }) {
    const n = Math.max(0, ...this.tape.events.filter(x => x.t <= this.now).map(x => x.n)) + 0.01 * (this.more.length + 1)
    const data = { ...e, t: Math.floor(this.now), n }
    this.more.push(data)
    this.on?.message({ topic: 'event', data })
  }

  async sim(s: SimCommand) {
    if (s.type !== 'speed') throw new Refused('演示模式不支持触发新的扰动')
    this.speed = s.value
  }
}
