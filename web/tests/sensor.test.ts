import { expect, test } from 'vitest'
import { alarmDetail, pending } from '../src/lib/alarms'
import { alertOf, troubles } from '../src/lib/devices'
import { errorOf, offBy, offText } from '../src/lib/sensor'
import type { Alarm, ZoneState } from '../src/types'

const zone = (more: Partial<ZoneState> = {}): ZoneState => ({
  T: 16, RH: 84, CO2: 800, soil: 74, RHfix: 84, CO2fix: 790, sd: 0.5, light: 5, doubt: 0, lost: 0, guard: 0, u: [0, 0, 0, 0, 0, 0, 0, 0], manual: 0, left: [], ...more })
const alarm = (more: Partial<Alarm> = {}): Alarm => ({ id: 1, house: '1', kind: 'bias', zone: 3, level: 0, t: 100, end: null, worst: -6.7, limit: 5, seen: null, ...more })

test('传感器状态按偏差分级，阈值随报警设置变化', () => {
  const level = (rh: number, limit?: number, alarmed = false) => offBy(zone({ RH: 84 + rh }), limit, alarmed).level
  expect([2.9, 3.1, 5.1, -5.1].map(v => level(v))).toEqual(['good', 'watch', 'old', 'old'])
  expect([3.5, 4.9].map(v => level(v, 8))).toEqual(['good', 'watch'])
  expect(offBy(zone({ RH: 95, doubt: 1 })).level).toBe('check')
  expect(offBy(zone({ RH: 95, doubt: 1, lost: 1 })).level).toBe('lost')
  // 报警未结束时按回差保持“建议更换”，更换后偏差恢复正常即不再提示
  expect([4.5, 3.9, 0.8].map(v => level(v, 5, true))).toEqual(['old', 'watch', 'good'])
})

test('偏差说明与估计误差', () => {
  expect([6.12, -2, 0.02].map(offText)).toEqual(['偏高 6.1\u00a0%RH', '偏低 2.0\u00a0%RH', '无明显偏差'])
  expect(alarmDetail(alarm())).toBe('最大偏差 6.7\u00a0%RH，阈值 5\u00a0%RH')
  expect(errorOf(0)).toBeCloseTo(0.29)
  expect(errorOf(0.4)).toBeCloseTo(0.494, 3)
})

test('偏差报警不代替湿度显示，其他报警代替', () => {
  const z = zone({ RH: 90.1 })
  expect(troubles(z, 3, [alarm()])).toEqual([{ icon: 'bias', text: '已校正 6.1\u00a0%RH', tone: 'note' }])
  expect(alertOf(troubles(z, 3, [alarm()]))).toBeUndefined()
  const both = troubles(z, 3, [alarm(), alarm({ id: 2, kind: 'wet', level: 1 })])
  expect([both[0].text, alertOf(both)?.text]).toEqual(['湿度过高', '湿度过高'])
  expect(alertOf(troubles(zone({ lost: 1 }), 3, []))?.text).toBe('通信中断')
})

test('提示级报警结束后无需处理，其余报警需人工确认', () => {
  expect([alarm(), alarm({ end: 200 }), alarm({ kind: 'wet', level: 1, end: 200 }), alarm({ seen: '技术员' })].map(pending)).toEqual([true, false, true, false])
})
