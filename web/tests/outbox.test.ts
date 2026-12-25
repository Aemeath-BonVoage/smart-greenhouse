import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { Outbox, type Progress } from '../src/data/outbox'
import { Refused } from '../src/data/source'
import type { Command, CommandRecord } from '../src/types'

const car: Command = { type: 'car', zone: 2 }
const reply = (id: number, ok: boolean | null, why: string | null = null): CommandRecord =>
  ({ id, t: 0, time: '', who: '', command: car, ok, why })

let steps: string[]
const show = (p: Progress) => steps.push(p.why ? `${p.step} ${p.why}` : p.step)

beforeEach(() => { vi.useFakeTimers(); steps = [] })
afterEach(() => { vi.useRealTimers() })

test('依次给出已发送状态与执行结果', async () => {
  const box = new Outbox(async () => 5)
  const done = box.send(car, show)
  await vi.advanceTimersByTimeAsync(100)
  box.hear(reply(5, null))                                       // 新指令同样会推送，但不是响应
  box.hear(reply(4, true))                                       // 其他用户的指令
  expect(steps).toEqual(['sending', 'waiting'])
  box.hear(reply(5, false, '小车电量不足'))
  await done
  expect(steps.at(-1)).toBe('failed 小车电量不足')
})

test('响应早于编号到达时仍能匹配', async () => {
  let post!: (id: number) => void
  const box = new Outbox(() => new Promise(r => { post = r }))
  const done = box.send(car, show)
  box.hear(reply(9, true))
  post(9)
  await done
  expect(steps).toEqual(['sending', 'ok'])
})

test('响应超时后给出提示，之后到达时仍会更新', async () => {
  const box = new Outbox(async () => 1)
  const done = box.send(car, show)
  await vi.advanceTimersByTimeAsync(11_900)
  expect(steps.at(-1)).toBe('waiting')
  await vi.advanceTimersByTimeAsync(200)
  await done
  expect(steps.at(-1)).toBe('late')
  box.hear(reply(1, true))
  expect(steps.at(-1)).toBe('ok')
})

test('服务器拒绝时给出原因；未收到答复时，执行结果未知', async () => {
  await new Outbox(async () => { throw new Refused('控制器离线，无法下发指令', 503) }).send(car, show)
  expect(steps).toEqual(['sending', 'failed 控制器离线，无法下发指令'])
  steps = []
  await new Outbox(async () => { throw new Refused('无法连接服务器') }).send(car, show)
  expect(steps).toEqual(['sending', 'late 无法连接服务器'])
})

test('后端判为超时后，控制器的响应到达时更正结果；重复的记录不再处理', async () => {
  const box = new Outbox(async () => 1)
  const done = box.send(car, show)
  await vi.advanceTimersByTimeAsync(100)
  box.hear(reply(1, false, '控制器响应超时'))
  await done
  box.hear(reply(1, false, '控制器响应超时'))
  box.hear(reply(1, true))
  box.hear(reply(1, true))
  expect(steps).toEqual(['sending', 'waiting', 'failed 控制器响应超时', 'ok'])
})
