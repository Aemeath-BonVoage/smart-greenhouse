<!-- 手动控制设备：设定开度与时长，到时恢复自动控制 -->
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ask } from '../lib/ask'
import { vBlock } from '../lib/block'
import { useCommand } from '../lib/command'
import { isGuarded, isManual, NAME, ON_OFF, openText } from '../lib/devices'
import { fmt, long } from '../lib/format'
import { useHouse } from '../stores/house'
import { useSession } from '../stores/session'
import { DEVICES, type Device } from '../types'
import PickOne from './PickOne.vue'
import SayResult from './SayResult.vue'
import SheetBox from './SheetBox.vue'
import ValueSlider from './ValueSlider.vue'

const open = defineModel<boolean>({ required: true })
const p = defineProps<{ zone: number; device: Device }>()
const house = useHouse(), session = useSession(), { run, busy, bad, text, clear } = useCommand()

const i = computed(() => DEVICES.indexOf(p.device)), z = computed(() => house.state!.zones[p.zone - 1])
const twoWay = computed(() => ON_OFF.has(p.device)), manual = computed(() => isManual(z.value.manual, i.value))
const u = ref(0), minutes = ref(60)
const spans = [{ value: 30, text: '30 分钟' }, { value: 60, text: '1 小时' }, { value: 120, text: '2 小时' }, { value: 240, text: '4 小时' }, { value: 0, text: '不限时' }]
watch(open, on => {
  clear()
  if (!on) return
  u.value = twoWay.value ? Number(manual.value ? z.value.u[i.value] >= 0.5 : z.value.u[i.value] < 0.5) : Math.round(z.value.u[i.value] * 20) / 20
  minutes.value = 60
}, { immediate: true })
/** 不可手动控制的原因。通信中断时由控制器判定：读数无效但从站仍有响应的分区可以控制 */
const no = computed(() => session.whySend || (isGuarded(z.value, p.device) ? '安全保护生效中，该设备暂不可手动控制' : ''))

const now = computed(() => {
  const how = openText(p.device, z.value.u[i.value])
  if (isGuarded(z.value, p.device)) return `安全保护生效中，${how}，暂不可手动控制`
  return manual.value ? `手动控制，${how}，${z.value.left[i.value] ? `${long(z.value.left[i.value])}后恢复自动` : '不限时'}` : `自动控制，${how}`
})
const until = computed(() => (minutes.value ? `${long(minutes.value)}` : '不限时'))
const what = computed(() => (twoWay.value ? (u.value ? '开启' : '关闭') : `设为 ${fmt.open(u.value)}`))

async function send(value: number | null) {
  if (value && p.device === 'heat' && !(await ask({
    title: '手动开启加热？', yes: '开启', text: `${house.name(p.zone)}加热${what.value}，${minutes.value ? `${long(minutes.value)}后恢复自动控制` : '直至手动恢复自动控制'}。手动期间不受温度设定约束，仅在棚温达到 35 ℃ 时由安全保护关闭。`,
  }))) return
  if (await run({ type: 'device', zone: p.zone, device: p.device, value, ...(value !== null && minutes.value ? { minutes: minutes.value } : {}) })) {
    open.value = false
    session.saved(value === null ? '已恢复自动控制' : '已执行')
  }
}
</script>

<template>
  <SheetBox v-model="open" :title="`${house.name(zone)}${NAME[device]}`">
    <div class="now"><p class="soft even">{{ now }}</p><button v-if="manual" v-block="session.whySend" class="btn" :disabled="busy" @click="send(null)">恢复自动</button></div>
    <section>
      <h3>手动控制</h3>
      <PickOne v-if="twoWay" v-model="u" label="开关状态" :options="[{ value: 1, text: '开启' }, { value: 0, text: '关闭' }]" />
      <template v-else>
        <p class="figure even big">{{ Math.round(u * 100) }}<small>%</small></p>
        <ValueSlider :label="`${NAME[device]}开度`" :min="0" :max="100" :step="5" :value="Math.round(u * 100)" :say="fmt.open(u)" @drag="u = $event / 100" />
      </template>
    </section>
    <section><h3>持续时间</h3><PickOne v-model="minutes" class="spans" label="持续时间" :options="spans" /></section>
    <template #foot>
      <SayResult :text="text" :busy="busy" :bad="bad" />
      <button v-block="no" class="btn main even" :disabled="busy" @click="send(u)">{{ what }}，{{ until }}</button>
    </template>
  </SheetBox>
</template>

<style scoped>
.now { display: flex; align-items: center; justify-content: space-between; gap: var(--s4); }
.now .btn { flex: none; }
section { display: grid; gap: var(--s2); }
.big { text-align: center; font-size: 3.25rem; line-height: 1.1; letter-spacing: -.02em; }
small { margin-left: .25rem; font: 600 1.125rem var(--font); color: var(--ink-2); }
.spans :deep(label) { padding: 0 .25rem; }
</style>
