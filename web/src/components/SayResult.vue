<!-- 指令执行状态 -->
<script setup lang="ts">
import AppIcon from './AppIcon.vue'

defineProps<{ text: string; busy: boolean; bad: boolean }>()
</script>

<template>
  <Transition name="pop">
    <p v-if="text" :class="{ bad }" role="status">
      <i v-if="busy" /><AppIcon v-else :name="bad ? 'alarm' : 'check'" :size="18" />{{ text }}
    </p>
  </Transition>
</template>

<style scoped>
p { display: flex; align-items: center; gap: .375rem; font-size: .8125rem; font-weight: 600; color: var(--ink-2); line-height: 1.4; }
.bad { color: var(--alert-ink); }
i { flex: none; width: .875rem; height: .875rem; margin: .0625rem; border-radius: 50%; border: 2px solid rgb(99 6 95 / .2); border-top-color: var(--purple); animation: turn .8s linear infinite; }
@keyframes turn { to { rotate: 1turn; } }
</style>
