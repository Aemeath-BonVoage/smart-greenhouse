/** 分页列表，新的在前 */
import { ref, shallowRef } from 'vue'
import { sayError } from '../data/source'

const PAGE = 50

/** id：记录编号。get：获取编号为 before 的记录之后的一页，省略时为最新一页。at：排序依据，默认为编号，相同时按编号排列，须与服务器一致 */
export function usePages<T>(id: (x: T) => number, get: (before?: number) => Promise<T[]>, at = id) {
  const list = shallowRef<T[]>([]), end = ref(false), busy = ref(false), wrong = ref(''), loaded = ref(false)
  const newer = (a: T, b: T) => at(a) - at(b) || id(a) - id(b)   // a 较新时为正
  let last: T | undefined, turn = 0                              // last：已加载的最早一条，由此继续加载

  function put(...some: T[]) {
    const all = new Map([...list.value, ...some].map(x => [id(x), x]))
    list.value = [...all.values()].sort((a, b) => newer(b, a))
  }
  /** 仅保留符合条件的记录 */
  function only(ok: (x: T) => boolean) { list.value = list.value.filter(ok) }
  const away = new Set<number>()                                 // 获取期间删除的记录
  function drop(n: number) {
    away.add(n)
    only(x => id(x) !== n)
  }
  function clear() {
    turn++
    list.value = []
    end.value = busy.value = loaded.value = false
    wrong.value = ''
    last = undefined
  }

  /** 获取一页。重新获取最新一页时，舍弃服务器上已不存在的记录，此时返回 true */
  async function load(before?: number): Promise<boolean> {
    const mine = ++turn, had = [...list.value]
    let gone = false
    busy.value = true
    away.clear()
    try {
      const page = await get(before)
      if (mine !== turn) return false
      const old = new Set(had), pushed = new Set(list.value.filter(x => !old.has(x)).map(id))            // 获取期间收到的更新以推送为准
      const ids = new Set(page.map(id)), full = page.length === PAGE, tail = page[page.length - 1]
      const older = (x: T) => full && newer(x, tail) < 0                                                 // 早于该页，不在本次获取的范围内
      const joined = before === undefined && full && had.some(x => id(x) === id(tail))                   // 原有记录与该页衔接，更早的记录仍然有效
      if (before === undefined) {
        gone = had.some(x => !older(x) && !ids.has(id(x)))
        only(x => !old.has(x) || (joined && older(x)))
      }
      put(...page.filter(x => !pushed.has(id(x)) && !away.has(id(x))))
      if (!joined || last === undefined || newer(last, tail) > 0) {
        last = tail ?? last
        end.value = !full
      }
      loaded.value = true
      wrong.value = ''
    } catch (e) {
      if (mine === turn) wrong.value = sayError(e)
    }
    if (mine === turn) busy.value = false
    return gone
  }
  return { list, end, busy, wrong, loaded, put, only, drop, clear, reload: () => load(), older: () => load(last && id(last)) }
}
