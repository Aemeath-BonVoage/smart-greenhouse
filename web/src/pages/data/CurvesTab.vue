<!-- 历史曲线，各图共用时间轴与光标 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, ref, useTemplateRef, watch } from 'vue'
import AppIcon, { type IconName } from '../../components/AppIcon.vue'
import DeviceBand from '../../components/DeviceBand.vue'
import LineChart, { type Line } from '../../components/LineChart.vue'
import ListState from '../../components/ListState.vue'
import NoData from '../../components/NoData.vue'
import PickOne from '../../components/PickOne.vue'
import { nearest } from '../../data/history'
import { sayError } from '../../data/source'
import { ALARMS, alarmTitle } from '../../lib/alarms'
import { vBlock } from '../../lib/block'
import { NAME } from '../../lib/devices'
import { DAY, dayOf, fmt, hm, long, md, num, when } from '../../lib/format'
import { useHistory } from '../../lib/history'
import { saveText } from '../../lib/save'
import { minutesOf, minutesOn, summary } from '../../lib/summary'
import { timeTicks } from '../../lib/ticks'
import { say } from '../../lib/toast'
import { eventText } from '../../lib/words'
import { useHouse } from '../../stores/house'
import { useSession } from '../../stores/session'
import { type Column, DEVICES } from '../../types'

const LEFT = 44, RIGHT = 10                                      // 与 LineChart 的左边距一致
const house = useHouse(), session = useSession()
const zones = computed(() => (house.state?.zones ?? []).map((_, i) => ({ value: i + 1, text: house.name(i + 1) })))
const spans = [{ value: 360, text: '6 小时' }, { value: DAY, text: '1 天' }, { value: 3 * DAY, text: '3 天' }, { value: 7 * DAY, text: '7 天' }, { value: 30 * DAY, text: '30 天' }]
const minutes = ref(DAY), end = ref<number | null>(null)         // end：显示范围的终点，null 表示跟随当前时刻
watch(minutes, () => { end.value = null })
const until = computed(() => end.value ?? house.now ?? 0)
const { data, full, wrong, load } = useHistory(() => (house.now === null ? null : { key: `${house.zone}/${minutes.value}/${end.value}`, zone: house.zone, from: until.value - minutes.value, to: until.value }))
function turn(by: number) {
  const to = until.value + by * minutes.value
  end.value = to >= (house.now ?? 0) ? null : to
}

// 以时间轴元素的宽度作为图宽
const plot = useTemplateRef<HTMLElement>('plot'), width = ref(0)
const size = new ResizeObserver(([e]) => { width.value = e.contentRect.width })
watch(plot, el => { size.disconnect(); if (el) size.observe(el) })
onBeforeUnmount(() => size.disconnect())

const t = computed(() => data.value?.t ?? []), from = computed(() => t.value[0] ?? 0), to = computed(() => Math.max(from.value + 1, t.value.at(-1) ?? 0))
const x = computed(() => { const [a, k] = [from.value, (width.value - LEFT - RIGHT) / (to.value - from.value)]; return (m: number) => LEFT + (m - a) * k })
const axis = computed(() => timeTicks(from.value, to.value, Math.max(3, Math.floor(width.value / 88)), house.now ?? to.value))
const merged = computed(() => (t.value.length > 1 ? Math.round(t.value[1] - t.value[0]) : 1))

// 光标记录时刻而非数据点序号，数据推进时位置不变
const at = ref<number | null>(null)
watch([minutes, end], () => { at.value = null })
const i = computed(() => (at.value === null || !t.value.length ? -1 : nearest(t.value, at.value)))
const shown = computed(() => (i.value < 0 ? t.value.length - 1 : i.value))
function point(e: PointerEvent) {
  const b = plot.value!.getBoundingClientRect(), k = (e.clientX - b.left - LEFT) / (b.width - LEFT - RIGHT)
  at.value = k < -0.03 || k > 1.03 ? null : from.value + Math.min(1, Math.max(0, k)) * (to.value - from.value)
}

