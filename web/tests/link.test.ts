/** 断线重连、令牌失效与权限 */
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { createApi, tidyAddress } from '../src/data/api'
import { openSocket } from '../src/data/socket'
import type { Link } from '../src/data/source'
import { useSession } from '../src/stores/session'
import type { Role } from '../src/types'
import { fakeBrowser } from './browser'

class FakeSocket {
  static all: FakeSocket[] = []
  static get now() { return FakeSocket.all.at(-1)! }
  sent: string[] = []
  onopen = () => {}
  onmessage = (_: { data: string }) => {}
  onclose = (_: { code: number }) => {}
  constructor(readonly url: string) { FakeSocket.all.push(this) }
  send(s: string) { this.sent.push(s) }
  close() { this.onclose({ code: 1006 }) }
  hello() { this.onopen(); this.onmessage({ data: '{"topic":"hello"}' }) }
}
const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status })

beforeEach(() => {
  vi.useFakeTimers()
  FakeSocket.all = []
  vi.stubGlobal('WebSocket', FakeSocket)
})
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })

describe('断线重连', () => {
  let links: Link[], denied: () => void, house: string
  const open = () => openSocket('ws://x/ws/state', '秘密', () => house, { message: () => {}, link: l => links.push(l), denied })
  beforeEach(() => { links = []; denied = vi.fn<() => void>(); house = '' })

  test('令牌通过首条消息发送，不出现在地址中；验证通过后视为已连接', () => {
    open()
    FakeSocket.now.onopen()
    expect(FakeSocket.now.url).not.toContain('秘密')
    expect(FakeSocket.now.sent).toEqual(['{"token":"秘密"}'])    // 尚未选定大棚时省略该字段
    expect(links.at(-1)!.up).toBe(false)
    FakeSocket.now.hello()
    expect(links.at(-1)!.up).toBe(true)
  })

  test('切换大棚时通知服务器；验证通过前不发送，由验证消息携带', () => {
    house = '1'
    const s = open()
    house = '2'
    s.enter()
    expect(FakeSocket.now.sent).toEqual([])
    FakeSocket.now.hello()
    expect(FakeSocket.now.sent).toEqual(['{"token":"秘密","house":"2"}'])
    house = '3'
    s.enter()
    expect(FakeSocket.now.sent.at(-1)).toBe('{"house":"3"}')
  })

  test('长时间未收到任何消息时，判定连接已失效并重连；旧版后端没有心跳，不作判断', () => {
    const s = open(), beat = () => FakeSocket.now.onmessage({ data: '{"topic":"beat"}' }), at = () => [FakeSocket.all.length, links.at(-1)!.up]
    FakeSocket.now.hello()
    vi.advanceTimersByTime(300_000)
    expect(at()).toEqual([1, true])                              // 1.1.1 之前的后端
    for (let i = 0; i < 10; i++) { beat(); vi.advanceTimersByTime(15_000) }
    expect(at()).toEqual([1, true])
    vi.advanceTimersByTime(25_000)
    expect(at()).toEqual([2, false])
    FakeSocket.now.hello()
    vi.setSystemTime(Date.now() + 10_000)
    s.hurry()
    expect(at()).toEqual([2, true])
    vi.setSystemTime(Date.now() + 600_000)                       // 手机休眠期间定时器不运行，返回前台时检查
    s.hurry()
    expect(at()).toEqual([3, false])
    FakeSocket.now.hello()
    s.close()
    expect(vi.getTimerCount()).toBe(0)
  })

  test('重连间隔逐次延长，最长 30 s，连接成功后重置', () => {
    open()
    const waits = Array.from({ length: 8 }, () => {
      FakeSocket.now.close()
      const ms = links.at(-1)!.retryAt! - Date.now()
      vi.advanceTimersByTime(ms)
      return ms / 1000
    })
    expect(waits).toEqual([1, 2, 4, 8, 15, 30, 30, 30])
    FakeSocket.now.hello()
    FakeSocket.now.close()
    expect(links.at(-1)!.retryAt! - Date.now()).toBe(1000)
  })

  test('连接后长时间无响应时视为连接失败', () => {
    open()
    FakeSocket.now.onopen()
    vi.advanceTimersByTime(10_000)
    expect(links.at(-1)!.retryAt).not.toBeNull()
  })

  test('令牌无效时停止重连', () => {
    open()
    FakeSocket.now.onclose({ code: 4401 })
    vi.advanceTimersByTime(60_000)
    expect(denied).toHaveBeenCalledOnce()
    expect(FakeSocket.all.length).toBe(1)
  })

  test('等待期间可立即重连；主动关闭后不再重连', () => {
    const s = open()
    FakeSocket.now.close()
    s.hurry()
    expect(FakeSocket.all.length).toBe(2)
    s.close()
    vi.advanceTimersByTime(60_000)
    expect(FakeSocket.all.length).toBe(2)
  })
})

