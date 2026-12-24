<!-- 分区湿度表，轮廓为大棚横截面，左端 60 %RH，右端 100 %RH -->
<script setup lang="ts">
import { computed } from 'vue'
import { archPath, profile } from '../lib/arch'
import { useEased } from '../lib/ease'
import { fmt, num } from '../lib/format'

const p = defineProps<{ fixed: number; read: number; limit: number | null; lost: boolean }>()
const S = 15, FROM = 60, TO = 100                                // 每米对应 15 个绘图单位

const place = (rh: number) => Math.min(1, Math.max(0, (rh - FROM) / (TO - FROM)))
const spot = (rh: number, out = 1) => { const [z, y] = profile(place(rh)); return { x: z * S * out, y: -y * S * out } }
const fixed = useEased(() => p.fixed), read = useEased(() => p.read)
const mark = computed(() => (p.limit === null ? null : [0.87, 1.12, 1.28].map(k => spot(p.limit!, k))))
const wet = computed(() => p.limit !== null && !p.lost && p.fixed > p.limit)
const say = computed(() => p.lost ? '通信中断，无湿度数据' : `湿度校正值 ${fmt.RH(p.fixed)}，传感器读数 ${fmt.RH(p.read)}${p.limit === null ? '' : `，报警阈值 ${fmt.RH(p.limit)}`}`)
</script>

<template>
  <svg viewBox="-66 -72 134 78" role="img" :aria-label="say" :class="{ wet, lost }">
    <path class="track" :d="archPath(S)" />
    <path v-if="!lost" class="value" :d="archPath(S, 0, Math.max(0.01, place(fixed)))" />
    <template v-if="mark">
      <line :x1="mark[0].x" :y1="mark[0].y" :x2="mark[1].x" :y2="mark[1].y" />
      <text class="max" :x="mark[2].x + 1" :y="mark[2].y + 3">{{ limit }}</text>
    </template>
    <circle v-if="!lost" :cx="spot(read).x" :cy="spot(read).y" r="4.25" />
    <text class="number" y="-17">{{ lost ? '—' : num(fixed, 1) }}</text>
    <text class="unit" y="-1">%RH</text>
  </svg>
</template>

<style scoped>
svg { display: block; width: 100%; overflow: visible; }
path { fill: none; stroke-width: 7.5; stroke-linecap: round; stroke-linejoin: round; }
.track { stroke: rgb(42 36 48 / .11); }
.value { stroke: var(--purple); transition: stroke var(--quick); }
.wet .value { stroke: var(--alert); }
line { stroke: var(--alert); stroke-width: 2; stroke-linecap: round; }
circle { fill: #fff; stroke: var(--gold); stroke-width: 2.75; }
text { text-anchor: middle; font-family: var(--figure); fill: var(--ink); }
.number { font-size: 30px; font-weight: 650; letter-spacing: -.02em; font-variant-numeric: tabular-nums; }
.unit { font-size: 11px; font-weight: 600; fill: var(--ink-2); }
.max { font-size: 10.5px; font-weight: 650; fill: var(--alert-ink); }
.wet .number { fill: var(--alert-ink); }
.lost .number { fill: var(--ink-2); }
</style>
