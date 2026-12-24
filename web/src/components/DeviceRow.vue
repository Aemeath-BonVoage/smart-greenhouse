<!-- 设备状态行，点击后可修改 -->
<script setup lang="ts">
import { computed } from 'vue'
import { isManual, NAME, openText } from '../lib/devices'
import { long } from '../lib/format'
import { DEVICES, type Device, type ZoneState } from '../types'
import AppIcon from './AppIcon.vue'

const p = defineProps<{ z: ZoneState; device: Device }>()
defineEmits<{ open: [] }>()
const i = computed(() => DEVICES.indexOf(p.device)), manual = computed(() => isManual(p.z.manual, i.value))
const mode = computed(() => (!manual.value ? '自动' : p.z.left[i.value] ? `手动，剩余 ${long(p.z.left[i.value])}` : '手动，不限时'))
</script>

<template>
  <li>
    <button class="row" :class="{ manual }" aria-haspopup="dialog" @click="$emit('open')">
      <AppIcon :name="device" :size="26" /><b>{{ NAME[device] }}</b>
      <span class="mode even">{{ mode }}</span>
      <i :style="{ '--k': z.u[i] }" />
      <span class="end even">{{ openText(device, z.u[i]) }}</span><AppIcon name="arrow" :size="18" />
    </button>
  </li>
</template>

<style scoped>
.row { display: grid; grid-template-columns: auto 5rem 11rem minmax(0, 1fr) 3.5rem auto; min-height: 3.625rem; }
.row > :first-child:is(svg) { color: var(--ink-2); }
.manual > :first-child:is(svg) { color: var(--purple); }
.mode { font-weight: 400 !important; font-size: var(--t2); color: var(--ink-2); }
.manual .mode { justify-self: start; padding: .125rem .625rem; border-radius: var(--cap); background: #f1e4f0; color: var(--purple); font-weight: 600 !important; }
i { height: .375rem; border-radius: var(--cap); background: linear-gradient(90deg, var(--bar, rgb(42 36 48 / .34)) calc(var(--k) * 100%), rgb(42 36 48 / .1) 0); }
.manual { --bar: var(--purple); }
.end { color: var(--ink) !important; font-weight: 650; }
@media (max-width: 959px) {
  .row { grid-template-columns: auto minmax(0, 1fr) auto auto; gap: .125rem var(--s3); padding-block: .625rem; }
  .row > :first-child { grid-row: 1 / 3; }
  .mode { grid-column: 2; grid-row: 2; justify-self: start; }
  .end { grid-column: 3; grid-row: 1; }
  .row > :last-child { grid-column: 4; grid-row: 1 / 3; }
  i { grid-column: 3; grid-row: 2; width: 4.5rem; }
}
</style>
