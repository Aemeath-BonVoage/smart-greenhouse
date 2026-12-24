/** 玻璃边缘的折射效果。仅 Chromium 支持，其他浏览器只有模糊 */
import type { Directive } from 'vue'

const EDGE = 22, BEND = 34                                       // 折射带宽度与最大位移，px
const undo = new WeakMap<HTMLElement, () => void>()
let count = 0

/** 位移贴图：红、绿通道分别表示水平与垂直位移，中间区域为零 */
function bendMap(w: number, h: number, r: number): string {
  const c = document.createElement('canvas')
  c.width = w
  c.height = h
  const g = c.getContext('2d')!, img = g.createImageData(w, h)
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const px = x + 0.5 - w / 2, py = y + 0.5 - h / 2, qx = Math.abs(px) - (w / 2 - r), qy = Math.abs(py) - (h / 2 - r)
    const ox = Math.max(qx, 0), oy = Math.max(qy, 0), len = Math.hypot(ox, oy)
    const k = Math.min(1, Math.max(0, 1 - (r - len - Math.min(Math.max(qx, qy), 0)) / EDGE))      // 与边缘的接近程度，1 表示边缘
    const bend = 1 - Math.sqrt(1 - k * k), [nx, ny] = len ? [ox / len, oy / len] : qx > qy ? [1, 0] : [0, 1]
    img.data.set([128 - Math.sign(px) * nx * bend * 127, 128 - Math.sign(py) * ny * bend * 127, 128, 255], (y * w + x) * 4)
  }
  g.putImageData(img, 0, 0)
  return c.toDataURL()
}

export const vLens: Directive<HTMLElement> = {
  mounted(el) {
    if (!('userAgentData' in navigator) || matchMedia('(pointer: coarse), (max-width: 959px), (prefers-reduced-transparency: reduce)').matches) return
    const id = `lens${++count}`, holder = document.createElement('div')
    holder.style.cssText = 'position:absolute;width:0;height:0'
    document.body.append(holder)
    let wait = 0
    const make = () => {
      const { offsetWidth: w, offsetHeight: h } = el
      if (!w || !h) return
      const r = Math.min(parseFloat(getComputedStyle(el).borderTopLeftRadius), w / 2, h / 2)
      holder.innerHTML = `<svg width="0" height="0"><filter id="${id}" primitiveUnits="objectBoundingBox" x="0" y="0" width="1" height="1" color-interpolation-filters="sRGB">
        <feImage href="${bendMap(w, h, r)}" x="0" y="0" width="1" height="1" preserveAspectRatio="none" result="map"/>
        <feDisplacementMap in="SourceGraphic" in2="map" scale="${2 * BEND / Math.sqrt((w * w + h * h) / 2)}" xChannelSelector="R" yChannelSelector="G"/></filter></svg>`
      el.style.backdropFilter = `blur(${el.classList.contains('pane') ? 14 : 5}px) url(#${id}) saturate(1.7)`
    }
    const size = new ResizeObserver(() => { clearTimeout(wait); wait = window.setTimeout(make, 90) })
    size.observe(el)
    undo.set(el, () => { size.disconnect(); clearTimeout(wait); holder.remove() })
  },
  unmounted(el) { undo.get(el)?.() },
}
