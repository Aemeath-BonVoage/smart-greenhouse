/** APP 在线更新：签名校验、下载、切换、失败恢复与安装包更新。原生接口使用测试替身，文件保存在内存中 */
import { createHash, generateKeyPairSync, sign as signWith, webcrypto } from 'node:crypto'
import { gzipSync } from 'node:zlib'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { version } from '../package.json'
import { newer } from '../src/lib/version'
import { fakeBrowser } from './browser'
import { film } from './film'

const ROOT = '/data/user/0/io.github.greenhouse/files', SERVER = 'http://192.168.1.10:8080', GITHUB = 'https://github.com/Aemeath-BonVoage/smart-greenhouse/releases/latest/download'
const NEXT = '9.1.0', files = { 'index.html': '<!doctype html>新版本', 'assets/index-a1.js': `const x = "🍅${'长'.repeat(700_000)}"` }

const phone = vi.hoisted(() => ({
  web: new Map<string, { status: number; data: unknown }>(), disk: new Map<string, string>(), build: 2, base: 'public', kept: '', started: [] as string[], installed: [] as string[],
  apk: '', failed: false, full: false, resume: () => {},         // apk：缓存目录中安装包的校验和；failed：原生部分已恢复原版本；full：存储空间已满
}))
vi.mock('@capacitor/app', () => ({ App: { getInfo: async () => ({ build: String(phone.build) }), addListener: async (_: string, on: () => void) => { phone.resume = on } } }))
vi.mock('@capacitor/core', () => ({
  CapacitorHttp: { get: vi.fn(async ({ url }: { url: string }) => { const r = phone.web.get(url); if (!r) throw new Error('timeout'); return r }) },
  WebView: { getServerBasePath: async () => ({ path: phone.base }), persistServerBasePath: async () => { phone.kept = phone.base } },
  registerPlugin: () => ({
    start: async ({ path }: { path: string }) => {
      if (!phone.disk.has(`${path.slice(ROOT.length + 1)}/index.html`)) throw new Error('更新文件不存在')
      const ok = !phone.failed
      phone.failed = false
      if (ok) phone.started.push(path)
      return { ok }
    },
    install: async ({ file, sha256 }: { file: string; sha256: string }) => {
      if (phone.apk === sha256) phone.installed.push(file)
      return { ok: phone.apk === sha256 }
    },
  }),
}))
vi.mock('@capacitor/filesystem', () => ({
  Directory: { Data: 'DATA', Cache: 'CACHE' }, Encoding: { UTF8: 'utf8' },
  Filesystem: {
    writeFile: async ({ path, data }: { path: string; data: string }) => { if (phone.full) throw new Error('ENOSPC'); phone.disk.set(path, data) },
    appendFile: async ({ path, data }: { path: string; data: string }) => { phone.disk.set(path, phone.disk.get(path) + Buffer.from(data, 'utf8').toString('utf8')) },
    getUri: async ({ path }: { path: string }) => ({ uri: `file://${ROOT}/${path}` }),
    readFile: async ({ path }: { path: string }) => { if (!phone.disk.has(path)) throw new Error('文件不存在'); return { data: phone.disk.get(path)! } },
    readdir: async () => ({ files: [...new Set([...phone.disk.keys()].filter(k => k.startsWith('web/')).map(k => k.split('/')[1]))].map(name => ({ name })) }),
    rmdir: async ({ path }: { path: string }) => { for (const k of phone.disk.keys()) if (k.startsWith(`${path}/`)) phone.disk.delete(k) },
    addListener: async () => ({ remove() {} }), downloadFile: vi.fn(async ({ url }: { url: string }) => { if (!phone.web.has(url)) throw new Error('404'); phone.apk = phone.web.get(url)!.data as string }),
  },
}))

const { publicKey, privateKey } = generateKeyPairSync('rsa', { modulusLength: 2048 }), other = generateKeyPairSync('rsa', { modulusLength: 2048 }).privateKey
/** 在 at 处发布一个版本 */
function publish(at: string, to = NEXT, { shell = 2, key = privateKey, spoil = false } = {}) {
  const pack = gzipSync(JSON.stringify(files)), info = { version: to, shell, notes: ['新功能'], size: pack.length, sha256: createHash('sha256').update(pack).digest('hex'), apk: 5000, apkSha256: `安装包 ${to}` }
  const data = JSON.stringify(info), sent = Buffer.from(pack)
  if (spoil) sent[sent.length >> 1] ^= 1
  phone.web.set(`${at}/update.json`, { status: 200, data: { data, sign: signWith('sha256', Buffer.from(data), key).toString('base64') } })
  phone.web.set(`${at}/update.gz`, { status: 200, data: sent.toString('base64').replace(/.{76}/g, '$&\n') })           // 原生接口返回的 base64 带换行
  phone.web.set(`${at}/smart-greenhouse.apk`, { status: 200, data: info.apkSha256 })
}
/** 更新进度 */
const note = () => JSON.parse(phone.disk.get('update.json') ?? 'null') as { next: string; tries: number; bad: string; auto: boolean } | null
/** 重新启动 APP 或重新加载页面 */
async function launch() {
  vi.resetModules()
  setActivePinia(createPinia())
  const m = await import('../src/lib/update'), { toast } = await import('../src/lib/toast'), app = await import('../src/lib/app')
  return { ...m, toast, fresh: app.fresh }
}

