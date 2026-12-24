/** 后端 HTTP 接口。令牌仅放在请求头中 */
import type { Health, Login } from '../types'
import { Refused } from './source'

const FALLBACK: Record<number, string> = {
  401: '用户名或密码错误', 403: '权限不足', 404: '记录不存在或已被删除', 409: '内容冲突，请刷新后重试', 413: '内容过长', 429: '尝试次数过多，请 1 分钟后重试',
}
export const AWAY = '无法连接服务器'

export type Api = ReturnType<typeof createApi>

/** base：服务器地址，同源时为空字符串。expired：令牌失效时的回调 */
export function createApi(base: () => string, token: () => string | null, expired: () => void) {
  async function ask(method: string, path: string, body?: unknown, open = false, patience = 15_000): Promise<Response> {
    const headers: Record<string, string> = {}, key = token(), file = body instanceof Blob
    if (body !== undefined) headers['Content-Type'] = file ? 'application/octet-stream' : 'application/json'
    if (key && !open) headers.Authorization = `Bearer ${key}`
    const r = await fetch(base() + path, {
      method, headers, body: body === undefined || file ? (body as Blob | undefined) : JSON.stringify(body), signal: AbortSignal.timeout(patience),
    }).catch(() => { throw new Refused(AWAY) })
    if (r.status === 401 && !open) {
      expired()
      throw new Refused('登录已失效，请重新登录', 401)
    }
    if (r.ok) return r
    const why = (await r.json().catch(() => null) as { why?: string } | null)?.why
    throw new Refused(why || FALLBACK[r.status] || (r.status >= 500 ? AWAY : `请求失败（${r.status}）`), r.status)
  }
  async function call<T>(method: string, path: string, body?: unknown, open = false, patience?: number): Promise<T> {
    const r = await ask(method, path, body, open, patience)
    if (r.status === 204) return undefined as T
    const reply = await r.json().catch(() => undefined) as T | undefined
    if (reply === undefined) throw new Refused('该地址不是智慧大棚服务器，请检查')
    return reply
  }

  return {
    get: <T>(path: string) => call<T>('GET', path),
    post: <T = void>(path: string, body: unknown = {}, patience?: number) => call<T>('POST', path, body, false, patience),
    drop: (path: string, patience?: number) => call<void>('DELETE', path, undefined, false, patience),
    /** 文本内容，例如导出的表格，超时时间较长 */
    text: async (path: string) => (await ask('GET', path, undefined, false, 60_000)).text(),

    /** 检查服务器是否可用 */
    health: () => call<Health>('GET', '/api/health', undefined, true, 6_000),
    /** 尚未创建账号时为 true */
    fresh: async () => (await call<{ needed: boolean }>('GET', '/api/setup', undefined, true)).needed,
    /** first：创建首个账号，否则为登录 */
    login: (name: string, password: string, first: boolean) => call<Login>('POST', first ? '/api/setup' : '/api/login', { name, password }, true),
  }
}

/** 将 APP 中输入的服务器地址补全为 http://主机:端口，无法解析时返回 null */
export function tidyAddress(text: string): string | null {
  const s = text.trim()
  if (!s) return null
  try {
    const u = new URL(/^https?:\/\//i.test(s) ? s : `http://${s}`), typed = s.replace(/^https?:\/\//i, '').split(/[/:]/)[0]
    return /^[\d.]+$/.test(typed) && typed !== u.hostname ? null : u.origin             // 浏览器会把 192.168.1 解析为 192.168.0.1
  } catch {
    return null
  }
}
