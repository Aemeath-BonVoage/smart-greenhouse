/** 演示模式的业务数据：报警处理、大棚资料、成员、农事记录、操作记录。修改仅保存在内存中，刷新后恢复 */
import { DAY, dayOf, toInput } from '../lib/format'
import type { Command, CommandRecord, Device, Firmware, Member, NewNote, Note, Role, Settings } from '../types'
import type { Recording } from './replay'
import { type Listener, Refused } from './source'

export const OWNER = '演示账号'
const WORKER = '技术员', ADVISER = '农技站'
const CROPS = ['生菜', '生菜', '油麦菜', '生菜']
/** 将大棚时间转换为后端的时间格式 */
const iso = (t: number) => new Date((t + new Date().getTimezoneOffset()) * 60_000).toISOString()

export class DemoDesk {
  protected on: Listener | null = null
  protected now: number                                          // 当前播放时刻
  protected book: Settings
  protected log: CommandRecord[]
  protected fresh: Firmware
  private people: Member[]
  private diary: Note[]
  private handled = new Map<number, string>()                    // 报警编号 → 处理人

  constructor(protected tape: Recording) {
    this.now = tape.d.play
    const today = dayOf(tape.d.play), at = (days: number, h: number, m: number) => (today - days) * DAY + h * 60 + m
    this.book = structuredClone({ notify: { to: 'none' as const, url: '' }, ...tape.d.settings })
    this.book.zones.forEach((z, i) => { z.crop ||= CROPS[i]; z.since ||= toInput(at(26, 0, 0)).slice(0, 10) })
    this.people = [{ name: OWNER, role: 'owner', last: iso(at(0, 7, 58)) }, { name: WORKER, role: 'operator', last: iso(at(0, 6, 41)) }, { name: ADVISER, role: 'viewer', last: iso(at(3, 15, 20)) }]
    this.fresh = { version: next(tape.d.info.version), size: 1_153_024, time: iso(at(1, 18, 5)), who: OWNER }

    const note = (t: number, zone: number, kind: Note['kind'], text: string, who = WORKER) => ({ t, zone, kind, text, who })
    this.diary = [
      note(at(5, 9, 10), 4, 'plant', '补苗 40 株'), note(at(4, 8, 30), 0, 'other', '清洗滴灌过滤器'), note(at(3, 10, 20), 1, 'spray', '叶背发现霉斑，全区施药一次'),
      note(at(2, 8, 50), 2, 'harvest', '采收 120 kg'), note(at(1, 15, 10), 3, 'feed', '追施水溶肥一次', OWNER), note(at(0, 7, 20), 4, 'water', '手动灌溉 10 分钟'),
    ].map((n, i) => ({ ...n, id: i + 1 }))

    const hand = (zone: number, device: Device, value: number, minutes: number): Command => ({ type: 'device', zone, device, value, minutes })
    const did = (t: number, who: string, command: CommandRecord['command'], why: string | null = null) => ({ t, time: iso(t), who, command, ok: !why, why })
    this.log = [
      did(at(6, 10, 2), OWNER, { type: 'member', do: 'add', name: ADVISER, role: 'viewer' }), did(at(4, 17, 40), OWNER, { type: 'plan', plan: tape.d.plan }),
      did(at(3, 13, 5), WORKER, hand(3, 'window', 0.3, 30)), did(at(2, 8, 10), WORKER, hand(2, 'co2', 1, 120), '控制器响应超时'),
      did(at(2, 8, 12), WORKER, hand(2, 'co2', 1, 120)), did(at(1, 16, 0), OWNER, { type: 'settings', alarms: this.book.alarms }),
      did(at(1, 18, 5), OWNER, { type: 'firmware', version: this.fresh.version }), did(at(0, 7, 10), WORKER, hand(4, 'drip', 1, 10)),
    ].map((r, i) => ({ ...r, id: i + 1 })).reverse()
  }

  /** 为报警附加处理人 */
  protected mark<A extends { id: number; seen: string | null }>(a: A): A {
    const who = this.handled.get(a.id)
    return who ? { ...a, seen: who } : a
  }
  protected handle(ids: number[]) { for (const id of ids) this.handled.set(id, OWNER) }
  /** 写入操作记录，返回编号 */
  protected record(command: CommandRecord['command'], why: string | null = null, ok = true): number {
    const r = { id: this.log.length + 1, t: Math.floor(this.now), time: new Date().toISOString(), who: OWNER, command, ok, why }
    this.log = [r, ...this.log]
    this.on?.message({ topic: 'command', data: r })
    return r.id
  }

  async commands(before = Infinity) { return this.log.filter(r => r.id < before).slice(0, 50) }
  async settings() { return structuredClone(this.book) }
  async dropHouse(): Promise<void> { throw new Refused('演示模式不支持删除大棚') }
  async tryNotify() { return { ok: false, why: '演示模式不发送推送' } }

  async notes(before = Infinity) { return this.diary.filter(n => n.id < before).sort((a, b) => b.t - a.t || b.id - a.id) }
  async addNote(n: NewNote) {
    const note = { ...n, id: (this.diary.at(-1)?.id ?? 0) + 1, who: OWNER }
    this.diary.push(note)
    return note
  }
  async dropNote(id: number) { this.diary = this.diary.filter(n => n.id !== id) }

  async firmware() { return this.fresh }
  async upload(): Promise<Firmware> { throw new Refused('演示模式不支持上传固件') }

  async members() { return this.people.map(p => ({ ...p })) }
  async addMember(name: string, _: string, role: Role) {
    if (this.people.some(p => p.name === name)) throw new Refused('用户名已存在', 409)
    this.people.push({ name, role, last: null })
    this.record({ type: 'member', do: 'add', name, role })
  }
  async editMember(name: string, change: { role: Role } | { password: string }) {
    if (!('role' in change)) return void this.record({ type: 'member', do: 'password', name })
    for (const p of this.people) if (p.name === name) p.role = change.role
    this.record({ type: 'member', do: 'role', name, role: change.role })
  }
  async dropMember(name: string) {
    this.people = this.people.filter(p => p.name !== name)
    this.record({ type: 'member', do: 'remove', name })
  }
  async password(): Promise<void> { throw new Refused('演示模式不支持修改密码') }
}

/** 1.1.0 → 1.2.0，模拟可用的新版本 */
function next(version: string) {
  const [a, b] = version.split('.').map(Number)
  return `${a || 1}.${(b || 0) + 1}.0`
}
