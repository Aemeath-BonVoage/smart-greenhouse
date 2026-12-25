<!-- 录像播放条：播放控制、速度、时间轴与事件标记 -->
<script setup lang="ts">
import { computed, ref } from 'vue'
import type { Source } from '../data/source'
import { actOf, SPEEDS } from '../lib/acts'
import { hm } from '../lib/format'
import { useHouse } from '../stores/house'
import { useStage } from '../stores/stage'
import AppIcon from './AppIcon.vue'

const p = defineProps<{ film: NonNullable<Source['film']> }>()
const house = useHouse(), stage = useStage()
const speed = computed(() => house.speed ?? 1), before = ref(1)  // before：暂停前的速度
const spot = (t: number) => `${((t - p.film.from) / (p.film.to - p.film.from) * 100).toFixed(2)}%`

function set(value: number) {
  if (speed.value) before.value = speed.value
  house.sim({ type: 'speed', value })
}
const step = (by: number) => SPEEDS[SPEEDS.indexOf(speed.value || before.value) + by]
</script>

<template>
  <div class="bar">
    <button class="round press main" :aria-label="speed ? '暂停' : '继续'" @click="set(speed ? 0 : before)">
      <AppIcon :name="speed ? 'pause' : 'play'" />
    </button>
    <div class="speed" role="group" aria-label="播放速度">
      <button class="round press" aria-label="减速" :disabled="!step(-1)" @click="set(step(-1))"><AppIcon name="minus" :size="20" /></button>
      <span class="even" aria-live="polite">{{ speed ? `${speed} 分钟/秒` : '已暂停' }}</span>
      <button class="round press" aria-label="加速" :disabled="!step(1)" @click="set(step(1))"><AppIcon name="plus" :size="20" /></button>
    </div>
    <div v-if="house.now !== null" class="line">
      <i class="rail"><i :style="{ width: spot(house.now) }" /></i>
      <button v-for="a in film.acts" :key="a.from" class="press" :style="{ left: spot(a.from) }" :class="{ past: a.from <= house.now }"
        :aria-label="`${actOf(a.type).name}，${a.zone} 区，${hm(a.from)}，跳转`" @click="stage.visit(a)">
        <AppIcon :name="a.type" :size="18" /><span>{{ actOf(a.type).name }}</span>
      </button>
      <b :style="{ left: spot(house.now) }" />
    </div>
  </div>
</template>

<style scoped>
.bar { display: flex; flex-wrap: wrap; align-items: center; gap: .25rem .5rem; min-width: 0; }
.main { background: var(--purple); color: #fff; box-shadow: inset 0 1px 1px rgb(255 255 255 / .45), inset 0 -6px 12px rgb(255 255 255 / .1); }
.speed { display: flex; align-items: center; }
.speed .round { width: 2.5rem; }
.speed .round:disabled { opacity: .3; cursor: not-allowed; }
.speed .round:hover:not(:disabled) { background: var(--fill); }
.speed span { min-width: 6.25rem; text-align: center; font-size: var(--t2); font-weight: 600; }
.line { container-type: inline-size; position: relative; flex: 1 1 18rem; height: 2.75rem; margin: 0 1.75rem 0 var(--s2); }
.rail { position: absolute; inset: auto 0 .25rem; height: .25rem; border-radius: var(--cap); background: rgb(42 36 48 / .16); overflow: hidden; }
.rail i { display: block; height: 100%; border-radius: inherit; background: var(--purple); }
.line b { position: absolute; bottom: .375rem; width: .875rem; height: .875rem; translate: -50% 50%; border-radius: 50%; background: #fff; box-shadow: 0 0 0 .5px rgb(42 36 48 / .2), 0 2px 6px rgb(34 24 44 / .35); pointer-events: none; }
.line button { position: absolute; inset: 0 auto; translate: -50%; display: flex; align-items: start; padding: .3125rem .375rem 0; gap: .1875rem; min-width: 2.75rem; font-size: .8125rem; font-weight: 600; white-space: nowrap; border-radius: var(--r); }
.line button::after { content: ""; position: absolute; left: 50%; bottom: .1875rem; width: .375rem; height: .375rem; translate: -50%; border-radius: 50%; background: var(--gold); box-shadow: 0 0 0 2px #fff; }
.line button:hover { color: var(--purple); }
@container (max-width: 26rem) { .line button span { display: none; } }                 /* 手机端仅显示图标，名称和时间见下方列表 */
</style>
