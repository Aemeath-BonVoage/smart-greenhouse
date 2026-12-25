<!-- 三维场景不可用时的平面示意图：俯视，配色与三维场景一致 -->
<script setup lang="ts">
import { computed } from 'vue'
import { alertOf, type Trouble } from '../lib/devices'
import { num } from '../lib/format'
import { wetColor } from '../lib/wet'
import { wide } from '../lib/wide'
import type { CarState, State } from '../types'

defineProps<{ state: State; car: CarState | null; zone: number; bad: Trouble[][]; names: string[]; limit: number }>()
defineEmits<{ pick: [zone: number] }>()

/** 手机端分区较窄，名称与数值分两行。W、H 为分区尺寸，bed 为种植床宽度，其余为株数与间距 */
const g = computed(() => (wide.value
  ? { width: 668, height: 236, left: 25, top: 30, W: 150, H: 190, rim: 9, bed: 50, cols: 8, rows: 3, dx: 15.5, dy: 14 }
  : { width: 352, height: 246, left: 3, top: 44, W: 82, H: 198, rim: 6, bed: 68, cols: 4, rows: 4, dx: 16.5, dy: 15.5 }))
const x = (i: number) => g.value.left + i * (g.value.W + 6)
const plants = computed(() => {
  const { W, bed, cols, rows, dx, dy } = g.value
  return Array.from({ length: cols * rows }, (_, k) => { const row = Math.floor(k / cols); return { x: (W - (cols - 1) * dx) / 2 + k % cols * dx, y: (bed - (rows - 1) * dy) / 2 + row * dy, red: row === 1 } })
})
const beds = computed(() => { const { top, H, rim, bed } = g.value; return [top + rim + 3, top + H - rim - 3 - bed] })
const carAt = (m: number) => `translate(${x(0) + 14 + m / 48 * (4 * g.value.W - 10)}px, ${g.value.top + g.value.H / 2}px)`      // 实际通道长 48 m
</script>

<template>
  <div class="plan">
    <svg :viewBox="`0 0 ${g.width} ${g.height}`" role="group" aria-label="大棚平面图，1 区位于左侧靠门处">
      <defs><pattern id="hatch" width="10" height="10" patternTransform="rotate(45)" patternUnits="userSpaceOnUse">
        <rect width="10" height="10" fill="#8b8792" /><rect width="4" height="10" fill="#a8a4ae" />
      </pattern></defs>
      <g v-for="(z, i) in state.zones" :key="i" :class="[alertOf(bad[i])?.tone, { picked: zone === i + 1 }]" @click="$emit('pick', i + 1)">
        <rect class="slab" :x="x(i)" :y="g.top" :width="g.W" :height="g.H" rx="18" :fill="z.lost ? 'url(#hatch)' : wetColor(z.RHfix, limit)" />
        <template v-for="y in beds" :key="y">
          <rect :x="x(i) + g.rim" :y="y" :width="g.W - 2 * g.rim" :height="g.bed" rx="11" fill="#fff" />
          <circle v-for="(p, k) in plants" :key="k" :cx="x(i) + p.x" :cy="y + p.y" r="6" :fill="p.red ? '#96566b' : '#7fae4d'" />
        </template>
        <text :x="x(i) + g.W / 2" :y="g.top - (wide ? 10 : 26)">{{ names[i] }}<tspan v-if="!wide" :x="x(i) + g.W / 2" dy="16">{{ alertOf(bad[i])?.text ?? `${num(z.RHfix, 1)} %RH` }}</tspan><template v-else>　{{ alertOf(bad[i])?.text ?? `${num(z.RHfix, 1)} %RH` }}</template></text>
      </g>
      <g v-if="car" class="car" :style="{ transform: carAt(car.x) }">
        <rect x="-15" y="-10" width="30" height="20" rx="6" fill="#2a2430" /><rect x="-11" y="-7" width="18" height="14" rx="4" fill="#fff" /><circle cx="11" cy="0" r="3" fill="#e6ba6c" />
      </g>
    </svg>
  </div>
</template>

<style scoped>
.plan { display: grid; place-items: center; }
svg { width: min(100%, 66rem); max-height: 100%; }
g { cursor: pointer; }
text { text-anchor: middle; font-size: 14px; font-weight: 600; fill: var(--ink); }
.slab { stroke: transparent; stroke-width: 3; transition: fill var(--quick), stroke var(--quick); }
.picked .slab { stroke: var(--gold); }
.bad .slab { stroke: var(--alert); stroke-width: 5; animation: blink 1.1s ease-in-out infinite; }
.bad text { fill: var(--alert-ink); }
.car { cursor: default; transition: transform .22s linear; }
@media (max-width: 959px) { .plan { place-items: end center; padding: 0 .75rem 1.25rem; } text { font-size: 12.5px; } }
@keyframes blink { 50% { stroke-opacity: .25; } }
</style>
