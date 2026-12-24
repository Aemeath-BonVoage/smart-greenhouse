<!-- 空状态插图：加载中、无数据、连接中断 -->
<script setup lang="ts">
import { archPath } from '../lib/arch'

defineProps<{ mood: 'busy' | 'empty' | 'broken' }>()
const ribs = Array.from({ length: 6 }, (_, i) => ({ s: 13 * 0.82 ** i, x: i * 26 * 0.9 ** i, y: -i * 7 * 0.9 ** i }))
</script>

<template>
  <div class="wrap" :role="mood === 'busy' ? 'status' : undefined">
    <svg viewBox="-60 -62 176 72" aria-hidden="true" :class="mood">
      <path v-for="(r, i) in ribs" :key="i" class="rib" :d="archPath(r.s)" :transform="`translate(${r.x} ${r.y})`" pathLength="1" :style="{ '--i': i, opacity: 1 - i * 0.14 }" />
      <path class="ground" d="M-58 1H104" />
      <path v-if="mood === 'broken'" class="cut" d="M-7 -33l14 14m0 -14l-14 14" />
      <path v-else class="sprout" d="M0 0v-14c0-7-7-9-12-9 0 6 5 9 12 9 0-9 6-13 13-13 0 8-6 13-13 13" />
    </svg>
    <div class="words"><slot /></div>
  </div>
</template>

<style scoped>
.wrap { display: grid; justify-items: center; align-content: center; gap: var(--s4); text-align: center; }
svg { width: min(16rem, 66vw); fill: none; stroke: currentColor; stroke-width: 2.25; stroke-linecap: round; stroke-linejoin: round; }
.ground { stroke-width: 1.5; opacity: .4; }
.sprout { stroke: var(--gold); stroke-width: 2.75; }
.busy .rib { stroke-dasharray: 1; animation: build 2.4s calc(var(--i) * .14s) ease-in-out infinite both; }
.broken .rib { stroke-dasharray: .035 .03; }
.cut { stroke: var(--alert); stroke-width: 3.5; }
.words { display: grid; gap: var(--s2); justify-items: center; max-width: 26rem; }
.words :deep(p) { text-wrap: balance; word-break: keep-all; overflow-wrap: anywhere; }
.words :deep(b) { font-size: var(--t4); font-weight: 650; }
@keyframes build { 0% { stroke-dashoffset: 1; } 45%, 75% { stroke-dashoffset: 0; } 100% { stroke-dashoffset: -1; } }
</style>
