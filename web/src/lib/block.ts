/** 禁用按钮的指令：变灰，点击时提示原因。用法 v-block="原因"，空字符串表示可用 */
import type { Directive } from 'vue'
import { say } from './toast'

const reasons = new WeakMap<HTMLElement, string>()
const MOVES = new Set(['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End', 'PageUp', 'PageDown'])

function stop(e: Event) {
  const el = e.currentTarget as HTMLElement, why = reasons.get(el)
  if (!why || e instanceof KeyboardEvent && !MOVES.has(e.key)) return
  e.preventDefault()
  e.stopImmediatePropagation()
  say(why, true)
}
function mark(el: HTMLElement, why: string) {
  reasons.set(el, why)
  if (why) el.setAttribute('aria-disabled', 'true')
  else el.removeAttribute('aria-disabled')
}

export const vBlock: Directive<HTMLElement, string> = {
  beforeMount(el, { value }) {
    el.addEventListener('click', stop, { capture: true })
    el.addEventListener('keydown', stop, { capture: true })
    mark(el, value)
  },
  updated(el, { value }) { mark(el, value) },
}
