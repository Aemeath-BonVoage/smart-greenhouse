import { onScopeDispose, type Ref, ref, watch } from 'vue'

/** 数值变化时以 0.2 s 过渡；系统启用“减少动态效果”时直接更新 */
export function useEased(value: () => number, ms = 220): Ref<number> {
  const shown = ref(value()), calm = matchMedia('(prefers-reduced-motion: reduce)')
  let id = 0
  watch(value, to => {
    cancelAnimationFrame(id)
    if (calm.matches || document.hidden) return void (shown.value = to)
    const from = shown.value, start = performance.now()
    const step = (now: number) => {
      const k = Math.min(1, (now - start) / ms)
      shown.value = from + (to - from) * (1 - (1 - k) ** 3)
      if (k < 1) id = requestAnimationFrame(step)
    }
    id = requestAnimationFrame(step)
  })
  onScopeDispose(() => cancelAnimationFrame(id))
  return shown
}
