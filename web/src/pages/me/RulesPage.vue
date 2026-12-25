<!-- 报警设置：启用状态、阈值与持续时间 -->
<script setup lang="ts">
import { computed, ref } from 'vue'
import AppIcon from '../../components/AppIcon.vue'
import NoData from '../../components/NoData.vue'
import NumStep from '../../components/NumStep.vue'
import OnOff from '../../components/OnOff.vue'
import OwnerNote from '../../components/OwnerNote.vue'
import SheetBox from '../../components/SheetBox.vue'
import SubPage from '../../components/SubPage.vue'
import { sayError } from '../../data/source'
import { ALARMS, KINDS, ruleText } from '../../lib/alarms'
import { ask } from '../../lib/ask'
import { vBlock } from '../../lib/block'
import { say } from '../../lib/toast'
import { useHouse } from '../../stores/house'
import { useSession } from '../../stores/session'
import type { AlarmKind, Rule } from '../../types'

const house = useHouse(), session = useSession()
const rules = computed(() => house.settings?.alarms), busy = ref(false)
const open = ref(false), kind = ref<AlarmKind>('cold'), limit = ref(0), minutes = ref(0)

const put = (k: AlarmKind, r: Partial<Rule>) => house.change({ alarms: { [k]: r } })
async function flip(k: AlarmKind, on: boolean) {
  if (!on && ['cold', 'hot', 'guard', 'offline'].includes(k)
    && !(await ask({ title: `关闭“${ALARMS[k].name}”报警？`, text: '关闭后，该类异常不再提醒，也不再记录。', yes: '关闭', bad: true }))) return
  await put(k, { on }).then(() => session.saved(on ? '已开启' : '已关闭'), e => say(sayError(e), true))
}
function edit(k: AlarmKind) {
  kind.value = k
  limit.value = rules.value![k].limit ?? 0
  minutes.value = rules.value![k].minutes ?? 0
  open.value = true
}
async function save() {
  busy.value = true
  const r: Partial<Rule> = { minutes: minutes.value }
  if (ALARMS[kind.value].range) r.limit = limit.value
  await put(kind.value, r).then(() => { open.value = false; session.saved() }, e => say(sayError(e), true))
  busy.value = false
}
const usual = computed(() => ALARMS[kind.value].usual!)
const edited = computed(() => limit.value !== (usual.value.limit ?? 0) || minutes.value !== (usual.value.minutes ?? 0))
</script>

<template>
  <SubPage title="报警设置" up="/me">
    <OwnerNote />
    <ul v-if="rules" class="list">
      <li v-for="k in KINDS" :key="k" :class="{ off: !rules[k].on }">
        <component :is="ALARMS[k].usual && session.owner ? 'button' : 'div'" class="row" @click="ALARMS[k].usual && session.owner && edit(k)">
          <AppIcon :name="ALARMS[k].icon" /><span>{{ ALARMS[k].name }}<small class="even">{{ rules[k].on ? ruleText(k, rules) : '已关闭' }}</small></span>
          <AppIcon v-if="ALARMS[k].usual && session.owner" name="edit" :size="18" />
        </component>
        <OnOff v-block="session.whyOwner" :label="`启用${ALARMS[k].name}报警`" :on="rules[k].on" @flip="flip(k, $event)" />
      </li>
    </ul>
    <NoData v-else class="sheet" />

    <SheetBox v-model="open" :title="ALARMS[kind].name">
      <div class="list">
        <div v-if="ALARMS[kind].range" class="row"><span>{{ kind === 'bias' ? '偏差超过' : ALARMS[kind].over ? '高于' : '低于' }}</span>
          <NumStep v-model="limit" class="end" label="阈值" :unit="ALARMS[kind].unit!" :min="ALARMS[kind].range![0]" :max="ALARMS[kind].range![1]" :step="ALARMS[kind].range![2]" /></div>
        <div v-if="usual?.minutes" class="row"><span>{{ kind === 'offline' ? '离线超过' : '持续' }}</span>
          <NumStep v-model="minutes" class="end" label="持续时间" unit="分钟" :min="1" :max="kind === 'offline' ? 60 : 180" :step="kind === 'offline' ? 1 : 5" /></div>
      </div>
      <button v-if="usual" class="btn" :style="{ visibility: edited ? undefined : 'hidden' }" @click="limit = usual.limit ?? 0; minutes = usual.minutes ?? 0">恢复默认值：{{ ALARMS[kind].range ? ALARMS[kind].say(usual.limit) : '' }}{{ ALARMS[kind].range && usual.minutes ? '，' : '' }}{{ usual.minutes ? `${usual.minutes} 分钟` : '' }}</button>
      <template #foot><button v-block="session.whyOwner" class="btn main" :disabled="busy" @click="save">保存</button></template>
    </SheetBox>
  </SubPage>
</template>

<style scoped>
li { display: flex; align-items: center; padding-right: 1.125rem; }
li .row { flex: 1; min-width: 0; min-height: 4rem; }
.row > span { display: grid; line-height: 1.4; }
small { font: 400 var(--t2)/1.4 var(--font); color: var(--ink-2); text-wrap: balance; }
@media (max-width: 959px) { li .row { padding-right: .5rem; } }
.row > svg:last-child:not(:first-child) { margin-left: auto; color: rgb(42 36 48 / .4); }
.off .row > :first-child { color: #958d9b; }
.end { margin-left: auto; }
</style>
