/** 底部消息条，数秒后自动关闭 */
import { ref } from 'vue'

export const toast = ref<{ text: string; bad: boolean } | null>(null)
let timer: ReturnType<typeof setTimeout> | undefined

export function say(text: string, bad = false) {
  clearTimeout(timer)
  toast.value = { text, bad }
  timer = setTimeout(() => { toast.value = null }, bad ? 5000 : 3200)
}
