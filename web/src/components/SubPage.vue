<!-- “我的”和“消息”的下级页面：标题栏，手机端带返回按钮 -->
<script setup lang="ts">
import { useRouter } from 'vue-router'
import AppIcon from './AppIcon.vue'

const p = defineProps<{ title: string; up: string }>()           // up：上级页面
const router = useRouter()
/** 由上级页面进入时后退；直接打开时跳转到上级页面 */
const back = () => ((history.state as { back?: string } | null)?.back?.startsWith(p.up) ? router.back() : router.replace(p.up))
</script>

<template>
  <section class="sub">
    <header>
      <button class="glass round press" aria-label="返回" @click="back"><AppIcon name="back" :size="22" /></button>
      <h1>{{ title }}</h1><slot name="side" />
    </header>
    <slot />
  </section>
</template>

<style scoped>
.sub { display: grid; align-content: start; gap: var(--s4); min-width: 0; }
header { display: flex; align-items: center; gap: var(--s3); min-height: 2.75rem; }
h1 { font-size: 1.625rem; margin-right: auto; }
.glass { flex: none; }
@media (min-width: 960px) { .glass { display: none; } h1 { font-size: var(--t4); } }
@media (max-width: 959px) {
  .glass { position: fixed; z-index: 15; top: var(--head); left: var(--side-l); --thin: .7; }
  header { padding: 0 8rem 0 3.5rem; }
  h1 { font-size: 1.25rem; }
}
</style>
