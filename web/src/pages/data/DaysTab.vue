<!-- 日报：温湿度、光照与用量，含前一日对比和近 7 日趋势 -->
<script setup lang="ts">
import { computed, onUnmounted, ref, shallowRef, watch } from 'vue'
import AppIcon from '../../components/AppIcon.vue'
import DayRow, { type Bar } from '../../components/DayRow.vue'
import ListState from '../../components/ListState.vue'
import NoData from '../../components/NoData.vue'
import PickOne from '../../components/PickOne.vue'
import { sayError } from '../../data/source'
import { dayName, dayOf, fmt, GAP, long, md, num, weekday } from '../../lib/format'
import { daySum, type DaySum, LIGHT_GOAL } from '../../lib/usage'
import { useHouse } from '../../stores/house'
import type { DayReport } from '../../types'

const KEEP = 30                                                  // 最多可回看的天数
const house = useHouse(), today = computed(() => (house.now === null ? null : dayOf(house.time)))
const last = computed(() => (house.now === null ? null : dayOf(house.now)))                    // 最近上报的日期，控制器长期离线时仍可查看此前的日报
const list = shallowRef<DayReport[] | null>(null), wrong = ref(''), zone = ref(0), day = ref<number | null>(null)
const zones = computed(() => [{ value: 0, text: '整棚' }, ...(house.state?.zones ?? []).map((_, i) => ({ value: i + 1, text: house.name(i + 1) }))])

let upto: number | null = null, round = 0                        // 已获取数据的截止时间；查询的次数，仅最近一次的结果有效
async function load() {
  const mine = ++round
  if (today.value === null || last.value === null || !house.source) return
  upto = house.now
  try {
    const days = await house.source.days(last.value - KEEP, last.value)
    if (mine !== round) return
    list.value = days
    wrong.value = ''
    // 默认显示昨日，仅有当日数据时显示今日，均无数据时显示最近一日。首次查询完成前，当前日期可能取自本机缓存
    const has = list.value.map(d => d.day)
    if (house.ready) day.value ??= [today.value - 1, today.value].find(d => has.includes(d)) ?? has.at(-1) ?? today.value
  } catch (e) { if (mine === round) wrong.value = sayError(e) }
}
watch(() => house.id, () => { list.value = day.value = null })
watch(() => [house.id, today.value, last.value, house.ready, house.link.up, house.settings], load, { immediate: true })
/** 显示当日时，数据有更新则重新获取 */
const timer = setInterval(() => { if (day.value === today.value && upto !== house.now && house.link.up && !document.hidden) load() }, 10_000)
onUnmounted(() => clearInterval(timer))

const sumOf = (d: number) => { const r = list.value?.find(x => x.day === d); return r && house.settings ? daySum(r, zone.value, house.settings) : null }
const first = computed(() => list.value?.[0]?.day ?? 0)
const now = computed(() => (day.value === null ? null : sumOf(day.value)))
/** 前一日，用于对比。当日尚未结束，不与全天数据对比 */
const before = computed(() => (day.value === null || day.value === today.value ? null : sumOf(day.value - 1)))
/** 近 7 日，所选日期尽量位于最右侧 */
const week = computed(() => { const last = Math.min(today.value ?? 0, (day.value ?? 0) + 3), a = Math.max(last - 6, 0); return Array.from({ length: 7 }, (_, i) => a + i) })
const at = computed(() => week.value.indexOf(day.value ?? -1))

const than = (f: (s: DaySum) => number, unit: string, digits: number, up = '高', down = '低') => {
  if (!now.value || !before.value) return ''
  const d = f(now.value) - f(before.value), s = num(Math.abs(d), digits)
  return Number(s) === 0 ? '与前一日持平' : `较前一日${d > 0 ? up : down} ${s}${GAP}${unit}`
}
const ratio = (f: (s: DaySum) => number) => {
  if (!now.value || !before.value || f(before.value) < 0.05) return ''
  const k = Math.round((f(now.value) / f(before.value) - 1) * 100)
  return k === 0 ? '与前一日持平' : `较前一日${k > 0 ? '多' : '少'} ${Math.abs(k)}${GAP}%`
}
const bars = (f: (s: DaySum) => Bar) => week.value.map(d => { const s = sumOf(d); return s ? f(s) : null })
const range = (k: 'T' | 'RH' | 'CO2', say: (v: number) => string) => bars(s => ({ from: s[k][0], to: s[k][2], text: say(s[k][1]) }))
const span = (r: number[], digits: number) => `${num(r[0], digits)}～${num(r[2], digits)}`

