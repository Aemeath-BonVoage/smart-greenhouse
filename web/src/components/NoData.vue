<!-- 无数据时的提示 -->
<script setup lang="ts">
import { computed } from 'vue'
import { useHouse } from '../stores/house'
import ArchScene from './ArchScene.vue'

const house = useHouse()
const say = computed(() => {
  if (house.link.retryAt) return { mood: 'broken' as const, title: '无法连接服务器', text: '正在自动重连，请检查网络与服务器状态' }
  if (!house.ready) return { mood: 'busy' as const, title: '', text: '正在加载数据' }
  if (house.none) return { mood: 'empty' as const, title: '尚未接入大棚', text: '控制器联网后将自动添加' }
  return { mood: 'empty' as const, title: '暂无数据', text: '控制器每分钟上报一次数据' }
})
</script>

<template>
  <ArchScene class="none" :mood="say.mood"><b v-if="say.title">{{ say.title }}</b><p class="soft">{{ say.text }}</p></ArchScene>
</template>

<style scoped>
.none { min-height: 60vh; padding: var(--s5); }
.none.sheet { min-height: 24rem; }
</style>
