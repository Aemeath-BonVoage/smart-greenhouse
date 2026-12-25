<!-- 控制页：设定计划、设备、巡检小车。指令均等待控制器响应 -->
<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppIcon from '../components/AppIcon.vue'
import DeviceRow from '../components/DeviceRow.vue'
import DeviceSheet from '../components/DeviceSheet.vue'
import NoData from '../components/NoData.vue'
import PickOne from '../components/PickOne.vue'
import PlanChart from '../components/PlanChart.vue'
import PlanEditor from '../components/PlanEditor.vue'
import SayResult from '../components/SayResult.vue'
import { vBlock } from '../lib/block'
import { useCommand } from '../lib/command'
import { guardText } from '../lib/devices'
import { ago, fmt } from '../lib/format'
import { modeOf, MODES } from '../lib/plan'
import { carText } from '../lib/words'
import { useHouse } from '../stores/house'
import { useSession } from '../stores/session'
import { DEVICES, type Device } from '../types'

const house = useHouse(), session = useSession(), route = useRoute(), router = useRouter()
const zones = computed(() => (house.state?.zones ?? []).map((_, i) => ({ value: i + 1, text: house.name(i + 1) })))
const auto = useCommand(), car = useCommand()
const editing = ref(false), device = ref<Device>('heat'), sheet = ref(false)

/** 由报警详情跳转而来时直接打开对应设备 */
onMounted(async () => {
  const want = route.query.device as Device
  if (!DEVICES.includes(want) || !house.state) return
  await router.replace('/control')                               // 弹窗会写入一条历史记录，须在地址更新后打开，否则返回时弹窗再次出现
  open(want)
})
function open(d: Device) {
  device.value = d
  sheet.value = true
}

const mean = (f: 'T' | 'RHfix') => {
  const ok = house.state!.zones.filter(z => !z.lost)
  return ok.length ? ok.reduce((a, z) => a + z[f], 0) / ok.length : null
}
const hands = computed(() => (house.state?.zones ?? []).reduce((n, z) => n + DEVICES.filter((_, i) => z.manual >> i & 1).length, 0))
const checked = (zone: number) => {
  const e = house.events.list.find(x => x.type === 'check' && x.zone === zone)
  return e ? `${ago(house.time - e.t)}校准` : !house.events.loaded ? '' : house.events.end ? '暂无校准记录' : '近期无校准记录'
}
</script>

<template>
  <div class="page">
    <div class="head"><h1>控制</h1><p v-if="!session.hands" class="soft">当前账号为只读权限</p></div>
    <div v-if="house.state" class="two">
      <div class="left">
        <section class="sheet plan">
          <header><h2>设定计划</h2><span class="soft small">{{ MODES.find(m => m.value === modeOf(house.state!.plan))!.text }}</span></header>
          <PlanChart :plan="house.state.plan" :minute="house.state.t % 1440" />
          <dl class="even">
            <div><dt>当前设定</dt><dd>{{ fmt.T(house.state.set.T) }}</dd><dd>{{ fmt.RH(house.state.set.RH) }}</dd></div>
            <div><dt>各区平均</dt><dd>{{ fmt.T(mean('T')) }}</dd><dd>{{ fmt.RH(mean('RHfix')) }}</dd></div>
          </dl>
          <button v-if="session.hands" v-block="session.whySend" class="btn main" @click="editing = true">编辑计划</button>
        </section>
        <section class="sheet car">
          <header><h2>巡检小车</h2><p class="soft small">{{ !house.online.car ? '离线' : house.car ? carText(house.car, house.name) : '暂无状态' }}</p></header>
          <ul>
            <li v-for="z in zones" :key="z.value"><b>{{ z.text }}</b><span class="soft small">{{ checked(z.value) }}</span>
              <button v-if="session.hands" v-block="session.whySend || (!house.online.car ? '小车离线，无法派车' : house.sensors[z.value - 1]?.level === 'lost' ? '该分区通信中断，恢复后方可校准' : '')" class="btn" :aria-label="`派小车校准 ${z.text}`" :disabled="car.busy.value" @click="car.run({ type: 'car', zone: z.value })">派车</button>
            </li>
          </ul>
          <SayResult :text="car.text.value" :busy="car.busy.value" :bad="car.bad.value" />
        </section>
      </div>
      <section class="devices">
        <header class="sheet"><h2>设备</h2><PickOne v-model="house.zone" label="分区" :options="zones" />
          <p v-if="house.state.zones[house.zone - 1].guard" class="problem small"><AppIcon name="guard" :size="20" />{{ guardText(house.state.zones[house.zone - 1]) }}</p>
          <p v-else-if="house.state.zones[house.zone - 1].lost" class="soft small"><AppIcon name="lost" :size="20" />传感器通信中断，设备保持中断前的开度</p>
        </header>
        <ul class="list"><DeviceRow v-for="d in DEVICES" :key="d" :z="house.state.zones[house.zone - 1]" :device="d" @open="open(d)" /></ul>
        <footer class="sheet">
          <p class="soft small">{{ hands ? `${hands} 台设备处于手动控制` : '全部设备为自动控制' }}</p>
          <SayResult :text="auto.text.value" :busy="auto.busy.value" :bad="auto.bad.value" />
          <button v-if="session.hands" v-block="session.whySend" class="btn" :disabled="!hands || auto.busy.value" @click="auto.run({ type: 'auto' })">全部恢复自动</button>
        </footer>
      </section>
      <DeviceSheet v-model="sheet" :zone="house.zone" :device="device" />
      <PlanEditor v-model="editing" />
    </div>
    <NoData v-else />
  </div>
</template>

<style scoped>
.two, .left { display: grid; gap: var(--s4); align-content: start; min-width: 0; }
section > header { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: var(--s2) var(--s4); }
.plan { display: grid; gap: var(--s4); padding-block: 1.25rem; }
dl { display: grid; gap: .25rem; }
dl div { display: grid; grid-template-columns: 1fr 5rem 6rem; text-align: right; }
dt { color: var(--ink-2); text-align: left; }
dd { font-weight: 650; }
.car { padding-bottom: var(--s3); }
.car li { display: flex; align-items: center; gap: var(--s3); min-height: 3.5rem; }
.car li + li { border-top: 1px solid var(--hair); }
.car .btn { margin-left: auto; padding: 0 1.25rem; }
/* 设备卡片由表头、列表、表尾三段拼接 */
.devices { align-self: start; }
.devices > header { padding: 1rem 1.125rem 1rem 1.5rem; border-radius: var(--r2) var(--r2) 0 0; }
.devices .problem, .devices header .soft { width: 100%; display: flex; align-items: center; gap: var(--s2); }
.devices > ul { border-radius: 0; border-block: 1px solid var(--hair); }
.devices > footer { display: flex; flex-wrap: wrap; align-items: center; gap: var(--s2) var(--s4); padding: .75rem 1.125rem .75rem 1.5rem; border-radius: 0 0 var(--r2) var(--r2); }
.devices footer .btn { margin-left: auto; }
@media (min-width: 1100px) { .two { grid-template-columns: 26rem minmax(0, 1fr); } }
@media (max-width: 1099px) { .left { display: contents; } .car { order: 1; } }      /* 单列布局时设备排在小车之前 */
@media (max-width: 959px) { .devices > header .pick { width: 100%; } }
</style>
