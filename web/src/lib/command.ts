/** 下发指令并给出执行状态的文字说明 */
import { computed, onScopeDispose, ref } from 'vue'
import type { Progress } from '../data/outbox'
import { useHouse } from '../stores/house'
import type { Command } from '../types'
import { say } from './toast'
import { commandText } from './words'

export function useCommand() {
  const house = useHouse(), progress = ref<Progress | null>(null), type = ref<Command['type']>()
  let fade: ReturnType<typeof setTimeout> | undefined, turn = 0

  /** 获得结果后返回，成功时为 true。期间已下发其他指令、关闭弹窗或离开页面的，改用消息条告知结果，返回 false */
  async function run(c: Command): Promise<boolean> {
    clearTimeout(fade)
    const mine = ++turn, { source } = house
    type.value = c.type
    await house.send(c, p => {
      if (mine === turn) progress.value = p
      else if (house.source === source && p.step !== 'sending' && p.step !== 'waiting') say(`${commandText(c, house.name)}，${tell(p, c.type)}`, p.step !== 'ok')
    })
    const ok = mine === turn && progress.value?.step === 'ok'
    if (ok) fade = setTimeout(clear, 6000)                       // 成功提示显示一段时间后关闭
    return ok
  }
  function clear() {
    turn++
    progress.value = null
  }
  onScopeDispose(() => { clearTimeout(fade); clear() })
  const busy = computed(() => progress.value?.step === 'sending' || progress.value?.step === 'waiting')
  const bad = computed(() => progress.value?.step === 'failed' || progress.value?.step === 'late')
  const text = computed(() => (progress.value ? tell(progress.value, type.value) : ''))
  return { run, busy, bad, text, clear }
}

function tell(p: Progress, type?: Command['type']): string {
  switch (p.step) {
    case 'sending': return '正在发送'
    case 'waiting': return '等待控制器响应'
    case 'ok': return p.why ?? (type === 'car' ? '指令已接收，小车将依次前往校准' : '已执行')
    case 'failed': return `执行失败：${p.why ?? '未返回原因'}`
    case 'late': return `${p.why ?? '控制器响应超时'}，执行结果未知`
  }
}
