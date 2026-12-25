<!-- 独立小图：自带时间轴、图例和光标 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useTemplateRef } from 'vue'
import { nearest } from '../data/history'
import { num, when } from '../lib/format'
import { timeTicks } from '../lib/ticks'
import LineChart, { type Line, type Rule } from './LineChart.vue'

const p = withDefaults(defineProps<{ title: string; t: number[]; lines: Line[]; digits: number; least: number; now: number; high?: number; rules?: Rule[]; band?: [number, number] }>(), { high: 170, rules: () => [], band: undefined })
const LEFT = 44, RIGHT = 8

const box = useTemplateRef<HTMLElement>('box'), width = ref(0)
const size = new ResizeObserver(([e]) => { width.value = e.contentRect.width })
onMounted(() => size.observe(box.value!))
onBeforeUnmount(() => size.disconnect())

const from = computed(() => p.t[0] ?? 0), to = computed(() => Math.max(from.value + 1, p.t.at(-1) ?? 0))
const x = (m: number) => LEFT + (m - from.value) / (to.value - from.value) * (width.value - LEFT - RIGHT)
const axis = computed(() => timeTicks(from.value, to.value, Math.max(2, Math.floor(width.value / 76)), p.now))
const at = ref<number | null>(null)
const i = computed(() => (at.value === null || !p.t.length ? -1 : nearest(p.t, at.value))), shown = computed(() => (i.value < 0 ? p.t.length - 1 : i.value))
function point(e: PointerEvent) {
  const b = box.value!.getBoundingClientRect(), k = (e.clientX - b.left - LEFT) / (b.width - LEFT - RIGHT)
  at.value = from.value + Math.min(1, Math.max(0, k)) * (to.value - from.value)
}
</script>

<template>
  <figure ref="box" @pointermove="point" @pointerdown="point" @pointerleave="at = null">
    <figcaption class="even"><b>{{ title }}</b><time>{{ when(t[shown], now) }}</time>
      <span v-for="l in lines" :key="l.name"><i :style="{ background: l.color }" />{{ l.name }}<b>{{ num(l.values[shown], digits) }}</b></span>
    </figcaption>
    <LineChart v-if="width" :lines="lines" :t="t" :x="x" :width="width - RIGHT" :height="high" :least="least" :digits="digits" :at="i" :rules="rules" :band="band && [Math.max(band[0], from), Math.min(band[1], to)]" />
    <i v-if="i >= 0" class="cursor" :style="{ left: `${x(t[i])}px` }" />
    <p class="axis even"><span v-for="m in axis" :key="m.t" :style="{ left: `${x(m.t)}px` }">{{ m.text }}</span></p>
  </figure>
</template>

<style scoped>
figure { position: relative; min-width: 0; touch-action: pan-y; }
figcaption { display: flex; flex-wrap: wrap; align-items: center; gap: .125rem var(--s4); margin-bottom: var(--s2); font-size: .8125rem; color: var(--ink-2); }
figcaption b { color: var(--ink); font-weight: 650; }
figcaption time { margin-left: auto; order: 9; }
figcaption span { display: flex; align-items: center; gap: .375rem; }
figcaption i { width: .875rem; height: .25rem; border-radius: var(--cap); }
.axis { position: relative; height: 1.375rem; font-size: var(--t1); color: var(--ink-2); }
.axis span { position: absolute; bottom: 0; translate: -50%; white-space: nowrap; }
.cursor { position: absolute; top: 1.75rem; bottom: 1.375rem; width: 1px; background: rgb(42 36 48 / .5); pointer-events: none; }
</style>
