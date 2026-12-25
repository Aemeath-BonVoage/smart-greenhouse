<!-- 折线图。横轴由外部统一给定，多图上下对齐 -->
<script setup lang="ts">
import { computed } from 'vue'
import { num } from '../lib/format'
import { span, ticks } from '../lib/ticks'
import type { Column } from '../types'

export interface Line { name: string; color: string; values: Column }
export interface Rule { value: number; text: string; mild?: boolean }            // 水平参考线
const p = defineProps<{
  lines: Line[]; t: number[]; x: (t: number) => number; width: number; height: number
  least: number                                                  // 纵轴的最小跨度
  digits: number
  at: number                                                     // 光标所在的数据点序号，−1 表示无光标
  rules?: Rule[]
  band?: [from: number, to: number]                              // 需要突出显示的时间段，例如报警期间
}>()

const LEFT = 44, PAD = 6
const range = computed(() => span(p.lines.map(l => l.values), p.least, (p.rules ?? []).map(r => r.value)))
const y = (v: number) => PAD + (range.value[1] - v) / (range.value[1] - range.value[0]) * (p.height - 2 * PAD)
const marks = computed(() => ticks(...range.value, p.height > 140 ? 5 : 3))
/** 缺失数据处断开，不做连线 */
const path = (c: Column) => {
  let pen = false
  return c.map((v, i) => {
    if (v == null) return (pen = false, '')
    const s = `${pen ? 'L' : 'M'}${p.x(p.t[i]).toFixed(1)},${y(v).toFixed(1)}`
    pen = true
    return s
  }).join('')
}
/** 参考线文字的位置：在参考线上方和下方由右至左各取 9 处，选择遮挡曲线最少的一处 */
const rules = computed(() => (p.rules ?? []).map(r => {
  const wide = [...r.text].reduce((n, c) => n + (c > '~' ? 12 : 7), 4), level = y(r.value), room = Math.max(0, p.width - 2 - wide - LEFT)
  const places = [-5, 16].flatMap(down => Array.from({ length: 9 }, (_, k) => ({ end: p.width - 2 - room * k / 8, at: level + down, hits: 0 })))
  for (const { values } of p.lines) {
    let last: number | undefined
    values.forEach((v, i) => {
      if (v == null) return void (last = undefined)
      const a = p.x(p.t[i]), b = y(v), top = Math.min(b, last ?? b), low = Math.max(b, last ?? b)            // 计入与前一点之间的连线
      for (const s of places) if (a > s.end - wide - 2 && a < s.end + 3 && low > s.at - 13 && top < s.at + 4) s.hits++
      last = b
    })
  }
  return { ...r, ...places.reduce((a, b) => (b.hits < a.hits ? b : a)) }
}))
const dots = computed(() => (p.at < 0 ? [] : p.lines.flatMap(l => {
  const v = l.values[p.at]
  return v == null ? [] : [{ color: l.color, x: p.x(p.t[p.at]), y: y(v) }]
})))
</script>

<template>
  <svg :width="width" :height="height" aria-hidden="true">
    <rect v-if="band" class="band" :x="x(band[0])" y="0" :width="Math.max(2, x(band[1]) - x(band[0]))" :height="height" rx="6" />
    <g class="grid">
      <template v-for="v in marks" :key="v">
        <line :x1="LEFT" :x2="width" :y1="y(v)" :y2="y(v)" />
        <text :x="LEFT - 8" :y="y(v) + 4">{{ num(v, marks.every(Number.isInteger) ? 0 : 1) }}</text>
      </template>
    </g>
    <g v-for="r in rules" :key="r.value" class="rule" :class="{ mild: r.mild }">
      <line :x1="LEFT" :x2="width" :y1="y(r.value)" :y2="y(r.value)" />
      <text :x="r.end" :y="r.at">{{ r.text }}</text>
    </g>
    <path v-for="l in lines" :key="l.name" :d="path(l.values)" :stroke="l.color" />
    <circle v-for="(d, i) in dots" :key="i" :cx="d.x" :cy="d.y" r="4.5" :fill="d.color" />
  </svg>
</template>

<style scoped>
svg { display: block; overflow: visible; }
.grid line { stroke: rgb(42 36 48 / .09); shape-rendering: crispEdges; }
text { font: 500 .75rem var(--figure); fill: var(--ink-2); text-anchor: end; font-variant-numeric: tabular-nums; }
.rule line { stroke: var(--alert); stroke-width: 1; shape-rendering: crispEdges; }
.mild line { stroke: var(--gold); stroke-dasharray: 5 4; }
.band { fill: rgb(196 48 28 / .08); }
.rule text { fill: var(--alert-ink); font-weight: 600; paint-order: stroke; stroke: #fff; stroke-width: 4px; stroke-linejoin: round; }
.mild text { fill: var(--gold-ink); }
path { fill: none; stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
circle { stroke: #fff; stroke-width: 2; }
</style>
