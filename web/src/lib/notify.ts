/** 系统通知：网页端使用浏览器接口，APP 使用系统接口 */
import type { Alarm } from '../types'
import { inApp } from './app'

const phone = () => import('./phone')
/** 浏览器仅允许 https 页面与本机地址使用系统通知，局域网 http 地址不可用 */
export const canNotify = () => inApp() || ('Notification' in globalThis && isSecureContext)
/** 是否允许通知。APP 中需异步查询，先按允许处理，再由 stillAllowed 核实 */
export const allowed = () => inApp() || (canNotify() && Notification.permission === 'granted')
export const stillAllowed = async () => (inApp() ? (await phone()).mayNotify() : allowed())
export const askNotify = async () => (inApp() ? (await phone()).askNotify() : canNotify() && (await Notification.requestPermission()) === 'granted')

/** 点击后切换至报警所属的大棚，并打开对应详情 */
export async function notify(title: string, text: string, { id, house }: Pick<Alarm, 'id' | 'house'>): Promise<void> {
  const to = `/messages/alarms/${id}?house=${encodeURIComponent(house)}`
  if (inApp()) return (await phone()).notify(title, text, id, to)
  new Notification(title, { body: text, tag: `alarm-${id}`, icon: `${import.meta.env.BASE_URL}icon.svg` }).onclick = () => {
    window.focus()
    location.hash = `#${to}`
  }
}
