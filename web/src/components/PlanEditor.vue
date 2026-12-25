<!-- 设定计划编辑器，下发后等待控制器响应 -->
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { vBlock } from '../lib/block'
import { useCommand } from '../lib/command'
import { fmt, hm } from '../lib/format'
import { modeOf, MODES, MOST, type PlanMode, recast, RH_RANGE, samePlan, slotAt, sorted, split, T_RANGE, wrongWith } from '../lib/plan'
import { useHouse } from '../stores/house'
import { useSession } from '../stores/session'
import type { Slot } from '../types'
import AppIcon from './AppIcon.vue'
import NumStep from './NumStep.vue'
import PickOne from './PickOne.vue'
import PlanChart from './PlanChart.vue'
import SayResult from './SayResult.vue'
import SheetBox from './SheetBox.vue'

const open = defineModel<boolean>({ required: true })
const house = useHouse(), session = useSession(), { run, busy, bad, text, clear } = useCommand()
const plan = ref<Slot[]>([]), mode = ref<PlanMode>('same')
watch(open, on => {
  clear()
  if (!on) return
  plan.value = house.state!.plan.map(s => [...s] as Slot)
  mode.value = modeOf(plan.value)
})

/** 编辑期间各时段保持原位，避免输入起始时间时顺序改变；图表、校验和下发时按时间排序 */
const order = computed(() => sorted(plan.value))
const pick = computed({ get: () => mode.value, set: m => { mode.value = m; plan.value = recast(order.value, m) } })
const wrong = computed(() => wrongWith(plan.value))
const high = computed(() => house.wetLimit !== null && plan.value.some(s => s[2] >= house.wetLimit!))
const same = computed(() => !!house.state && samePlan(order.value, house.state.plan))
const title = (i: number) => (mode.value === 'same' ? '全天' : mode.value === 'daynight' ? (order.value[slotAt(order.value, 720)] === plan.value[i] ? '白天' : '夜间') : `时段 ${i + 1}`)

function set(i: number, k: 0 | 1 | 2, v: number) {
  const next = plan.value.map(s => [...s] as Slot)
  next[i][k] = v
  plan.value = next
}
function time(i: number, e: Event) {
  const [h, m] = (e.target as HTMLInputElement).value.split(':').map(Number)
  if (Number.isFinite(h + m)) set(i, 0, h * 60 + m)
}
async function send() {
  if (await run({ type: 'plan', plan: order.value })) {
    open.value = false
    session.saved('设定计划已生效')
  }
}
</script>

<template>
  <SheetBox v-model="open" title="设定计划" wide>
    <PickOne v-model="pick" label="时段划分" :options="MODES" />
    <PlanChart v-if="plan.length" :plan="order" :minute="house.now === null ? null : house.now % 1440" />
    <ul class="list">
      <li v-for="(s, i) in plan" :key="i">
        <b>{{ title(i) }}</b>
        <label v-if="mode !== 'same'"><span class="sr">{{ title(i) }}</span>起始<input type="time" step="300" :value="hm(s[0])" @change="time(i, $event)"></label>
        <NumStep :label="`${title(i)}温度`" unit="℃" :min="T_RANGE[0]" :max="T_RANGE[1]" :step="0.5" :model-value="s[1]" @update:model-value="set(i, 1, $event)" />
        <NumStep :label="`${title(i)}湿度`" unit="%RH" :min="RH_RANGE[0]" :max="RH_RANGE[1]" :step="1" :model-value="s[2]" @update:model-value="set(i, 2, $event)" />
        <button v-if="mode === 'custom' && plan.length > 1" class="btn round drop" :aria-label="`删除${title(i)}`" @click="plan = plan.filter((_, n) => n !== i)"><AppIcon name="trash" :size="20" /></button>
      </li>
    </ul>
    <button v-if="mode === 'custom' && plan.length < MOST" class="btn" @click="plan = split(order)"><AppIcon name="plus" :size="20" />添加时段</button>
    <p v-if="wrong" class="problem small" role="alert">{{ wrong }}</p>
    <p v-else-if="high" class="problem small">湿度设定不低于报警阈值 {{ fmt.RH(house.wetLimit) }}，将持续触发报警</p>
    <template #foot>
      <SayResult :text="text" :busy="busy" :bad="bad" />
      <button v-block="session.whySend" class="btn main" :disabled="busy || same || !!wrong" @click="send">保存计划</button>
    </template>
  </SheetBox>
</template>

<style scoped>
.list { background: rgb(255 255 255 / .8); }
li { display: grid; grid-template-columns: 1fr auto auto; align-items: center; gap: .375rem var(--s3); padding: .75rem .875rem .75rem 1.125rem; }
label { justify-self: end; display: flex; align-items: center; gap: .375rem; color: var(--ink-2); }
input { min-height: 2.75rem; padding: 0 .75rem; border: 0; border-radius: var(--cap); background: var(--fill); font: 650 1rem var(--figure); color: var(--ink); }
.step { grid-column: 1 / -1; justify-content: space-between; }
.step :deep(output) { flex: 1; }
.drop { grid-area: 1 / 3; color: var(--alert-ink); }
@media (min-width: 700px) {
  li { grid-template-columns: 4rem 1fr auto auto 2.75rem; }
  li:not(:has(label)) .step:nth-child(2) { grid-column: 3; }
  .step { grid-column: auto; }
  label { justify-self: start; }
  .drop { grid-area: auto / 5; }
}
</style>
