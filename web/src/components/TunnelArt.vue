<!-- 登录页背景：大棚内部透视图，天色随本机时间变化 -->
<script setup lang="ts">
import { profile } from '../lib/arch'
import { skyAt, skyCss } from '../lib/sky'

const clock = new Date(), sky = skyAt(clock.getHours() * 60 + clock.getMinutes(), 420), { night } = sky

const EYE = 1.62, K = 128                                        // 视点高度 m；距视点 1 m 处的比例尺
const at = (z: number, y: number, far: number) => `${(z * K / far).toFixed(1)},${((EYE - y) * K / far).toFixed(1)}`
const shape = (pts: string[]) => `M${pts.join('L')}Z`

const DEPTH = Array.from({ length: 15 }, (_, i) => 1.1 * 1.21 ** i), END = DEPTH[DEPTH.length - 1]
const arch = (far: number) => Array.from({ length: 49 }, (_, i) => { const [z, y] = profile(i / 48); return at(z, y, far) })
/** 相邻拱架之间的薄膜，距离越远越密 */
const skins = DEPTH.slice(0, -1).map((far, i) => ({ d: shape([...arch(far), ...arch(DEPTH[i + 1]).reverse()]), o: i % 2 ? 0.3 : 0.38 })).reverse()
const ribs = DEPTH.map(far => ({ d: `M${arch(far).join('L')}`, w: Math.max(0.7, 9 / far) })).reverse()
const strip = (z0: number, z1: number, y: number) => shape([at(z0, y, 0.8), at(z0, y, END), at(z1, y, END), at(z1, y, 0.8)])
const beds = [-1, 1].map(s => ({ top: strip(s * 1.15, s * 3.7, 0.4), side: shape([at(s * 1.15, 0.4, 0.8), at(s * 1.15, 0.4, END), at(s * 1.15, 0, END), at(s * 1.15, 0, 0.8)]) }))
const lamps = DEPTH.slice(1, -2).flatMap(far => [-1.9, 1.9].map(z => ({ d: `M${at(z, 2.75, far)}L${at(z, 2.75, far * 1.12)}`, w: 13 / far }))).reverse()
/** 种植床上的作物，由远及近绘制 */
const plants = Array.from({ length: 27 }, (_, i) => 1.35 * 1.105 ** i).reverse()
  .flatMap((far, i) => [-3.3, -2.72, -2.14, -1.56, 1.56, 2.14, 2.72, 3.3].map((z, k) => ({ x: z * K / far, y: (EYE - 0.4) * K / far, s: K / far / 34 * (0.94 + ((i * 5 + k * 3) % 7) / 50), red: k % 4 === 1 })))
</script>

<template>
  <svg viewBox="-300 -200 600 360" preserveAspectRatio="xMidYMid slice" aria-hidden="true" :style="{ background: skyCss(sky) }">
    <defs>
      <g v-for="[id, a, b, c] in [['green', '#4f8a3c', '#74ad4e', '#a5d06c'], ['red', '#7d3a4c', '#a04f62', '#c17a80']]" :id="id" :key="id">
        <ellipse v-for="r in [-68, -36, 0, 36, 68]" :key="r" rx="5" ry="9" cy="-8" :transform="`rotate(${r})`" :fill="a" />
        <ellipse v-for="r in [-50, -18, 18, 50]" :key="r" rx="4.6" ry="7.4" cy="-6.5" :transform="`rotate(${r})`" :fill="b" />
        <ellipse v-for="r in [-26, 0, 26]" :key="r" rx="3.4" ry="5.6" cy="-6" :transform="`rotate(${r})`" :fill="c" />
      </g>
    </defs>
    <path :d="shape([at(-4, 0, 0.8), at(-4, 0, END), at(4, 0, END), at(4, 0, 0.8)])" fill="#e9e6e1" />
    <path v-for="s in skins" :key="s.d" :d="s.d" fill="#fff" :opacity="s.o" />
    <path v-for="r in ribs" :key="r.d" :d="r.d" fill="none" stroke="#f9fafb" :stroke-width="r.w" />
    <g v-for="b in beds" :key="b.top"><path :d="b.side" fill="#f4f3f1" /><path :d="b.top" fill="#5c4738" /></g>
    <use v-for="(p, i) in plants" :key="i" :href="p.red ? '#red' : '#green'" :transform="`translate(${p.x.toFixed(1)} ${p.y.toFixed(1)}) scale(${p.s.toFixed(2)})`" />
    <rect x="-900" y="-900" width="1800" height="1800" fill="#17142f" :opacity="0.62 * night" />
    <path v-for="l in lamps" :key="l.d" :d="l.d" :stroke="night > 0.4 ? '#ffe9f6' : '#fff'" :stroke-width="l.w" stroke-linecap="round" :class="{ glow: night > 0.4 }" />
  </svg>
</template>

<style scoped>
svg { display: block; }
.glow { filter: drop-shadow(0 0 6px #ffc4ea) drop-shadow(0 0 18px #ff9fdc); }
</style>
