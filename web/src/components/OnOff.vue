<!-- 开关 -->
<script setup lang="ts">
defineProps<{ label: string; on: boolean; disabled?: boolean }>()
defineEmits<{ flip: [on: boolean] }>()
</script>

<template>
  <button role="switch" :aria-checked="on" :aria-label="label" :disabled="disabled" @click="$emit('flip', !on)"><i /></button>
</template>

<style scoped>
button { display: grid; align-items: center; width: 3.75rem; height: 2.75rem; padding: 0 .125rem; }
button::before { content: ""; grid-area: 1 / 1; height: 1.75rem; border-radius: var(--cap); background: rgb(42 36 48 / .16); transition: background 240ms; }
i { grid-area: 1 / 1; z-index: 1; width: 2.125rem; height: 1.5rem; margin-left: .125rem; border-radius: var(--cap); background: #fff; box-shadow: 0 .125rem .375rem rgb(34 24 44 / .26); transition: translate var(--spring), width var(--spring); }
[aria-checked=true]::before { background: var(--purple); }
[aria-checked=true] i { translate: 1.125rem; }
button:active:not(:disabled) i { width: 2.375rem; }
[aria-checked=true]:active:not(:disabled) i { translate: .875rem; }
button:disabled { opacity: .45; cursor: not-allowed; }
</style>
