<!-- 通知设置：本机通知与群机器人推送 -->
<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import OnOff from '../../components/OnOff.vue'
import PickOne from '../../components/PickOne.vue'
import SubPage from '../../components/SubPage.vue'
import { sayError } from '../../data/source'
import { vBlock } from '../../lib/block'
import { say } from '../../lib/toast'
import { newer } from '../../lib/version'
import { useHouse } from '../../stores/house'
import { useNotice } from '../../stores/notice'
import { useSession } from '../../stores/session'
import type { BotKind } from '../../types'

const house = useHouse(), session = useSession(), notice = useNotice()
const BOTS: { value: BotKind; text: string; host?: string }[] = [
  { value: 'none', text: '关闭' }, { value: 'wecom', text: '企业微信', host: 'qyapi.weixin.qq.com' }, { value: 'dingtalk', text: '钉钉', host: 'oapi.dingtalk.com' }, { value: 'feishu', text: '飞书', host: 'open.feishu.cn' },
]
const to = ref<BotKind>('none'), url = ref(''), busy = ref('')
const saved = computed(() => house.settings?.notify), bot = computed(() => BOTS.find(b => b.value === to.value)!)
const equal = (n = saved.value) => to.value === (n?.to ?? 'none') && (to.value === 'none' || url.value.trim() === n?.url)
const same = computed(() => equal())
const fill = () => { to.value = saved.value?.to ?? 'none'; url.value = saved.value?.url ?? '' }
watch(saved, (_, old) => { if (equal(old ?? { to: 'none', url: '' })) fill() }, { immediate: true })                 // 编辑中的内容不覆盖
watch(() => house.id, fill)
const odd = computed(() => to.value !== 'none' && url.value.trim() !== '' && !url.value.trim().startsWith(`https://${bot.value.host}/`))

/** 群机器人的关键词。1.1.0 及以前的后端以大棚名称作为关键词 */
const old = ref(false), keyword = computed(() => (old.value ? house.settings?.name : '智慧大棚'))
onMounted(() => { if (!house.film) session.health().then(h => { old.value = newer('1.1.1', h.version) }, () => {}) })

async function save() {
  if (to.value !== 'none' && !url.value.trim()) return say('请填写机器人地址', true)
  busy.value = 'save'
  await house.change({ notify: { to: to.value, url: to.value === 'none' ? '' : url.value.trim() } }).then(() => session.saved(), e => say(sayError(e), true))
  busy.value = ''
}
async function test() {
  busy.value = 'test'
  await house.source!.tryNotify().then(r => say(r.ok ? '测试消息已发送' : r.why ?? '发送失败', !r.ok), e => say(sayError(e), true))
  busy.value = ''
}
</script>

<template>
  <SubPage title="通知设置" up="/me">
    <h2>本机通知</h2>
    <div class="list">
      <div v-if="notice.can" class="row"><span>系统通知</span><OnOff label="系统通知" :on="notice.system" @flip="notice.setSystem($event)" /></div>
      <div class="row"><span>提示音</span><OnOff label="提示音" :on="notice.sound" @flip="notice.setSound($event)" /></div>
    </div>
    <p v-if="notice.refused" class="problem small under">未获得通知权限，请在系统设置中开启</p>

    <h2>群机器人推送</h2>
    <form v-if="session.owner && house.settings" @submit.prevent="save">
      <PickOne v-model="to" label="推送平台" :options="BOTS" />
      <template v-if="to !== 'none'">
        <label class="field"><span>机器人地址</span><input v-model="url" type="url" inputmode="url" autocapitalize="off" autocomplete="off" :placeholder="`https://${bot.host}/`"></label>
        <p v-if="odd" class="problem small">{{ bot.text }}机器人地址格式错误</p>
        <p v-if="to !== 'wecom'" class="soft small">机器人的安全设置请选择“自定义关键词”，并填写“{{ keyword }}”</p>
      </template>
      <footer v-if="!same || (saved && saved.to !== 'none')">
        <button v-block="session.whyOwner" class="btn main" :disabled="!!busy || same || odd">保存</button>
        <button v-if="saved && saved.to !== 'none'" v-block="session.whyOwner" type="button" class="btn" :disabled="!!busy || !same" @click="test">{{ busy === 'test' ? '正在发送' : '发送测试消息' }}</button>
      </footer>
    </form>
    <p v-else class="sheet soft">{{ !session.owner ? '仅管理员可配置' : house.none ? '接入大棚后可配置' : '连接服务器后可配置' }}</p>
  </SubPage>
</template>

<style scoped>
h2 { margin: var(--s2) 0 calc(-1 * var(--s1)) 1.125rem; font-size: var(--t2); color: var(--ink-2); }
.row { min-height: 4rem; justify-content: space-between; }
.row span { display: grid; line-height: 1.4; }
small { font: 400 var(--t2)/1.4 var(--font); color: var(--ink-2); }
form { display: grid; gap: var(--s4); padding: 1.125rem; border-radius: var(--r2); background: rgb(255 255 255 / .78); }
form .pick { width: fit-content; max-width: 100%; }
footer { display: flex; gap: var(--s3); }
@media (max-width: 959px) { form .pick { width: 100%; } form .pick :deep(label) { padding: 0; } footer .btn { flex: 1; min-height: 3rem; } }
</style>
