<!-- 事件卡片：依次显示报警、派车、测量、校正的进度；无事件时仅显示小车状态。
    桌面端位于顶部居中，横向排列；手机端纵向排列 -->
<script setup lang="ts">
import { hm } from '../lib/format'
import { vLens } from '../lib/lens'
import type { Story } from '../lib/story'
import { carText } from '../lib/words'
import { useHouse } from '../stores/house'
import type { CarState } from '../types'
import AppIcon from './AppIcon.vue'

defineProps<{ story: Story | null; car: CarState | null }>()
const house = useHouse()
</script>

<template>
  <section v-if="story || car" v-lens class="pane" :class="{ open: story }" aria-label="当前事件">
    <header>
      <h2 v-if="story">{{ story.title }}</h2>
      <p v-if="car"><AppIcon name="car" :size="22" />小车{{ house.online.car ? carText(car, house.name) : '离线' }}</p>
    </header>
    <div class="fold"><div>
      <ol v-if="story" aria-live="polite">
        <li v-for="(s, i) in story.steps" :key="i" :class="s.state">
          <i /><span class="lines">{{ s.text }}</span><time class="even">{{ s.at === null || s.state === 'next' ? '' : hm(s.at) }}</time>
        </li>
      </ol>
    </div></div>
  </section>
</template>

<style scoped>
section { border-radius: 1.375rem; padding: 0 1.125rem; overflow: clip; }
.open { border-radius: var(--r2); }
header { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 0 var(--s4); min-height: 2.75rem; }
h2 { font-size: 1.125rem; }
.open h2 { padding: .625rem 0 .25rem; }
p { display: flex; align-items: center; gap: var(--s2); font-size: var(--t2); font-weight: 600; }
.open p { font-weight: 400; }
.fold { display: grid; grid-template-rows: 0fr; transition: grid-template-rows var(--spring); }
.open .fold { grid-template-rows: 1fr; }
.fold > div { overflow: hidden; min-height: 0; }
ol { padding: .25rem 0 .875rem; }
li { --dot: #aaa1b0; position: relative; display: grid; grid-template-columns: 1rem 1fr auto; gap: .625rem; padding: .3125rem 0; font-size: var(--t2); line-height: 1.45; transition: color var(--quick); }
time { color: var(--ink-2); font-size: .8125rem; }
i { position: relative; }
i::before { content: ""; position: absolute; z-index: 1; left: .1875rem; top: .3125rem; width: .625rem; height: .625rem; border-radius: 50%; background: #fff; box-shadow: inset 0 0 0 2px var(--dot); transition: background var(--quick), box-shadow var(--quick), scale var(--spring); }
li:not(:last-child) i::after { content: ""; position: absolute; left: calc(.5rem - 1px); top: .75rem; bottom: -.9375rem; width: 2px; background: rgb(42 36 48 / .14); transition: background var(--quick); }
.done i::before { background: var(--purple); box-shadow: none; }
li.done:not(:last-child) i::after { background: var(--purple); }
.now { font-weight: 650; }
.now i::before { background: var(--gold); box-shadow: 0 0 0 .25rem rgb(184 128 41 / .28); scale: 1.15; animation: wait 1.8s ease-in-out infinite; }
.next { color: var(--ink-2); }
@keyframes wait { 50% { box-shadow: 0 0 0 .5rem rgb(184 128 41 / .1); } }

@media (min-width: 960px) {
  header { flex-wrap: nowrap; white-space: nowrap; }
  .open h2 { padding: 0; }
  section { width: max-content; transition: width var(--spring), border-radius var(--spring); }
  .open { width: min(47rem, 100vw - var(--taken)); }
  ol { display: flex; gap: var(--s3); padding: .125rem 0 1rem; }
  li { flex: 1 1 0; grid-template-columns: 1fr; align-content: start; gap: 0; padding: 0; font-size: .8125rem; }
  i { height: 1.25rem; }
  i::before { left: .125rem; }
  li:not(:last-child) i::after { left: .5rem; right: calc(-.875rem - 1px); top: calc(.625rem - 1px); bottom: auto; width: auto; height: 2px; }
  time { min-height: 1.25rem; }
}
@media (min-width: 960px) and (max-width: 1239px) { .lines { word-break: normal; } }       /* 单列过窄，不足以容纳短句 */
</style>
