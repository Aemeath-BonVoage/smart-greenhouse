/** docs/protocol.md 中的数据结构，字段名保持一致。
    时间 t 为自 1970-01-01 00:00 起的分钟数，采用大棚当地时间，不做时区换算 */

export const DEVICES = ['heat', 'fan', 'window', 'co2', 'shade', 'mist', 'lamp', 'drip'] as const
export type Device = (typeof DEVICES)[number]

// ---- 经 MQTT 转发的内容 ----
export interface ZoneState {
  T: number; RH: number; CO2: number; soil: number
  RHfix: number; CO2fix: number
  sd: number                    // 湿度偏差估计的标准差，%RH
  light: number                 // 当日累计光照，mol/m²
  doubt: number; lost: number; guard: number                     // 1 为是，0 为否
  u: number[]                   // 8 种设备的开度 0～1，顺序同 DEVICES
  manual: number                // 按位表示，第 0 位为加热
  left: number[]                // 手动控制的剩余分钟数，0 表示自动或无限期手动
}
export interface Outside { T: number; RH: number; G: number }
/** 设定计划的时段：起始分钟、温度、湿度 */
export type Slot = [from: number, T: number, RH: number]
export interface State { t: number; set: { T: number; RH: number }; plan: Slot[]; out: Outside; zones: ZoneState[] }

export type CarMode = 'dock' | 'drive' | 'wait' | 'align' | 'measure' | 'idle' | 'back'
export interface CarState { t: number; x: number; v: number; state: CarMode; zone: number; id: number }

export type BootReason = 'power' | 'watchdog' | 'update' | 'rollback' | 'software'
export interface Info { version: string; chip: string; ip: string; boot: BootReason }

export interface TruthZone { T: number; RH: number; CO2: number; soil: number }
export interface Truth { t: number; zones: TruthZone[] }

export type HouseEvent = { t: number; n: number } & (
  | { type: 'doubt'; zone: number; jump: number }
  | { type: 'check'; zone: number; rh: number; co2: number; before: number; after: number }
  | { type: 'late' | 'lost' | 'found'; zone: number }
  | { type: 'boot'; reason: BootReason }
  | { type: 'update'; ok: boolean; version?: string; why?: string }
)

// ---- 用户指令 ----
export type Command =
  | { type: 'plan'; plan: Slot[] }
  | { type: 'device'; zone: number; device: Device; value: number | null; minutes?: number }     // null 表示立即恢复自动控制
  | { type: 'auto' }
  | { type: 'car'; zone: number }
  | { type: 'update'; version?: string }                         // 版本由后端记录，下发时省略
export type SimCommand =
  | { type: 'speed'; value: number }
  | { type: 'door' | 'splash' | 'mute' | 'swap'; zone: number; minutes: number }
  | { type: 'jump'; zone: number; value: number }

/** 仿真控制台触发的扰动。后端不下发该信息，由客户端记录 */
export interface Act { type: 'jump' | 'door' | 'splash' | 'mute' | 'swap'; zone: number; from: number; to: number; value?: number }

// ---- 账号 ----
export type Role = 'owner' | 'operator' | 'viewer'
export interface Me { name: string; role: Role }
export interface Login extends Me { token: string }
export interface Member extends Me { last: string | null }
export interface Health { version: string; up: number; mqtt: boolean }

// ---- 大棚 ----
export interface Online { esp32: boolean; car: boolean; sim: boolean }
export interface HouseItem { id: string; name: string; online: Online; state: State | null; alarms: number }
export interface Snapshot { state: State | null; car: CarState | null; online: Online; info: Info | null; alarms: Alarm[] }

export type AlarmKind = 'cold' | 'hot' | 'wet' | 'co2' | 'dry' | 'bias' | 'lost' | 'guard' | 'offline'
export interface Alarm {
  id: number; house: string; kind: AlarmKind
  zone: number                  // 0 表示整棚
  level: number                 // 2 紧急，1 一般，0 提示
  t: number; end: number | null // end 为恢复时间
  worst?: number | null; limit?: number | null
  seen: string | null           // 处理人
  past?: boolean                // 仿真回放历史数据期间产生，仅在推送中出现
  worse?: boolean               // 仅极值更新，仅在推送中出现
}
export interface Rule { on: boolean; limit?: number; minutes?: number }
export type BotKind = 'none' | 'wecom' | 'dingtalk' | 'feishu'
export interface Settings {
  name: string; area: number
  zones: { name: string; crop: string; since: string }[]
  rated: { heat: number; lamp: number; co2: number; drip: number; mist: number }
  alarms: Record<AlarmKind, Rule>
  notify?: { to: BotKind; url: string }                          // 仅对管理员返回
}
/** 对设置的修改，仅含修改的项，由后端逐层合并 */
export type Patch = Partial<Omit<Settings, 'alarms'>> & { alarms?: Partial<Record<AlarmKind, Partial<Rule>>> }

