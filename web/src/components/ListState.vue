<!-- 列表的占位状态：加载中、加载失败、无数据。无数据时的文字由外部给定 -->
<script setup lang="ts">
import ArchScene from './ArchScene.vue'

withDefaults(defineProps<{ busy: boolean; wrong?: string; rows?: number }>(), { wrong: '', rows: 5 })
defineEmits<{ again: [] }>()
</script>

<template>
  <div v-if="busy" class="ghosts" role="status" aria-label="正在加载">
    <p v-for="i in rows" :key="i"><i class="ghost dot" /><span><i class="ghost" :style="{ width: `${38 + (i * 17) % 30}%` }" /><i class="ghost thin" :style="{ width: `${62 + (i * 23) % 30}%` }" /></span></p>
  </div>
  <ArchScene v-else-if="wrong" mood="broken" class="say"><b>加载失败</b><p class="soft">{{ wrong }}</p><button class="btn" @click="$emit('again')">重试</button></ArchScene>
  <ArchScene v-else mood="empty" class="say"><slot /></ArchScene>
</template>

<style scoped>
.ghosts { display: grid; gap: 1.375rem; padding: .75rem 0; }
.ghosts p { display: flex; align-items: center; gap: var(--s4); }
.ghosts span { flex: 1; display: grid; gap: .5rem; }
.ghost { height: .9375rem; }
.thin { height: .6875rem; }
.dot { flex: none; width: 2.5rem; height: 2.5rem; border-radius: 50%; }
.say { padding: 3rem 1rem; }
</style>
