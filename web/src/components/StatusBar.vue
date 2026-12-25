<!-- 右上角状态栏：大棚时间、报警数量、连接状态。连接中断时下方显示数据的更新时间 -->
<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ago, when } from '../lib/format'
import { vLens } from '../lib/lens'
import { useHouse } from '../stores/house'
import AppIcon from './AppIcon.vue'

const house = useHouse(), route = useRoute()
const tick = ref(Date.now()), timer = setInterval(() => { tick.value = Date.now() }, 5000)
onUnmounted(() => clearInterval(timer))

const failed = ref(false)                                        // 曾经连接后断开，不含首次连接过程
watch(() => house.link, l => { failed.value = l.up ? false : failed.value || l.retryAt !== null }, { immediate: true })
const away = computed(() => !house.film && failed.value)

const label = computed(() => {
  if (house.film) return { text: '演示', tone: 'film' }
  if (!house.link.up) return failed.value ? { text: '已断开', tone: 'bad' } : { text: '连接中', tone: 'wait' }
  if (!house.houses?.length || !house.ready) return { text: '已连接', tone: 'ok' }
  return house.online.esp32 ? { text: '在线', tone: 'ok' } : { text: '控制器离线', tone: 'bad' }
})
/** 通知外层是否显示提示条，以便内容下移 */
const emit = defineEmits<{ cut: [on: boolean] }>()
const strip = computed(() => {
  const upto = house.state && !house.online.esp32 ? `数据更新至${when(house.state.t, house.time)}` : ''              // 控制器离线时，以最近一次上报的时间为准
  if (away.value) return [navigator.onLine ? '服务器连接中断' : '网络不可用', upto || house.at && `显示${ago((Math.max(tick.value, Date.now()) - house.at) / 60_000).replace(/^\d/, ' $&')}的数据`].filter(Boolean).join('，')
  return !house.film && house.link.up && house.ready && upto ? `控制器离线，${upto}` : ''
})
watch(() => !!strip.value, on => emit('cut', on), { immediate: true })
</script>

<template>
  <header :class="{ home: route.path === '/', tall: house.story }">
    <div v-lens class="glass bar">
      <Transition name="pop"><RouterLink v-if="house.unseen.length" to="/messages/alarms" class="badge wide" :class="{ mild: house.mild }"><AppIcon name="alarm" :size="16" />{{ house.unseen.length }} 条报警</RouterLink></Transition>
      <time v-if="route.path !== '/' && house.now !== null" class="figure even wide">{{ when(house.now, house.time) }}</time>
      <p><i :class="label.tone" />{{ label.text }}</p>
    </div>
    <Transition name="pop">
      <div v-if="strip" class="glass strip" role="status">
        <AppIcon name="offline" :size="20" /><span>{{ strip }}</span>
        <button v-if="away" class="btn main press" @click="house.source?.hurry()">立即重连</button>
      </div>
    </Transition>
  </header>
</template>

<style scoped>
header {
  position: fixed; z-index: 15; top: var(--head); right: var(--side-r); left: var(--side-l);
  display: grid; justify-items: end; gap: var(--s2); pointer-events: none;
}
header > * { pointer-events: auto; }
.bar { display: flex; align-items: center; gap: var(--s3); min-height: 2.75rem; padding: 0 var(--s4); font-size: var(--t2); white-space: nowrap; --thin: .66; }
time { font-size: var(--t3); }
p { display: flex; align-items: center; gap: .4375rem; font-weight: 600; }
i { width: .5rem; height: .5rem; border-radius: 50%; background: #3d9a5f; }
.film { background: var(--gold); }
.bad { background: var(--alert); }
.wait { background: #a59dab; }
.badge { margin-left: -.5rem; text-decoration: none; }
.bar .wide { display: none; }
.strip { display: flex; align-items: center; gap: var(--s2); min-height: 2.75rem; padding: .25rem var(--s4); border-radius: 1.5rem; font-size: var(--t2); font-weight: 600; background: rgb(255 246 226 / .92); color: var(--gold-ink); }
.strip:has(button) { padding-right: .1875rem; }
.strip .btn { flex: none; margin-left: auto; min-height: 2.375rem; padding: 0 var(--s4); }
@media (max-width: 959px) { .strip { width: 100%; } }
@media (min-width: 960px) {
  header { top: 1.25rem; right: calc(1.25rem + var(--edge-right)); left: auto; }
  header:not(.home) { grid-auto-flow: column; }
  header:not(.home) .strip { order: -1; }                        /* 普通页面右侧有按钮时排在其左侧 */
  .home.tall .strip { flex-wrap: wrap; width: 14rem; }           /* 顶部卡片展开时，仅占用其右侧的宽度 */
  .home.tall .strip span { flex: 1 1 8rem; }
  .bar { --thin: .5; }
  .bar .wide { display: inline-flex; }
}
</style>
