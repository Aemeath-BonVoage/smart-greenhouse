/** 将读数异常、派车、校准等事件整理为步骤，展示处理进度 */
import type { Act, CarState, HouseEvent, ZoneState } from '../types'
import { fmt } from './format'
import { marksOf, offText } from './sensor'

export interface Step { text: string; at: number | null; state: 'done' | 'now' | 'next' }
export interface Story { zone: number; title: string; steps: Step[]; end: string | null }

const LINGER = 15                                                // 处理结束后继续显示的时长，分钟
const MEASURE = 3                                                // 单次测量时间，分钟
const AGAIN = 15                                                 // 小车未返回结果时，至重新派车的间隔，分钟
/** 控制器启动、检测到突变或通信恢复后，在此时长内不检测突变，分钟 */
export const QUIET = 45
const WIDE = 12                                                  // 分区长度 m，小车位置由此换算为分区
const TITLE = { jump: '传感器偏差突变', door: '侧门开启', splash: '地面洒水', mute: '传感器通信中断', swap: '更换传感器' }

/** 现场测量值与原偏差估计之差超过该值时判为传感器漂移，否则为湿度实际变化。与控制器的突变检测阈值一致，%RH */
export const DRIFTED = 2.5

type Check = Extract<HouseEvent, { type: 'check' }>
export const drifted = (c: Check) => Math.abs(c.rh - c.before) > DRIFTED
/** 由现场测量结果得出的结论。jumped：此次测量因读数突变触发，传感器偏差未变时即为湿度实际变化；limit：偏差报警的阈值 */
function verdict(c: Check, jumped: boolean, limit?: number): string {
  const large = Math.abs(c.rh) > marksOf(limit).watch
  if (drifted(c)) return !large && Math.abs(c.rh) < Math.abs(c.before) ? '偏差已消除，校正值已更新' : `传感器${offText(c.rh)}，已校正`
  if (jumped) return large ? '偏差未变，为湿度实际变化' : '传感器正常，为湿度实际变化'
  return large ? `传感器仍${offText(c.rh)}，已校正` : '传感器正常'
}

/** ended：检测到的突变由扰动结束引起 */
function cause(a: Act, ended = false): string {
  switch (a.type) {
    case 'jump': return `传感器偏差突变 ${(a.value ?? 0) > 0 ? '+' : ''}${fmt.RH(a.value)}`
    case 'door': return ended ? '侧门关闭，湿度回升' : '侧门开启，冷空气进入'
    case 'splash': return ended ? '洒水结束，湿度回落' : '地面洒水，湿度上升'
    case 'mute': return '传感器停止响应'
    case 'swap': return '更换传感器，期间停止采集'
  }
}

