/** 历史数据查询：分区或时间范围变化时重新获取，时间推进时每 2 s 更新一次，获取期间保留原图 */
import { onUnmounted, ref, shallowRef, watch } from 'vue'
import { breakGaps, thin, trimBlank } from '../data/history'
import { sayError } from '../data/source'
import { useHouse } from '../stores/house'
import type { History } from '../types'
import { statsOf } from './summary'

const POINTS = 500                                               // 单图的最大数据点数

/** key 变化时立即获取；仅 to 推进时等待定时更新 */
export interface Span { key: string; zone: number; from: number; to: number }

export function useHistory(want: () => Span | null) {
  const house = useHouse()
  const data = shallowRef<History | null>(null), wrong = ref(''), busy = ref(false)
  let turn = 0, got = '', shown = ''                             // shown：当前显示的大棚、分区与时间范围

  async function load() {
    const w = want(), mine = ++turn, { source } = house
    if (!w || !source) return
    const what = `${house.id}/${w.zone}/${w.key}`
    busy.value = true
    try {
      const h = await source.history(w.zone, w.from, w.to)
      if (mine !== turn) return                                  // 期间条件已再次变化
      const full = trimBlank(h)
      data.value = { ...breakGaps(thin(full, POINTS)), stats: h.stats ?? statsOf(full, house.wetLimit ?? 90) }                  // 1.1.0 及以前的后端不返回统计值
      wrong.value = ''
      got = JSON.stringify(w)
      shown = what
    } catch (e) {
      if (mine !== turn) return
      wrong.value = sayError(e)
      if (shown !== what) data.value = null                      // 原图属于其他分区或时间范围，不再显示
    }
    if (mine === turn) busy.value = false
  }

  watch(() => [want()?.key, house.id, house.link.up], load, { immediate: true })
  const timer = setInterval(() => {
    if (!busy.value && !document.hidden && house.link.up && JSON.stringify(want()) !== got) load()
  }, 2000)
  onUnmounted(() => { clearInterval(timer); turn++ })
  return { data, wrong, busy, load }
}
