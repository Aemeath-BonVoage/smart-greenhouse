<!-- 数值步进器，长按连续变化 -->
<script setup lang="ts">
import { onBeforeUnmount } from 'vue'
import { num } from '../lib/format'
import AppIcon from './AppIcon.vue'

const p = defineProps<{ label: string; unit: string; min: number; max: number; step: number }>()
const v = defineModel<number>({ required: true })
const digits = Number.isInteger(p.step) ? 0 : 1

/** 按步长取整：16.1 增加一档为 16.5 */
function move(by: number) {
  const k = v.value / p.step
  v.value = Number(Math.min(p.max, Math.max(p.min, (by > 0 ? Math.floor(k + 1e-6) + 1 : Math.ceil(k - 1e-6) - 1) * p.step)).toFixed(4))
}
let timer: ReturnType<typeof setTimeout> | undefined, held = false
function press(by: number) {
  held = false
  const go = (wait: number) => { timer = setTimeout(() => { held = true; move(by); go(90) }, wait) }
  go(420)
}
const lift = () => clearTimeout(timer)
onBeforeUnmount(lift)
</script>

<template>
  <div class="step" role="group" :aria-label="label">
    <button v-for="by in [-1, 1]" :key="by" type="button" class="btn round" :style="{ order: by }" :aria-label="`${by < 0 ? '减小' : '增大'}${label}`" :disabled="by < 0 ? v <= min : v >= max"
      @pointerdown="press(by)" @pointerup="lift" @pointerleave="lift" @pointercancel="lift" @contextmenu.prevent @click="held || move(by); held = false">
      <AppIcon :name="by < 0 ? 'minus' : 'plus'" :size="20" />
    </button>
    <output class="figure even">{{ num(v, digits || (v % 1 ? 1 : 0)) }}<small>{{ unit }}</small></output>
  </div>
</template>

<style scoped>
.step { color: var(--ink) !important; display: flex; align-items: center; gap: var(--s1); touch-action: manipulation; user-select: none; }
output { min-width: 5.25rem; text-align: center; font-size: 1.25rem; }
small { margin-left: .1875rem; font: 600 .8125rem var(--font); color: var(--ink-2); }
</style>
