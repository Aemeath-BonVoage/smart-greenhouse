/** 下发指令并给出执行状态的文字说明 */
import { computed, ref } from 'vue'
import type { Progress } from '../data/outbox'
import { useHouse } from '../stores/house'
import type { Command } from '../types'

export function useCommand() {
  const house = useHouse(), progress = ref<Progress | null>(null), type = ref<Command['type']>()
  let fade: ReturnType<typeof setTimeout> | undefined

  /** 获得结果后返回，成功时为 true */
  async function run(c: Command): Promise<boolean> {
    clearTimeout(fade)
    type.value = c.type
    await house.send(c, p => { progress.value = p })
    const ok = progress.value?.step === 'ok'
    if (ok) fade = setTimeout(() => { progress.value = null }, 6000)      // 成功提示显示一段时间后关闭
    return ok
  }
  const busy = computed(() => progress.value?.step === 'sending' || progress.value?.step === 'waiting')
  const bad = computed(() => progress.value?.step === 'failed' || progress.value?.step === 'late')
  const text = computed(() => {
    const p = progress.value
    switch (p?.step) {
      case 'sending': return '正在发送'
      case 'waiting': return '等待控制器响应'
      case 'ok': return p.why ?? (type.value === 'car' ? '指令已接收，小车将依次前往校准' : '已执行')
      case 'failed': return `执行失败：${p.why ?? '未返回原因'}`
      case 'late': return '控制器响应超时，执行结果未知'
      default: return ''
    }
  })
  const clear = () => { progress.value = null }
  return { run, busy, bad, text, clear }
}
