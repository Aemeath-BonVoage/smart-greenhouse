import { expect, test } from 'vitest'
import { alarmDetail, alarmState, alarmTitle, ruleText } from '../src/lib/alarms'
import { offBy } from '../src/lib/sensor'
import { commandText, eventText, planLines, resultText } from '../src/lib/words'
import type { Alarm, CommandRecord, ZoneState } from '../src/types'
import { film } from './film'

const name = (z: number) => (z ? `${z} 区` : '整棚'), plain = (s: string) => s.replaceAll('\u00a0', ' ')
const alarm = (own: Partial<Alarm>): Alarm => ({ id: 1, house: '1', kind: 'wet', zone: 4, level: 1, t: 1000, end: null, worst: 92.4, limit: 90, seen: null, ...own })

test('报警包含位置、数值与持续时间', () => {
  const a = alarm({})
  expect([alarmTitle(a, name), alarmDetail(a), alarmState(a, 1090)].map(plain)).toEqual(['4 区湿度过高', '最高 92.4 %RH，阈值 90 %RH', '未恢复，已持续 1.5 小时'])
  expect(plain(alarmState(alarm({ end: 1055 }), 1060))).toBe('持续 55 分钟，5 分钟前恢复')
  expect(plain(alarmDetail(alarm({ kind: 'bias', worst: -6.5, limit: 5 })))).toBe('偏差 6.5 %RH，阈值 5 %RH')
  const off = alarm({ kind: 'offline', zone: 0, worst: null, limit: null })
  expect([alarmTitle(off, name), alarmDetail(off)]).toEqual(['控制器离线', '未收到控制器数据'])
})

test('报警规则说明', () => {
  const s = film(1).settings.alarms
  expect((['cold', 'wet', 'bias', 'lost', 'offline'] as const).map(k => plain(ruleText(k, s)))).toEqual([
    '低于 10 ℃，持续 10 分钟', '高于 90 %RH，持续 30 分钟', '偏差超过 5 %RH', '连续 3 分钟读取失败', '离线超过 1 分钟'])
})

test('校准结果注明偏高或偏低', () => {
  expect(plain(eventText({ t: 0, n: 1, type: 'check', zone: 2, rh: 6.47, co2: -12, before: 0.5, after: 6.4 }, name).detail)).toBe('湿度偏高 6.5 %RH，CO₂ 偏低 12 ppm')
})

test('控制器版本较新时，未知事件不影响页面', () => {
  expect(eventText({ t: 0, n: 1, type: '未知类型' } as never, name).title).toBe('控制器消息')
})

test('操作记录的文字说明，未知类型不报错', () => {
  const say = (c: unknown) => plain(commandText(c as CommandRecord['command'], name))
  expect(say({ type: 'device', zone: 2, device: 'fan', value: 0.6, minutes: 60 })).toBe('2 区风机手动设为 60 %，1 小时')
  expect(say({ type: 'device', zone: 2, device: 'lamp', value: null })).toBe('2 区补光恢复自动控制')
  expect(say({ type: 'plan', plan: [[0, 16.1, 84]] })).toBe('设定值修改为 16.1 ℃，84.0 %RH')
  expect(say({ type: 'member', do: 'role', name: '技术员', role: 'viewer' })).toBe('将 技术员 的角色改为访客')
  expect(say({ type: 'settings', alarms: {} })).toBe('修改报警设置')
  expect(say({ type: 'house', do: 'remove', id: '2', name: '2 号大棚' })).toBe('删除 2 号大棚')
  expect(say({ type: '未知类型' })).toBe('其他操作')
  expect(planLines({ type: 'plan', plan: [[480, 18, 75], [1080, 12, 80]] }).map(plain)).toEqual(['08:00～18:00　18.0 ℃，75.0 %RH', '18:00～08:00　12.0 ℃，80.0 %RH'])
  const r = { id: 1, t: 0, time: '', who: '', command: { type: 'auto' as const }, why: '响应超时' }
  expect([null, true, false].map(ok => resultText({ ...r, ok }))).toEqual(['等待控制器响应', '响应超时', '执行失败：响应超时'])
})

test('偏差超过 3 %RH 为需关注，超过 5 %RH 为建议更换，通信中断单独处理', () => {
  const z = (RH: number, lost = 0) => ({ RH, RHfix: 80, CO2: 612, CO2fix: 600, lost }) as ZoneState
  expect([82, 83.5, 86, 74].map(v => offBy(z(v)).level)).toEqual(['good', 'watch', 'old', 'old'])
  expect(offBy(z(90, 1)).level).toBe('lost')
  expect(offBy(z(82))).toMatchObject({ rh: 2, co2: 12 })
})
