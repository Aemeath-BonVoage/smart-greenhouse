/** 指令的执行状态，以及编辑内容的合并 */
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { effectScope } from 'vue'
import type { Listener, Source } from '../src/data/source'
import { useCommand } from '../src/lib/command'
import { merge } from '../src/lib/merge'
import { toast } from '../src/lib/toast'
import { useHouse } from '../src/stores/house'
import type { Command, CommandRecord } from '../src/types'
import { fakeBrowser } from './browser'

let on: Listener, id = 0
beforeEach(() => {
  vi.useFakeTimers(); fakeBrowser(); setActivePinia(createPinia())
  id = 0
  toast.value = null
  useHouse().start({ open: (l: Listener) => { on = l; return () => {} }, enter: () => {}, send: async () => ++id } as unknown as Source)
})
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })
const fan: Command = { type: 'device', zone: 2, device: 'fan', value: 0.5, minutes: 60 }
const reply = (n: number, ok: boolean, why: string | null = null) => on.message({ topic: 'command', data: { id: n, t: 0, time: '', who: '', command: fan, ok, why } as CommandRecord })

test('前一条指令的结果不作用于新的弹窗，改由消息条告知', async () => {
  const scope = effectScope(), c = scope.run(useCommand)!
  const first = c.run(fan)
  await vi.advanceTimersByTimeAsync(0)
  c.clear()                                                      // 关闭弹窗
  expect(c.text.value).toBe('')
  const second = c.run({ ...fan, zone: 3 })
  await vi.advanceTimersByTimeAsync(0)
  reply(1, false, '该分区通信中断，设备无法控制')
  expect([await first, c.text.value, toast.value?.bad]).toEqual([false, '等待控制器响应', true])
  expect(toast.value?.text.replaceAll('\u00a0', ' ')).toBe('2 区风机手动设为 50 %，1 小时，执行失败：该分区通信中断，设备无法控制')
  reply(2, true)
  expect([await second, c.text.value]).toEqual([true, '已执行'])
  await vi.advanceTimersByTimeAsync(6000)
  expect(c.text.value).toBe('')

  const third = c.run({ type: 'car', zone: 1 })
  await vi.advanceTimersByTimeAsync(0)
  scope.stop()                                                   // 离开页面
  reply(3, true)
  expect([await third, toast.value]).toMatchObject([false, { text: '派小车校准 1 区，指令已接收，小车将依次前往校准', bad: false }])
})

test('其他成员修改后，仅更新未编辑的项', () => {
  const old = { name: '甲', area: 384, zones: [{ crop: '生菜' }, { crop: '生菜' }] }
  const mine = { ...old, zones: [{ crop: '番茄' }, { crop: '生菜' }] }, now = { name: '乙', area: 500, zones: [{ crop: '芹菜' }, { crop: '芹菜' }] }
  expect(merge(mine, old, now)).toEqual({ name: '乙', area: 500, zones: [{ crop: '番茄' }, { crop: '芹菜' }] })
})
