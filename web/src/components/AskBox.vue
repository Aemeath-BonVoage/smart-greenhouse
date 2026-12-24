<!-- 确认对话框，由 lib/ask.ts 的 ask() 调用 -->
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { question } from '../lib/ask'
import SheetBox from './SheetBox.vue'

const last = ref<{ title: string; text: string; yes: string; bad?: boolean } | null>(null)       // 关闭动画期间保留文字
watch(question, q => { if (q) last.value = q })
const open = computed({ get: () => !!question.value, set: on => { if (!on) question.value?.answer(false) } })
</script>

<template>
  <SheetBox v-model="open" :title="last?.title ?? ''">
    <p>{{ last?.text }}</p>
    <template #foot>
      <button class="btn" @click="question?.answer(false)">取消</button>
      <button class="btn main" :class="{ bad: last?.bad }" @click="question?.answer(true)">{{ last?.yes }}</button>
    </template>
  </SheetBox>
</template>

<style scoped>
.btn { min-height: 3.125rem; }
.bad { background: var(--alert); box-shadow: none; }
.bad:hover:not(:disabled) { background: #ab2816; }
</style>
