<!-- 选中项的滑块，移动时前沿先到、后沿跟随。
    方向由外部的 --x、--y 决定：横向为 1、0，纵向为 0、1 -->
<script setup lang="ts">
import { ref, watch } from 'vue'

const p = defineProps<{ at: number; of: number }>()
const ahead = ref(true)
watch(() => p.at, (now, old) => { ahead.value = now > old })
</script>

<template>
  <i aria-hidden="true" :class="{ ahead }" :style="{ '--a': Math.max(0, at) / of, '--b': (of - 1 - Math.max(0, at)) / of, opacity: at < 0 ? 0 : 1 }" />
</template>

<style scoped>
i {
  --first: 260ms cubic-bezier(.3, .8, .3, 1); --then: 480ms linear(0, .046, .153, .287, .426, .556, .67, .765, .84, .898, .941, .971, .991, 1.004, 1.011, 1.014, 1.015, 1.014, 1.013, 1.011, 1.008, 1.006, 1);
  position: absolute; border-radius: var(--thumb-r, var(--cap)); background: var(--thumb, #fff);
  top: calc(var(--a) * 100% * var(--y, 0)); bottom: calc(var(--b) * 100% * var(--y, 0));
  left: calc(var(--a) * 100% * var(--x, 1)); right: calc(var(--b) * 100% * var(--x, 1));
  transition: top var(--first), left var(--first), bottom var(--then), right var(--then), opacity var(--quick);
  box-shadow: inset 0 0 0 1px rgb(255 255 255 / .7), 0 2px 8px rgb(34 24 44 / .12), 0 0 1px rgb(34 24 44 / .25);
}
i.ahead { transition: top var(--then), left var(--then), bottom var(--first), right var(--first), opacity var(--quick); }
</style>
