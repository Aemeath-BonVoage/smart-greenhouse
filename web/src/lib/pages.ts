/** 分页列表，新的在前 */
import { ref, shallowRef } from 'vue'
import { sayError } from '../data/source'

const PAGE = 50

/** id：记录编号，随时间递增。get：获取编号小于 before 的一页，省略时为最新一页 */
export function usePages<T>(id: (x: T) => number, get: (before?: number) => Promise<T[]>) {
  const list = shallowRef<T[]>([]), end = ref(false), busy = ref(false), wrong = ref(''), loaded = ref(false)
  let last: number | undefined, turn = 0

  function put(...some: T[]) {
    const all = new Map([...list.value, ...some].map(x => [id(x), x]))
    list.value = [...all.values()].sort((a, b) => id(b) - id(a))
  }
  function drop(n: number) { list.value = list.value.filter(x => id(x) !== n) }
  function clear() {
    turn++
    list.value = []
    end.value = busy.value = loaded.value = false
    wrong.value = ''
    last = undefined
  }

  async function load(before?: number) {
    const mine = ++turn
    busy.value = true
    try {
      const page = await get(before)
      if (mine !== turn) return
      put(...page)
      last = page.length ? id(page[page.length - 1]) : last
      end.value = page.length < PAGE
      loaded.value = true
      wrong.value = ''
    } catch (e) {
      if (mine === turn) wrong.value = sayError(e)
    }
    if (mine === turn) busy.value = false
  }
  return { list, end, busy, wrong, loaded, put, drop, clear, reload: () => load(), older: () => load(last) }
}
