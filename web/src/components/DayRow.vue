<!-- 日报中的一行：指标名称、数值、与前一日对比、近 7 日柱状图 -->
<script setup lang="ts">
import { computed } from 'vue'
import AppIcon, { type IconName } from './AppIcon.vue'

/** 从 0 起的柱只给 to，表示范围的柱给出 from */
export interface Bar { from?: number; to: number; text: string }
const p = defineProps<{ icon: IconName; name: string; value: string; unit: string; more: string; diff: string; bars: (Bar | null)[]; at: number; goal?: number; warn?: boolean }>()

const scale = computed(() => {
  const some = p.bars.filter(b => b !== null), top = Math.max(p.goal ?? 0, ...some.map(b => b.to), 1e-6)
  const low = some.every(b => b.from !== undefined) ? Math.min(...some.map(b => b.from!)) : 0, pad = low ? (top - low) * 0.12 : 0
  return (v: number) => (v - low + pad) / (top - low + 2 * pad || 1) * 100
})
</script>

<template>
  <li>
    <AppIcon :name="icon" :size="24" />
    <div class="name"><h3>{{ name }}</h3><p class="even">{{ more }}</p></div>
    <p class="value figure even" :class="{ warn }">{{ value }}<small>{{ unit }}</small></p>
    <p class="diff even">{{ diff }}</p>
    <div class="bars" role="img" :aria-label="`近 7 日${name}：${bars.map(b => b?.text ?? '无数据').join('，')}`">
      <i v-if="goal" class="goal" :style="{ bottom: `${scale(goal)}%` }" />
      <span v-for="(b, i) in bars" :key="i" :class="{ on: i === at }" :title="b?.text"><i v-if="b" :style="{ bottom: `${b.from === undefined ? 0 : scale(b.from)}%`, height: `max(3px, ${scale(b.to) - (b.from === undefined ? 0 : scale(b.from))}%)` }" /></span>
    </div>
  </li>
</template>

<style scoped>
li { display: grid; grid-template-columns: auto minmax(6.5rem, 1fr) auto 10.5rem; align-items: center; gap: 0 var(--s4); padding: .875rem 0; }
li > svg { grid-row: span 2; color: var(--purple); }
.name { grid-row: span 2; }
h3 { font-weight: 600; }
p { font-size: .8125rem; color: var(--ink-2); }
.value { grid-column: 3; justify-self: end; font-size: 1.625rem; line-height: 1.15; color: var(--ink); white-space: nowrap; }
.warn { color: var(--alert-ink); }
small { margin-left: .25rem; font: 600 .8125rem var(--font); color: var(--ink-2); }
.diff { grid-column: 3; justify-self: end; white-space: nowrap; }
.bars { grid-column: 4; grid-row: 1 / 3; position: relative; display: grid; grid-template-columns: repeat(7, 1fr); height: 3.25rem; }
.bars span { position: relative; }
.bars span i { position: absolute; left: 50%; width: .75rem; translate: -50%; border-radius: .25rem; background: #d5c6d6; transition: height var(--spring), bottom var(--spring); }
.bars .on i { background: var(--purple); }
.goal { position: absolute; inset-inline: 0; border-top: 1.5px dashed var(--gold); }
@media (max-width: 959px) {
  li { grid-template-columns: auto minmax(0, 1fr) auto; }
  .bars { grid-column: 2 / -1; grid-row: 3; height: 2.5rem; margin-top: .5rem; }
}
</style>
