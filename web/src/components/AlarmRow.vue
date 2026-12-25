<!-- 报警列表项 -->
<script setup lang="ts">
import { computed } from 'vue'
import { sayError } from '../data/source'
import { ALARMS, alarmDetail, alarmState, alarmTitle, pending } from '../lib/alarms'
import { vBlock } from '../lib/block'
import { dayName, dayOf, hm, when } from '../lib/format'
import { say } from '../lib/toast'
import { wide } from '../lib/wide'
import { useHouse } from '../stores/house'
import { useSession } from '../stores/session'
import type { Alarm } from '../types'
import AppIcon from './AppIcon.vue'

const p = defineProps<{ alarm: Alarm; picked: boolean }>()
const house = useHouse(), session = useSession()
const todo = computed(() => pending(p.alarm) && session.hands), now = computed(() => house.time)
/** 未处理的报警不按日期分组，需显示日期；昨天以前的省略时刻 */
const at = computed(() => {
  const t = p.alarm.t, day = dayOf(t), today = dayOf(now.value)
  return !pending(p.alarm) ? hm(t) : today - day > 1 ? dayName(day, today) : when(t, now.value)
})
const done = (a: Alarm) => house.seen(session.name, a.id).then(() => { if (house.film) session.saved() }, e => say(sayError(e), true))
</script>

<template>
  <li :class="[`l${alarm.level}`, { picked, todo, over: alarm.end !== null, seen: !pending(alarm) }]">
    <span class="dot"><AppIcon :name="ALARMS[alarm.kind].icon" :size="22" /></span>
    <h3><RouterLink :to="`/messages/alarms/${alarm.id}`" :replace="wide">{{ alarmTitle(alarm, house.name) }}</RouterLink><em v-if="alarm.level === 2 && alarm.end === null">紧急</em></h3>
    <p class="how">{{ alarmDetail(alarm) }}</p>
    <p class="state lines">{{ alarmState(alarm, now) }}</p>
    <time class="even">{{ at }}</time>
    <button v-if="todo" v-block="session.away" class="btn" @click="done(alarm)">标为已处理</button>
  </li>
</template>

<style scoped>
li { position: relative; display: grid; grid-template-columns: 2.5rem minmax(0, 1fr) auto; gap: 0 var(--s3); padding: .875rem 1.125rem; transition: background var(--quick); }
li:hover { background: rgb(42 36 48 / .03); }
.picked, .picked:hover { background: rgb(99 6 95 / .07); }
h3, .how, .state { grid-column: 2; }
.state { grid-row: 3; }
.dot { grid-row: 1 / 4; display: grid; place-items: center; width: 2.5rem; height: 2.5rem; border-radius: 50%; background: #fbe2dc; color: var(--alert-ink); }
.l2 .dot { background: var(--alert); color: #fff; }
.l0 .dot { background: var(--gold-wash); color: var(--gold-ink); }
.over.seen .dot { background: var(--fill); color: var(--ink-2); }
a { color: inherit; text-decoration: none; }
a::after { content: ""; position: absolute; inset: 0; }
a:focus-visible { outline: 0; }
a:focus-visible::after { outline: 3px solid var(--gold); outline-offset: -3px; border-radius: var(--r2); }
h3 { font-weight: 650; }
em { margin-left: .375rem; padding: 0 .4375rem; border-radius: var(--cap); background: var(--alert); color: #fff; font: 650 .75rem/1.25rem var(--font); display: inline-block; }
p { font-size: var(--t2); color: var(--ink-2); line-height: 1.45; }
time { grid-area: 1 / 3; justify-self: end; font-size: .8125rem; color: var(--ink-2); padding-top: .125rem; white-space: nowrap; }
.btn { position: relative; grid-area: 2 / 3 / 4; align-self: end; min-height: 2.5rem; padding: 0 var(--s4); font-size: var(--t2); }
/* 窄屏时标题与按钮各占一行的右侧，互不限制宽度；未恢复的报警已显示持续时长，省略触发时间 */
@media (max-width: 959px) {
  li { grid-template-columns: 2.5rem minmax(0, 1fr); }
  h3, time { grid-row: 1; }
  time { grid-column: 2; }
  .how { grid-row: 2; }
  .over h3 { padding-right: 4.75rem; }
  li:not(.over) time { display: none; }
  .state { align-self: center; }
  .todo .state { padding-right: 7.25rem; }
  .btn { grid-area: 3 / 2; justify-self: end; min-height: 2.75rem; }
}
</style>
