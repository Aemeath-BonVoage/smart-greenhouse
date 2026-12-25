/** 实时推送，断开后自动重连，间隔逐次延长 */
import type { Message } from '../types'
import type { Listener } from './source'

const WAIT = [1, 2, 4, 8, 15, 30]                                // 各次重连前的等待时间 s，之后均为 30 s
const PATIENCE = 10_000                                          // 连接超时时间
const SILENT = 35_000                                            // 服务器每 15 s 发送一次心跳，超过该时间未收到任何消息时，判定连接已失效
const DENIED = 4401                                              // 令牌无效时服务器使用的关闭码

/** house：当前大棚，未确定时为空字符串 */
export function openSocket(url: string, token: string, house: () => string, on: Listener & { denied(): void }) {
  let ws: WebSocket | null = null, tries = 0, passed = false
  let timer: ReturnType<typeof setTimeout> | undefined
  let heard = 0, beats = false                                   // 最近一次收到消息的时间；服务器是否发送心跳，1.1.1 之前的后端不发送

  function connect() {
    clearTimeout(timer)
    passed = false
    on.link({ up: false, retryAt: null })
    let s: WebSocket
    try {
      s = ws = new WebSocket(url)
    } catch {                                                    // 地址无效，或 https 页面连接 http 后端
      return again()
    }
    timer = setTimeout(() => s.close(), PATIENCE)
    s.onopen = () => s.send(JSON.stringify({ token, house: house() || undefined }))
    s.onmessage = e => {
      if (s !== ws) return
      const m = JSON.parse(e.data) as Message | { topic: 'hello' } | { topic: 'beat' }
      heard = Date.now()
      if (m.topic === 'beat') return void (beats = true)
      if (m.topic !== 'hello') return on.message(m)
      clearTimeout(timer)
      tries = 0
      passed = true
      on.link({ up: true, retryAt: null })
    }
    s.onclose = e => {
      if (s !== ws) return                                       // 已建立新连接，或由客户端主动关闭
      clearTimeout(timer)
      ws = null
      if (e.code === DENIED) on.denied()
      else again()
    }
  }

  function again() {
    const ms = WAIT[Math.min(tries++, WAIT.length - 1)] * 1000
    on.link({ up: false, retryAt: Date.now() + ms })
    timer = setTimeout(connect, ms)
  }

  /** 手机休眠或切换网络后，连接可能已失效而未收到关闭通知，此时主动重连 */
  function check() {
    if (!ws || !passed || !beats || Date.now() - heard < SILENT) return
    const s = ws
    ws = null
    s.close()
    connect()
  }
  const guard = setInterval(check, 5000)

  connect()
  return {
    /** 等待重连期间立即连接，已连接时检查连接是否有效 */
    hurry() { if (ws) check(); else connect() },
    /** 切换大棚。连接尚未通过验证时无需发送，验证通过后自动携带 */
    enter() { if (passed) ws?.send(JSON.stringify({ house: house() })) },
    close() {
      const s = ws
      ws = null
      passed = false
      clearTimeout(timer)
      clearInterval(guard)
      s?.close()
    },
  }
}
