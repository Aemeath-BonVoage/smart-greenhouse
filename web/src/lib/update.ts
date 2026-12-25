/**
 * APP 在线更新，网页端不加载本文件。
 * 界面与功能的更新只下载网页文件，校验后切换；原生部分有变化时下载安装包，由系统安装。
 * 更新文件由 web/apk.py 生成并签名：update.json 为版本信息，update.gz 为全部网页文件，smart-greenhouse.apk 为安装包
 */
import { App } from '@capacitor/app'
import { CapacitorHttp, type PluginListenerHandle, registerPlugin, WebView } from '@capacitor/core'
import { Directory, Encoding, Filesystem } from '@capacitor/filesystem'
import { reactive, watch } from 'vue'
import { repository, version } from '../../package.json'
import { useHouse } from '../stores/house'
import { useSession } from '../stores/session'
import { fresh } from './app'
import { pieces } from './path'
import { say } from './toast'

/** 自定义原生插件，见 android 目录的 UpdatePlugin.java。ok 为假时分别表示：新版本未能显示，已恢复原版本；安装包不存在或校验和不符 */
const native = registerPlugin<{
  start(o: { path: string }): Promise<{ ok: boolean }>
  install(o: { file: string; sha256: string }): Promise<{ ok: boolean }>
}>('Update')

const RELEASE = `https://github.com/${repository.replace('github:', '')}/releases/latest/download`
const HOME = 'web', APK = 'smart-greenhouse.apk'                 // 网页文件保存于应用数据目录的 web/版本号，安装包保存于缓存目录
const NOTE = { path: 'update.json', directory: Directory.Data, encoding: Encoding.UTF8 }
const TRIES = 3
const PAUSE = 10 * 60_000                                        // 自动检查的最短间隔

/** shell：所需的原生部分版本，即安装包的 versionCode。size、sha256 为更新包的字节数与校验和，apk、apkSha256 为安装包的 */
interface Release { version: string; shell: number; notes: string[]; size: number; sha256: string; apk: number; apkSha256: string }
/** 更新进度与设置。next：已下载、等待切换的版本；tries：已尝试切换的次数；bad：无法正常显示、不再使用的版本；auto：是否自动更新 */
interface Note { next: string; tries: number; bad: string; auto: boolean }
/** 依次为：未检查、正在检查、已是最新、正在下载、等待切换、等待安装、失败 */
export type Step = 'idle' | 'look' | 'latest' | 'load' | 'ready' | 'apk' | 'bad'

export const update = reactive({ step: 'idle' as Step, to: '', notes: [] as string[], part: 0, why: '', auto: true })
let found: { at: string; info: Release } | undefined, last = -PAUSE
let failed = ''                                                  // 本次启动时未能正常显示的新版本

/** a 是否比 b 新 */
export function newer(a: string, b: string) {
  const [x, y] = [a, b].map(v => v.split('.').map(Number))
  for (let i = 0; i < 3; i++) if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) > (y[i] || 0)
  return false
}
/** 保存于文件：localStorage 延迟数秒至一分钟才写入磁盘，新版本启动后随即崩溃时，已尝试的次数会丢失 */
const recall = () => Filesystem.readFile(NOTE).then(r => JSON.parse(r.data as string) as Note).catch((): Note => ({ next: '', tries: 0, bad: '', auto: true }))
const save = (n: Partial<Note>) => recall().then(old => Filesystem.writeFile({ ...NOTE, data: JSON.stringify({ ...old, ...n }) }))
/** 存储空间不足等原因导致写入失败时，不影响使用 */
const trySave = (n: Partial<Note>) => save(n).catch(() => {})
const bytes = (base64: string) => Uint8Array.from(atob(base64), c => c.charCodeAt(0))
const folder = (v: string) => ({ path: `${HOME}/${v}`, directory: Directory.Data })

// ---- 启动 ----
/** 创建界面之前调用。存在已下载的新版本时切换并返回 true，当前页面随即被替换。关闭自动更新后，仅继续用户已确认的切换 */
export async function boot() {
  const n = await recall()
  update.auto = n.auto
  if (!n.next || !newer(n.next, version) || !n.tries && !n.auto) return false
  let bad = n.tries >= TRIES                                     // 多次切换均未完成，可能是新版本启动后随即退出
  try {
    if (!bad && await turn(n.next, n.tries + 1)) return true
    bad = true
  } catch { /* 文件缺失，重新下载 */ }
  if (bad) failed = n.next
  await trySave({ next: '', tries: 0, bad: bad ? n.next : n.bad })
  return false
}

async function turn(next: string, tries: number) {
  await save({ next, tries })
  const { uri } = await Filesystem.getUri(folder(next))
  return (await native.start({ path: decodeURIComponent(new URL(uri).pathname) })).ok
}

/** 首帧绘制后调用：确认当前版本可用，清理旧文件，并开始自动检查 */
export async function settled() {
  const n = await recall(), house = useHouse()
  if (n.next === version) {
    await WebView.persistServerBasePath()                        // 此后启动时直接使用该版本
    say(`已更新至 ${version}`)
  }
  if (n.next && !newer(n.next, version)) await trySave({ next: '', tries: 0 })
  else if (n.next) {                                             // 已下载，尚未切换
    Object.assign(update, { step: 'ready', to: n.next })
    fresh.value = n.next
  }
  if (failed) say(`新版本 ${failed} 无法正常显示，已恢复原版本`, true)
  await sweep().catch(() => {})
  watch(() => house.link.up, up => { if (up) auto() }, { immediate: true })
  App.addListener('resume', auto)
  setTimeout(auto, 8000)                                         // 未登录或处于演示模式时同样检查
}

