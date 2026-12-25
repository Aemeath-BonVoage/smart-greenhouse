/** 将演示录像 demo.json 还原为与后端一致的数据格式 */
import { DAY, dayOf } from '../lib/format'
import { slotAt } from '../lib/plan'
import { statsOf } from '../lib/summary'
import type { Alarm, CarRow, CarState, DayReport, DayZone, Film, FilmFile, FilmZone, History, HouseEvent, Message, State, Truth } from '../types'
import { thin } from './history'

export const HOUSE = '1'                                         // 录像中的大棚
const PER_MIN = 0.3 * 60                                         // 小车每分钟行驶 18 m

/** 小车在 t 时刻的位置。录像仅在移动时密集记录：停止时保持不变，到达下一位置前才开始移动 */
export function carAt(rows: CarRow[], t: number): CarState {
  const i = Math.max(0, rows.findLastIndex(r => r[0] <= t))
  const [t0, x0, v, state, zone, id] = rows[i], next = rows[i + 1]
  if (!next || t <= t0) return { t, x: x0, v, state, zone, id }
  const [t1, x1] = next
  const start = v ? t0 : Math.max(t0, t1 - Math.abs(x1 - x0) / PER_MIN)
  const k = t1 > start ? Math.max(0, (t - start) / (t1 - start)) : 0
  return { t, x: x0 + (x1 - x0) * k, v, state, zone, id }
}

/** 还原录像文件中省略的内容 */
export function unpack(f: FilmFile): Film {
  const n = Math.max(...Object.values(f.out).map(c => (Array.isArray(c) ? c.length : 0)))
  const full = (c: number | number[]) => (Array.isArray(c) ? c : new Array<number>(n).fill(c))
  const all = (g: object) => Object.fromEntries(Object.entries(g).map(([k, c]) => [k, k === 'u' || k === 'left' ? c.map(full) : full(c)]))
  return { ...f, out: all(f.out), zones: f.zones.map(all), truth: f.truth.map(all), alarms: f.alarms.map(a => ({ ...a, house: HOUSE })) } as Film
}

/** 平移日期，使播放起始日对应 today */
export function moveTo(d: Film, today: number): Film {
  const by = (today - dayOf(d.play)) * DAY
  return {
    ...d, t: d.t + by, play: d.play + by,
    events: d.events.map(e => ({ ...e, t: e.t + by })),
    alarms: d.alarms.map(a => ({ ...a, t: a.t + by, end: a.end === null ? null : a.end + by })),
    car: d.car.map(([t, ...rest]) => [t + by, ...rest]),
    acts: d.acts.map(a => ({ ...a, from: a.from + by, to: a.to + by })),
  }
}

export class Recording {
  readonly first: number
  readonly last: number
  readonly events: HouseEvent[]

  constructor(readonly d: Film) {
    this.first = d.t
    this.last = d.t + d.out.T.length - 1
    this.events = d.events.map((e, i) => ({ ...e, n: i + 1 }) as HouseEvent)
  }

  private row(t: number) {
    return Math.min(Math.max(Math.floor(t), this.first), this.last) - this.first
  }

  state(at: number): State {
    const i = this.row(at), t = this.first + i, { out, plan, zones } = this.d, [, T, RH] = plan[slotAt(plan, t % DAY)]
    return {
      t, plan, set: { T, RH }, out: { T: out.T[i], RH: out.RH[i], G: out.G[i] },
      zones: zones.map(z => ({
        T: z.T[i], RH: z.RH[i], CO2: z.CO2[i], soil: z.soil[i], RHfix: z.RHfix[i], CO2fix: z.CO2fix[i], sd: z.sd[i], light: z.light[i],
        doubt: z.doubt[i], lost: z.lost[i], guard: z.guard[i], u: z.u.map(c => c[i]), manual: z.manual[i], left: z.u.map((_, k) => z.left?.[k]?.[i] ?? 0),
      })),
    }
  }

  truth(t: number): Truth {
    const i = this.row(t)
    return { t: this.first + i, zones: this.d.truth.map(z => ({ T: z.T[i], RH: z.RH[i], CO2: z.CO2[i], soil: z.soil[i] })) }
  }

