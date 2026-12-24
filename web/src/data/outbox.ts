/** 下发指令并等待控制器响应。响应由推送到达，可能早于指令编号，也可能延迟十余秒 */
import type { Command, CommandRecord } from '../types'
import { sayError } from './source'

export interface Progress {
  step: 'sending' | 'waiting' | 'late' | 'ok' | 'failed'         // late：长时间未收到响应，之后到达时仍会更新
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
      return show({ step: 'failed', why: sayError(e) })
    } finally {
      this.posting--
    }
    const early = this.early.get(id)
    if (!this.posting) this.early.clear()
    await new Promise<void>(done => {
      const timer = setTimeout(() => { show({ step: 'late', why: null }); done() }, this.patience)
      const answer = (r: CommandRecord) => {
        clearTimeout(timer)
        this.open.delete(id)
        show({ step: r.ok ? 'ok' : 'failed', why: r.why })
        done()
      }
      if (early) return answer(early)
      show({ step: 'waiting', why: null })
      this.open.set(id, answer)
    })
  }

  /** 处理推送的指令记录 */
  hear(r: CommandRecord) {
    if (r.ok === null) return
    const answer = this.open.get(r.id)
    if (answer) answer(r)
    else if (this.posting) this.early.set(r.id, r)
  }
}
