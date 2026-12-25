<!-- 事件记录：校准、通信中断与恢复、控制器重启 -->
<script setup lang="ts">
import { computed, ref } from 'vue'
import AppIcon from '../../components/AppIcon.vue'
import DriftScale from '../../components/DriftScale.vue'
import ListState from '../../components/ListState.vue'
import PickOne from '../../components/PickOne.vue'
import { dayName, dayOf, hm } from '../../lib/format'
import { byDay } from '../../lib/group'
import { eventText } from '../../lib/words'
import { useHouse } from '../../stores/house'

const house = useHouse()
const kinds = [{ value: 'all', text: '全部' }, { value: 'check', text: '校准' }, { value: 'lost', text: '通信' }, { value: 'boot', text: '控制器' }]
const KIND = { doubt: 'check', check: 'check', late: 'check', lost: 'lost', found: 'lost', boot: 'boot', update: 'boot' } as const
const kind = ref('all')
const days = computed(() => byDay(house.events.list.filter(e => kind.value === 'all' || KIND[e.type] === kind.value), e => e.t))
const today = computed(() => dayOf(house.time))
const none = computed(() => (house.events.list.length && !house.events.end ? `最近 ${house.events.list.length} 条事件中无此类事件` : '暂无事件'))
</script>

<template>
  <section class="sheet">
    <PickOne v-model="kind" class="kinds" label="事件类型" :options="kinds" />
    <template v-for="g in days" :key="g.day">
      <h2>{{ dayName(g.day, today) }}</h2>
      <ol>
        <li v-for="e in g.list" :key="e.n" :class="e.type">
          <time class="even">{{ hm(e.t) }}</time>
          <span class="dot"><AppIcon :name="e.type" :size="20" /></span>
          <div class="what"><h3>{{ eventText(e, house.name).title }}</h3><p>{{ eventText(e, house.name).detail }}</p></div>
          <DriftScale v-if="e.type === 'check'" :before="e.before" :after="e.after" />
        </li>
      </ol>
    </template>
    <ListState v-if="!days.length" :busy="house.events.busy || !house.events.loaded && !house.events.wrong" :wrong="house.events.wrong" @again="house.events.reload()"><b>{{ none }}</b></ListState>
    <button v-if="!house.events.end && house.events.loaded" class="btn more" :disabled="house.events.busy" @click="house.events.older()">加载更多</button>
    <p v-if="days.length && house.events.wrong" class="problem small">加载失败：{{ house.events.wrong }}</p>
  </section>
</template>

<style scoped>
.sheet { padding-block: 1.25rem; }
.kinds { width: fit-content; }
h2 { margin: var(--s5) 0 var(--s2); font-size: var(--t2); color: var(--ink-2); }
li { display: grid; grid-template-columns: 2.75rem 2.25rem minmax(0, 1fr); gap: 0 var(--s3); }
time { padding-top: .4375rem; font-size: var(--t2); font-weight: 600; color: var(--ink-2); }
.dot { grid-row: span 2; position: relative; display: grid; justify-items: center; align-content: start; }
.dot svg { z-index: 1; width: 2.25rem; height: 2.25rem; padding: .5rem; border-radius: 50%; background: #efebf1; color: var(--ink); }
.dot::after { content: ""; position: absolute; top: 2.5rem; bottom: .25rem; width: 2px; border-radius: 1px; background: rgb(42 36 48 / .1); }
li:last-child .dot::after { display: none; }
.doubt .dot svg, .late .dot svg { background: var(--gold-wash); color: var(--gold-ink); }
.lost .dot svg { background: #5b5462; color: #fff; }
.check .dot svg, .update .dot svg { background: #f1e4f0; color: var(--purple); }
.what { padding: .375rem 0 1.125rem; }
p { font-size: var(--t2); color: var(--ink-2); }
li > :last-child:not(.what) { grid-column: 3; margin: -1rem 0 1.125rem; }
.more { width: 100%; }
@media (min-width: 960px) {
  li { grid-template-columns: 3.25rem 2.25rem minmax(0, 1fr) 24rem; }
  .dot { grid-row: auto; }
  li > :last-child:not(.what) { grid-column: 4; margin: .5rem 0 0; }
}
@media (max-width: 959px) {
  .kinds { width: 100%; }
  li { position: relative; grid-template-columns: 2.25rem minmax(0, 1fr); }
  time { position: absolute; right: 0; top: .0625rem; font-weight: 400; }       /* 时间移至右侧，为文字留出宽度 */
  li > :last-child:not(.what) { grid-column: 2; }
}
</style>
