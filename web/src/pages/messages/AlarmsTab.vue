<!-- 报警列表，未处理的置顶。宽屏为左侧列表、右侧详情，手机端分级显示 -->
<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import AlarmDetail from '../../components/AlarmDetail.vue'
import AlarmRow from '../../components/AlarmRow.vue'
import ListState from '../../components/ListState.vue'
import SubPage from '../../components/SubPage.vue'
import { pending } from '../../lib/alarms'
import { dayName, dayOf } from '../../lib/format'
import { byDay } from '../../lib/group'
import { useSpot, wide } from '../../lib/wide'
import { useHouse } from '../../stores/house'

const house = useHouse(), route = useRoute()
useSpot(() => !!route.params.id)
const list = computed(() => house.alarms.list), id = computed(() => Number(route.params.id) || 0)
const shown = computed(() => list.value.find(a => a.id === id.value) ?? (wide.value ? house.unseen[0] ?? list.value[0] : undefined))
const today = computed(() => dayOf(house.now ?? list.value[0]?.t ?? 0))
const groups = computed(() => [
  ...(house.unseen.length ? [{ title: '未处理', list: house.unseen }] : []),
  ...byDay(list.value.filter(a => !pending(a)), a => a.t).map(g => ({ title: dayName(g.day, today.value), list: g.list })),
])
</script>

<template>
  <div class="two" :class="{ deep: id }">
    <section class="left" aria-label="报警列表">
      <template v-for="g in groups" :key="g.title">
        <h2>{{ g.title }}</h2>
        <ul class="list"><AlarmRow v-for="a in g.list" :key="a.id" :alarm="a" :picked="wide && shown?.id === a.id" /></ul>
      </template>
      <div v-if="!list.length" class="sheet"><ListState :busy="house.alarms.busy || !house.alarms.loaded && !house.alarms.wrong" :wrong="house.alarms.wrong" @again="house.alarms.reload()"><b>暂无报警</b></ListState></div>
      <button v-else-if="!house.alarms.end && house.alarms.loaded" class="btn more" :disabled="house.alarms.busy" @click="house.alarms.older()">加载更多</button>
      <p v-if="list.length && house.alarms.wrong" class="problem small">加载失败：{{ house.alarms.wrong }}</p>
    </section>
    <SubPage v-if="shown" class="right" title="报警" up="/messages/alarms"><AlarmDetail :key="shown.id" class="sheet" :alarm="shown" /></SubPage>
    <SubPage v-else-if="id" class="right" title="报警" up="/messages/alarms"><div class="sheet"><ListState :busy="house.alarms.busy"><b>未找到该报警</b><p class="soft">请在列表中加载更早的记录</p></ListState></div></SubPage>
  </div>
</template>

<style scoped>
.two { display: grid; gap: var(--s5); align-items: start; }
.left { display: grid; gap: var(--s2); min-width: 0; }
h2 { margin: var(--s2) 0 0 1.125rem; font-size: var(--t2); color: var(--ink-2); }
h2:first-child { margin-top: 0; }
.more { margin-top: var(--s2); }
@media (min-width: 960px) { .two:has(.right) { grid-template-columns: minmax(20rem, 27rem) minmax(0, 1fr); } .right { position: sticky; top: 5.5rem; } .right :deep(> header) { display: none; } }
@media (max-width: 959px) { .deep .left { display: none; } }
</style>
