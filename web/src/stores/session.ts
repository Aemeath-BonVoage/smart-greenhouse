/** 登录、演示模式与退出 */
import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { createApi } from '../data/api'
import { forgetAll } from '../data/cache'
import { loadDemo, NOT_KEPT } from '../data/demo'
import { OWNER } from '../data/desk'
import { liveSource } from '../data/live'
import { inApp } from '../lib/app'
import { question } from '../lib/ask'
import { say } from '../lib/toast'
import type { Login, Me, Role } from '../types'
import { useHouse } from './house'

const TOKEN = 'gh-token', NAME = 'gh-name', ROLE = 'gh-role', SERVER = 'gh-server', DEMO = 'gh-demo'

export const useSession = defineStore('session', () => {
  const house = useHouse()
  const token = ref(sessionStorage.getItem(TOKEN) ?? localStorage.getItem(TOKEN))
  const name = ref(localStorage.getItem(NAME) ?? '')
  const role = ref<Role>((localStorage.getItem(ROLE) as Role | null) ?? 'viewer')
  const server = ref(localStorage.getItem(SERVER) ?? '')         // 仅 APP 使用：网页端与后端同源
  const inside = ref(false)                                      // 已登录或处于演示模式
  const notice = ref('')                                         // 登录页显示的提示

  const base = () => (inApp() ? server.value : '')
  const api = createApi(base, () => token.value, expired)

  // 操作权限。why 为当前不可操作的原因，可操作时为空
  const owner = computed(() => role.value === 'owner'), hands = computed(() => role.value !== 'viewer')
  const away = computed(() => (house.film || house.link.up ? '' : '服务器未连接，暂时无法操作'))
  const why = computed(() => (hands.value ? away.value : '当前账号为只读权限'))
  const whyOwner = computed(() => (owner.value ? away.value : '该操作需要管理员权限'))
  const whySend = computed(() => why.value || (house.online.esp32 ? '' : '控制器离线，无法下发指令'))

  function remember(me: Me) {
    localStorage.setItem(NAME, name.value = me.name)
    localStorage.setItem(ROLE, role.value = me.role)
  }
  function enter() {
    house.start(liveSource(api, base(), token.value!, expired))
    inside.value = true
    notice.value = ''
  }

  /** keep：长期保持登录，否则仅当前会话有效 */
  async function login(who: string, password: string, first: boolean, keep: boolean) {
    const r: Login = await api.login(who, password, first)
    ;(keep ? localStorage : sessionStorage).setItem(TOKEN, token.value = r.token)
    remember({ name: r.name, role: r.role ?? 'owner' })
    enter()
  }

  async function demo() {
    const film = await loadDemo()
    sessionStorage.setItem(DEMO, '1')
    name.value = OWNER
    role.value = 'owner'
    house.start(film)
    inside.value = true
    notice.value = ''
  }

  /** 返回登录页。仅清除本标签页使用的令牌，其他标签页的登录不受影响 */
  function forget() {
    for (const box of [sessionStorage, localStorage]) if (token.value && box.getItem(TOKEN) === token.value) box.removeItem(TOKEN)
    close()
  }
  function close() {
    question.value?.answer(false)                                // 会话失效时，关闭等待确认的对话框
    token.value = null
    sessionStorage.removeItem(DEMO)
    name.value = localStorage.getItem(NAME) ?? ''
    inside.value = false
    house.close()
  }

  function expired() {
    if (!token.value) return
    forget()
    notice.value = '登录已失效，请重新登录'
  }

  function leave() {
    notice.value = ''
    if (house.film) return close()                               // 退出演示时保留已有的登录
    if (token.value) {
      api.post('/api/logout').catch(() => {})                    // 离线时同样允许退出
      forgetAll()
    }
    forget()
  }

  /** 刷新后恢复会话。角色可能已变更，需重新查询 */
  async function resume() {
    if (sessionStorage.getItem(DEMO)) return demo().catch(close)
    if (!token.value) return
    enter()
    api.get<Me>('/api/me').then(remember).catch(() => {})
  }

  function setServer(address: string) {
    localStorage.setItem(SERVER, server.value = address)
  }
  /** 保存成功的提示 */
  const saved = (text = '已保存') => say(house.film ? NOT_KEPT : text)

  return { name, role, server, inside, notice, owner, hands, away, why, whyOwner, whySend, health: api.health, fresh: api.fresh, login, demo, leave, resume, setServer, saved }
})
