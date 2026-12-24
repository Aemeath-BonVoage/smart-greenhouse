import type {
  Act, Alarm, Command, CommandRecord, DayReport, Firmware, History, HouseEvent, HouseItem, Member, Message, NewNote, Note, Role, Settings, SimCommand, Snapshot,
} from '../types'

/** 连接状态。retryAt：下次重连时刻（毫秒），未断开或正在连接时为 null */
export interface Link { up: boolean; retryAt: number | null }

export interface Listener {
  message(m: Message): void
  link(l: Link): void
}

/** 数据源接口。后端（live.ts）和演示录像（demo.ts）均实现该接口。
    带 before 的方法分页返回，新的在前，before 为上一页最后一条的编号 */
export interface Source {
  /** 开始接收消息，返回停止函数 */
  open(on: Listener): () => void
  /** 等待重连期间立即连接 */
  hurry(): void
  /** 切换大棚。除账号外，以下方法均针对当前大棚 */
  enter(house: string): void

  houses(): Promise<HouseItem[]>
  /** 删除当前大棚及其全部数据 */
  dropHouse(): Promise<void>
  state(): Promise<Snapshot>
  history(zone: number, from: number, to: number): Promise<History>
  days(from: number, to: number): Promise<DayReport[]>
  csv(from: number, to: number): Promise<string>
  events(before?: number): Promise<HouseEvent[]>
  alarms(before?: number): Promise<Alarm[]>
  /** 标记为已处理，不指定编号时标记全部 */
  seen(id?: number): Promise<void>
  commands(before?: number): Promise<CommandRecord[]>
  /** 返回指令编号，执行结果由推送给出 */
  send(c: Command): Promise<number>
  settings(): Promise<Settings>
  /** 仅提交修改的项，返回完整设置 */
  change(s: Partial<Settings>): Promise<Settings>
  /** 向当前配置的群机器人发送测试消息，失败时 why 为原因 */
  tryNotify(): Promise<{ ok: boolean; why: string | null }>
  notes(before?: number): Promise<Note[]>
  addNote(n: NewNote): Promise<Note>
  dropNote(id: number): Promise<void>
  firmware(): Promise<Firmware | null>
  upload(file: Blob): Promise<Firmware>

  members(): Promise<Member[]>
  addMember(name: string, password: string, role: Role): Promise<void>
  editMember(name: string, change: { role: Role } | { password: string }): Promise<void>
  dropMember(name: string): Promise<void>
  password(old: string, fresh: string): Promise<void>

  /** 仿真控制台使用 */
  sim(s: SimCommand): Promise<void>
  /** 仅录像提供：时间范围、事件列表与跳转 */
  film?: { from: number; to: number; acts: Act[]; seek(t: number): void }
}

/** 操作失败。message 可直接显示给用户 */
export class Refused extends Error {
  constructor(message: string, readonly status = 0) { super(message) }
}
export const sayError = (e: unknown) => (e instanceof Refused ? e.message : '发生未知错误，请刷新后重试')
