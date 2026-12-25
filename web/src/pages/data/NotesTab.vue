<!-- 农事记录：灌溉、施肥、施药、采收等 -->
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import AppIcon from '../../components/AppIcon.vue'
import ListState from '../../components/ListState.vue'
import PickOne from '../../components/PickOne.vue'
import SheetBox from '../../components/SheetBox.vue'
import { Refused, sayError } from '../../data/source'
import { ask } from '../../lib/ask'
import { vBlock } from '../../lib/block'
import { dayName, dayOf, fromInput, hm, toInput } from '../../lib/format'
import { byDay } from '../../lib/group'
import { say } from '../../lib/toast'
import { NOTES } from '../../lib/words'
import { useHouse } from '../../stores/house'
import { useSession } from '../../stores/session'
import type { Note, NoteKind } from '../../types'

const house = useHouse(), session = useSession()
watch(() => [house.id, house.link.up], () => { if (house.id) house.notes.reload() }, { immediate: true })
const now = computed(() => house.time)
const days = computed(() => byDay(house.notes.list, n => n.t))

const kinds = Object.entries(NOTES).map(([value, k]) => ({ value: value as NoteKind, ...k }))
const zones = computed(() => [{ value: 0, text: '整棚' }, ...(house.settings?.zones ?? []).map((z, i) => ({ value: i + 1, text: z.name || `${i + 1} 区` }))])
const need = computed(() => (kind.value === 'other' && !text.value.trim() ? '请填写内容' : !at.value ? '请选择时间' : fromInput(at.value) > now.value ? '时间不能晚于当前时间' : ''))
const open = ref(false), busy = ref(false), kind = ref<NoteKind>('water'), zone = ref(0), text = ref(''), at = ref('')
/** 各类农事最近一次的日期 */
const last = (k: NoteKind) => {
  const n = days.value.flatMap(g => g.list).find(x => x.kind === k)
  return n ? dayName(dayOf(n.t), dayOf(now.value)) : !house.notes.loaded ? '' : house.notes.end ? '无记录' : '近期无记录'
}
function start(k: NoteKind = kind.value) {
  kind.value = k
  text.value = ''
  at.value = toInput(now.value)
  open.value = true
}
async function add() {
  busy.value = true
  try {
    house.notes.put(await house.source!.addNote({ zone: zone.value, kind: kind.value, text: text.value.trim(), t: fromInput(at.value) }))
    open.value = false
    session.saved()
  } catch (e) { say(sayError(e), true) }
  busy.value = false
}
async function drop(n: Note) {
  if (!(await ask({ title: '删除该记录？', text: `${dayName(dayOf(n.t), dayOf(now.value))}的${NOTES[n.kind].name}记录，删除后无法恢复。`, yes: '删除', bad: true }))) return
  await house.source!.dropNote(n.id).then(() => { house.notes.drop(n.id); session.saved('已删除') }, e => {
    if (e instanceof Refused && e.status === 404) house.notes.drop(n.id)                    // 已在其他设备上删除
    say(sayError(e), true)
  })
}
</script>

