<!-- 24 小时设定计划图：上方为天色，下方为温度与湿度的阶梯曲线 -->
<script setup lang="ts">
import { computed } from 'vue'
import { DAY, hm, num } from '../lib/format'
import { RH_RANGE, spanText, T_RANGE } from '../lib/plan'
import { skyAt } from '../lib/sky'
import type { Slot } from '../types'

const p = defineProps<{ plan: Slot[]; minute?: number | null }>()      // minute：当日第几分钟
const ROWS = [{ name: '温度 ℃', k: 1, range: T_RANGE, kind: 'warm' }, { name: '湿度 %RH', k: 2, range: RH_RANGE, kind: 'wet' }] as const
const SKY = `linear-gradient(90deg, ${Array.from({ length: 25 }, (_, h) => skyAt(Math.min(h * 60, DAY - 1), 420).low).join(', ')})`

/** 首个时段之前沿用最后一个时段 */
const pieces = computed(() => {
  const s = p.plan, last = s.length - 1, list = s.map((x, i) => ({ from: x[0], to: s[i + 1]?.[0] ?? DAY, s: x }))
  return s[0][0] > 0 ? [{ from: 0, to: s[0][0], s: s[last] }, ...list] : list
})
const pct = (m: number) => `${(m / DAY * 100).toFixed(3)}%`
const high = (v: number, [lo, hi]: readonly [number, number]) => `${30 + 62 * Math.min(1, Math.max(0, (v - lo) / (hi - lo)))}%`
const spoken = computed(() => p.plan.map((s, i) => `${spanText(p.plan, i)} ${num(s[1], 1)} ℃，${num(s[2])} %RH`).join('；'))
</script>

<template>
  <div class="chart even" role="img" :aria-label="spoken">
    <i class="sky" :style="{ background: SKY }" />
    <template v-for="r in ROWS" :key="r.k">
      <small>{{ r.name }}</small>
      <div class="track" :class="r.kind">
        <i v-for="(x, i) in pieces" :key="i" :style="{ left: pct(x.from), width: pct(x.to - x.from), height: high(x.s[r.k], r.range) }"><b v-if="x.to - x.from >= 100">{{ num(x.s[r.k], r.k === 1 || x.s[r.k] % 1 ? 1 : 0) }}</b></i>
      </div>
    </template>
    <i v-if="minute != null" class="now" :style="{ left: pct(minute) }" />
    <p><span v-for="h in [0, 6, 12, 18, 24]" :key="h" :style="{ left: pct(h * 60) }">{{ h === 24 ? '24:00' : hm(h * 60) }}</span></p>
  </div>
</template>

<style scoped>
.chart { position: relative; }
i { display: block; font-style: normal; }
.sky { height: .625rem; border-radius: var(--cap); }
small { position: relative; z-index: 1; display: block; width: fit-content; margin-top: var(--s2); padding-right: .375rem; border-radius: var(--cap); background: rgb(255 255 255 / .7); font-size: var(--t1); line-height: 1.4; color: var(--ink-2); }
.track { position: relative; height: 3.75rem; border-bottom: 1px solid var(--hair); }
.track > i { position: absolute; bottom: 0; border-top: 2.5px solid; border-radius: .375rem .375rem 0 0; transition: left var(--spring), width var(--spring), height var(--spring); }
.warm > i { border-color: var(--gold); background: linear-gradient(rgb(184 128 41 / .2), rgb(184 128 41 / .05)); }
.wet > i { border-color: #5b98a1; background: linear-gradient(rgb(127 177 184 / .34), rgb(127 177 184 / .08)); }
.track b { position: relative; z-index: 2; display: block; width: fit-content; margin: .125rem auto; padding: 0 .375rem; border-radius: var(--cap); background: rgb(255 255 255 / .62); font-size: var(--t2); line-height: 1.4; font-weight: 650; }
.now { position: absolute; top: -.1875rem; bottom: 1.25rem; width: 2px; margin-left: -1px; border-radius: 1px; background: var(--purple); }
.now::before { content: ""; position: absolute; left: -.25rem; top: 0; width: .625rem; height: .625rem; border-radius: 50%; background: var(--purple); box-shadow: 0 0 0 2px #fff; }
p { position: relative; height: 1.375rem; font-size: var(--t1); color: var(--ink-2); }
p span { position: absolute; bottom: 0; translate: -50%; }
p span:first-child { translate: 0; }
p span:last-child { translate: -100%; }
</style>
