<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import AppIcon from '../components/AppIcon.vue'
import HouseView from '../components/HouseView.vue'
import OnOff from '../components/OnOff.vue'
import SheetBox from '../components/SheetBox.vue'
import TunnelArt from '../components/TunnelArt.vue'
import { AWAY, tidyAddress } from '../data/api'
import { Refused, sayError } from '../data/source'
import { inApp } from '../lib/app'
import { vLens } from '../lib/lens'
import { skyAt } from '../lib/sky'
import { useSession } from '../stores/session'
import type { CarState, State } from '../types'

const session = useSession(), app = inApp(), icon = `${import.meta.env.BASE_URL}icon.svg`
const first = ref(false)                                         // 尚未创建账号，需要初始化
const reach = ref<boolean | null>(null)                          // 服务器是否可用，null 表示正在检查
const who = ref(session.name), password = ref(''), again = ref('')
const keep = ref(true), bare = ref(false), caps = ref(false)     // 保持登录、显示密码、大写锁定状态
const busy = ref(false), wrong = ref(''), forgot = ref(false)

// APP 中须先设置服务器地址，连接成功后继续
const plain = (server: string) => server.replace(/^http:\/\//, '')
const finding = ref(app && !session.server), address = ref(plain(session.server))

// 连续输错后服务器锁定 1 分钟，按钮显示倒计时
const now = ref(Date.now()), until = ref(0)
const wait = computed(() => Math.max(0, Math.ceil((until.value - now.value) / 1000)))
let ticks = 0
const timer = setInterval(() => {
  now.value = Date.now()
  if (++ticks % 5 === 0 && !reach.value && !document.hidden && !finding.value) ask()      // 服务器可能刚启动，定时重试
}, 1000)
onUnmounted(() => clearInterval(timer))

async function ask() {
  if (app && !session.server) return void (reach.value = false)
  try {
    first.value = await session.fresh()
    reach.value = true
    if (wrong.value === AWAY) wrong.value = ''
  } catch {
    reach.value = false
  }
}
onMounted(ask)

async function find() {
  const tidy = tidyAddress(address.value), old = session.server
  if (!tidy) return void (wrong.value = '地址格式错误，示例：192.168.1.10:8080')
  session.setServer(tidy)
  await attempt(() => session.health().catch(e => { session.setServer(old); throw e }).then(() => {}))
  if (wrong.value) return void (wrong.value += '，请检查地址，并确认手机与服务器处于同一网络')
  address.value = plain(tidy)
  finding.value = false
  await ask()
}

async function submit() {
  wrong.value = ''
  if (finding.value) return find()
  if (!reach.value) {
    await ask()
    if (!reach.value) return void (wrong.value = AWAY)
    if (first.value) return                                      // 尚未创建账号时切换为初始化表单
  }
  if (first.value && password.value.length < 8) return void (wrong.value = '密码长度不能少于 8 位')
  if (first.value && password.value !== again.value) return void (wrong.value = '两次输入的密码不一致')
  await attempt(() => session.login(who.value.trim(), password.value, first.value, keep.value))
}

async function attempt(job: () => Promise<void>) {
  busy.value = true
  try {
    await job()
  } catch (e) {
    wrong.value = sayError(e)
    if (wrong.value === AWAY) reach.value = false
    if (e instanceof Refused && e.status === 429) until.value = (now.value = Date.now()) + 60_000
    if (e instanceof Refused && e.status === 409) await ask()    // 账号已在其他设备上创建，改为登录
  } finally { busy.value = false }
}

// 背景天色随本机时间变化
const flat = ref(false), clock = new Date(), t = clock.getHours() * 60 + clock.getMinutes(), { up, night } = skyAt(t, 420)
const zone = { T: 18, RH: 76, CO2: 800, soil: 75, RHfix: 76, CO2fix: 800, sd: 0.5, light: 6, doubt: 0, lost: 0, guard: 0, left: [0, 0, 0, 0, 0, 0, 0, 0], u: [0, 0.2, 0, 0, 0, 0, night > 0.3 ? 1 : 0, 0], manual: 0 }
const still: State = { t, set: { T: 18, RH: 84 }, plan: [[0, 18, 84]], out: { T: 8, RH: 70, G: 420 * up }, zones: [zone, zone, zone, zone] }
const car: CarState = { t, x: 9.4, v: 0, state: 'idle', zone: 1, id: 0 }
</script>

<template>
  <div class="login">
    <TunnelArt v-if="flat" class="art" />
    <HouseView v-else class="art" plain :state="still" :car="car" :zone="0" view="inside" :pad="{ top: 0, bottom: 0, left: 0 }" :doors="[]" :wet="[]" @fail="flat = true" />
    <main>
      <form v-lens class="pane" @submit.prevent="submit">
        <header><img :src="icon" alt="" width="60" height="60"><h1>智慧大棚</h1></header>
        <p v-if="session.notice" class="notice" role="status">{{ session.notice }}</p>
        <h2 v-else-if="finding">连接服务器</h2>
        <h2 v-else-if="first">创建管理员账号</h2>

        <template v-if="finding">
          <div class="rows"><label><span>地址</span><input v-model="address" inputmode="url" autocapitalize="off" autocomplete="off" placeholder="192.168.1.10:8080" required></label></div>
        </template>
        <template v-else>
          <div class="rows">
            <label><span>用户名</span><input v-model="who" autocomplete="username" autocapitalize="off" maxlength="20" required></label>
            <label><span>密码</span>
              <input v-model="password" :type="bare ? 'text' : 'password'" :autocomplete="first ? 'new-password' : 'current-password'" :placeholder="first ? '至少 8 位' : ''" required
                @keyup="caps = $event.getModifierState?.('CapsLock') ?? false" @blur="caps = false">
              <button type="button" class="round" :aria-label="bare ? '隐藏密码' : '显示密码'" :aria-pressed="bare" @click="bare = !bare"><AppIcon :name="bare ? 'hide' : 'eye'" :size="22" /></button>
            </label>
            <label v-if="first"><span>确认密码</span><input v-model="again" :type="bare ? 'text' : 'password'" autocomplete="new-password" required></label>
          </div>
          <p v-if="caps" class="soft small caps">大写锁定已开启</p>
          <div class="more">
            <span><OnOff label="保持登录" type="button" :on="keep" @flip="keep = $event" />保持登录</span>
            <button v-if="!first" type="button" @click="forgot = true">忘记密码</button>
          </div>
        </template>
        <Transition name="pop"><p v-if="wrong" class="problem lines" role="alert">{{ wrong }}</p></Transition>
        <button class="btn main" :disabled="busy || wait > 0">{{ wait ? `${wait} 秒后重试` : finding ? (busy ? '正在连接' : '连接') : first ? '创建账号' : '登录' }}</button>
      </form>
      <button v-lens class="glass demo press" :disabled="busy" @click="attempt(session.demo)"><AppIcon name="stage" />演示模式</button>
    </main>
    <p class="glass link" role="status"><i :class="{ ok: reach, wait: reach === null }" />{{ finding ? '未连接服务器' : reach === null ? '正在连接服务器' : reach ? '服务器已连接' : '无法连接服务器' }}
      <button v-if="app && !finding" @click="finding = true; wrong = ''">{{ plain(session.server) }}，更换</button></p>
    <SheetBox v-model="forgot" title="忘记密码"><p>请联系管理员，在“我的 → 成员”中重置密码。</p><p class="soft">管理员忘记密码时，在服务器上运行 <code>greenhouse-server --reset 用户名</code> 重置。</p></SheetBox>
  </div>
</template>

<style scoped>
.login { --thin: .56; --pane: .7; position: relative; height: 100dvh; overflow: hidden auto; }
.art { position: fixed; inset: 0; width: 100%; height: 100%; }
main {
  position: relative; display: grid; gap: var(--s4); place-content: center; min-height: 100%; grid-template-columns: min(24rem, 100%);
  padding: calc(var(--edge-top) + 1.5rem) 1.25rem calc(var(--edge-bottom) + 6.5rem);
}
form { display: grid; gap: var(--s4); padding: 1.75rem 1.5rem 1.5rem; }
header { display: grid; justify-items: center; gap: var(--s2); }
header img { border-radius: 1.05rem; box-shadow: 0 .25rem .875rem rgb(34 24 44 / .16); }
h1 { font-size: 1.75rem; }
h2, .notice { margin-top: -.5rem; text-align: center; font-size: var(--t3); font-weight: 600; color: var(--ink-2); }
.rows { border-radius: 1.5rem; background: rgb(255 255 255 / .74); overflow: hidden; }
label { display: flex; align-items: center; padding-left: 1.125rem; transition: box-shadow var(--quick); }
label + label { border-top: 1px solid var(--hair); }
label span { flex: none; width: 5rem; font-weight: 600; font-size: .9375rem; }
label .round { color: var(--ink-2); }
input { flex: 1; min-width: 0; min-height: 3rem; padding: 0 1.125rem 0 0; border: 0; background: none; font-size: max(16px, 1rem); }
input:focus { outline: 0; }
label:focus-within { box-shadow: inset 0 0 0 2px var(--purple); }
label:first-child { border-radius: 1.5rem 1.5rem 0 0; }
label:last-child { border-radius: 0 0 1.5rem 1.5rem; }
.caps { margin-top: -.5rem; text-align: center; }
.more { display: flex; align-items: center; justify-content: space-between; margin: -.375rem 0; font-size: var(--t2); font-weight: 600; }
.more span { display: flex; align-items: center; gap: var(--s2); }
.more > button { min-height: 2.75rem; padding: 0 var(--s2); color: var(--purple); border-radius: var(--cap); }
.problem { text-align: center; font-size: var(--t2); }
form .main { min-height: 3rem; }
.demo { justify-self: center; display: flex; align-items: center; gap: var(--s2); min-height: 3rem; padding: 0 1.5rem 0 1.125rem; font-weight: 600; }
.link { position: absolute; left: 50%; bottom: calc(var(--edge-bottom) + 1.25rem); translate: -50%; display: flex; align-items: center; gap: .4375rem; min-height: 2.25rem; padding: 0 var(--s4); font-size: .8125rem; font-weight: 600; white-space: nowrap; --thin: .7; }
.link i { width: .5rem; height: .5rem; border-radius: 50%; background: var(--alert); }
.link i.ok { background: #3d9a5f; }
.link i.wait { background: #a59dab; }
.link button { min-height: 2.25rem; margin-right: -.375rem; padding: 0 .375rem; color: var(--purple); font-weight: 600; }
@media (max-height: 699px) { .link { position: static; translate: none; width: fit-content; margin: -5.25rem auto 1rem; } }
</style>
