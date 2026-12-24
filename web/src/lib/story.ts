/** 将读数异常、派车、校准等事件整理为步骤，展示处理进度 */
import type { Act, CarState, HouseEvent } from '../types'
import { fmt } from './format'

export interface Step { text: string; at: number | null; state: 'done' | 'now' | 'next' }
export interface Story { zone: number; title: string; steps: Step[]; end: string | null }

const LINGER = 15                                                // 处理结束后继续显示的时长，分钟
const TITLE = { jump: '传感器偏差突变', door: '侧门开启', splash: '地面洒水', mute: '传感器通信中断' }

/** 现场测量值与原偏差估计之差超过该值时判为传感器漂移，否则为湿度实际变化。与控制器的突变检测阈值一致，%RH */
export const DRIFTED = 2.5

type Check = Extract<HouseEvent, { type: 'check' }>
export const drifted = (c: Check) => Math.abs(c.rh - c.before) > DRIFTED

function cause(a: Act, doubtAt: number | null): string {
  switch (a.type) {
    case 'jump': return `传感器偏差突变 ${(a.value ?? 0) > 0 ? '+' : ''}${fmt.RH(a.value)}`
    case 'door': return doubtAt != null && doubtAt >= a.to ? '侧门关闭，湿度回升' : '侧门开启，冷空气进入'
    case 'splash': return '地面洒水，湿度上升'
    case 'mute': return '传感器停止响应'
  }
}

/** events 新的在前，name 将区号转换为名称。无进行中的事件时返回 null */
export function storyOf(events: HouseEvent[], acts: Act[], car: CarState | null, now: number, name: (zone: number) => string): Story | null {
  const past = events.filter(e => e.t <= now)
  // 从最近一次异常或扰动开始
  const start = past.find(e => e.type === 'doubt' || e.type === 'lost')
  const act = acts.filter(a => a.from <= now && now - a.from <= 60).sort((a, b) => b.from - a.from)[0]
  const fresh = act && (!start || act.from > start.t) ? act : null
  if (!fresh && !start) return null

  const zone = fresh ? fresh.zone : (start as { zone: number }).zone
  const why = fresh ?? acts.filter(a => a.zone === zone && a.from <= start!.t && start!.t - Math.max(a.from, a.to) <= 30
    && (a.type === 'mute') === (start!.type === 'lost')).sort((a, b) => b.from - a.from)[0] ?? null
  const from = fresh ? fresh.from : start!.t
  const later = past.filter(e => 'zone' in e && e.zone === zone && e.t >= from).reverse()
  const steps: Step[] = []
  const add = (text: string, at: number | null, state: Step['state']) => steps.push({ text, at, state })
  let end: string | null = null, endAt = now

  if (why?.type === 'mute' || start?.type === 'lost' && !fresh) {
    const lost = later.find(e => e.type === 'lost'), found = later.find(e => e.type === 'found')
    if (why) add(cause(why, null), why.from, 'done')
    add('连续 3 次读取失败，判定为通信中断', lost?.t ?? null, lost ? 'done' : 'now')
    add('设备保持中断前的开度', lost?.t ?? null, found ? 'done' : lost ? 'now' : 'next')
    add('通信恢复', found?.t ?? null, found ? 'done' : 'next')
    if (found) [end, endAt] = ['恢复正常', found.t]
  } else {
    const doubt = later.find(e => e.type === 'doubt'), check = later.find((e): e is Check => e.type === 'check')
    const late = later.find(e => e.type === 'late')
    const here = !!car && car.zone === zone && (car.state === 'align' || car.state === 'measure')
    if (why) add(cause(why, doubt?.t ?? null), doubt && doubt.t >= why.to ? why.to : why.from, 'done')
    add(doubt?.type === 'doubt' ? `检测到读数偏${doubt.jump > 0 ? '高' : '低'} ${fmt.RH(Math.abs(doubt.jump))}` : '等待控制器检测',
      doubt?.t ?? null, doubt ? 'done' : 'now')
    add(late && !check ? '小车未返回结果，15 分钟后重新派车' : '小车前往测点', doubt?.t ?? null, !doubt ? 'next' : check || here ? 'done' : 'now')
    add('现场测量 3 分钟', null, check ? 'done' : here ? 'now' : 'next')
    if (check) {
      const off = `偏${check.rh > 0 ? '高' : '低'} ${fmt.RH(Math.abs(check.rh))}`
      end = drifted(check) ? `传感器${off}，已校正` : Math.abs(check.rh) > DRIFTED ? '偏差未变，为湿度实际变化' : '传感器正常，为湿度实际变化'
      endAt = check.t
    }
    add(end ?? '判定原因', check?.t ?? null, check ? 'done' : 'next')
  }
  if (end && now - endAt > LINGER) return null
  return { zone, title: `${name(zone)}，${why ? TITLE[why.type] : start?.type === 'lost' ? TITLE.mute : '湿度读数突变'}`, steps, end }
}
