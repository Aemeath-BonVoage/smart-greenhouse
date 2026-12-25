/** 九种报警的名称、阈值与处理建议 */
import type { IconName } from '../components/AppIcon.vue'
import { type Alarm, type AlarmKind, DEVICES, type History, type Rule, type Settings } from '../types'
import { ago, fmt, GAP, long, num } from './format'

interface Kind {
  name: string
  icon: IconName
  /** 超过上限还是低于下限时报警，无阈值时省略 */
  over?: boolean
  say: (v: number | null | undefined) => string
  /** 阈值的可调范围、步长与单位 */
  range?: [low: number, high: number, step: number]
  unit?: string
  /** 默认值 */
  usual?: Rule
  todo: string[]
}
/** 整数不显示小数位：90 %RH、9.2 ℃ */
const short = (unit: string) => (v: number | null | undefined) => (v == null ? '—' : `${num(v, v % 1 ? 1 : 0)}${GAP}${unit}`)
const rh = short('%RH'), deg = short('℃')

export const ALARMS: Record<AlarmKind, Kind> = {
  cold: { name: '温度过低', icon: 'cold', over: false, say: deg, range: [2, 18, 0.5], unit: '℃', usual: { on: true, limit: 10, minutes: 10 }, todo: [
    '在控制页检查加热是否开启及当前开度。', '现场检查大门、侧窗是否关闭，薄膜有无破损。', '加热已全开而温度仍在下降时，加盖保温覆盖物并联系检修。'] },
  hot: { name: '温度过高', icon: 'hot', over: true, say: deg, range: [24, 40, 0.5], unit: '℃', usual: { on: true, limit: 33, minutes: 10 }, todo: [
    '将风机和侧窗手动开至最大。', '日照较强时展开遮阳网，并关闭加热和补光。', '10 分钟后温度仍未下降时，现场检查风机和侧窗是否正常动作。'] },
  wet: { name: '湿度过高', icon: 'wet', over: true, say: rh, range: [70, 99, 1], unit: '%RH', usual: { on: true, limit: 90, minutes: 30 }, todo: [
    '将风机手动开至 60 %，观察 10 分钟内湿度是否下降。', '检查地面有无积水，滴灌有无渗漏。', '长时间高湿易诱发霜霉病，近期应检查叶片背面。'] },
  co2: { name: 'CO₂ 过高', icon: 'co2', over: true, say: fmt.CO2, range: [800, 5000, 100], unit: 'ppm', usual: { on: true, limit: 1500, minutes: 10 }, todo: [
    '关闭 CO₂ 补给，增大风机开度。', '充分通风后，人员方可进入。', '检查气瓶阀门是否关闭，管路有无泄漏。'] },
  dry: { name: '土壤过干', icon: 'dry', over: false, say: fmt.soil, range: [20, 80, 1], unit: '%', usual: { on: true, limit: 60, minutes: 30 }, todo: [
    '检查滴灌是否开启，未开启时手动运行 20 分钟。', '检查水箱水位，以及过滤器有无堵塞。', '仅个别分区过干时，检查该分区的滴灌带有无断裂。'] },
  bias: { name: '传感器偏差过大', icon: 'bias', over: true, say: rh, range: [2, 10, 0.5], unit: '%RH', usual: { on: true, limit: 5, minutes: 0 }, todo: [
    '控制器使用校正值，环境控制不受影响。', '校准不能消除传感器自身的偏差，请更换该分区的湿度传感器。', '更换后，控制器自动派小车现场校准；偏差恢复正常后，报警自动结束。'] },
  lost: { name: '传感器通信中断', icon: 'lost', say: () => '', todo: [
    '该分区设备保持中断前的开度，请先现场确认温度。', '检查传感器接线和插头有无松动、进水，必要时更换传感器。', '多个分区同时中断时，检查供电和总线。'] },
  guard: { name: '安全保护', icon: 'guard', say: () => '', todo: [
    '温度超出安全范围，控制器已接管加热、风机等设备，期间这些设备不可手动控制。', '现场检查风机、侧窗和加热设备是否正常动作。', '温度恢复至 7～33 ℃ 后，保护自动解除。'] },
  offline: { name: '控制器离线', icon: 'offline', say: () => '', usual: { on: true, minutes: 1 }, todo: [
    '离线期间，控制器按原设定继续自动控制。', '检查控制器的供电和大棚内的网络。', '离线数据保存在控制器中，恢复连接后自动补传。'] },
}
export const KINDS = Object.keys(ALARMS) as AlarmKind[]

type Named = (zone: number) => string
export const alarmTitle = (a: Alarm, name: Named) => (a.zone ? `${name(a.zone)}${ALARMS[a.kind].name}` : ALARMS[a.kind].name)

/** 报警数值说明：最高 92.4 %RH，阈值 90.0 %RH */
export function alarmDetail(a: Alarm): string {
  const k = ALARMS[a.kind]
  if (a.worst == null || k.over === undefined) return { lost: '无法读取该分区的传感器', guard: '控制器已强制接管设备', offline: '未收到控制器数据' }[a.kind as string] ?? ''
  if (a.kind === 'bias') return `最大偏差 ${k.say(Math.abs(a.worst))}，阈值 ${k.say(a.limit)}`
  return `${k.over ? '最高' : '最低'} ${k.say(a.worst)}${a.limit == null ? '' : `，阈值 ${k.say(a.limit)}`}`
}
/** 是否待处理。提示级报警结束后无需确认，与后端的统计口径一致 */
export const pending = (a: Alarm) => !a.seen && (a.level > 0 || a.end === null)
export const alarmState = (a: Alarm, now: number) => (a.end === null ? `未恢复${now - a.t < 1 ? '' : `，已持续 ${long(now - a.t)}`}` : `持续 ${long(a.end - a.t)}，${ago(now - a.end)}恢复`)

/** 报警规则说明：低于 10.0 ℃，持续 10 分钟 */
export function ruleText(kind: AlarmKind, s: Settings['alarms']): string {
  const k = ALARMS[kind], r = s[kind]
  const still = r.minutes ? `持续 ${r.minutes} 分钟` : ''
  if (k.over === undefined) return { lost: '连续 3 分钟读取失败', guard: '控制器强制接管设备时', offline: `离线超过 ${r.minutes ?? 1} 分钟` }[kind as string] ?? ''
  return [`${kind === 'bias' ? '偏差超过' : k.over ? '高于' : '低于'} ${k.say(r.limit)}`, still].filter(Boolean).join('，')
}

/** 详情图中绘制的曲线。控制器离线时无数据，不绘制 */
export function alarmLines(kind: AlarmKind, h: History) {
  const main = 'var(--purple)', read = 'var(--gold)'
  switch (kind) {
    case 'cold': case 'hot': case 'guard': return { title: '温度/℃', digits: 1, least: 4, lines: [{ name: '温度', color: main, values: h.T }] }
    case 'co2': return { title: 'CO₂/ppm', digits: 0, least: 300, lines: [{ name: 'CO₂', color: main, values: h.CO2fix }] }
    case 'dry': return { title: '土壤水分/%', digits: 0, least: 8, lines: [{ name: '土壤水分', color: main, values: h.soil }] }
    case 'offline': return null
    default: return { title: '湿度/%RH', digits: 1, least: 8, lines: [{ name: '传感器读数', color: read, values: h.RH }, { name: '校正值', color: main, values: h.RHfix }] }
  }
}
/** 与该报警相关的设备 */
export const helper: Partial<Record<AlarmKind, (typeof DEVICES)[number]>> = { cold: 'heat', hot: 'fan', wet: 'fan', co2: 'fan', dry: 'drip' }
