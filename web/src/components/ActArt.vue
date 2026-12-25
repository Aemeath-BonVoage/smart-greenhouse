<!-- 仿真控制台按钮的示意图：大棚横截面及对应扰动 -->
<script setup lang="ts">
import { archPath } from '../lib/arch'
import type { Act } from '../types'

defineProps<{ type: Act['type'] }>()
const S = 17, plants = [-54, -42, -30, -18, 18, 30, 42, 54]
</script>

<template>
  <svg viewBox="-100 -84 200 96" aria-hidden="true" :class="type">
    <path class="film" :d="archPath(S) + 'Z'" />
    <path class="rib" :d="archPath(S)" />
    <path class="ground" d="M-96 1H96" />
    <g v-for="x in [-60, 12]" :key="x"><rect class="bed" :x="x" y="-9" width="48" height="9" rx="3" /></g>
    <path v-for="x in plants" :key="x" class="leaf" :d="`M${x} -9c-6 0-7-5-6-8 4 0 6 3 6 8 0-5 2-8 6-8 1 3 0 8-6 8`" />

    <g v-if="type === 'jump'" class="live">
      <path class="pole" d="M0 0v-32" /><path class="cap" d="M-5 -46h10M-6 -41.5h12M-6 -37h12M-5 -32.5h10" />
      <circle class="ring" cy="-39" r="14" /><g class="tip"><rect x="14" y="-66" width="33" height="19" rx="9.5" /><text x="30.5" y="-52">+6</text></g>
    </g>
    <g v-else-if="type === 'door'" class="live">
      <path class="gap" d="M68 -1v-26" /><path class="door" d="M68 0l19 5v-29l-19 -5z" />
      <path v-for="(y, i) in [-22, -13, -4]" :key="y" class="wind" :style="{ '--i': i }" :d="`M92 ${y}c-9 -5-14 5-23 0s-13 4-19 0`" />
    </g>
    <g v-else-if="type === 'splash'" class="live">
      <path v-for="(p, i) in [[-9, -44], [0, -52], [9, -42], [-4, -27], [5, -24]]" :key="i" class="drop" :style="{ '--i': i }" :d="`M${p[0]} ${p[1]}c2.5 3.5 3.7 5.5 3.7 7.5a3.7 3.7 0 0 1-7.4 0c0-2 1.2-4 3.7-7.5z`" />
      <path class="pool" d="M-10 -2.5h20M-5 -6h10" />
    </g>
    <g v-else-if="type === 'swap'" class="live">
      <path class="pole" d="M0 0v-32" /><path class="cap" d="M-5 -46h10M-6 -41.5h12M-6 -37h12M-5 -32.5h10" />
      <g class="tip"><rect x="14" y="-66" width="33" height="19" rx="9.5" /><text x="30.5" y="-52">新</text></g>
    </g>
    <g v-else class="live">
      <path class="pole" d="M0 0v-32" /><path class="cap" d="M-5 -46h10M-6 -41.5h12M-6 -37h12M-5 -32.5h10" />
      <path class="wave" d="M-13 -50a15 15 0 0 0 0 21M13 -50a15 15 0 0 1 0 21M-20 -56a24 24 0 0 0 0 33M20 -56a24 24 0 0 1 0 33" /><path class="cut" d="M-19 -61l38 43" />
    </g>
  </svg>
</template>

<style scoped>
svg { display: block; width: 100%; fill: none; stroke-linecap: round; stroke-linejoin: round; stroke: var(--ink); stroke-width: 2.5; overflow: visible; }
.film { fill: rgb(255 255 255 / .75); stroke: none; }
.rib { stroke: #8d8495; }
.ground { stroke: rgb(42 36 48 / .22); stroke-width: 2; }
.bed { fill: #fff; stroke: #8d8495; stroke-width: 1.75; }
.leaf { fill: #8cb95a; stroke: #5b8a3a; stroke-width: 1.5; }
.pole { stroke: #8d8495; }
.cap { stroke-width: 3; }
.ring { stroke: var(--gold); stroke-dasharray: 3 5; }
.tip rect { fill: var(--gold-ink); stroke: none; }
.tip text { fill: #fff; stroke: none; text-anchor: middle; font: 700 13px var(--figure); }
.gap { stroke: #f5f3f6; stroke-width: 5; stroke-linecap: butt; }
.door { fill: #fff; stroke: var(--purple); transform-origin: 68px 0; }
.wind { stroke: var(--blue); }
.drop { fill: #7cc0cb; stroke: #3d8895; stroke-width: 1.5; }
.pool { stroke: #3d8895; }
.wave { stroke: #b6aebb; stroke-width: 2; }
.cut { stroke: var(--alert); stroke-width: 3; }
.mute .cap, .mute .pole { stroke: #a69dac; }

/* 悬停或获得焦点时播放动画 */
:is(button:hover, button:focus-visible) .tip { animation: hop 500ms var(--bounce, ease-out); transform-origin: 14px -48px; }
:is(button:hover, button:focus-visible) .door { animation: open 520ms ease-out; }
:is(button:hover, button:focus-visible) .wind { animation: blow 700ms calc(var(--i) * 90ms) ease-out both; stroke-dasharray: 60; }
:is(button:hover, button:focus-visible) .drop { animation: fall 560ms calc(var(--i) * 60ms) ease-in both; }
:is(button:hover, button:focus-visible) .cut { stroke-dasharray: 60; animation: blow 380ms ease-out both; }
@keyframes hop { from { scale: .3; opacity: 0; } 60% { scale: 1.12; } }
@keyframes open { from { transform: scaleX(.05); } }
@keyframes blow { from { stroke-dashoffset: 60; } to { stroke-dashoffset: 0; } }
@keyframes fall { from { transform: translateY(-16px); opacity: 0; } }
</style>