const inside = computed(() => {
  const s = now.value!, lack = LIGHT_GOAL - s.light, whole = day.value !== today.value
  return [
    { icon: 'hot', name: '温度', value: num(s.T[1], 1), unit: '℃', more: span(s.T, 1), diff: than(x => x.T[1], '℃', 1), bars: range('T', fmt.T) },
    { icon: 'wet', name: '湿度', value: num(s.RH[1], 1), unit: '%RH', more: span(s.RH, 1), diff: than(x => x.RH[1], '%RH', 1), bars: range('RH', fmt.RH) },
    { icon: 'alarm', name: '湿度超限', value: num(s.wet), unit: '分钟', more: s.wet && !zone.value ? `最长：${house.name(s.worst)}` : `高于 ${house.settings?.alarms.wet.limit ?? 90}${GAP}%RH 的时长`, diff: than(x => x.wet, '分钟', 0, '多', '少'), bars: bars(x => ({ to: x.wet, text: long(x.wet) })), warn: s.wet > 0 },
    { icon: 'sun', name: '光照', value: num(s.light, 1), unit: 'mol/m²', more: lack > 0.75 ? (whole ? `未达标，相差 ${num(lack, 1)}` : `距目标 ${LIGHT_GOAL} 差 ${num(lack, 1)}`) : `${lack < 0.05 ? '达标' : '基本达标'}，目标 ${LIGHT_GOAL}`, diff: than(x => x.light, 'mol/m²', 1, '多', '少'), bars: bars(x => ({ to: x.light, text: fmt.light(x.light) })), goal: LIGHT_GOAL },
    { icon: 'co2', name: 'CO₂', value: num(s.CO2[1]), unit: 'ppm', more: span(s.CO2, 0), diff: than(x => x.CO2[1], 'ppm', 0), bars: range('CO2', fmt.CO2) },
  ] as const
})
const spent = computed(() => {
  const s = now.value!, one = (v: number) => num(v, v < 100 ? 1 : 0)
  return [
    { icon: 'power', name: '用电', value: one(s.power), unit: 'kWh', more: '加热与补光', diff: ratio(x => x.power), bars: bars(x => ({ to: x.power, text: `${one(x.power)} kWh` })) },
    { icon: 'drip', name: '用水', value: num(s.water), unit: 'L', more: '滴灌与喷雾', diff: ratio(x => x.water), bars: bars(x => ({ to: x.water, text: `${num(x.water)} L` })) },
    { icon: 'co2', name: 'CO₂ 用量', value: one(s.gas), unit: 'kg', more: '气瓶供给', diff: ratio(x => x.gas), bars: bars(x => ({ to: x.gas, text: `${one(x.gas)} kg` })) },
  ] as const
})
/** 当日概述 */
const headline = computed(() => {
  const s = now.value
  if (!s) return { text: '', bad: false }
  const { cold, hot } = house.settings!.alarms
  const bad = [s.wet > 0 && `湿度超限 ${long(s.wet)}`, day.value !== today.value && LIGHT_GOAL - s.light > 0.75 && `光照不足 ${num(LIGHT_GOAL - s.light, 1)}${GAP}mol/m²`, s.T[0] < (cold.limit ?? 10) && `最低温度 ${fmt.T(s.T[0])}`, s.T[2] > (hot.limit ?? 33) && `最高温度 ${fmt.T(s.T[2])}`].filter(Boolean)
  return { text: bad.join('，') || (day.value === today.value ? '截至目前各项指标正常' : '温度、湿度、光照均正常'), bad: bad.length > 0 }
})
</script>

<template>
  <NoData v-if="house.now === null" />
  <div v-else class="days">
    <div class="bar">
      <PickOne v-model="zone" label="分区" :options="zones" />
      <div v-if="day !== null" class="turn">
        <button class="btn round" aria-label="前一日" :disabled="day <= first" @click="day--"><AppIcon name="back" :size="20" /></button>
        <p><b>{{ dayName(day, today!) }}</b><span class="soft small">{{ dayName(day, today!) === md(day, today!) ? '' : md(day) }} {{ weekday(day) }}</span></p>
        <button class="btn round" aria-label="后一日" :disabled="day >= today!" @click="day++"><AppIcon name="arrow" :size="20" /></button>
      </div>
    </div>
    <template v-if="now">
      <h2 class="headline"><AppIcon :name="headline.bad ? 'info' : 'check'" :size="24" />{{ headline.text }}</h2>
      <div class="two">
        <section class="sheet"><header><h2>环境</h2><p class="week" aria-hidden="true"><span v-for="(d, k) in week" :key="d" :class="{ on: k === at }">{{ weekday(d).slice(1) }}</span></p></header><ul><DayRow v-for="r in inside" :key="r.name" v-bind="r" :at="at" /></ul></section>
        <section class="sheet"><header><h2>能耗与用量</h2><p class="week" aria-hidden="true"><span v-for="(d, k) in week" :key="d" :class="{ on: k === at }">{{ weekday(d).slice(1) }}</span></p></header><ul><DayRow v-for="r in spent" :key="r.name" v-bind="r" :at="at" /></ul><p class="soft small">按设备运行时间与额定值估算</p></section>
      </div>
    </template>
    <div v-else class="sheet"><ListState :busy="(!list || day === null) && !wrong" :wrong="wrong" @again="load"><b>当日无数据</b></ListState></div>
  </div>
</template>

<style scoped>
.days { display: grid; gap: var(--s4); }
.bar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: var(--s3); }
.turn { display: flex; align-items: center; gap: var(--s2); }
.turn p { display: flex; align-items: baseline; justify-content: center; gap: var(--s2); min-width: 11rem; }
.turn b { font-size: 1.125rem; }
.turn .btn { background: rgb(255 255 255 / .7); }
.headline { display: flex; align-items: center; gap: var(--s2); }
.headline svg { color: var(--purple); }
.two { display: grid; gap: var(--s4); align-items: start; }
section { padding-block: 1.125rem .5rem; }
section > header { display: flex; align-items: end; justify-content: space-between; }
.week { display: grid; grid-template-columns: repeat(7, 1fr); width: 10.5rem; font-size: var(--t1); color: var(--ink-2); text-align: center; }
.week .on { color: var(--purple); font-weight: 650; }
li + li { border-top: 1px solid var(--hair); }
section > p { padding: .5rem 0 .75rem; border-top: 1px solid var(--hair); }
@media (min-width: 1200px) { .two { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 959px) { .bar > .pick { width: 100%; } .bar :deep(label) { padding: 0 .25rem; } .turn { width: 100%; justify-content: space-between; } section > header { display: block; } .week { width: auto; margin: .375rem 0 0 2.5rem; } .headline { font-size: 1.125rem; } }
</style>
