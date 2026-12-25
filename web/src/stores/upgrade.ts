/** 固件升级进度，离开页面后继续跟踪 */
import { defineStore } from 'pinia'
import { computed, ref, watch } from 'vue'
import { useHouse } from './house'

/** 依次为：下发、下载、重启、试运行、成功、失败 */
export type Stage = 'send' | 'load' | 'boot' | 'trial' | 'ok' | 'bad'
const QUIET = 6 * 60_000                                         // 控制器各阶段最长 5 分钟，客户端略长
const RUNNING = '正在升级，请稍后重试'                           // 升级已由其他设备或刷新前的页面发起，继续跟踪

export const useUpgrade = defineStore('upgrade', () => {
  const house = useHouse()
  const to = ref(''), stage = ref<Stage | null>(null), why = ref('')
  const busy = computed(() => stage.value !== null && stage.value !== 'ok' && stage.value !== 'bad')
  /** 已开始且尚未成功。因超时判为失败后，之后收到的版本与事件仍可更正结果 */
  const open = () => stage.value !== null && stage.value !== 'ok'
  let since = 0, begin = 0, turn = 0, timer: ReturnType<typeof setTimeout> | undefined       // since、begin：开始升级时最新事件的编号与大棚的时间

  function step(s: Stage | null, text: string | null = '') {
    clearTimeout(timer)
    stage.value = s
    why.value = text ?? ''
    if (busy.value) timer = setTimeout(quiet, QUIET)
  }
  /** 长时间无进展。与服务器的连接中断时无法判断，待恢复后再判定 */
  function quiet() {
    if (house.film || house.link.up) step('bad', '控制器 6 分钟无响应，请检查供电与网络')
    else timer = setTimeout(quiet, 30_000)
  }
  function start(version: string) {
    to.value = version
    since = house.events.list[0]?.n ?? 0
    begin = house.now ?? 0
    step('send')
    const mine = ++turn
    return house.send({ type: 'update' }, p => {
      if (mine !== turn || (stage.value !== 'send' && stage.value !== 'bad')) return
      if (p.step === 'ok' || p.why === RUNNING) step('load')
      else if (p.step === 'failed' || p.step === 'late') step('bad', p.why ?? '控制器响应超时')
    })
  }

  watch(() => house.source, () => step(null))
  watch(() => house.id, () => step(null))
  watch(() => house.online.esp32, on => { if (!on && stage.value === 'load') step('boot') })
  watch(() => house.info?.version, v => { if (open() && v === to.value) step('trial') })
  // 试运行通过或版本回滚时，控制器均会上报事件。下载期间断电或异常复位的，只有重启事件，仍运行原版本；
  // 断网期间的重启事件可能在升级开始后才补传，按时间排除
  watch(() => house.events.list, list => {
    if (!open()) return
    const news = list.filter(x => x.n > since), e = news.find(x => x.type === 'update'), b = news.find(x => x.type === 'boot' && x.t >= begin)
    if (e?.type === 'update') step(e.ok ? 'ok' : 'bad', e.why)
    else if (b?.type === 'boot' && b.reason !== 'update' && b.reason !== 'rollback' && (stage.value === 'load' || stage.value === 'boot')) step('bad', '控制器在升级过程中重启，仍使用原版本')
  })
  return { to, stage, why, busy, start }
})
