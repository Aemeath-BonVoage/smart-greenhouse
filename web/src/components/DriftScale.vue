<!-- 校准记录中的偏差标尺：校准前后的偏差估计值 -->
<script setup lang="ts">
import { computed } from 'vue'
import { fmt, num } from '../lib/format'

const p = defineProps<{ before: number; after: number }>()
const most = computed(() => Math.max(8, Math.abs(p.before), Math.abs(p.after)))              // 标尺范围，不小于 ±8 %RH
const place = (v: number) => (v / most.value + 1) * 50
const a = computed(() => place(p.before)), b = computed(() => place(p.after))
</script>

<template>
  <div class="even">
    <span>偏差估计 {{ num(before, 1) }} → <b>{{ fmt.RH(after) }}</b></span>
    <i class="rule"><i class="zero" /><i class="move" :style="{ left: `${Math.min(a, b)}%`, width: `${Math.abs(b - a)}%` }" /><i v-if="Math.abs(b - a) > 6" class="was" :style="{ left: `${a}%` }" /><i class="is" :style="{ left: `${b}%` }" /></i>
  </div>
</template>

<style scoped>
div { display: flex; flex-wrap: wrap; align-items: center; gap: .125rem var(--s4); font-size: .8125rem; color: var(--ink-2); }
div > span { white-space: nowrap; }
b { color: var(--ink); font-weight: 650; }
.rule { position: relative; flex: 0 1 11rem; min-width: 3rem; height: 1.25rem; }
@media (min-width: 960px) { div { display: grid; grid-template-columns: 1fr minmax(3rem, 11rem); } div > span { text-align: right; } }
.rule::before { content: ""; position: absolute; inset: calc(50% - 1px) 0 auto; height: 2px; border-radius: 1px; background: rgb(42 36 48 / .13); }
.rule i { position: absolute; top: 50%; }
.zero { left: 50%; width: 2px; height: .625rem; translate: -50% -50%; border-radius: 1px; background: rgb(42 36 48 / .3); }
.move { height: .25rem; translate: 0 -50%; background: var(--purple); opacity: .35; }
.was, .is { width: .6875rem; height: .6875rem; translate: -50% -50%; border-radius: 50%; }
.was { background: #fff; box-shadow: inset 0 0 0 2px var(--ink-2); }
.is { background: var(--purple); box-shadow: 0 0 0 2px #fff; }
</style>
