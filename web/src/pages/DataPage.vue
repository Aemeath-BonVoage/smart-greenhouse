<!-- 数据页：曲线、日报、农事记录 -->
<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import NoData from '../components/NoData.vue'
import PickOne from '../components/PickOne.vue'
import { useHouse } from '../stores/house'

const house = useHouse(), route = useRoute(), router = useRouter()
const tabs = [{ value: 'curves', text: '曲线' }, { value: 'days', text: '日报' }, { value: 'notes', text: '农事' }]
const tab = computed({ get: () => route.path.split('/')[2] ?? 'curves', set: v => { router.replace(`/data/${v}`) } })
</script>

<template>
  <div class="page">
    <div class="head"><h1>数据</h1><PickOne v-model="tab" label="数据类型" :options="tabs" /></div>
    <NoData v-if="house.none" />
    <RouterView v-else v-slot="{ Component }"><Transition name="turn" mode="out-in"><component :is="Component" /></Transition></RouterView>
  </div>
</template>
