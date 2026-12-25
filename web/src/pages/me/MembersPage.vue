<!-- 成员管理，仅管理员可用 -->
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import AppIcon from '../../components/AppIcon.vue'
import ListState from '../../components/ListState.vue'
import OwnerNote from '../../components/OwnerNote.vue'
import RolePick from '../../components/RolePick.vue'
import SheetBox from '../../components/SheetBox.vue'
import SubPage from '../../components/SubPage.vue'
import { sayError } from '../../data/source'
import { ask } from '../../lib/ask'
import { vBlock } from '../../lib/block'
import { wall } from '../../lib/format'
import { say } from '../../lib/toast'
import { ROLES } from '../../lib/words'
import { useHouse } from '../../stores/house'
import { useSession } from '../../stores/session'
import type { Member, Role } from '../../types'

const house = useHouse(), session = useSession()
const list = ref<Member[] | null>(null), wrong = ref(''), busy = ref(false)
async function load() {
  if (!session.owner) return
  await house.source!.members().then(m => { list.value = m; wrong.value = '' }, e => { wrong.value = sayError(e) })
}
watch(() => house.link.up, load, { immediate: true })

const open = ref(false), who = ref<Member | null>(null)          // who 为 null 时为添加成员
const name = ref(''), role = ref<Role>('operator'), password = ref('')
function edit(m: Member | null) {
  who.value = m
  name.value = m?.name ?? ''
  role.value = m?.role ?? 'operator'
  password.value = ''
  open.value = true
}
const problem = computed(() => (!who.value && !name.value.trim() ? '请填写用户名' : (!who.value || password.value) && password.value.length < 8 ? '密码长度不能少于 8 位' : ''))
const same = computed(() => !!who.value && role.value === who.value.role && !password.value)

/** 执行操作，成功后关闭弹层并刷新 */
async function run(job: () => Promise<void>, done: string) {
  busy.value = true
  await job().then(() => { open.value = false; session.saved(done); return load() }, e => say(sayError(e), true))
  busy.value = false
}
const save = () => run(async () => {
  const s = house.source!, m = who.value
  if (!m) return s.addMember(name.value.trim(), password.value, role.value)
  if (role.value !== m.role) await s.editMember(m.name, { role: role.value })
  if (password.value) await s.editMember(m.name, { password: password.value })
}, who.value ? '已保存' : `已添加成员 ${name.value.trim()}`)
async function drop() {
  const m = who.value!
  if (await ask({ title: `删除成员 ${m.name}？`, text: '该账号将立即无法登录，历史操作记录保留。', yes: '删除', bad: true })) run(() => house.source!.dropMember(m.name), '已删除')
}
</script>

<template>
  <SubPage title="成员" up="/me">
    <template #side><button v-if="session.owner" v-block="session.away" class="btn add afloat" @click="edit(null)"><AppIcon name="plus" :size="20" />添加成员</button></template>
    <OwnerNote>仅管理员可查看成员</OwnerNote>
    <template v-if="session.owner">
      <div v-if="list" class="list">
        <component :is="m.name === session.name ? 'div' : 'button'" v-for="m in list" :key="m.name" class="row" @click="m.name === session.name || edit(m)">
          <i><AppIcon name="person" :size="22" /></i><span>{{ m.name }}{{ m.name === session.name ? '（本人）' : '' }}<small>{{ m.last ? `最近在线 ${wall(m.last)}` : '从未登录' }}</small></span>
          <span class="end">{{ ROLES[m.role].name }}</span><AppIcon v-if="m.name !== session.name" name="arrow" :size="18" /><em v-else />
        </component>
      </div>
      <div v-else class="sheet"><ListState :busy="!wrong" :wrong="wrong" :rows="3" @again="load" /></div>
    </template>

    <SheetBox v-model="open" :title="who ? who.name : '添加成员'">
      <div v-if="!who" class="list"><label class="row"><span>用户名</span><input v-model="name" maxlength="20" autocomplete="off"></label></div>
      <RolePick v-model="role" />
      <div class="list"><label class="row"><span>{{ who ? '重置密码' : '密码' }}</span><input v-model="password" type="text" autocomplete="off" autocapitalize="off" :placeholder="who ? '留空则不修改' : '至少 8 位'"></label></div>
      <template #foot>
        <button v-if="who" v-block="session.away" class="btn drop" :disabled="busy" @click="drop"><AppIcon name="trash" :size="20" />删除</button>
        <button v-block="session.away || problem" class="btn main" :disabled="busy || same" @click="save">{{ who ? '保存' : '添加' }}</button>
      </template>
    </SheetBox>
  </SubPage>
</template>

<style scoped>
.list .row { min-height: 4.25rem; }
i { display: grid; place-items: center; width: 2.5rem; height: 2.5rem; border-radius: 50%; background: #f1e4f0; color: var(--purple); }
.row > i { flex: none; }
.row > span:first-of-type { display: grid; min-width: 0; line-height: 1.4; overflow-wrap: anywhere; }
small { font: 400 var(--t2)/1.4 var(--font); color: var(--ink-2); }
.row > .end { flex: none; font-weight: 600 !important; }
em { width: 1.125rem; }
.drop { min-height: 3.125rem; color: var(--alert-ink); }
.add { background: rgb(255 255 255 / .7); }
@media (max-width: 959px) { .add { position: fixed; z-index: 14; right: 1rem; bottom: calc(5.75rem + var(--edge-bottom)); min-height: 3.25rem; background: var(--purple); color: #fff; } }
</style>
