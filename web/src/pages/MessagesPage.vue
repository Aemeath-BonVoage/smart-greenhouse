<!-- 消息页：报警、事件、操作 -->
<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import NoData from '../components/NoData.vue'
import PickOne from '../components/PickOne.vue'
import { sayError } from '../data/source'
import { vBlock } from '../lib/block'
import { say } from '../lib/toast'
import { useHouse } from '../stores/house'
import { useSession } from '../stores/session'

const house = useHouse(), session = useSession(), route = useRoute(), router = useRouter()
const tabs = [{ value: 'alarms', text: '报警' }, { value: 'events', text: '事件' }, { value: 'actions', text: '操作' }]
const tab = computed({ get: () => route.path.split('/')[2] ?? 'alarms', set: v => { router.replace(`/messages/${v}`) } })

const busy = ref(false)
async function all() {
  busy.value = true
  await house.seen(session.name).then(() => session.saved('已全部标为已处理'), e => say(sayError(e), true))
  busy.value = false
}
</script>

<template>
  <div class="page">
    <div class="head" :class="{ deep: route.params.id }">
      <h1>消息</h1><PickOne v-model="tab" label="消息类型" :options="tabs" />
      <button v-if="tab === 'alarms' && house.unseen.length > 1 && session.hands" v-block="session.away" class="btn" :disabled="busy" @click="all">全部标为已处理</button>
    </div>
    <NoData v-if="house.none" />
    <RouterView v-else v-slot="{ Component }"><Transition name="turn" mode="out-in"><component :is="Component" /></Transition></RouterView>
  </div>
</template>

<style scoped>
@media (max-width: 959px) { .deep { display: none; } .head .btn { width: 100%; } }
</style>
