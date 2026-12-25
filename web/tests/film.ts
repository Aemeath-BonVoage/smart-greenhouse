/** 生成测试用录像，格式与 public/demo.json 一致，使测试结果不受重新录制影响。
    最后一天包含偏差突变、开门、洒水、通信中断四种扰动，并更换一次传感器 */
import type { Act, Alarm, CarRow, Film, FilmZone } from '../src/types'

const DAY = 1440
/** 2026-12-24 的日序号 */
export const TODAY = Date.UTC(2026, 11, 24) / 86_400_000
const SPOT = [6, 18, 30, 42]
const STAGED: [Act['type'], number, number, number, number][] = [['jump', 2, 570, 0, 6], ['door', 3, 780, 30, 0], ['splash', 4, 980, 20, 0], ['mute', 1, 1200, 25, 0], ['swap', 2, 720, 5, 0]]

/** 固定种子的伪随机数 */
function dice(seed: number) {
  return () => {
    seed = (seed * 1664525 + 1013904223) >>> 0
    return seed / 2 ** 32
  }
}

export function film(days = 3): Film {
  const n = days * DAY, first = (TODAY - days + 1) * DAY, last = TODAY * DAY, roll = dice(5), noise = (k: number) => (roll() + roll() + roll() - 1.5) * k
  const zero = () => new Array<number>(n).fill(0), one = (v: number) => Math.round(v * 10) / 10
  const cloud = Array.from({ length: days }, () => 0.55 + 0.45 * roll())
  const sun = (i: number) => { const m = i % DAY; return m < 390 || m > 1080 ? 0 : Math.sin(Math.PI * (m - 390) / 690) * cloud[Math.floor(i / DAY)] }
  const G = zero().map((_, i) => Math.round(470 * sun(i)))
  const out = { T: G.map((g, i) => one(3.5 + g / 80 + 1.5 * Math.sin(i / 700) + noise(0.1))), RH: G.map(g => one(80 - g / 24 + noise(0.6))), G }

  // 最后一天的校准：分钟、分区、校准前后的偏差估计
  const at = n - DAY, jump = at + 570, swap = at + 720, wetSpell = (i: number, from: number, to: number) => (i < from ? 0 : i < to ? 1 - Math.exp((from - i) / 6) : Math.exp((to - i) / 14))
  const truth: Film['truth'] = [], zones: FilmZone[] = []
  for (let z = 0; z < 4; z++) {
    const T = zero(), RH = zero(), CO2 = zero(), soil = zero(), u = Array.from({ length: 8 }, zero), light = zero(), lost = zero(), doubt = zero()
    const bias = zero(), known = zero(), sd = zero()
    let water = 74 + z, sum = 0
    for (let i = 0; i < n; i++) {
      const s = sun(i), m = i % DAY, door = z === 2 ? wetSpell(i, at + 780, at + 810) : 0, splash = z === 3 ? wetSpell(i, at + 980, at + 1000) : 0
      if (m === 0) sum = 0
      u[6][i] = Number(m >= 900 && m < 1380 && sum < 15)
      sum += 1.35 * (470 * s + 111 * u[6][i]) * 60e-6
      light[i] = Math.round(sum * 100) / 100
      T[i] = one(16.1 + 6 * s ** 1.4 + 0.9 * u[6][i] - 2.2 * door + noise(0.08))
      RH[i] = one(84 - 4.5 * s - 8 * door + 11 * splash + (z - 1.5) * 0.4 + noise(0.5))
      u[0][i] = Math.max(0, Math.round((0.42 - s - 0.12 * u[6][i] + 0.3 * door) * 100) / 100)
      u[1][i] = Math.round(Math.min(1, 0.1 + 0.1 * s + 0.6 * splash) * 100) / 100
      u[3][i] = s > 0.1 ? Math.round(Math.min(1, 0.3 + 0.5 * s) * 100) / 100 : 0
      water -= 0.012 + 0.02 * s
      if (water < 70) u[7][i] = 1
      if (u[7][i]) water += 0.2
      if (water < 79 && u[7][i] && i + 1 < n) u[7][i + 1] = 1
      soil[i] = one(water)
      CO2[i] = Math.round(420 + 480 * s ** 0.5 + noise(12))
      bias[i] = z === 1 && i >= swap ? 0.8 : [3.4, 0.5, -0.4, 0.8][z] * (0.6 + 0.4 * i / n) + (z === 1 && i >= jump ? 6 : 0)
      known[i] = z === 1 && i >= jump && i < jump + 8 ? 0.5 : z === 1 && i >= swap && i < swap + 10 ? 6.5 : bias[i]
      sd[i] = Math.round((0.4 + 0.5 * ((i + z * 300) % 900) / 900) * 100) / 100
      lost[i] = Number((z === 0 && i >= at + 1203 && i < at + 1225) || (z === 1 && i >= swap + 3 && i < swap + 5))
      doubt[i] = Number((z === 1 && i >= jump + 3 && i < jump + 8) || (z === 1 && i >= swap + 5 && i < swap + 10) || (z === 0 && i >= at + 1225 && i < at + 1230) || (z === 2 && i >= at + 784 && i < at + 790) || (z === 3 && i >= at + 984 && i < at + 991))
    }
    truth.push({ T, RH, CO2, soil })
    zones.push({
      T, CO2, soil, RH: RH.map((v, i) => one(v + bias[i])), RHfix: RH.map((v, i) => one(v + bias[i] - known[i])), CO2fix: CO2.map(v => v - 12),
      sd, light, doubt, lost, guard: zero(), manual: zero(), u, left: Array.from({ length: 8 }, zero),
    })
  }

  const events: Film['events'] = [], car: CarRow[] = [[first, 0, 0, 'dock', 0, 0]]
  let id = 0
  /** 检测到突变后派车 */
  const visit = (t: number, zone: number, rh: number, before: number, jumped?: number) => {
    const x = SPOT[zone - 1], go = x / 18, end = t + Math.ceil(go) + 4                       // end：收到测量结果，此前小车在原处待命
    if (jumped !== undefined) events.push({ t, type: 'doubt', zone, jump: jumped })
    id++
    car.push([t, 0, 0.3, 'drive', zone, id], [t + go, x, 0, 'align', zone, id], [t + go + 0.5, x, 0, 'measure', zone, id], [t + go + 3.5, x, 0, 'idle', 0, 0], [end, x, -0.3, 'back', 0, 0], [end + go, 0, 0, 'dock', 0, 0])
    events.push({ t: end, type: 'check', zone, rh, co2: 12, before, after: rh })
  }
  for (let d = days - 1; d > 0; d--) visit(last - d * DAY + 400 + 90 * (d % 3), 1 + d % 4, [3.1, 0.6, -0.4, 0.8][d % 4], [2.4, 0.3, 0.1, 0.6][d % 4])
  visit(last + 573, 2, 6.47, 0.49, 4)
  visit(last + 784, 3, -0.3, 0.1, -3.4)
  visit(last + 984, 4, 0.8, 0.5, 3.9)
  for (const [zone, from, to, rh, before] of [[2, 723, 725, 0.8, 6.5], [1, 1203, 1225, 3.4, 3.4]]) {
    events.push({ t: last + from, type: 'lost', zone }, { t: last + to, type: 'found', zone })
    visit(last + to, zone, rh, before)                           // 恢复通信后派小车核实
  }
  events.sort((a, b) => a.t - b.t)
  car.sort((a, b) => a[0] - b[0])

  const alarm = (t: number, zone: number, kind: Alarm['kind'], level: number, long: number | null, worst?: number, limit?: number, seen: string | null = null) =>
    ({ t, zone, kind, level, end: long === null ? null : t + long, worst, limit, seen, house: '1' })
  const alarms = [
    ...(days > 6 ? [alarm(last - 5 * DAY + 130, 0, 'offline', 2, 6, undefined, undefined, '演示账号'), alarm(last - 3 * DAY + 1000, 4, 'wet', 1, 55, 92.4, 90, '技术员'), alarm(last - 2 * DAY + 365, 1, 'cold', 2, 38, 9.2, 10, '技术员')] : []),
    alarm(last - DAY + 300, 1, 'dry', 1, 42, 58.3, 60, '技术员'), alarm(last + 578, 2, 'bias', 0, 157, 6.5, 5), alarm(last + 990, 4, 'wet', 1, 32, 95.2, 90), alarm(last + 1203, 1, 'lost', 2, 27),
  ].map((a, i) => ({ ...a, id: i + 1 }))

  const rule = (limit?: number, minutes?: number) => ({ on: true, limit, minutes })
  return {
    t: first, play: last + 480, acts: STAGED.map(([type, zone, at, long, value]) => ({ type, zone, from: last + at, to: last + at + long, value })), plan: [[0, 16.1, 84]], out, zones, truth, events, alarms, car,
    info: { version: '1.1.0', chip: 'ESP32 v3.0', ip: '10.0.2.15', boot: 'power' },
    settings: {
      name: '1 号大棚', area: 384, zones: ['生菜', '生菜', '油麦菜', '生菜'].map((crop, i) => ({ name: `${i + 1} 区`, crop, since: '2026-11-28' })),
      rated: { heat: 220, lamp: 60, co2: 10.8, drip: 3, mist: 0.25 },
      alarms: { cold: rule(10, 10), hot: rule(33, 10), wet: rule(90, 30), co2: rule(1500, 10), dry: rule(60, 30), bias: rule(5, 0), lost: rule(), guard: rule(), offline: rule(undefined, 1) },
    },
  }
}