const READ = 'var(--gold)', FIXED = 'var(--purple)'
const charts = computed(() => {
  const h = data.value, line = (name: string, color: string, values: Column): Line => ({ name, color, values }), limit = house.wetLimit
  return !h?.t.length ? [] : [
    { name: '湿度/%RH', digits: 1, least: 14, high: 148, rules: limit === null ? [] : [{ value: limit, text: `报警阈值 ${limit} %RH` }], lines: [line('传感器读数', READ, h.RH), line('校正值', FIXED, h.RHfix)] },
    { name: '温度/℃', digits: 1, least: 4, high: 84, lines: [line('温度', FIXED, h.T)] },
    { name: 'CO₂/ppm', digits: 0, least: 200, high: 84, lines: [line('传感器读数', READ, h.CO2), line('校正值', FIXED, h.CO2fix)] },
    { name: '土壤水分/%', digits: 0, least: 12, high: 84, lines: [line('土壤水分', FIXED, h.soil)] },
  ]
})
/** 各图的统计值，使用未合并的数据计算 */
const sums = computed(() => { const h = full.value; return h ? [h.RHfix, h.T, h.CO2fix, h.soil].map(summary) : [] })
const over = computed(() => (full.value && house.wetLimit !== null ? minutesOf(full.value.t, full.value.RHfix, v => v > house.wetLimit!) : null))
const opened = computed(() => (full.value ? full.value.u.map(u => minutesOn(full.value!.t, u)) : []))

// 在湿度图顶部标记该分区的报警、校准与通信中断。事件不足时向前加载
interface Mark { t: number; icon: IconName; text: string; tone: string }
const marks = computed<Mark[]>(() => [
  ...house.alarms.list.filter(a => a.zone === house.zone && a.kind !== 'lost').map(a => ({ t: a.t, icon: ALARMS[a.kind].icon, text: alarmTitle(a, house.name), tone: a.level ? 'bad' : 'mild' })),
  ...house.events.list.filter(e => 'zone' in e && e.zone === house.zone && (e.type === 'check' || e.type === 'lost')).map(e => ({ t: e.t, icon: e.type as IconName, text: eventText(e, house.name).title, tone: e.type })),
].filter(m => m.t >= from.value && m.t <= to.value))
let pages = 0
watch([from, () => house.events.list.length], () => {
  if (house.events.end || house.events.busy || pages >= 4 || !data.value || (house.events.list.at(-1)?.t ?? 0) <= from.value) return
  pages++
  house.events.older()
})
/** 光标附近最近的一条标记，显示在表头 */
const near = computed(() => {
  const far = (m: Mark) => Math.abs(m.t - (at.value ?? -Infinity)), m = marks.value.length ? marks.value.reduce((a, b) => (far(b) < far(a) ? b : a)) : undefined
  return m && far(m) < (to.value - from.value) / 90 ? m : undefined
})

const saving = ref(false)
async function save() {
  saving.value = true
  const a = Math.max(until.value - minutes.value, 0), stamp = (m: number) => `${md(dayOf(m))}${hm(m).replace(':', '')}`
  await house.source!.csv(a, until.value).then(text => saveText(`${house.settings?.name ?? '大棚'} ${stamp(a)}至${stamp(until.value)}.csv`, text)).catch(e => say(sayError(e), true))
  saving.value = false
}

/** 供屏幕阅读器使用的说明 */
const spoken = computed(() => `${when(t.value[shown.value], house.now)}，` + charts.value.map(c => `${c.name.split('/')[0]} ${num(c.lines.at(-1)!.values[shown.value], c.digits)}`).join('，'))
</script>

