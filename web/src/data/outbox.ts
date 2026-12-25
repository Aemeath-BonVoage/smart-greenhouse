/** 下发指令并等待控制器响应。响应由推送到达，可能早于指令编号，也可能延迟十余秒 */
import type { Command, CommandRecord } from '../types'
import { Refused, sayError } from './source'

export interface Progress {
  step: 'sending' | 'waiting' | 'late' | 'ok' | 'failed'         // late：未收到响应，执行结果未知，之后到达时仍会更新
  why: string | null
}

/** 后端等待 10 s 后标记为失败并推送；客户端多等 2 s，以应对该推送丢失 */
export class Outbox {
  private open = new Map<number, (r: CommandRecord) => void>()
  private posting = 0                                            // 已发送但尚未获得编号的指令数
  private early = new Map<number, CommandRecord>()               // 在此期间先到达的响应

  constructor(private post: (c: Command) => Promise<number>, private patience = 12_000) {}

  /** show 在每个阶段调用。收到结果或超时后返回 */
  async send(c: Command, show: (p: Progress) => void): Promise<void> {
    show({ step: 'sending', why: null })
    let id: number
    this.posting++
    try {
      id = await this.post(c)
    } catch (e) {
      const refused = e instanceof Refused && e.status > 0       // 未收到服务器的答复时，指令可能已送达
      return show({ step: refused ? 'failed' : 'late', why: sayError(e) })
    } finally {
      this.posting--
    }
    const early = this.early.get(id)
    if (!this.posting) this.early.clear()
    await new Promise<void>(done => {
      const timer = setTimeout(() => { show({ step: 'late', why: null }); done() }, this.patience)
      let last: boolean | null = null
      const answer = (r: CommandRecord) => {
        if (r.ok === last) return
        last = r.ok
        clearTimeout(timer)
        if (r.ok) this.open.delete(id)                           // 因超时判为失败后，控制器的响应仍可能到达，由后端更正记录
        show({ step: r.ok ? 'ok' : 'failed', why: r.why })
        done()
      }
      if (!early) show({ step: 'waiting', why: null })
      this.open.set(id, answer)
      if (early) answer(early)
    })
  }

  /** 处理推送的指令记录，以及重新连接后获取的记录 */
  hear(r: CommandRecord) {
    if (r.ok === null) return
    const answer = this.open.get(r.id)
    if (answer) answer(r)
    else if (this.posting) this.early.set(r.id, r)
  }
}
