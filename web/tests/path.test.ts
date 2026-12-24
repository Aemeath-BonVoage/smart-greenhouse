import { expect, test } from 'vitest'
import { above, pieces } from '../src/lib/path'

test('返回键的目标页面', () => {
  expect(['/', '/login', '/control', '/messages/alarms', '/messages/alarms/5', '/data/days', '/me', '/me/house'].map(above)).toEqual([null, null, '/', '/', '/messages/alarms', '/', '/', '/me'])
})

test('长文本分段写入，拼接后内容一致，且不在行内断开', () => {
  const line = '2026-12-24 08:00,1,🍅 区,18.1\r\n', text = line.repeat(1000), all = [...pieces(text, 5000)]
  expect(all.join('')).toBe(text)
  expect(all.every(p => p.length <= 5000 && p.endsWith('\n'))).toBe(true)
  expect([[...pieces('', 9)], [...pieces('不含换行的文本', 3)].join('')]).toEqual([[], '不含换行的文本'])
})