/** 删除不再使用的版本 */
async function sweep() {
  const { path } = await WebView.getServerBasePath(), keep = [path.split('/').pop(), (await recall()).next]
  const { files } = await Filesystem.readdir(folder(''))
  for (const f of files) if (!keep.includes(f.name)) await Filesystem.rmdir({ ...folder(f.name), recursive: true })
}

// ---- 检查与下载 ----
export function setAuto(on: boolean) {
  update.auto = on
  void trySave({ auto: on })
  if (on) auto()
}
function auto() {
  if (update.auto && update.step !== 'ready' && update.step !== 'apk' && Date.now() - last >= PAUSE) void check(false)
}

class Offline extends Error {}
const SLOW = { connectTimeout: 8000, readTimeout: 20_000 }
async function get(url: string, responseType: 'json' | 'blob') {
  const r = await CapacitorHttp.get({ url, responseType, ...SLOW }).catch(() => { throw new Offline('无法连接更新服务器') })
  if (r.status !== 200) throw new Error('未找到更新文件')
  return r.data as unknown
}

/** 读取版本信息并验证签名。签名与安装包使用同一密钥，公钥在打包时写入 */
async function read(at: string) {
  const { data, sign } = await get(`${at}/update.json`, 'json') as { data: string; sign: string }, way = { name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256' }
  const key = await crypto.subtle.importKey('spki', bytes(import.meta.env.VITE_UPDATE_KEY), way, false, ['verify'])
  if (!await crypto.subtle.verify(way.name, key, bytes(sign), new TextEncoder().encode(data))) throw new Error('更新文件的签名无效')
  return { at, info: JSON.parse(data) as Release }
}

/** 检查更新，有新版本时下载。使用所连接的服务器，使 APP 与服务器版本一致；服务器未提供更新文件或处于演示模式时，使用 GitHub 发布页。
 *  服务器暂时无法连接时不改用 GitHub，避免 APP 的版本超前于服务器 */
export async function check(byHand: boolean) {
  if (update.step === 'look' || update.step === 'load') return
  last = Date.now()
  update.step = 'look'
  try {
    const server = useHouse().film ? '' : useSession().server
    found = await (server ? read(server).catch(e => { if (e instanceof Offline) throw e; return read(RELEASE) }) : read(RELEASE))
    const { version: to, shell, notes } = found.info, n = await recall()
    if (!newer(to, version)) return void (update.step = 'latest')
    if (!byHand && to === n.bad) return void (update.step = 'idle')
    Object.assign(update, { to, notes })
    fresh.value = to
    if (shell > Number((await App.getInfo()).build)) {
      update.step = 'apk'
      if (!byHand) say(`新版本 ${to} 已发布`, false, { text: '下载并安装', run: install })
    } else {
      if (n.next !== to) await load(found)
      update.step = 'ready'
      if (!byHand) say(`新版本 ${to} 已下载`, false, { text: '立即更新', run: apply })
    }
  } catch (e) { fail(e) }
}
function fail(e: unknown) {
  update.step = 'bad'
  update.why = e instanceof Error && /[一-龥]/.test(e.message) ? e.message : '更新文件无法使用'
}

async function load({ at, info }: { at: string; info: Release }) {
  update.step = 'load'
  update.part = 0
  const pack = bytes(await get(`${at}/update.gz`, 'blob') as string)
  const sum = [...new Uint8Array(await crypto.subtle.digest('SHA-256', pack))].map(b => b.toString(16).padStart(2, '0')).join('')
  if (sum !== info.sha256) throw new Error('更新文件不完整，请重试')
  const files = Object.entries(await new Response(new Blob([pack]).stream().pipeThrough(new DecompressionStream('gzip'))).json() as Record<string, string>)
  const all = files.reduce((n, [, text]) => n + text.length, 0)
  let done = 0
  for (const [name, text] of files) {
    const file = { ...folder(`${info.version}/${name}`), encoding: Encoding.UTF8 }
    await Filesystem.writeFile({ ...file, data: '', recursive: true })
    for (const data of pieces(text, 500_000)) {
      await Filesystem.appendFile({ ...file, data })
      update.part = (done += data.length) / all
    }
  }
  await save({ next: info.version, tries: 0, bad: '' })
}

// ---- 切换与安装 ----
/** 切换到已下载的版本，未切换时在下次启动时生效 */
export async function apply() {
  await turn(update.to, 1).then(ok => { if (!ok) throw new Error('新版本无法正常显示') }).catch(fail)
}

/** 下载安装包并打开系统安装界面。此前已下载时直接安装 */
export async function install() {
  if (update.step === 'load') return
  update.step = 'load'
  update.part = 0
  const { at, info } = found!, open = async () => (await native.install({ file: APK, sha256: info.apkSha256 })).ok
  let ear: PluginListenerHandle | undefined
  try {
    if (!await open()) {
      ear = await Filesystem.addListener('progress', p => { update.part = Math.min(1, p.bytes / info.apk) })
      await Filesystem.downloadFile({ path: APK, directory: Directory.Cache, url: `${at}/${APK}`, progress: true, ...SLOW }).catch(() => { throw new Error('下载安装包失败') })
      if (!await open()) throw new Error('安装包不完整，请重试')
    }
    update.step = 'apk'
  } catch (e) { fail(e) } finally { ear?.remove() }
}