let box: ReturnType<typeof fakeBrowser>
beforeEach(() => {
  box = fakeBrowser()
  vi.stubGlobal('crypto', webcrypto)
  vi.stubEnv('VITE_UPDATE_KEY', publicKey.export({ type: 'spki', format: 'der' }).toString('base64'))
  Object.assign(phone, { web: new Map(), disk: new Map(), build: 2, base: 'public', kept: '', started: [], installed: [], apk: '', failed: false, full: false })
  box.local.setItem('gh-server', SERVER)
})
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); vi.unstubAllEnvs() })

test('版本号比较', () => {
  expect([newer('1.2.0', '1.1.9'), newer('1.10.0', '1.9.0'), newer('2.0', '1.9.9'), newer('1.1.0', '1.1.0'), newer('1.1.0', '1.1'), newer('1.0.9', '1.1.0')]).toEqual([true, true, true, false, false, false])
})

test('下载后于下次启动时切换，确认可用后保留，并清理旧文件', async () => {
  publish(SERVER)
  phone.disk.set('web/1.0.5/index.html', '更早的版本')
  let app = await launch()
  expect(await app.boot()).toBe(false)
  await app.check(false)
  expect([app.update.step, app.update.to, app.fresh.value, app.toast.value?.act?.text]).toEqual(['ready', NEXT, NEXT, '立即更新'])
  for (const [name, text] of Object.entries(files)) expect(phone.disk.get(`web/${NEXT}/${name}`)).toBe(text)

  app = await launch()
  expect(await app.boot()).toBe(true)
  expect(phone.started).toEqual([`${ROOT}/web/${NEXT}`])

  // 新版本启动成功
  phone.base = `${ROOT}/web/${NEXT}`
  phone.disk.set('update.json', JSON.stringify({ next: version, tries: 1, bad: '', auto: true }))
  app = await launch()
  expect(await app.boot()).toBe(false)
  await app.settled()
  expect([phone.kept, note()!.next, app.toast.value?.text]).toEqual([phone.base, '', `已更新至 ${version}`])
  expect([...phone.disk.keys()].filter(k => k.includes('1.0.5'))).toEqual([])
})

test('新版本未能显示、已恢复原版本时，给出提示，不再尝试', async () => {
  publish(SERVER)
  await (await launch()).check(false)
  expect(await (await launch()).boot()).toBe(true)
  phone.failed = true
  const app = await launch()
  expect(await app.boot()).toBe(false)
  await app.settled()
  expect(app.toast.value).toMatchObject({ text: `新版本 ${NEXT} 无法正常显示，已恢复原版本`, bad: true })
  expect(await (await launch()).boot()).toBe(false)
  expect([phone.started.length, note()!.bad]).toEqual([1, NEXT])
})

test('新版本三次启动均未完成时放弃，自动检查不再提示，手动检查时可再次下载', async () => {
  publish(SERVER)
  let app = await launch()
  await app.check(false)
  for (const expected of [true, true, true, false]) {
    app = await launch()
    expect(await app.boot()).toBe(expected)
  }
  await app.settled()
  expect([...phone.disk.keys()]).toEqual(['update.json'])
  await app.check(false)
  expect([app.update.step, app.toast.value?.act]).toEqual(['idle', undefined])
  await app.check(true)
  expect(app.update.step).toBe('ready')
})

test('已下载的文件缺失时重新下载', async () => {
  publish(SERVER)
  await (await launch()).check(false)
  phone.disk.delete(`web/${NEXT}/index.html`)
  const app = await launch()
  expect(await app.boot()).toBe(false)
  await app.check(false)
  expect([app.update.step, note()]).toEqual(['ready', { next: NEXT, tries: 0, bad: '', auto: true }])
  expect(await (await launch()).boot()).toBe(true)
})

