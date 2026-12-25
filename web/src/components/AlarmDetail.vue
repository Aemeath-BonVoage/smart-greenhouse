<!-- 报警详情：报警信息、前后一小时曲线、处理建议 -->
<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { sayError } from '../data/source'
import { ALARMS, alarmDetail, alarmLines, alarmState, alarmTitle, helper, pending } from '../lib/alarms'
import { vBlock } from '../lib/block'
import { when } from '../lib/format'
import { useHistory } from '../lib/history'
import { offText } from '../lib/sensor'
import { say } from '../lib/toast'
import { useHouse } from '../stores/house'
import { useSession } from '../stores/session'
import type { Alarm } from '../types'
import AppIcon from './AppIcon.vue'
import ChartBox from './ChartBox.vue'

const p = defineProps<{ alarm: Alarm }>()
const house = useHouse(), session = useSession(), router = useRouter()
const kind = computed(() => ALARMS[p.alarm.kind]), upto = computed(() => house.now ?? p.alarm.t)            // upto：最近一次上报的时间，曲线至此为止

const AROUND = 60                                                // 前后各显示的时长，分钟
const span = computed(() => {
  const a = p.alarm
  if (!a.zone || a.kind === 'offline') return null
  return { key: String(a.end === null), zone: a.zone, from: a.t - AROUND, to: Math.min(upto.value, (a.end ?? upto.value) + AROUND) }
})
const { data, wrong } = useHistory(() => span.value)
const chart = computed(() => data.value && data.value.t.length > 1 ? alarmLines(p.alarm.kind, data.value) : null)
const rules = computed(() => (p.alarm.limit == null || p.alarm.kind === 'bias' ? [] : [{ value: p.alarm.limit, text: `阈值 ${kind.value.say(p.alarm.limit)}` }]))

/** 未恢复的偏差报警显示当前偏差，估计不可靠时不显示 */
const off = computed(() => {
  const a = p.alarm, z = a.kind === 'bias' && a.end === null ? house.state?.zones[a.zone - 1] : undefined
  return z && !z.lost && !z.doubt ? offText(z.RH - z.RHfix) : ''
})

const done = () => house.seen(session.name, p.alarm.id).then(() => session.saved('已标为已处理'), e => say(sayError(e), true))
function control() {
  house.zone = p.alarm.zone
  router.push({ path: '/control', query: { device: helper[p.alarm.kind] } })
}
</script>

<template>
  <article>
    <header>
      <span class="dot" :class="`l${alarm.level}`"><AppIcon :name="kind.icon" :size="26" /></span>
      <div><h2>{{ alarmTitle(alarm, house.name) }}</h2><p class="lines">{{ alarmDetail(alarm) }}</p><p v-if="off" class="soft even">当前{{ off }}，控制器已校正</p></div>
      <span class="badge" :class="alarm.end !== null ? 'calm' : alarm.level ? '' : 'mild'">{{ alarm.end === null ? '未恢复' : '已恢复' }}</span>
    </header>
    <p class="soft even">{{ when(alarm.t, house.time) }} 触发，{{ alarmState(alarm, house.time) }}{{ alarm.seen ? `。处理人：${alarm.seen}` : '' }}</p>

    <template v-if="span">
      <ChartBox v-if="chart" :title="chart.title" :t="data!.t" :lines="chart.lines" :digits="chart.digits" :least="chart.least" :now="house.time" :rules="rules" :band="[alarm.t, alarm.end ?? upto]" />
      <p v-else-if="wrong" class="soft small">曲线加载失败：{{ wrong }}</p>
      <i v-else class="ghost chart" />
    </template>

    <section><h3>处理建议</h3><ol><li v-for="t in kind.todo" :key="t">{{ t }}</li></ol></section>

    <footer>
      <button v-if="pending(alarm) && session.hands" v-block="session.away" class="btn main" @click="done">标为已处理</button>
      <button v-if="helper[alarm.kind]" class="btn" @click="control">前往控制</button>
      <button v-if="alarm.kind === 'bias' || alarm.kind === 'lost'" class="btn" @click="router.push('/me/sensors')">传感器状态</button>
      <button v-if="alarm.kind === 'offline'" class="btn" @click="router.push('/me/controller')">控制器状态</button>
    </footer>
  </article>
</template>

<style scoped>
article { display: grid; gap: var(--s4); padding-block: 1.25rem; }
header { display: flex; align-items: center; gap: var(--s3); }
header .badge { margin-left: auto; padding-inline: .75rem; }
.dot { flex: none; display: grid; place-items: center; width: 3.25rem; height: 3.25rem; border-radius: 50%; background: #fbe2dc; color: var(--alert-ink); }
.l2 { background: var(--alert); color: #fff; }
.l0 { background: var(--gold-wash); color: var(--gold-ink); }
.chart { height: 13rem; border-radius: var(--r); }
section { padding: var(--s4) 1.25rem; border-radius: 1.375rem; background: rgb(42 36 48 / .04); }
ol { counter-reset: n; display: grid; gap: .5rem; margin-top: var(--s2); }
li { counter-increment: n; display: grid; grid-template-columns: 1.5rem 1fr; }
li::before { content: counter(n); font-weight: 650; color: var(--purple); }
footer { display: flex; flex-wrap: wrap; gap: var(--s2) var(--s3); }
@media (max-width: 959px) { header .badge { display: none; } header h2 { font-size: 1.125rem; } footer .btn { flex: 1; min-height: 3rem; } }
</style>