describe('令牌与权限', () => {
  test('登录时用户名或密码错误不视为令牌失效', async () => {
    const expired = vi.fn()
    vi.stubGlobal('fetch', async () => json(401, { why: '用户名或密码错误' }))
    await expect(createApi(() => '', () => null, expired).login('甲', '12345678', false)).rejects.toThrow('用户名或密码错误')
    expect(expired).not.toHaveBeenCalled()
  })

  test('错误提示：优先使用服务器返回的原因，否则使用默认文字', async () => {
    const say = async (r: () => Response) => {
      vi.stubGlobal('fetch', async () => r())
      return createApi(() => '', () => '秘密', () => {}).get('/api/x').then(() => '', (e: Error) => e.message)
    }
    expect(await say(() => json(409, { why: '控制器离线' }))).toBe('控制器离线')
    expect(await say(() => json(403, null))).toBe('权限不足')
    expect(await say(() => new Response('错误', { status: 502 }))).toBe('无法连接服务器')
    expect(await say(() => { throw new TypeError('Failed to fetch') })).toBe('无法连接服务器')
    expect(await say(() => new Response('<html>', { status: 200 }))).toContain('不是智慧大棚服务器')
  })

  async function enter(role: Role, fetch = async (path: string) => json(path === '/api/login' ? 200 : 503, { token: '秘密', name: '甲', role })) {
    const box = fakeBrowser()
    vi.stubGlobal('fetch', fetch)
    setActivePinia(createPinia())
    const session = useSession()
    await session.login('甲', '12345678', false, true)
    return { ...box, session }
  }

  test('令牌失效时清除令牌、停止推送、返回登录页并说明原因', async () => {
    let status = 200
    const fetch = vi.fn(async (_: string, _init?: RequestInit) => json(status, status === 200 ? { token: '秘密', name: '甲', role: 'owner' } : { why: '' }))
    const { session, local } = await enter('owner', fetch)
    expect([session.inside, local['gh-token']]).toEqual([true, '秘密'])
    status = 401
    FakeSocket.now.hello()                                       // 连接后获取数据时令牌已失效
    await vi.runAllTimersAsync()
    expect(fetch.mock.lastCall![1]!.headers).toMatchObject({ Authorization: 'Bearer 秘密' })
    expect(fetch.mock.calls.every(([url]) => !url.includes('秘密'))).toBe(true)
    expect(session.inside).toBe(false)
    expect(session.notice).toContain('失效')
    expect(local['gh-token']).toBeUndefined()
    expect(FakeSocket.all.length).toBe(1)                        // 不再重连
  })

  test('访客只读，操作员不能修改设置；离线时均不可操作', async () => {
    const why = async (role: Role) => { const { session } = await enter(role); return [session.why, session.whyOwner] }
    expect(await why('viewer')).toEqual([expect.stringContaining('只读'), expect.stringContaining('管理员')])
    expect(await why('operator')).toEqual([expect.stringContaining('未连接'), expect.stringContaining('管理员')])
    expect(await why('owner')).toEqual([expect.stringContaining('未连接'), expect.stringContaining('未连接')])
    FakeSocket.now.hello()
    const session = useSession()
    expect([session.why, session.whyOwner]).toEqual(['', ''])
    expect(session.whySend).toContain('控制器离线')
  })

  test('退出登录时清除本机数据', async () => {
    const { session, local } = await enter('owner')
    Object.assign(local, { 'gh-last-1': '{}', 'gh-houses': '[]' })
    session.leave()
    expect(Object.keys(local).sort()).toEqual(['gh-name', 'gh-role'])
  })

  test('APP 服务器地址的解析', () => {
    expect(tidyAddress(' 192.168.1.10:8080/ ')).toBe('http://192.168.1.10:8080')
    expect(tidyAddress('https://a.example/api')).toBe('https://a.example')
    expect(['', 'http://', '192.168.1', '192.168.1.300'].map(tidyAddress)).toEqual([null, null, null, null])
  })
})
