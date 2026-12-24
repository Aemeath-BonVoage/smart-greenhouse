<!-- 读数、校正值与真值的对比曲线。真值仅由仿真程序提供 -->
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { GAP, num } from '../lib/format'
import { useHistory } from '../lib/history'
import { useHouse } from '../stores/house'
import type { Column, History } from '../types'
import ChartBox from './ChartBox.vue'
import ListState from './ListState.vue'
import PickOne from './PickOne.vue'

const house = useHouse()
const kinds = [{ value: 'RH', text: '湿度' }, { value: 'CO2', text: 'CO₂' }, { value: 'T', text: '温度' }, { value: 'soil', text: '土壤水分' }] as const
const kind = ref<(typeof kinds)[number]['value']>('RH')
const HOURS = 12
const zone = ref((house.state?.zones ?? []).reduce((best, z, i, all) => (Math.abs(z.RH - z.RHfix) > Math.abs(all[best].RH - all[best].RHfix) ? i : best), 0) + 1)      // 默认显示偏差最大的分区
watch([() => house.zone, () => house.acts.length], () => { zone.value = house.zone })      // 切换分区或触发扰动后，显示对应分区
const zones = computed(() => (house.state?.zones ?? []).map((_, i) => ({ value: i + 1, text: house.name(i + 1) })))
const { data, wrong, load } = useHistory(() => (house.now === null ? null : { key: String(zone.value), zone: zone.value, from: house.now - HOURS * 60, to: house.now }))

const SHOW = {
  RH: { title: '湿度/%RH', unit: '%RH', digits: 1, least: 10, fixed: (h: History): Column | null => h.RHfix },
  CO2: { title: 'CO₂/ppm', unit: 'ppm', digits: 0, least: 200, fixed: (h: History): Column | null => h.CO2fix },
  T: { title: '温度/℃', unit: '℃', digits: 1, least: 4, fixed: () => null },
  soil: { title: '土壤水分/%', unit: '%', digits: 1, least: 8, fixed: () => null },
}
const view = computed(() => SHOW[kind.value])
const lines = computed(() => {
  const h = data.value, fixed = h && view.value.fixed(h)
  return !h ? [] : [{ name: '真值', color: 'var(--blue)', values: h.truth[kind.value] }, { name: '读数', color: 'var(--gold)', values: h[kind.value] }, ...(fixed ? [{ name: '校正值', color: 'var(--purple)', values: fixed }] : [])]
})
/** 平均绝对误差，不含通信中断期间 */
const gap = (a: Column, b: Column) => {
  const d = a.flatMap((v, i) => (v == null || b[i] == null ? [] : [Math.abs(v - b[i]!)]))
  return d.length ? d.reduce((s, v) => s + v, 0) / d.length : null
}
const gaps = computed(() => lines.value.slice(1).map(l => ({ name: l.name, by: gap(l.values, lines.value[0].values) })))
</script>

<template>
  <section class="sheet">
    <header><h2>真值对比</h2><PickOne v-model="zone" label="分区" :options="zones" /><PickOne v-model="kind" label="对比项" :options="[...kinds]" /></header>
    <template v-if="data && data.t.length > 1">
      <p class="gaps"><span v-for="g in gaps" :key="g.name">{{ g.name }}平均误差 <b class="figure even">{{ num(g.by, view.digits) }}</b>{{ GAP }}{{ view.unit }}</span></p>
      <ChartBox :title="view.title" :t="data.t" :lines="lines" :digits="view.digits" :least="view.least" :high="210" :now="house.now ?? 0" />
    </template>
    <ListState v-else :busy="!data && !wrong" :wrong="wrong" :rows="3" @again="load"><b>暂无数据</b></ListState>
  </section>
</template>

<style scoped>
section { display: grid; gap: var(--s3); padding-block: 1.125rem; }
header { display: flex; flex-wrap: wrap; align-items: center; gap: var(--s2) var(--s4); }
h2 { margin-right: auto; }
.gaps { display: flex; flex-wrap: wrap; gap: 0 var(--s6); color: var(--ink-2); }
b { font-size: 1.625rem; color: var(--ink); }
@media (max-width: 959px) { header .pick { width: 100%; } }
</style>
