/** 浏览器接口的测试替身 */
import { vi } from 'vitest'

class Box {
  [key: string]: unknown
  getItem(k: string) { return this[k] ?? null }
  setItem(k: string, v: string) { this[k] = String(v) }
  removeItem(k: string) { delete this[k] }
}

/** 返回两个存储对象，供测试预置和检查内容 */
export function fakeBrowser() {
  const local = new Box(), session = new Box(), listen = { addEventListener() {}, removeEventListener() {} }
  const all = { localStorage: local, sessionStorage: session, document: { ...listen, hidden: false }, location: { href: 'http://x/' }, ...listen }
  for (const [k, v] of Object.entries(all)) vi.stubGlobal(k, v)
  return { local, session }
}