/** events 新的在前；car 在小车离线时为 null；name 将区号转换为名称；look 返回分区的最新数据；limit 为偏差报警的阈值；probe 为小车最近一次测量时的状态。无进行中的事件时返回 null */
export function storyOf(events: HouseEvent[], acts: Act[], car: CarState | null, now: number, name: (zone: number) => string, look: (zone: number) => Pick<ZoneState, 'doubt' | 'lost' | 'RH'> | undefined, limit?: number, probe?: Pick<CarState, 'zone' | 't'> | null): Story | null {
  const past = events.filter(e => e.t <= now)
  // 从最近一次异常或扰动开始
  const start = past.find(e => e.type === 'doubt' || e.type === 'lost')
  const act = acts.filter(a => a.from <= now && now - a.from <= 60).sort((a, b) => b.from - a.from)[0]
  const fresh = act && (!start || act.from > start.t) ? act : null
  if (!fresh && !start) return null

  const zone = fresh ? fresh.zone : (start as { zone: number }).zone, z = look(zone), doubted = !!z?.doubt
  const why = fresh ?? acts.filter(a => a.zone === zone && a.from <= start!.t && start!.t - Math.max(a.from, a.to) <= 30
    && (a.type === 'mute' || a.type === 'swap') === (start!.type === 'lost')).sort((a, b) => b.from - a.from)[0] ?? null
  const from = fresh ? fresh.from : start!.t
  const later = past.filter(e => 'zone' in e && e.zone === zone && e.t >= from).reverse()
  const steps: Step[] = []
  const add = (text: string, at: number | null, state: Step['state']) => steps.push({ text, at, state })
  let end: string | null = null, endAt = now
  /** 小车前往测点并测量。since：派车时刻，尚未派车时为 null */
  const visit = (since: number | null, jumped: boolean) => {
    const check = later.find((e): e is Check => e.type === 'check' && since !== null && e.t >= since), spent = since === null ? 0 : now - since
    const late = later.findLast(e => e.type === 'late'), again = !!late && now - late.t < AGAIN
    const here = !!car && car.zone === zone && (car.state === 'align' || car.state === 'measure')
    // 测量结束约 1 分钟后收到结果，其间小车可能待命、返回或前往其他分区，因此以最近一次测量的分区和时间判断
    const probed = since !== null && !!probe && probe.zone === zone && probe.t - since >= MEASURE && Math.abs(now - probe.t) <= MEASURE
    const measured = !check && !again && !!car && car.zone !== zone && (probed || spent >= MEASURE && car.state === 'idle' && Math.ceil(car.x / WIDE) === zone)
    const full = doubted && z.RH >= 99.9 && spent > 2 * MEASURE  // 读数处于上限时，测量结果可能无法用于校准，控制器待读数下降后重新派车
    const text = check || measured || since === null || car?.zone === zone ? '小车前往测点' : !car ? '小车离线，恢复连接后前往测点'
      : full ? '读数已达上限，湿度下降后重新测量' : again ? `小车未返回结果，${AGAIN} 分钟后重新派车` : '等待小车前往测点'
    add(text, since, since === null ? 'next' : check || here || measured ? 'done' : 'now')
    add(`现场测量 ${MEASURE} 分钟`, null, check || measured ? 'done' : here && since !== null ? 'now' : 'next')
    if (check) [end, endAt] = [verdict(check, jumped, limit), check.t]
    add(end ?? '判定原因', check?.t ?? null, check ? 'done' : measured ? 'now' : 'next')
    return check
  }

  if (why?.type === 'mute' || why?.type === 'swap' || start?.type === 'lost' && !fresh) {
    const lost = later.find(e => e.type === 'lost'), found = later.find(e => e.type === 'found')
    // 控制器在中断期间重启且重启后通信正常时，不再上报通信恢复，以重启时间代替
    const boot = lost && z && !z.lost ? past.findLast(e => e.type === 'boot' && e.t >= lost.t) : undefined, back = (found ?? boot)?.t ?? null
    if (why) add(cause(why), why.from, 'done')
    add('通信中断，设备保持原开度', lost?.t ?? null, back === null ? 'now' : 'done')
    add('通信恢复', back, back === null ? 'next' : 'done')
    // 中断期间传感器可能已更换，恢复后由小车核实；中断时间很短时不派车，随通信恢复结束
    if (back === null || doubted || later.some(e => e.type === 'check' && e.t >= back)) visit(back, false)
    else [end, endAt] = ['恢复正常', back]
  } else {
    const doubt = later.find((e): e is Extract<HouseEvent, { type: 'doubt' }> => e.type === 'doubt')
    const ended = !!why && !!doubt && doubt.t >= why.to && (why.type === 'door' ? doubt.jump > 0 : doubt.jump < 0)
    if (why) add(cause(why, ended), ended ? why.to : why.from, 'done')
    // 抑制期内不检测突变，结束时读数仍不符则直接派车校准
    const quiet = !doubt && past.some(e => e.t > from - QUIET && (e.type === 'boot' || ((e.type === 'doubt' || e.type === 'found') && e.zone === zone)))
    const direct = quiet && (doubted || later.some(e => e.type === 'check'))
    add(doubt ? `检测到读数突${doubt.jump > 0 ? '增' : '降'} ${fmt.RH(Math.abs(doubt.jump))}` : direct ? '抑制期内不检测突变，直接安排校准'
      : z?.lost ? '通信中断，暂不检测突变' : quiet ? '抑制期内，暂不检测突变' : '等待控制器检测', doubt?.t ?? null, doubt || direct ? 'done' : 'now')
    visit(doubt?.t ?? (direct ? from : null), true)
  }
  if (end && now - endAt > LINGER) return null
  return { zone, title: `${name(zone)}，${why ? TITLE[why.type] : start?.type === 'lost' ? TITLE.mute : '湿度读数突变'}`, steps, end }
}