export type NoteKind = 'water' | 'feed' | 'spray' | 'plant' | 'harvest' | 'other'
export interface NewNote { zone: number; kind: NoteKind; text: string; t: number }
export interface Note extends NewNote { id: number; who: string }

/** 无需控制器响应的操作，与指令记录在同一张表中 */
export type Deed =
  | ({ type: 'settings' } & Patch)
  | { type: 'member'; do: 'add' | 'role'; name: string; role: Role }
  | { type: 'member'; do: 'password' | 'remove'; name: string }
  | { type: 'firmware'; version: string }
  | { type: 'house'; do: 'remove'; id: string; name: string }
export interface CommandRecord {
  id: number; t: number | null; time: string; who: string
  command: Command | Deed
  ok: boolean | null            // null 表示尚未响应
  why: string | null
}
export interface Firmware { version: string; size: number; time: string; who: string }

export type Column = (number | null)[]
export interface History {
  t: number[]
  T: Column; RH: Column; CO2: Column; soil: Column; RHfix: Column; CO2fix: Column
  u: Column[]
  out: { T: Column; RH: Column; G: Column }
  set: { T: Column; RH: Column }
  truth: { T: Column; RH: Column; CO2: Column; soil: Column }
  stats?: Stats                                                  // 1.1.1 之前的后端不提供
}
export type Range = [low: number, mean: number, high: number]
/** 由合并前的逐分钟数据统计，湿度和 CO₂ 使用校正值。wet：湿度超限的分钟数；on：各设备的运行分钟数 */
export interface Stats { T: Range | null; RH: Range | null; CO2: Range | null; soil: Range | null; wet: number; on: number[] }
/** minutes 为 0 表示该分区全天无数据，此时三个范围均为 null */
export interface DayZone { minutes: number; T: Range | null; RH: Range | null; CO2: Range | null; wet: number; light: number; hours: number[] }
/** 日报。day 为日序号，即 t / 1440 取整 */
export interface DayReport { day: number; zones: DayZone[] }

// ---- WebSocket ----
export type Message = { house?: string } & (
  | { topic: 'state'; data: State }
  | { topic: 'car'; data: CarState }
  | { topic: 'truth'; data: Truth }
  | { topic: 'info'; data: Info }
  | { topic: 'event'; data: HouseEvent }
  | { topic: 'alarm'; data: Alarm }
  | { topic: 'command'; data: CommandRecord }
  | { topic: 'online'; data: Online }
  | { topic: 'settings'; data: Settings }
  | { topic: 'note'; data: Note | { id: number; gone: true } }
  | { topic: 'house'; data: { id: string; gone?: true } }
)

// ---- 演示录像 public/demo.json ----
export interface FilmZone {
  T: number[]; RH: number[]; CO2: number[]; soil: number[]; RHfix: number[]; CO2fix: number[]
  sd: number[]; light: number[]; doubt: number[]; lost: number[]; guard: number[]; manual: number[]
  u: number[][]; left?: number[][]
}
export type CarRow = [t: number, x: number, v: number, state: CarMode, zone: number, id: number]
type WithoutN<E> = E extends unknown ? Omit<E, 'n'> : never
export interface Film {
  t: number; play: number
  plan: Slot[]
  out: { T: number[]; RH: number[]; G: number[] }
  zones: FilmZone[]
  truth: { T: number[]; RH: number[]; CO2: number[]; soil: number[] }[]
  events: WithoutN<HouseEvent>[]
  alarms: Alarm[]
  car: CarRow[]
  settings: Settings
  info: Info
  acts: Act[]                   // 录制时触发的扰动
}
/** 文件格式：整列相同时仅存一个数，报警省略棚号 */
export type FilmFile = Omit<Film, 'out' | 'zones' | 'truth' | 'alarms'> & {
  out: Packed<Film['out']>; zones: Packed<FilmZone>[]; truth: Packed<Film['truth'][number]>[]; alarms: Omit<Alarm, 'house'>[]
}
type Packed<G> = { [K in keyof G]: NonNullable<G[K]> extends number[][] ? (number | number[])[] : number | number[] }
