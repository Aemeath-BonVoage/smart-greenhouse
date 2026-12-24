/** 系统通知：网页端使用浏览器接口，APP 使用系统接口 */
import { inApp } from './app'

const phone = () => import('./phone')
export const canNotify = () => inApp() || 'Notification' in globalThis
/** 是否允许通知。APP 中需异步查询，先按允许处理，再由 stillAllowed 核实 */
export const allowed = () => inApp() || (canNotify() && Notification.permission === 'granted')
export const stillAllowed = async () => (inApp() ? (await phone()).mayNotify() : allowed())
export const askNotify = async () => (inApp() ? (await phone()).askNotify() : canNotify() && (await Notification.requestPermission()) === 'granted')

/** id 为报警编号，点击后打开对应详情 */
export async function notify(title: string, text: string, id: number): Promise<void> {
  const to = `/messages/alarms/${id}`
  if (inApp()) return (await phone()).notify(title, text, id, to)
  new Notification(title, { body: text, tag: `alarm-${id}`, icon: `${import.meta.env.BASE_URL}icon.svg` }).onclick = () => {
    window.focus()
    location.hash = `#${to}`
  }
}