  /** 截至 now 的报警，新的在前。未恢复的不给出恢复时间 */
  alarms(now: number): Alarm[] {
    return this.d.alarms.filter(a => a.t <= now).map(a => (a.end !== null && a.end > now ? { ...a, end: null } : a)).sort((a, b) => b.id - a.id)
  }

  /** 时间区间 (a, b] 内应推送的消息，按时间排序 */
  between(a: number, b: number): Message[] {
    const list: Message[] = []
    for (let t = Math.floor(a) + 1; t <= Math.min(b, this.last); t++) {
      list.push({ topic: 'state', data: this.state(t) }, { topic: 'truth', data: this.truth(t) })
      for (const e of this.events) if (e.t === t) list.push({ topic: 'event', data: e })
      for (const x of this.d.alarms) if (x.t === t || x.end === t) list.push({ topic: 'alarm', data: x.end === t ? x : { ...x, end: null } })
    }
    return list
  }

  /** most：最多返回的数据点数，超出时合并。wet：湿度报警阈值，用于统计超限时长 */
  history(zone: number, from: number, to: number, most?: number, wet = 90): History {
    const a = Math.max(0, Math.ceil(from) - this.first), b = to < this.first ? 0 : this.row(to) + 1
    const cut = (c: number[]) => c.slice(a, b)
    const z = this.d.zones[zone - 1], real = this.d.truth[zone - 1], { out, plan } = this.d
    const read = (c: number[]) => cut(c).map((v, i) => (z.lost[a + i] ? null : v))      // 通信中断期间录制的是旧读数，按无数据处理
    const t = Array.from({ length: Math.max(0, b - a) }, (_, i) => this.first + a + i), set = t.map(x => plan[slotAt(plan, x % DAY)])
    const h: History = {
      t, T: read(z.T), RH: read(z.RH), CO2: read(z.CO2), soil: read(z.soil), RHfix: read(z.RHfix), CO2fix: read(z.CO2fix),
      u: z.u.map(cut), out: { T: cut(out.T), RH: cut(out.RH), G: cut(out.G) }, set: { T: set.map(s => s[1]), RH: set.map(s => s[2]) },
      truth: { T: cut(real.T), RH: cut(real.RH), CO2: cut(real.CO2), soil: cut(real.soil) },
    }
    return { ...thin(h, most), stats: statsOf(h, wet) }
  }

  /** 自 from 起每分钟的当日累计光照，用于导出 */
  light(zone: number, from: number) { return this.d.zones[zone - 1].light.slice(Math.max(0, Math.ceil(from) - this.first)) }

  /** 日报，不含无数据的日期。until：统计截止时刻；wet：湿度上限 */
  days(from: number, to: number, until: number, wet: number): DayReport[] {
    return Array.from({ length: Math.max(0, to - from + 1) }, (_, i) => from + i).flatMap(day => {
      const a = Math.max(0, day * DAY - this.first), b = Math.min((day + 1) * DAY - this.first, this.row(until) + 1)
      return a < b ? [{ day, zones: this.d.zones.map(z => report(z, a, b, wet)) }] : []
    })
  }
}

function report(z: FilmZone, a: number, b: number, wet: number): DayZone {
  let minutes = 0, over = 0
  const range = () => [Infinity, 0, -Infinity] as [number, number, number], T = range(), RH = range(), CO2 = range()
  const add = (r: number[], v: number) => { r[0] = Math.min(r[0], v); r[1] += v; r[2] = Math.max(r[2], v) }
  for (let i = a; i < b; i++) {
    if (z.lost[i]) continue
    minutes++
    add(T, z.T[i])
    add(RH, z.RHfix[i])
    add(CO2, z.CO2fix[i])
    if (z.RHfix[i] > wet) over++
  }
  for (const r of [T, RH, CO2]) r[1] /= minutes || 1
  const light = z.light.slice(a, b)
  return { minutes, ...(minutes ? { T, RH, CO2 } : { T: null, RH: null, CO2: null }), wet: over, light: Math.max(...light), hours: z.u.map(c => c.slice(a, b).reduce((s, v) => s + v, 0) / 60) }
}