<template>
  <NoData v-if="house.now === null" />
  <div v-else class="sheet figure-sheet">
    <header>
      <PickOne v-model="house.zone" label="分区" :options="zones" />
      <PickOne v-model="minutes" label="时间范围" :options="spans" />
      <div class="turn"><button class="btn round" aria-label="前一时段" @click="turn(-1)"><AppIcon name="back" :size="20" /></button><button class="btn round" aria-label="后一时段" :disabled="end === null" @click="turn(1)"><AppIcon name="arrow" :size="20" /></button></div>
      <button v-block="session.away" class="btn save" :disabled="saving" @click="save"><AppIcon name="save" :size="20" />{{ saving ? '正在导出' : '导出表格' }}</button>
    </header>
    <template v-if="charts.length">
      <p class="time"><time class="figure even">{{ when(t[shown], house.now) }}</time><span v-if="near" class="near"><AppIcon :name="near.icon" :size="18" />{{ near.text }}</span><span v-else class="soft small">{{ i >= 0 ? '光标处' : end === null ? '最新' : '' }}</span><span v-if="merged > 1 && !wrong" class="soft small note">{{ long(merged) }}平均值</span><button v-if="i >= 0" class="back" @click="at = null">{{ end === null ? '回到最新' : '回到末尾' }}</button></p>
      <input class="sr" type="range" aria-label="选择时刻" :aria-valuetext="spoken" :min="0" :max="t.length - 1" :value="shown" @input="at = t[+($event.target as HTMLInputElement).value]" @blur="at = null">

      <div class="plots" @pointermove="point" @pointerdown="point" @pointercancel="at = null" @pointerleave="$event.pointerType === 'mouse' && (at = null)">
        <section v-for="(c, n) in charts" :key="c.name">
          <div class="rail">
            <h2>{{ c.name }}</h2>
            <dl class="even"><div v-for="l in c.lines" :key="l.name"><dt><i :style="{ background: l.color }" />{{ l.name }}</dt><dd>{{ num(l.values[shown], c.digits) }}</dd></div></dl>
            <p v-if="sums[n]" class="sum even">平均 {{ num(sums[n]!.mean, c.digits) }}，{{ num(sums[n]!.low, c.digits) }}～{{ num(sums[n]!.high, c.digits) }}<span v-if="n === 0 && over !== null">超限 {{ long(over) }}</span></p>
          </div>
          <div>
            <p v-if="n === 0" class="marks"><span v-for="m in marks" :key="m.t + m.icon" :class="m.tone" :style="{ left: `${x(m.t)}px` }" :title="`${when(m.t, house.now)} ${m.text}`"><AppIcon :name="m.icon" :size="14" /></span></p>
            <LineChart v-if="width" :lines="c.lines" :t="t" :x="x" :width="width - RIGHT" :height="c.high" :least="c.least" :digits="c.digits" :at="i" :rules="c.rules" />
          </div>
        </section>

        <section class="devices">
          <h2 class="band"><p><span>设备</span><span>开度</span><span>累计运行</span></p></h2>
          <div v-for="(d, k) in DEVICES" :key="d" class="band">
            <p class="even"><span>{{ NAME[d] }}</span><b>{{ fmt.open(data!.u[k][shown]) }}</b><span>{{ opened[k] ? long(opened[k]) : '—' }}</span></p>
            <DeviceBand :values="data!.u[k]" :t="t" :width="width - LEFT - RIGHT" />
          </div>
        </section>

        <footer ref="plot" class="even"><span v-for="m in axis" :key="m.t" :class="{ day: m.t % DAY === 0 }" :style="{ left: `${x(m.t)}px` }">{{ m.text }}</span></footer>
        <i v-if="i >= 0" class="cursor" :style="{ left: `calc(var(--rail) + ${x(t[i])}px)` }" />
      </div>
      <p v-if="wrong" class="problem small" role="alert">{{ wrong }}，当前显示上次加载的数据 <button class="btn press" @click="load">重试</button></p>
    </template>
    <ListState v-else :busy="!data && !wrong" :wrong="wrong" :rows="6" @again="load"><b>该时段无数据</b></ListState>
  </div>
</template>

