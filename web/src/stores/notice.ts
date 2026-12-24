/** 报警提醒：应用在前台时显示横幅，在后台时发送系统通知 */
import { defineStore } from 'pinia'
import { ref, watch } from 'vue'
import { alarmDetail, alarmTitle } from '../lib/alarms'
import { allowed, askNotify, canNotify, notify, stillAllowed } from '../lib/notify'
import type { Alarm } from '../types'
import { useHouse } from './house'

const SYSTEM = 'gh-notify', SOUND = 'gh-sound'
const STAY = 8000                                                // 横幅显示时长 ms

/** 提示音，由 Web Audio 合成 */
function beep() {
  const a = new AudioContext(), out = a.createGain()
  out.connect(a.destination)
  ;[0, 0.22].forEach((at, i) => {
    const o = a.createOscillator(), t = a.currentTime + at
    o.frequency.value = i ? 660 : 880
    out.gain.setValueAtTime(0.0001, t)
    out.gain.exponentialRampToValueAtTime(0.18, t + 0.02)
    out.gain.exponentialRampToValueAtTime(0.0001, t + 0.18)
    o.connect(out)
    o.start(t)
    o.stop(t + 0.2)
  })
  setTimeout(() => a.close(), 800)
}

export const useNotice = defineStore('notice', () => {
  const house = useHouse()
  const shown = ref<Alarm | null>(null)
  const can = canNotify()
  const system = ref(allowed() && localStorage.getItem(SYSTEM) === '1')
  const sound = ref(localStorage.getItem(SOUND) === '1')
  const refused = ref(false)                                     // 浏览器或系统未授予通知权限
  if (system.value) stillAllowed().then(ok => { system.value = ok })                        // 权限可能已在系统设置中关闭

  let timer: ReturnType<typeof setTimeout> | undefined
  const close = () => { shown.value = null }
  watch(() => house.source, close)
  watch(() => house.rang, a => {
    if (!a || (house.film && a.t < (house.now ?? 0) - 3)) return // 录像向后跳转时，忽略跳过的报警
    clearTimeout(timer)
    shown.value = a
    timer = setTimeout(close, STAY)
    if (sound.value) beep()
    if (system.value && document.hidden) notify(title(a), alarmDetail(a), a.id)
  })
  /** 其他大棚的报警附加大棚名称 */
  const title = (a: Alarm) => {
    const other = a.house !== house.id && house.houses?.find(h => h.id === a.house)
    return other ? `${other.name}，${alarmTitle(a, z => `${z} 区`)}` : alarmTitle(a, house.name)
  }

  async function setSystem(on: boolean) {
    refused.value = on && !(await askNotify())
    system.value = on && !refused.value
    localStorage.setItem(SYSTEM, system.value ? '1' : '0')
  }
  function setSound(on: boolean) {
    localStorage.setItem(SOUND, on ? '1' : '0')
    sound.value = on
    if (on) beep()
  }
  return { shown, title, close, can, system, sound, refused, setSystem, setSound }
})
