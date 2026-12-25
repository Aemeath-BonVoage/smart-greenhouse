<!-- 大棚资料：名称、面积、各分区作物与设备额定值 -->
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import NoData from '../../components/NoData.vue'
import OwnerNote from '../../components/OwnerNote.vue'
import SubPage from '../../components/SubPage.vue'
import { sayError } from '../../data/source'
import { ask } from '../../lib/ask'
import { vBlock } from '../../lib/block'
import { dayOf, fromInput } from '../../lib/format'
import { merge } from '../../lib/merge'
import { say } from '../../lib/toast'
import { useHouse } from '../../stores/house'
import { useSession } from '../../stores/session'
import type { Settings } from '../../types'

type Part = Pick<Settings, 'name' | 'area' | 'zones' | 'rated'>
const house = useHouse(), session = useSession()
const part = (s: Part): Part => ({ name: s.name, area: s.area, zones: s.zones.map(z => ({ ...z })), rated: { ...s.rated } })
const draft = ref<Part | null>(null), busy = ref(false), text = (x: unknown) => JSON.stringify(x)
const edited = computed(() => {
  const a = draft.value, b = house.settings
  return a && b ? (['name', 'area', 'zones', 'rated'] as const).filter(k => text(a[k]) !== text(part(b)[k])) : []
})
/** 其他成员修改资料后，未编辑的项随之更新，已编辑的项保留 */
watch(() => house.settings, (now, old) => { if (now) draft.value = draft.value && old ? merge(draft.value, part(old), part(now)) : part(now) }, { immediate: true })
watch(() => house.id, () => { draft.value = house.settings && part(house.settings) })

const RATED = [
  { k: 'heat', name: '加热', unit: 'W/m²' }, { k: 'lamp', name: '补光', unit: 'W/m²' }, { k: 'co2', name: 'CO₂ 补给', unit: 'g/(h·m²)' },
  { k: 'drip', name: '滴灌', unit: 'L/(h·m²)' }, { k: 'mist', name: '喷雾', unit: 'L/(h·m²)' },
] as const
/** 种植天数 */
const grown = (since: string) => {
  const n = since && house.now !== null ? dayOf(house.now) - dayOf(fromInput(`${since}T00:00`)) : -1
  return n >= 0 ? `第 ${n + 1} 天` : ''
}
const wrong = computed(() => {
  const d = draft.value
  if (!d) return ''
  if (!d.name.trim() || d.zones.some(z => !z.name.trim())) return '名称不能为空'
  if (!(d.area > 0) || RATED.some(r => typeof d.rated[r.k] !== 'number' || d.rated[r.k] < 0)) return '面积和额定值须为数字'
  return ''
})
const stuck = computed(() => session.whyOwner || (house.online.esp32 ? '控制器在线时不能删除，请先断开控制器电源' : ''))
async function drop() {
  const name = house.settings?.name ?? '当前大棚'
  if (!(await ask({ title: `删除 ${name}？`, text: '该大棚的数据、报警和农事记录将永久删除，无法恢复。', yes: '删除', bad: true }))) return
  busy.value = true
  await house.dropHouse().then(() => say(`${name} 已删除`), e => say(sayError(e), true))
  busy.value = false
}
async function save() {
  const sent = part(draft.value!)
  busy.value = true
  await house.change(Object.fromEntries(edited.value.map(k => [k, sent[k]]))).then(() => {
    draft.value = merge(draft.value!, sent, part(house.settings!))                            // 后端会去除首尾空格；保存期间继续编辑的内容保留
    session.saved()
  }, e => say(sayError(e), true))
  busy.value = false
}
</script>

<template>
  <SubPage title="大棚资料" up="/me">
    <OwnerNote />
    <form v-if="draft" @submit.prevent="save">
      <fieldset :disabled="!session.owner" class="all">
        <div class="list">
          <label class="row"><span>名称</span><input v-model="draft.name" maxlength="20"></label>
          <label class="row"><span>面积</span><input v-model.number="draft.area" type="number" inputmode="decimal" min="1" step="any"><em>m²</em></label>
        </div>
        <h2>分区与作物</h2>
        <div class="zones">
          <div v-for="(z, i) in draft.zones" :key="i" class="list">
            <label class="row"><span>名称</span><input v-model="z.name" maxlength="10"></label>
            <label class="row"><span>作物</span><input v-model="z.crop" maxlength="20" placeholder="未填写"></label>
            <label class="row"><span>种植日期</span><small v-if="grown(z.since)" class="soft">{{ grown(z.since) }}</small><input v-if="session.owner || z.since" v-model="z.since" type="date"><input v-else placeholder="未填写"></label>
          </div>
        </div>
        <h2>设备额定值</h2>
        <div class="list rated"><label v-for="r in RATED" :key="r.k" class="row"><span>{{ r.name }}</span><input v-model.number="draft.rated[r.k]" type="number" inputmode="decimal" min="0" step="any"><em>{{ r.unit }}</em></label></div>
      </fieldset>
      <button v-if="session.owner && !house.film" v-block="stuck" type="button" class="btn gone" :disabled="busy" @click="drop">删除大棚</button>
      <Transition name="pop"><div v-if="edited.length" class="glass bar afloat">
        <p v-if="wrong" class="problem small" role="alert">{{ wrong }}</p>
        <button type="button" class="btn" @click="draft = part(house.settings!)">取消</button>
        <button v-block="session.whyOwner" class="btn main" :disabled="busy || !!wrong">保存</button>
      </div></Transition>
    </form>
    <NoData v-else class="sheet" />
  </SubPage>
</template>

<style scoped>
.all, form { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--s4); min-width: 0; }
h2 { margin: var(--s2) 0 calc(-1 * var(--s1)) 1.125rem; font-size: var(--t2); color: var(--ink-2); }
em { font-style: normal; color: var(--ink-2); min-width: 1.5rem; }
.rated em { min-width: 4.25rem; }
input:disabled { opacity: 1; -webkit-text-fill-color: var(--ink); }
input[type=date] { flex: 0 1 9.5rem; margin-left: auto; }
input:disabled::-webkit-calendar-picker-indicator { display: none; }
input[type=number] { appearance: textfield; }
input::-webkit-inner-spin-button { display: none; }
.row span, .row small { white-space: nowrap; }
.row small { margin-left: auto; }
.row small + input { margin-left: 0; }
.under { margin-top: calc(-1 * var(--s2)); }
.gone { justify-self: start; margin-top: var(--s3); color: var(--alert-ink); }
.zones { display: grid; gap: var(--s4); grid-template-columns: repeat(auto-fill, minmax(min(22rem, 100%), 1fr)); }
.bar { position: sticky; z-index: 5; bottom: 1.25rem; justify-self: end; display: flex; align-items: center; gap: var(--s2); padding: .375rem; --thin: .82; }
.bar p { padding-left: var(--s4); }
@media (max-width: 959px) { .bar { bottom: calc(5.25rem + var(--edge-bottom)); width: 100%; } .bar .btn { flex: 1; } }
</style>
