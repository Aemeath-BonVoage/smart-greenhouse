/** 固件升级进度，离开页面后继续跟踪 */
import { defineStore } from 'pinia'
import { computed, ref, watch } from 'vue'
import { useHouse } from './house'

/** 依次为：下发、下载、重启、试运行、成功、失败 */
export type Stage = 'send' | 'load' | 'boot' | 'trial' | 'ok' | 'bad'
const QUIET = 6 * 60_000                                         // 控制器各阶段最长 5 分钟，客户端略长

export const useUpgrade = defineStore('upgrade', () => {
  const house = useHouse()
  const to = ref(''), stage = ref<Stage | null>(null), why = ref('')
  const busy = computed(() => stage.value !== null && stage.value !== 'ok' && stage.value !== 'bad')
  let since = 0, timer: ReturnType<typeof setTimeout> | undefined

  function step(s: Stage | null, text: string | null = '') {
    clearTimeout(timer)
    stage.value = s
    why.value = text ?? ''
    if (busy.value) timer = setTimeout(() => step('bad', '控制器 6 分钟无响应，请检查供电与网络'), QUIET)
  }
  function start(version: string) {
    to.value = version
    since = house.events.list[0]?.n ?? 0
    step('send')
    return house.send({ type: 'update' }, p => {
      if (stage.value !== 'send') return
      if (p.step === 'ok') step('load')
      else if (p.step === 'failed' || p.step === 'late') step('bad', p.why ?? '控制器响应超时')
    })
  }

  watch(() => house.source, () => step(null))
  watch(() => house.id, () => step(null))
  watch(() => house.online.esp32, on => { if (!on && stage.value === 'load') step('boot') })
  watch(() => house.info?.version, v => { if (busy.value && v === to.value) step('trial') })
  // 试运行通过或版本回滚时，控制器均会上报事件
  watch(() => house.events.list, list => {
    const e = busy.value ? list.find(x => x.n > since && x.type === 'update') : undefined
    if (e?.type === 'update') step(e.ok ? 'ok' : 'bad', e.why)
  })
  return { to, stage, why, busy, start }
})
