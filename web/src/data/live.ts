/** 连接后端的数据源 */
import type { Alarm, CommandRecord, DayReport, Firmware, History, HouseEvent, HouseItem, Member, Note, Settings, Snapshot } from '../types'
import type { Api } from './api'
import { BOM } from './csv'
import { openSocket } from './socket'
import type { Listener, Source } from './source'

type Query = Record<string, string | number | undefined>

/** denied：令牌失效时的回调 */
export function liveSource(api: Api, base: string, token: string, denied: () => void): Source {
  let socket: ReturnType<typeof openSocket> | null = null, house = ''
  const url = new URL('/ws/state', base || location.href)
  url.protocol = url.protocol.replace('http', 'ws')

  /** 拼接棚号和其他参数，忽略空值 */
  const to = (path: string, q: Query = {}) => {
    const s = new URLSearchParams(Object.entries({ ...q, house: house || undefined }).flatMap(([k, v]) => (v === undefined ? [] : [[k, String(v)]]))).toString()
    return `/api/${path}${s && `?${s}`}`
  }
  const page = <T>(path: string) => (before?: number) => api.get<T[]>(to(path, { limit: 50, before }))
  const member = (name: string) => `/api/members/${encodeURIComponent(name)}`

  return {
    open(on: Listener) {
      socket = openSocket(url.href, token, () => house, { ...on, denied })
      // APP 回到前台或网络恢复时立即重连
      const wake = () => { if (!document.hidden) socket?.hurry() }
      addEventListener('online', wake)
      document.addEventListener('visibilitychange', wake)
      return () => {
        removeEventListener('online', wake)
        document.removeEventListener('visibilitychange', wake)
        socket?.close()
        socket = null
      }
    },
    hurry: () => socket?.hurry(),
    enter(id) { house = id; socket?.enter() },

    houses: () => api.get<HouseItem[]>('/api/houses'),
    dropHouse: () => api.drop(`/api/houses/${encodeURIComponent(house)}`, 60_000),
    state: () => api.get<Snapshot>(to('state')),
    history: (zone, from, till) => api.get<History>(to('history', { zone, from, to: till, stats: 1 })),
    days: (from, till) => api.get<DayReport[]>(to('days', { from, to: till })),
    csv: async (from, till) => BOM + await api.text(to('export', { from, to: till })),       // 浏览器解码时会去除 BOM，此处补回
    events: page<HouseEvent>('events'),
    alarms: page<Alarm>('alarms'),
    seen: id => api.post(to(id === undefined ? 'alarms/seen' : `alarms/${id}/seen`)),
    commands: page<CommandRecord>('commands'),
    send: async c => (await api.post<{ id: number }>(to('commands'), c)).id,
    settings: () => api.get<Settings>(to('settings')),
    change: s => api.post<Settings>(to('settings'), s),
    tryNotify: () => api.post<{ ok: boolean; why: string | null }>(to('notify/test'), {}, 20_000),
    notes: page<Note>('notes'),
    addNote: n => api.post<Note>(to('notes'), n),
    dropNote: id => api.drop(to(`notes/${id}`)),
    firmware: () => api.get<Firmware | null>('/api/firmware'),
    upload: file => api.post<Firmware>('/api/firmware', file, 120_000),

    members: () => api.get<Member[]>('/api/members'),
    addMember: (name, password, role) => api.post('/api/members', { name, password, role }),
    editMember: (name, change) => api.post(member(name), change),
    dropMember: name => api.drop(member(name)),
    password: (old, fresh) => api.post('/api/password', { old, new: fresh }),
    sim: s => api.post(to('sim'), s),
  }
}
