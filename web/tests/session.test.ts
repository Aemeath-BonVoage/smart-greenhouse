/** 登录状态：演示模式与正式登录互不影响 */
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { ask, question } from '../src/lib/ask'
import { useHouse } from '../src/stores/house'
import { useSession } from '../src/stores/session'
import { fakeBrowser } from './browser'
import { film } from './film'

let box: ReturnType<typeof fakeBrowser>, asked: string[]
beforeEach(() => {
  box = fakeBrowser()
  asked = []
  setActivePinia(createPinia())
  vi.stubGlobal('WebSocket', class { close() {} send() {} })
  vi.stubGlobal('fetch', async (url: string, o: { method: string; headers: Record<string, string> }) => {
    asked.push(`${o?.method ?? 'GET'} ${url} ${o?.headers?.Authorization ?? ''}`.trim())
    if (url.endsWith('demo.json')) return { ok: true, json: async () => film() }
    return { ok: false, status: 503, json: async () => null }
  })
})
afterEach(() => { useHouse().close(); vi.unstubAllGlobals() })

test('退出演示时，保留同一浏览器中其他标签页的登录与缓存', async () => {
  box.local.setItem('gh-token', '甲')
  box.local.setItem('gh-houses', '[]')
  box.session.setItem('gh-demo', '1')
  const session = useSession()
  await session.resume()
  expect([session.inside, session.name]).toEqual([true, '演示账号'])
  session.leave()
  expect([session.inside, box.local.getItem('gh-token'), box.local.getItem('gh-houses'), box.session.getItem('gh-demo')]).toEqual([false, '甲', '[]', null])
  expect(asked.some(a => a.includes('logout'))).toBe(false)
})

test('退出登录时仅清除本标签页的令牌；等待确认的对话框随之关闭', async () => {
  box.local.setItem('gh-token', '甲')
  box.session.setItem('gh-token', '乙')
  const session = useSession()
  await session.resume()
  const sure = ask({ title: '', text: '', yes: '' })
  session.leave()
  expect([await sure, question.value]).toEqual([false, null])
  expect([box.local.getItem('gh-token'), box.session.getItem('gh-token'), session.inside]).toEqual(['甲', null, false])
  expect(asked).toContain('POST /api/logout Bearer 乙')
})