<template>
  <div>
  <section class="sheet">
    <div class="last" :class="{ busy: !house.notes.loaded }">
      <component :is="session.hands ? 'button' : 'p'" v-for="k in kinds.slice(0, 5)" :key="k.value" v-block="session.hands ? session.away : ''" :aria-label="session.hands ? `添加${k.name}记录${last(k.value) && `，最近一次：${last(k.value)}`}` : undefined" @click="session.hands && start(k.value)">
        <AppIcon :name="k.icon" :size="24" /><b>{{ k.name }}</b><span>{{ last(k.value) || '　' }}</span>
      </component>
      <button v-if="session.hands" v-block="session.away" class="more-kind" @click="start('other')"><AppIcon name="plus" :size="24" /><b>其他</b><span>添加记录</span></button>
    </div>
    <template v-for="g in days" :key="g.day">
      <h2>{{ dayName(g.day, dayOf(now)) }}</h2>
      <TransitionGroup tag="ul" name="pop">
        <li v-for="n in g.list" :key="n.id">
          <span class="dot"><AppIcon :name="NOTES[n.kind].icon" :size="22" /></span>
          <div><h3>{{ NOTES[n.kind].name }}，{{ house.name(n.zone) }}</h3><p v-if="n.text">{{ n.text }}</p><p class="soft small even">{{ hm(n.t) }}，{{ n.who }}</p></div>
          <button v-if="session.owner || (session.hands && n.who === session.name)" v-block="session.away" class="round press" :aria-label="`删除${NOTES[n.kind].name}记录`" @click="drop(n)"><AppIcon name="trash" :size="20" /></button>
        </li>
      </TransitionGroup>
    </template>
    <ListState v-if="!days.length" :busy="house.notes.busy || !house.notes.loaded && !house.notes.wrong" :wrong="house.notes.wrong" @again="house.notes.reload()"><b>暂无农事记录</b></ListState>
    <button v-if="!house.notes.end && house.notes.loaded" class="btn more" :disabled="house.notes.busy" @click="house.notes.older()">加载更多</button>
    <p v-if="days.length && house.notes.wrong" class="problem small">加载失败：{{ house.notes.wrong }}</p>
  </section>

  <SheetBox v-model="open" title="添加农事记录">
    <fieldset class="kinds"><legend class="sr">农事类型</legend>
      <label v-for="k in kinds" :key="k.value" :class="{ on: k.value === kind }"><input v-model="kind" class="sr" type="radio" name="kind" :value="k.value"><AppIcon :name="k.icon" :size="26" />{{ k.name }}</label>
    </fieldset>
    <PickOne v-model="zone" class="zones" label="分区" :options="zones" />
    <textarea v-model="text" aria-label="内容" :placeholder="kind === 'other' ? '请填写内容' : '用料、用量等（选填）'" maxlength="500" rows="3" />
    <div class="list"><label class="row"><span>时间</span><input v-model="at" type="datetime-local" :max="toInput(now)" required></label></div>
    <template #foot><button v-block="session.away || need" class="btn main" :disabled="busy" @click="add">保存</button></template>
  </SheetBox>
  </div>
</template>

<style scoped>
.sheet { position: relative; padding-block: 1.25rem; }
.last { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: var(--s3); }
.last > * { display: grid; grid-template-columns: auto 1fr; justify-items: start; gap: 0 var(--s3); padding: .75rem 1rem; border-radius: 1.25rem; background: rgb(42 36 48 / .045); text-align: left; transition: background var(--quick), scale var(--spring); }
.last > button:hover { background: rgb(42 36 48 / .09); }
.last > button:active { scale: .96; }
.last svg { grid-row: span 2; align-self: center; color: var(--purple); }
.last b { font-weight: 650; line-height: 1.35; }
.last span { font-size: .8125rem; color: var(--ink-2); }
.last .more-kind { background: var(--purple); color: #fff; }
.last .more-kind:hover { background: #7a1675; }
.more-kind svg, .more-kind span { color: inherit; }
h2 { margin: var(--s5) 0 .25rem; font-size: var(--t2); color: var(--ink-2); }
li { display: grid; grid-template-columns: 2.5rem minmax(0, 1fr) auto; gap: 0 var(--s3); align-items: center; padding: .75rem 0; }
li + li { border-top: 1px solid var(--hair); }
.dot { display: grid; place-items: center; width: 2.5rem; height: 2.5rem; border-radius: 50%; background: #f1e4f0; color: var(--purple); }
.round { color: var(--ink-2); }
.more { width: 100%; }
.kinds { display: grid; grid-template-columns: repeat(3, 1fr); gap: var(--s2); }
.kinds label { display: grid; justify-items: center; gap: .25rem; padding: .75rem 0; border-radius: 1.25rem; background: var(--fill); font-size: var(--t2); font-weight: 600; cursor: pointer; transition: background var(--quick), color var(--quick), scale var(--spring); }
.kinds label:active { scale: .95; }
.kinds .on { background: var(--purple); color: #fff; }
.kinds label:has(:focus-visible) { outline: 3px solid var(--gold); outline-offset: 2px; }
.zones :deep(label) { padding: 0 .25rem; }
textarea { width: 100%; padding: .75rem 1.125rem; border: 0; border-radius: 1.25rem; background: rgb(255 255 255 / .8); font: inherit; font-size: max(16px, 1rem); color: inherit; resize: vertical; }
@media (max-width: 1199px) { .last { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
@media (max-width: 959px) { .last { gap: var(--s2); } .last > * { grid-template-columns: minmax(0, 1fr); padding: .75rem .875rem; } }
</style>
