/** 弹层与返回键：打开弹层时在浏览历史中压入一条记录，返回时先关闭最上层弹层，不离开页面。
    以历史记录数与弹层数是否一致为准，不统计返回次数：连续关闭两层时浏览器可能只触发一次事件 */
const layers: (() => void)[] = []
let timer: ReturnType<typeof setTimeout> | undefined
let listening = false

const padded = () => (history.state as { layer?: number } | null)?.layer ?? 0

function settle() {
  clearTimeout(timer)
  if (layers.length > padded()) history.pushState({ ...history.state, layer: layers.length }, '')
  else timer = setTimeout(() => { if (padded() > layers.length) history.go(layers.length - padded()) })      // 延迟执行：随后可能立即打开新的弹层
}

/** 是否有弹层处于打开状态 */
export const layered = () => layers.length > 0

/** close：返回时的关闭方法。返回值在主动关闭弹层时调用 */
export function pushLayer(close: () => void): () => void {
  if (!listening) addEventListener('popstate', () => { while (layers.length > padded()) layers.pop()!() })
  listening = true
  layers.push(close)
  settle()
  return () => {
    const i = layers.indexOf(close)
    if (i >= 0) layers.splice(i, 1)
    settle()
  }
}