<style scoped>
.figure-sheet { --rail: 13rem; background: #fafafc; padding: 1.125rem var(--s5) var(--s2); }
.figure-sheet:has(> input:focus-visible) { outline: 3px solid var(--gold); outline-offset: 2px; }
header { display: flex; align-items: center; flex-wrap: wrap; gap: var(--s2) var(--s4); }
.turn { display: flex; gap: var(--s2); }
.turn .btn { width: 2.625rem; height: 2.625rem; min-height: 0; }
.save { min-height: 2.625rem; margin-left: auto; padding: 0 1.125rem 0 var(--s3); font-size: var(--t2); }
.time { display: flex; align-items: baseline; gap: var(--s2); margin-top: var(--s2); }
.time time { font-size: var(--t4); }
.back { display: none; margin-left: auto; padding: .25rem .5rem; color: var(--purple); font-size: var(--t2); font-weight: 600; }
@media (hover: none) { .back { display: block; } }            /* 触屏操作结束后光标保留，提供按钮取消 */
.near { display: flex; align-items: center; gap: .25rem; align-self: center; font-size: var(--t2); font-weight: 600; }
section { display: grid; grid-template-columns: var(--rail) minmax(0, 1fr); padding: .25rem 0; }
h2 { font-size: var(--t2); }
dl { margin-top: .125rem; padding-right: var(--s5); font-size: .8125rem; }
dl div { display: flex; justify-content: space-between; align-items: center; gap: var(--s2); line-height: 1.6; }
dt { display: flex; align-items: center; gap: .4375rem; color: var(--ink-2); }
dt i { width: .875rem; height: .25rem; border-radius: var(--cap); }
dd { font-weight: 650; font-size: var(--t2); }
.sum span { display: block; }
.sum { margin-top: .125rem; font-size: var(--t1); line-height: 1.5; color: var(--ink-2); }
.marks { position: relative; height: 1.375rem; }
.marks span { position: absolute; display: grid; place-items: center; width: 1.25rem; height: 1.25rem; translate: -50%; border-radius: 50%; background: #f1e4f0; color: var(--purple); }
.marks span::after { content: ""; position: absolute; top: 100%; left: 50%; width: 1px; height: 9.25rem; background: currentColor; opacity: .3; }
.marks .bad { background: #fbe2dc; color: var(--alert-ink); }
.marks .mild { background: #f3e6cf; color: var(--gold-ink); }
.marks .lost { background: #dcd8df; color: #4a4452; }
.devices { display: block; }
.band { display: grid; grid-template-columns: var(--rail) minmax(0, 1fr); align-items: center; height: 1.125rem; padding-right: 10px; }
h2.band { margin-bottom: .125rem; }
.band p { display: grid; grid-template-columns: 1fr 3rem 4.75rem; text-align: right; padding-right: var(--s5); font-size: .8125rem; font-weight: 400; color: var(--ink-2); }
.band p :first-child { text-align: left; }
.band b { font-weight: 600; color: var(--ink); }
.band canvas { margin-left: 44px; width: calc(100% - 44px); }
footer { position: sticky; bottom: 0; z-index: 2; height: 1.75rem; margin-left: var(--rail); background: linear-gradient(transparent, #fafafc 30%); font-size: var(--t1); color: var(--ink-2); }
footer span { position: absolute; bottom: .25rem; translate: -50%; white-space: nowrap; }
footer .day { color: var(--ink); font-weight: 650; }
.plots { position: relative; touch-action: pan-y; }
.cursor { position: absolute; z-index: 1; top: .5rem; bottom: 1.75rem; width: 1px; background: rgb(42 36 48 / .5); pointer-events: none; }
.note { margin-left: auto; }
.note + .back { margin-left: 0; }

@media (max-width: 959px) {
  .figure-sheet { --rail: 0px; padding: var(--s3) .375rem var(--s3) var(--s3); }
  header { padding-right: .375rem; }
  header > .pick { flex: 1 1 100%; }
  header > .pick :deep(label) { padding: 0 .125rem; }
  section, .band { grid-template-columns: minmax(0, 1fr); }
  .rail { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 0 var(--s3); padding-right: var(--s2); }
  dl { display: flex; flex-wrap: wrap; gap: 0 var(--s3); margin: 0; padding: 0; }
  dl div { gap: .3125rem; }
  .band { height: auto; padding: .125rem 10px .25rem 0; }
  .band p { grid-template-columns: 4rem 3rem 1fr; padding: 0 0 .125rem 44px; }
  .time { padding-right: var(--s2); }
  .time:has(.back) .note { display: none; }
  .note + .back { margin-left: auto; }
  .sum { width: 100%; }
  .sum span { display: inline; margin-left: .75rem; }
  footer { bottom: calc(4.75rem + var(--edge-bottom)); }
  .cursor { top: 1.75rem; }
}
</style>
