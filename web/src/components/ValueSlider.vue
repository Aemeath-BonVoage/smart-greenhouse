<!-- 滑块。拖动时仅更新显示，松开后生效 -->
<script setup lang="ts">
import { ref, watch } from 'vue'

const p = defineProps<{ label: string; min: number; max: number; step: number; value: number; say: string; disabled?: boolean }>()
const emit = defineEmits<{ drag: [v: number]; done: [v: number] }>()
const v = ref(p.value)
watch(() => p.value, x => { v.value = x })
</script>

<template>
  <input v-model.number="v" type="range" :min="min" :max="max" :step="step" :disabled="disabled" :aria-label="label" :aria-valuetext="say"
    :style="{ '--k': (v - min) / (max - min) }" @input="emit('drag', v)" @change="emit('done', v)">
</template>

<style scoped>
input {
  --thumb-w: 2.375rem; appearance: none; width: 100%; height: 2.75rem; margin: 0; background: none; cursor: pointer; touch-action: pan-y;
  --track: linear-gradient(90deg, var(--purple) calc(var(--thumb-w) / 2 + var(--k) * (100% - var(--thumb-w))), rgb(42 36 48 / .14) 0);
}
input::-webkit-slider-runnable-track { height: .375rem; border-radius: var(--cap); background: var(--track); }
input::-moz-range-track { height: .375rem; border-radius: var(--cap); background: var(--track); }
input::-webkit-slider-thumb {
  appearance: none; width: var(--thumb-w); height: 1.5rem; margin-top: -.5625rem; border-radius: var(--cap); background: #fff;
  box-shadow: 0 0 0 .5px rgb(42 36 48 / .16), 0 .125rem .5rem rgb(34 24 44 / .24); transition: scale var(--spring);
}
input::-moz-range-thumb { width: var(--thumb-w); height: 1.5rem; border: 0; border-radius: var(--cap); background: #fff; box-shadow: 0 0 0 .5px rgb(42 36 48 / .16), 0 .125rem .5rem rgb(34 24 44 / .24); }
input:active:not(:disabled)::-webkit-slider-thumb { scale: 1.16; }
input:disabled { cursor: not-allowed; opacity: .45; }
input:focus-visible { outline: 0; }
input:focus-visible::-webkit-slider-thumb { outline: 3px solid var(--gold); outline-offset: 2px; }
input:focus-visible::-moz-range-thumb { outline: 3px solid var(--gold); outline-offset: 2px; }
</style>
