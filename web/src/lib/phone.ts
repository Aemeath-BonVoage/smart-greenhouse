/** APP 专用功能：安全区、返回键、系统通知、文件分享。网页端不加载本文件 */
import { App } from '@capacitor/app'
import { type PluginListenerHandle, registerPlugin } from '@capacitor/core'
import { Directory, Encoding, Filesystem } from '@capacitor/filesystem'
import { LocalNotifications } from '@capacitor/local-notifications'
import { Share } from '@capacitor/share'
import { watch } from 'vue'
import type { Router } from 'vue-router'
import { layered } from './layers'
import { above, pieces } from './path'
import { settled } from './update'

/** 自定义原生插件，见 android 目录的 ScreenPlugin.java */
const screen = registerPlugin<{
  ready(): Promise<void>
  dark(o: { on: boolean }): Promise<void>
  addListener(event: 'edges', on: (e: Edges) => void): Promise<PluginListenerHandle>
}>('Screen')
type Edges = Record<'top' | 'right' | 'bottom' | 'left', number>
const EDGES = 'gh-edges'

/** 页面挂载后调用。dark：当前画面是否为深色 */
export async function settle(router: Router, dark: () => boolean) {
  const { style } = document.documentElement
  const put = (e: Partial<Edges>) => { for (const [k, v] of Object.entries(e)) style.setProperty(`--edge-${k}`, `${v}px`) }
  put(JSON.parse(sessionStorage.getItem(EDGES) ?? '{}'))         // 原生外壳仅在尺寸变化时通知，更新后重新加载时沿用已有的值
  screen.addListener('edges', e => { put(e); sessionStorage.setItem(EDGES, JSON.stringify(e)) })
  // 返回键：依次关闭弹层、返回上级页面，位于总览时切换到后台
  App.addListener('backButton', () => {
    if (layered()) return history.back()
    const up = above(router.currentRoute.value.path)
    if (up) router.replace(up)
    else App.minimizeApp()
  })
  LocalNotifications.addListener('localNotificationActionPerformed', a => { router.push(String(a.notification.extra?.to ?? '/messages/alarms')) })
  watch(dark, on => { screen.dark({ on }) }, { immediate: true })
  await router.isReady()
  requestAnimationFrame(() => requestAnimationFrame(() => screen.ready().then(settled)))       // 首帧绘制完成后关闭启动画面
}

export const mayNotify = async () => (await LocalNotifications.checkPermissions()).display === 'granted'
export async function askNotify() {
  if ((await LocalNotifications.requestPermissions()).display !== 'granted') return false
  await LocalNotifications.createChannel({ id: 'alarm', name: '报警通知', importance: 5, visibility: 1, vibration: true })
  return true
}
/** to：点击通知后打开的页面 */
export async function notify(title: string, body: string, id: number, to: string) {
  await LocalNotifications.schedule({ notifications: [{ id, title, body, channelId: 'alarm', extra: { to } }] })
}

/** 写入缓存文件后调用系统分享。表格可能超过 20 MB，分段写入 */
export async function share(name: string, text: string) {
  const file = { path: name, directory: Directory.Cache, encoding: Encoding.UTF8 }
  await Filesystem.writeFile({ ...file, data: '' })
  for (const data of pieces(text, 500_000)) await Filesystem.appendFile({ ...file, data })
  const { uri } = await Filesystem.getUri(file)
  await Share.share({ title: name, files: [uri] }).catch(e => { if (!/cancel/i.test(String(e?.message))) throw e })      // 用户取消分享不视为错误
}
