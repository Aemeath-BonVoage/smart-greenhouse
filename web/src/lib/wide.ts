/** 是否为宽屏（可并列两栏），手机端一次显示一栏 */
import { nextTick, ref, watch } from 'vue'

const mq = matchMedia('(min-width: 960px)')
export const wide = ref(mq.matches)
mq.addEventListener('change', e => { wide.value = e.matches })

/** 手机端由列表进入详情时从顶部显示，返回时恢复原滚动位置 */
export function useSpot(deep: () => boolean) {
  let spot = 0
  watch(deep, async on => {
    const main = document.querySelector('main')
    if (!main || wide.value) return
    if (on) spot = main.scrollTop
    await nextTick()
    main.scrollTo(0, on ? 0 : spot)
  })
}