test('关闭自动更新后，已下载的版本由用户确认后切换', async () => {
  publish(SERVER)
  let app = await launch()
  await app.check(false)
  app.setAuto(false)
  await vi.waitFor(() => expect(note()!.auto).toBe(false))
  app = await launch()
  expect(await app.boot()).toBe(false)
  await app.settled()
  expect([app.update.step, app.update.to, app.fresh.value]).toEqual(['ready', NEXT, NEXT])
  await app.apply()
  expect(phone.started.length).toBe(1)
  expect(await (await launch()).boot()).toBe(true)               // 切换未完成时，下次启动继续
})

test('存储空间已满时不切换，界面正常打开', async () => {
  publish(SERVER)
  await (await launch()).check(false)
  phone.full = true
  const app = await launch()
  expect(await app.boot()).toBe(false)
  await app.settled()
  expect(phone.started).toEqual([])
})

test('签名无效或文件损坏时拒绝更新', async () => {
  publish(SERVER, NEXT, { key: other })
  let app = await launch()
  await app.check(true)
  expect([app.update.step, app.update.why]).toEqual(['bad', '无法连接更新服务器'])             // 服务器的文件无效，且无法访问 GitHub
  box.local.removeItem('gh-server')
  publish(GITHUB, NEXT, { key: other })
  app = await launch()
  await app.check(true)
  expect([app.update.step, app.update.why]).toEqual(['bad', '更新文件的签名无效'])
  publish(GITHUB, NEXT, { spoil: true })
  app = await launch()
  await app.check(true)
  expect([app.update.step, app.update.why]).toEqual(['bad', '更新文件不完整，请重试'])
  expect([phone.disk.size, note()]).toEqual([0, null])
})

test('使用所连接的服务器，服务器未提供或处于演示模式时使用 GitHub，服务器无法连接时不更新', async () => {
  publish(GITHUB)
  let app = await launch()
  await app.check(true)
  expect([app.update.step, app.update.why]).toEqual(['bad', '无法连接更新服务器'])
  publish(SERVER, version)
  app = await launch()
  await app.check(true)
  expect(app.update.step).toBe('latest')
  const { useHouse } = await import('../src/stores/house'), { DemoSource } = await import('../src/data/demo'), { Recording } = await import('../src/data/replay')
  useHouse().start(new DemoSource(new Recording(film())))
  await app.check(true)
  expect([app.update.step, app.update.to]).toEqual(['ready', NEXT])
  useHouse().close()

  phone.disk.clear()
  phone.web.set(`${SERVER}/update.json`, { status: 404, data: '' })
  app = await launch()
  await app.check(true)
  expect([app.update.step, app.update.to]).toEqual(['ready', NEXT])
})

test('原生部分有变化时下载安装包，由系统安装', async () => {
  publish(SERVER, NEXT, { shell: 3 })
  const app = await launch()
  await app.check(false)
  expect([app.update.step, app.toast.value?.act?.text, phone.disk.size]).toEqual(['apk', '下载并安装', 0])
  const { Filesystem } = await import('@capacitor/filesystem'), download = vi.mocked(Filesystem.downloadFile)
  download.mockClear()
  await Promise.all([app.install(), app.install()])              // 下载期间重复点击不起作用
  await app.install()                                            // 已下载时直接安装
  expect([app.update.step, phone.installed.length, download.mock.calls.length]).toEqual(['apk', 2, 1])
})

test('安装包的内容与签名中的校验和不符时不安装', async () => {
  publish(SERVER, NEXT, { shell: 3 })
  phone.web.set(`${SERVER}/smart-greenhouse.apk`, { status: 200, data: '另一个安装包' })
  const app = await launch()
  await app.check(true)
  await app.install()
  expect([app.update.step, app.update.why, phone.installed]).toEqual(['bad', '安装包不完整，请重试', []])
})

test('自动检查：连接服务器后进行，10 分钟内不重复；关闭后仅手动检查；失败时不提示', async () => {
  vi.useFakeTimers()
  let app = await launch()
  const { CapacitorHttp } = await import('@capacitor/core'), get = vi.mocked(CapacitorHttp.get)
  get.mockClear()
  await app.settled()
  await vi.advanceTimersByTimeAsync(8000)
  expect([get.mock.calls.length, app.update.step, app.toast.value]).toEqual([1, 'bad', null])
  phone.resume()
  await vi.advanceTimersByTimeAsync(5 * 60_000)
  expect(get).toHaveBeenCalledTimes(1)
  await vi.advanceTimersByTimeAsync(6 * 60_000)
  phone.resume()
  await vi.advanceTimersByTimeAsync(0)
  expect(get).toHaveBeenCalledTimes(2)

  app.setAuto(false)
  await vi.waitFor(() => expect(note()!.auto).toBe(false))
  app = await launch()
  get.mockClear()
  await app.boot()
  await app.settled()
  await vi.advanceTimersByTimeAsync(60_000)
  expect([get.mock.calls.length, app.update.auto]).toEqual([0, false])
})
