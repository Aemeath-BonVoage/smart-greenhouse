/** 总览场景的状态：视角与明暗 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { Act } from '../types'
import { useHouse } from './house'

const FLAT = 'gh-flat'

export const useStage = defineStore('stage', () => {
  const house = useHouse()
  const view = ref<'all' | 'zone' | 'car' | null>('all')         // null 表示用户手动旋转后的自由视角
  const dark = ref(false)                                        // 天色较深，场景上的文字使用白色
  const flat = ref(localStorage.getItem(FLAT) === '1')           // 使用平面图代替三维场景：用户选择或三维不可用
  function setFlat(on: boolean) {
    flat.value = on
    localStorage.setItem(FLAT, on ? '1' : '0')
  }

  /** 跳转到录像中的事件：从发生前开始，半速播放，镜头对准对应分区 */
  function visit(a: Act) {
    house.zone = a.zone
    view.value = 'zone'
    house.sim({ type: 'speed', value: 0.5 })
    house.film!.seek(a.from - 1.5)
  }
  return { view, dark, flat, setFlat, visit }
})
