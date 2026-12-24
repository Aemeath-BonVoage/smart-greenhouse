import { expect, test } from 'vitest'
import { Refused } from '../src/data/source'
import { byDay } from '../src/lib/group'
import { usePages } from '../src/lib/pages'

const many = (from: number, n: number) => Array.from({ length: n }, (_, i) => ({ id: from - i }))

test('分页加载：由上一页末条继续，不足一页时结束', async () => {
  const asked: (number | undefined)[] = []
  const p = usePages<{ id: number }>(x => x.id, async before => { asked.push(before); return before ? many(before - 1, before > 60 ? 50 : 10) : many(120, 50) })
  await p.reload()
  expect([p.list.value.length, p.end.value]).toEqual([50, false])
  p.put({ id: 121 }, { id: 120 })                                // 新推送的记录排在最前，不重复
  expect(p.list.value.slice(0, 2)).toEqual([{ id: 121 }, { id: 120 }])
  await p.older()
  await p.older()
  expect(asked).toEqual([undefined, 71, 21])
  expect([p.list.value.length, p.end.value]).toEqual([111, true])
})

test('切换大棚后丢弃迟到的结果；加载失败时给出原因', async () => {
  let answer!: (x: { id: number }[]) => void
  const p = usePages<{ id: number }>(x => x.id, () => new Promise(r => { answer = r }))
  const first = p.reload()
  p.clear()
  answer(many(9, 3))
  await first
  expect(p.list.value).toEqual([])
  const q = usePages<{ id: number }>(x => x.id, async () => { throw new Refused('无法连接服务器') })
  await q.reload()
  expect([q.wrong.value, q.loaded.value, q.busy.value]).toEqual(['无法连接服务器', false, false])
})

test('按天分组并保持顺序', () => {
  expect(byDay([3000, 2900, 1500, 10], t => t)).toEqual([{ day: 2, list: [3000, 2900] }, { day: 1, list: [1500] }, { day: 0, list: [10] }])
})
