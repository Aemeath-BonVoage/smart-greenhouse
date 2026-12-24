<!-- 三维场景中底板颜色的图例 -->
<script setup lang="ts">
import { WET_FROM, WET_OVER, WET_RAMP } from '../lib/wet'

defineProps<{ limit: number }>()
</script>

<template>
  <p class="even"><b>湿度</b>{{ WET_FROM }}<i :style="{ background: `linear-gradient(90deg, ${WET_RAMP})` }" />{{ limit }}&nbsp;%RH<i class="over" :style="{ background: WET_OVER }" />超限</p>
</template>

<style scoped>
p { display: flex; align-items: center; gap: .4375rem; font-size: .8125rem; white-space: nowrap; }
b { font-weight: 600; margin-right: .1875rem; }
i { width: 4.5rem; height: .625rem; border-radius: var(--cap); box-shadow: 0 0 0 1px rgb(42 36 48 / .14); }
.over { width: .625rem; margin-left: .375rem; }
</style>
