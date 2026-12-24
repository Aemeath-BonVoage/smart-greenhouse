<!-- 无修改权限时的提示 -->
<script setup lang="ts">
import { useSession } from '../stores/session'
import AppIcon from './AppIcon.vue'

const session = useSession()
</script>

<template>
  <p v-if="!session.owner" class="note"><AppIcon name="lock" :size="20" /><slot>仅管理员可修改</slot></p>
</template>

<style scoped>
.note { display: flex; align-items: center; gap: var(--s2); width: fit-content; min-height: 2.5rem; padding: 0 1.125rem 0 .875rem; border-radius: var(--cap); background: rgb(255 246 226 / .85); color: var(--gold-ink); font-size: var(--t2); font-weight: 600; }
</style>
