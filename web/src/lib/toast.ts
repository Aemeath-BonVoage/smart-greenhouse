/** 底部消息条，数秒后自动关闭 */
import { shallowRef } from 'vue'

interface Act { text: string; run(): void }
export const toast = shallowRef<{ text: string; bad: boolean; act?: Act } | null>(null)
let timer: ReturnType<typeof setTimeout> | undefined

/** act：消息条右侧的按钮，此时显示时间较长 */
export function say(text: string, bad = false, act?: Act) {
  clearTimeout(timer)
  toast.value = { text, bad, act }
  timer = setTimeout(hush, act ? 12_000 : bad ? 5000 : 3200)
}
export function hush() {
  clearTimeout(timer)
  toast.value = null
}
