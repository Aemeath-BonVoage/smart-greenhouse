<!-- 导航栏：桌面端位于左侧，手机端位于底部 -->
<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { vLens } from '../lib/lens'
import { useHouse } from '../stores/house'
import AppIcon, { type IconName } from './AppIcon.vue'
import SlideThumb from './SlideThumb.vue'

const pages: { to: string; text: string; icon: IconName }[] = [
  { to: '/', text: '总览', icon: 'house' }, { to: '/messages', text: '消息', icon: 'bell' }, { to: '/control', text: '控制', icon: 'control' },
  { to: '/data', text: '数据', icon: 'chart' }, { to: '/me', text: '我的', icon: 'person' },
]
const house = useHouse(), route = useRoute()
const at = computed(() => pages.findIndex(p => route.path === p.to || (p.to !== '/' && route.path.startsWith(`${p.to}/`))))
const unseen = computed(() => house.unseen.length)
</script>

<template>
  <nav v-lens aria-label="主导航" class="glass">
    <div class="rail">
      <SlideThumb :at="at" :of="pages.length" />
      <RouterLink v-for="(p, i) in pages" :key="p.to" :to="p.to" :class="{ on: i === at }" :aria-current="i === at ? 'page' : undefined"><AppIcon :name="p.icon" :size="26" />{{ p.text }}
        <b v-if="p.to === '/messages' && unseen" class="even" :class="{ mild: house.mild }">{{ unseen > 99 ? '99+' : unseen }}<span class="sr">条报警未处理</span></b>
      </RouterLink>
    </div>
  </nav>
</template>

<style scoped>
nav {
  position: fixed; z-index: 20; left: var(--side-l); right: var(--side-r);
  bottom: max(.875rem, calc(var(--edge-bottom) - .375rem)); padding: .3125rem; max-width: 30rem; margin: 0 auto; --thin: .66;
}
.rail { position: relative; display: flex; --thumb: rgb(255 255 255 / .8); }
a {
  position: relative; flex: 1; display: grid; justify-items: center; align-content: center; gap: .0625rem; min-height: 3.25rem; border-radius: var(--cap);
  color: var(--ink); font-size: var(--t1); font-weight: 600; text-decoration: none; transition: color var(--quick), scale var(--spring);
}
a:active { scale: .92; }
a.on { color: var(--purple); }
b { position: absolute; top: .1875rem; left: calc(50% + .375rem); min-width: 1.125rem; padding: 0 .3125rem; border-radius: var(--cap); background: var(--alert); color: #fff; font-size: .6875rem; line-height: 1.125rem; text-align: center; }
.mild { background: var(--gold-ink); }

@media (min-width: 960px) {
  nav { left: calc(1.25rem + var(--edge-left)); right: auto; bottom: auto; top: calc(50% - 5.5rem); translate: 0 -50%; padding: .375rem; --thin: .5; }
  .rail { flex-direction: column; --x: 0; --y: 1; --thumb-r: 2rem; }
  a { flex: none; width: 4rem; min-height: 4rem; gap: .125rem; font-size: .8125rem; border-radius: 2rem; }
}
@media (min-width: 960px) and (max-height: 780px) { nav { top: calc(50% - 6.25rem); } a { min-height: 3.5rem; } }
</style>
