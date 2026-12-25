<!-- “我的”：宽屏为左侧目录、右侧内容，手机端分级显示 -->
<script setup lang="ts">
import { computed, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppIcon, { type IconName } from '../components/AppIcon.vue'
import PickOne from '../components/PickOne.vue'
import { fresh } from '../lib/app'
import { ask } from '../lib/ask'
import { LEVELS, type Level } from '../lib/sensor'
import { useSpot, wide } from '../lib/wide'
import { ROLES } from '../lib/words'
import { useHouse } from '../stores/house'
import { useSession } from '../stores/session'
import { useStage } from '../stores/stage'

interface Item { to: string; text: string; icon: IconName; say?: string; mild?: boolean }
const house = useHouse(), session = useSession(), stage = useStage(), route = useRoute(), router = useRouter()
const deep = computed(() => route.path !== '/me')
useSpot(() => deep.value)
watch(wide, on => { if (on && !deep.value) router.replace('/me/house') })                    // 由窄屏变为宽屏时，右侧内容区不留空

const sensors = computed(() => {
  const of = (l: Level) => house.sensors.filter(s => s.level === l).length, worst = (['lost', 'old', 'check', 'watch'] as const).find(of)
  return !house.sensors.length ? {} : worst ? { say: `${of(worst)} 个${LEVELS[worst].name}`, mild: true } : { say: '正常' }
})
const groups = computed<Item[][]>(() => [
  [
    { to: 'house', text: '大棚资料', icon: 'house', say: house.settings?.name },
    { to: 'sensors', text: '传感器状态', icon: 'sensor', ...sensors.value },
    { to: 'controller', text: '控制器', icon: 'chip', say: house.info ? (house.online.esp32 ? house.info.version : '离线') : undefined, mild: !!house.info && !house.online.esp32 },
  ],
  [
    { to: 'rules', text: '报警设置', icon: 'alarm' }, { to: 'notify', text: '通知设置', icon: 'bell' },
    ...(session.owner ? [{ to: 'members', text: '成员', icon: 'people' } as Item] : []),
  ],
  [{ to: 'account', text: '修改密码', icon: 'lock' }, { to: 'help', text: '使用帮助', icon: 'doubt' }, { to: 'privacy', text: '隐私政策', icon: 'privacy' }, { to: 'about', text: '关于', icon: 'info', say: fresh.value && '有新版本', mild: true }],
  ...(house.film || house.online.sim ? [[{ to: 'desk', text: '仿真控制台', icon: 'stage' } as Item]] : []),
])

async function leave() {
  if (house.film || await ask({ title: '退出登录？', text: '本机缓存的数据将一并清除。', yes: '退出', bad: true })) session.leave()
}
</script>

<template>
  <div class="page">
    <div class="head" :class="{ deep }"><h1>我的</h1></div>
    <div class="two">
      <nav aria-label="我的" :class="{ deep }">
        <header class="list"><p class="row who"><i><AppIcon name="person" :size="26" /></i><span>{{ session.name }}<small>{{ house.film ? '演示模式' : ROLES[session.role].name }}</small></span></p></header>
        <div v-for="(g, i) in groups" :key="i" class="list">
          <RouterLink v-for="x in g" :key="x.to" :to="`/me/${x.to}`" class="row" :class="{ on: route.path === `/me/${x.to}` }">
            <AppIcon :name="x.icon" /><b>{{ x.text }}</b><span class="end even" :class="{ mild: x.mild }">{{ x.say }}</span><AppIcon name="arrow" :size="18" />
          </RouterLink>
          <div v-if="i === 1" class="row"><AppIcon name="whole" /><b>总览视图</b>
            <PickOne class="end" :model-value="stage.flat ? 'flat' : 'solid'" label="总览视图" :options="[{ value: 'solid', text: '三维' }, { value: 'flat', text: '平面' }]" @update:model-value="stage.setFlat($event === 'flat')" />
          </div>
        </div>
        <button class="list out" @click="leave"><AppIcon name="exit" />{{ house.film ? '退出演示' : '退出登录' }}</button>
      </nav>
      <RouterView v-slot="{ Component }"><Transition name="deep" mode="out-in"><component :is="Component" class="detail" /></Transition></RouterView>
    </div>
  </div>
</template>

<style scoped>
.two { display: grid; gap: var(--s5); align-items: start; }
nav { display: grid; gap: var(--s4); min-width: 0; }
.who { min-height: 4.5rem; }
.who i { display: grid; place-items: center; width: 3rem; height: 3rem; border-radius: 50%; background: #f1e4f0; color: var(--purple); }
.who span { display: grid; font-size: 1.125rem; line-height: 1.35; }
small { font: 400 var(--t2) var(--font); color: var(--ink-2); }
.on, .on:hover { background: rgb(99 6 95 / .08) !important; }
.mild { color: var(--gold-ink) !important; font-weight: 600; }
.end.pick :deep(label) { min-height: 2.25rem; }
.out { display: flex; align-items: center; justify-content: center; gap: var(--s2); min-height: 3.25rem; color: var(--alert-ink); font-weight: 600; transition: background var(--quick), scale var(--spring); }
.out:hover { background: #fff; }
.out:active { scale: .97; }
@media (min-width: 960px) { nav { gap: var(--s3); } nav .row:not(.who) { min-height: 3rem; } .out { min-height: 3rem; } .two { grid-template-columns: 19rem minmax(0, 1fr); } .detail { max-width: 56rem; } .row > .end + svg { display: none; } }
@media (max-width: 959px) { .deep { display: none; } .end.pick :deep(label) { min-height: 2.5rem; } }
</style>
