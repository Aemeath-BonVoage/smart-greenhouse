<!-- 分段选择器，基于单选框实现，支持方向键 -->
<script setup lang="ts" generic="T extends string | number">
import { useId } from 'vue'
import AppIcon, { type IconName } from './AppIcon.vue'
import SlideThumb from './SlideThumb.vue'

defineProps<{ label: string; options: { value: T; text: string; icon?: IconName }[]; disabled?: boolean }>()
const picked = defineModel<T | null>({ required: true })
const name = useId()
</script>

<template>
  <fieldset class="pick" :disabled="disabled">
    <legend class="sr">{{ label }}</legend>
    <div class="rail" :style="{ gridTemplateColumns: `repeat(${options.length}, 1fr)` }">
      <SlideThumb :at="options.findIndex(o => o.value === picked)" :of="options.length" />
      <label v-for="o in options" :key="o.value" :class="{ on: o.value === picked, long: o.text.length > 4 }">
        <input class="sr" type="radio" :name="name" :checked="o.value === picked" @click="picked = o.value">
        <AppIcon v-if="o.icon" :name="o.icon" :size="20" /><span>{{ o.text }}</span>
      </label>
    </div>
  </fieldset>
</template>

<style scoped>
.pick { padding: .1875rem; border-radius: var(--cap); background: var(--fill); min-width: 0; }
.rail { position: relative; display: grid; border-radius: inherit; }
label {
  position: relative; display: flex; align-items: center; justify-content: center; gap: .375rem; min-height: 2.5rem; min-width: 2.75rem; padding: 0 .875rem;
  font-weight: 600; font-size: var(--t2); white-space: nowrap; cursor: pointer; color: #494150; border-radius: var(--cap); transition: color var(--quick), scale var(--spring);
}
.long span { display: -webkit-box; overflow: hidden; -webkit-box-orient: vertical; -webkit-line-clamp: 2; white-space: normal; overflow-wrap: anywhere; text-align: center; line-height: 1.2; }      /* 宽度不足时折为两行 */
label:hover, label.on { color: var(--ink); }
label:active { scale: .96; }
label:has(:focus-visible) { outline: 3px solid var(--gold); outline-offset: 1px; z-index: 1; }
.pick:disabled { opacity: .55; }
.pick:disabled label { cursor: not-allowed; }
@media (pointer: coarse), (max-width: 959px) { label { min-height: 2.75rem; padding: 0 .5rem; } }
</style>
