<!-- 底部面板中的分区数据 -->
<script setup lang="ts">
import { running, type Trouble } from '../lib/devices'
import { fmt, num } from '../lib/format'
import type { ZoneState } from '../types'
import AppIcon from './AppIcon.vue'
import WetArch from './WetArch.vue'

defineProps<{ name: string; crop: string; z: ZoneState; picked: boolean; bad: Trouble[]; limit: number | null; fixed: number | null }>()      // fixed：最近一次校准的校正量
defineEmits<{ pick: [] }>()
</script>

<template>
  <article :class="{ lost: z.lost }" @click="$emit('pick')">
    <header>
      <button :aria-pressed="picked">{{ name }}</button><span class="soft small">{{ crop }}</span>
      <TransitionGroup name="pop">
        <span v-for="b in bad.slice(0, 1)" :key="b.icon" class="badge" :class="b.tone === 'note' ? 'mild' : b.tone"><AppIcon :name="b.icon" :size="16" />{{ b.text }}{{ bad.length > 1 ? `等 ${bad.length} 项` : '' }}</span>
        <span v-if="fixed !== null && !bad.length" key="fixed" class="badge mild"><AppIcon name="check" :size="16" />已校正 {{ fmt.RH(fixed) }}</span>
      </TransitionGroup>
    </header>
    <div class="gauge">
      <WetArch :fixed="z.RHfix" :read="z.RH" :limit="limit" :lost="!!z.lost" />
      <p class="even"><i />{{ z.lost ? '无数据' : `读数 ${num(z.RH, 1)}` }}</p>
    </div>
    <dl class="even">
      <div><dt>温度</dt><dd>{{ z.lost ? '—' : fmt.T(z.T) }}</dd></div>
      <div><dt>CO₂</dt><dd>{{ z.lost ? '—' : fmt.CO2(z.CO2fix) }}</dd></div>
      <div><dt>土壤水分</dt><dd>{{ z.lost ? '—' : fmt.soil(z.soil) }}</dd></div>
      <div><dt><span>今日</span>光照</dt><dd>{{ num(z.light, 1) }}<small>&nbsp;mol/m²</small></dd></div>
    </dl>
    <ul class="even" aria-label="运行中的设备">
      <li v-for="o in running(z)" :key="o.d"><AppIcon :name="o.d" :size="16" />{{ o.text }}</li>
      <li v-if="!running(z).length">{{ z.lost ? '开度未知' : '设备均已关闭' }}</li>
    </ul>
  </article>
</template>

<style scoped>
article { container-type: inline-size; position: relative; display: grid; grid-template: auto auto auto / 8.25rem minmax(0, 1fr); gap: .125rem var(--s4); padding: .875rem 1.125rem; cursor: pointer; }
header { grid-column: 1 / -1; display: flex; align-items: baseline; gap: var(--s2); height: 1.75rem; }
header button { flex: 0 1 auto; font-weight: 650; font-size: var(--t4); }
header .soft { flex: 0 99 auto; }                                /* 宽度不足时先省略作物名称 */
header button, header .soft { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
header button::after { content: ""; position: absolute; inset: 0; border-radius: 1.375rem; }
header button:focus-visible { outline: 0; }
header button:focus-visible::after { outline: 3px solid var(--gold); outline-offset: -3px; }
header .badge { flex: none; margin-left: auto; align-self: center; }
.gauge { align-self: center; }
.gauge p { display: flex; align-items: center; justify-content: center; gap: .3125rem; margin-top: .125rem; font-size: var(--t1); color: var(--ink-2); }
.gauge i { width: .5625rem; height: .5625rem; border-radius: 50%; border: 2px solid var(--gold); background: #fff; }
.lost .gauge i { border-color: currentColor; }
dl { align-self: center; font-size: var(--t2); }
dl div { display: flex; justify-content: space-between; gap: var(--s2); padding: .1875rem 0; white-space: nowrap; }
dl div + div { border-top: 1px solid var(--hair); }
dt { color: var(--ink-2); }
dd { font-weight: 650; }
dd small { font-weight: 400; font-size: var(--t1); color: var(--ink-2); }
ul { grid-column: 1 / -1; display: flex; flex-wrap: wrap; gap: .125rem .625rem; margin-top: .25rem; font-size: .8125rem; color: var(--ink-2); }
li { display: inline-flex; align-items: center; gap: .1875rem; white-space: nowrap; }
@container (max-width: 20.5rem) { li svg { display: none; } }          /* 宽度不足时隐藏图标，保证四种设备排在一行 */
@media (min-width: 960px) and (max-width: 1339px) { dt span { display: none; } }
@media (min-width: 960px) and (max-width: 1259px) {             /* 平板横屏：四个分区排在一行，缩小湿度表 */
  article { grid-template-columns: 5.25rem minmax(0, 1fr); column-gap: .625rem; padding-inline: .75rem; }
  dl div { gap: .25rem; }
  .gauge :deep(.unit), .gauge :deep(.max) { font-size: 15px; }
}
</style>
