<!-- 操作记录：操作人、时间、内容与执行结果 -->
<script setup lang="ts">
import { computed } from 'vue'
import AppIcon from '../../components/AppIcon.vue'
import ListState from '../../components/ListState.vue'
import { dayName, dayOf, hm, localMinutes } from '../../lib/format'
import { byDay } from '../../lib/group'
import { commandText, planLines, resultText } from '../../lib/words'
import { useHouse } from '../../stores/house'
import type { CommandRecord } from '../../types'

const house = useHouse()
/** 控制器从未连接时没有大棚时间，使用本机时间 */
const at = (r: CommandRecord) => r.t ?? localMinutes(new Date(r.time))
const days = computed(() => byDay(house.commands.list, at)), today = computed(() => dayOf(house.now ?? localMinutes()))
</script>

<template>
  <section class="sheet">
    <template v-for="g in days" :key="g.day">
      <h2>{{ dayName(g.day, today) }}</h2>
      <ol>
        <li v-for="r in g.list" :key="r.id" :class="{ failed: r.ok === false, wait: r.ok === null }">
          <time class="even">{{ hm(at(r)) }}</time>
          <AppIcon :name="r.ok ? 'check' : r.ok === null ? 'late' : 'alarm'" :size="22" />
          <div><h3 class="lines">{{ commandText(r.command, house.name) }}</h3><p v-for="l in planLines(r.command)" :key="l" class="even">{{ l }}</p></div>
          <p class="how">{{ resultText(r) }}</p>
          <p class="who">{{ r.who }}</p>
        </li>
      </ol>
    </template>
    <ListState v-if="!days.length" :busy="house.commands.busy || !house.commands.loaded && !house.commands.wrong" :wrong="house.commands.wrong" @again="house.commands.reload()"><b>暂无操作记录</b></ListState>
    <button v-if="!house.commands.end && house.commands.loaded" class="btn more" :disabled="house.commands.busy" @click="house.commands.older()">加载更多</button>
    <p v-if="days.length && house.commands.wrong" class="problem small">加载失败：{{ house.commands.wrong }}</p>
  </section>
</template>

<style scoped>
.sheet { padding-block: 1.25rem; }
h2 { margin: var(--s4) 0 .125rem; font-size: var(--t2); color: var(--ink-2); }
h2:first-child { margin-top: 0; }
li { display: grid; grid-template-columns: 2.75rem auto minmax(0, 1fr) auto; gap: 0 var(--s3); align-items: baseline; padding: .75rem 0; }
li + li { border-top: 1px solid var(--hair); }
li > svg { align-self: center; color: var(--purple); }
time { font-size: var(--t2); font-weight: 600; color: var(--ink-2); }
h3 { font-weight: 600; }
p { font-size: var(--t2); color: var(--ink-2); }
.failed > svg, .failed .how { color: var(--alert-ink); }
.wait > svg { color: var(--gold-ink); }
.who { grid-column: 4; grid-row: 1; }
.how { grid-column: 3 / -1; }
.more { width: 100%; margin-top: var(--s2); }
@media (min-width: 960px) {
  li { grid-template-columns: 3.25rem auto minmax(0, 1.4fr) minmax(0, 1fr) 6rem; }
  .how { grid-column: 4; }
  .who { grid-column: 5; text-align: right; }
}
</style>
