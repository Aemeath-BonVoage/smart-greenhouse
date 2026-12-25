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

test('重新获取最新一页后，已加载的较早记录仍然有效，加载更多时由末条继续', async () => {
  let top = 200
  const asked: (number | undefined)[] = [], gone = new Set<number>()
  const p = usePages<{ id: number }>(x => x.id, async before => { asked.push(before); return many((before ?? top + 1) - 1, 50).filter(x => x.id > 0 && !gone.has(x.id)) })
  const ids = () => p.list.value.map(x => x.id)
  await p.reload(); await p.older(); await p.older()
  expect([ids().at(-1), p.end.value]).toEqual([51, false])
  top = 210
  expect(await p.reload()).toBe(false)
  expect([ids()[0], ids().length]).toEqual([210, 160])
  await p.older()
  expect(asked.slice(3)).toEqual([undefined, 51])
  expect([ids().length, p.end.value]).toEqual([210, false])

  top = 400                                                      // 离线较久，与原有记录不衔接
  p.put({ id: 401 })
  await p.reload()
  expect([ids()[0], ids().at(-1), ids().length]).toEqual([400, 351, 50])
})

test('按时间排序的列表：补录的较早记录归入实际日期，重新获取后不丢失，加载更多时由最早一条继续', async () => {
  const all = Array.from({ length: 70 }, (_, i) => ({ id: i + 1, t: 1000 + 10 * i })), asked: (number | undefined)[] = []
  const p = usePages<{ id: number; t: number }>(x => x.id, async before => {
    asked.push(before)
    const rows = [...all].sort((a, b) => b.t - a.t || b.id - a.id)
    return rows.slice(before === undefined ? 0 : rows.findIndex(x => x.id === before) + 1).slice(0, 50)
  }, x => x.t)
  const ids = () => p.list.value.map(x => x.id)
  await p.reload(); await p.older()
  expect([ids().length, p.end.value]).toEqual([70, true])
  all.push({ id: 71, t: 1055 })                                  // 编号最大，时间介于第 6、7 条之间
  p.put(all[70])
  expect(ids().slice(-8)).toEqual([7, 71, 6, 5, 4, 3, 2, 1])
  expect(await p.reload()).toBe(false)
  expect([ids().length, ids().includes(71), p.end.value]).toEqual([71, true, true])

  all.push({ id: 72, t: 1201 })                                  // 补录记录恰为最新一页的末条
  p.clear()
  await p.reload(); await p.older()
  expect([ids().length, p.end.value]).toEqual([72, true])
  expect(asked.at(-1)).toBe(72)
})

test('记录恰为整页时，确认没有更多记录后，重新获取不再显示“加载更多”', async () => {
  const p = usePages<{ id: number }>(x => x.id, async before => (before ? [] : many(50, 50)))
  await p.reload()
  expect(p.end.value).toBe(false)
  await p.older()
  expect(p.end.value).toBe(true)
  await p.reload()
  expect([p.list.value.length, p.end.value]).toEqual([50, true])
})

test('重新获取时，舍弃服务器上已不存在的记录并告知；期间收到的更新以推送为准', async () => {
  let page: { id: number; text?: string }[] = [{ id: 3 }, { id: 2 }, { id: 1 }], answer: () => void = () => {}
  const p = usePages<{ id: number; text?: string }>(x => x.id, async () => { await new Promise<void>(r => { answer = r }); return page })
  let job = p.reload()
  answer()
  expect(await job).toBe(false)
  page = [{ id: 4, text: '旧' }, { id: 3 }, { id: 1 }]
  job = p.reload()
  p.put({ id: 4, text: '新' }, { id: 5 })
  answer()
  expect(await job).toBe(true)
  expect(p.list.value).toEqual([{ id: 5 }, { id: 4, text: '新' }, { id: 3 }, { id: 1 }])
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
