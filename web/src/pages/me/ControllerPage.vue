<!-- 控制器：在线状态、版本、重启原因与固件升级 -->
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import AppIcon from '../../components/AppIcon.vue'
import NoData from '../../components/NoData.vue'
import SubPage from '../../components/SubPage.vue'
import { sayError } from '../../data/source'
import { ask } from '../../lib/ask'
import { vBlock } from '../../lib/block'
import { num, wall, when } from '../../lib/format'
import { say } from '../../lib/toast'
import { newer } from '../../lib/version'
import { BOOT } from '../../lib/words'
import { useHouse } from '../../stores/house'
import { useSession } from '../../stores/session'
import { type Stage, useUpgrade } from '../../stores/upgrade'
import type { Firmware } from '../../types'

const house = useHouse(), session = useSession(), job = useUpgrade()
const sure = computed(() => !!house.film || house.link.up)       // 客户端离线时无法确定控制器状态
const boot = computed(() => house.events.list.find(e => e.type === 'boot'))

const fresh = ref<Firmware | null | undefined>(undefined), wrong = ref(''), uploading = ref(false)      // undefined 表示尚未查询
async function look() {
  try {
    fresh.value = await house.source!.firmware()
    wrong.value = ''
  } catch (e) { wrong.value = sayError(e) }
}
watch(() => house.link.up, up => { if (up) look() }, { immediate: true })
const other = computed(() => !!fresh.value && !!house.info && fresh.value.version !== house.info.version)
/** 服务器上的固件可能早于当前版本，例如已通过 USB 烧录新版本 */
const verb = computed(() => (other.value && newer(house.info!.version, fresh.value!.version) ? '降级' : '升级'))

async function start() {
  const f = fresh.value!, how = verb.value
  if (await ask({ title: `${how}至 ${f.version}？`, yes: how, text: `${how}期间控制器将重启，约 1 分钟内暂停自动控制，设备保持当前开度。${how}失败时自动回滚至当前版本。` })) job.start(f.version)
}
async function upload(e: Event) {
  const input = e.target as HTMLInputElement, file = input.files?.[0]
  input.value = ''
  if (!file) return
  uploading.value = true
  try {
    fresh.value = await house.source!.upload(file)
    say(`固件 ${fresh.value.version} 已上传`)
  } catch (x) { say(sayError(x), true) }
  uploading.value = false
}

const STEPS: { stage: Stage; text: string }[] = [{ stage: 'send', text: '下发升级指令' }, { stage: 'load', text: '下载并校验固件' }, { stage: 'boot', text: '重启控制器' }, { stage: 'trial', text: '试运行 1 分钟' }]
const at = computed(() => STEPS.findIndex(s => s.stage === job.stage))
</script>

<template>
  <SubPage title="控制器" up="/me">
    <template v-if="house.info">
      <div class="list">
        <p class="row top"><i :class="{ on: sure && house.online.esp32 }"><AppIcon name="chip" :size="28" /></i><span>{{ sure ? (house.online.esp32 ? '在线' : '离线') : '状态未知' }}<small v-if="house.state && !(sure && house.online.esp32)">最近上报 {{ when(house.state.t, house.time) }}</small></span></p>
        <p class="row"><b>固件版本</b><span class="end even">{{ house.info.version }}</span></p>
        <p class="row"><b>芯片</b><span class="end even">{{ house.info.chip }}</span></p>
        <p class="row"><b>IP 地址</b><span class="end even">{{ house.info.ip }}</span></p>
        <p class="row"><b>最近重启</b><span class="end even">{{ boot ? `${when(boot.t, house.time)}，` : '' }}{{ BOOT[house.info.boot] ?? house.info.boot }}</span></p>
        <p class="row"><b>巡检小车</b><span class="end">{{ !sure ? '—' : house.online.car ? '在线' : '离线' }}</span></p>
      </div>

      <section class="sheet">
        <h2>{{ job.busy ? `正在升级至 ${job.to}` : other ? `${verb === '升级' ? '新版本' : '旧版本'} ${fresh!.version}` : job.stage === 'ok' ? '升级完成' : '固件升级' }}</h2>
        <ol v-if="job.busy">
          <li v-for="(s, i) in STEPS" :key="s.stage" :class="{ done: i < at, now: i === at }"><i />{{ s.text }}</li>
        </ol>
        <template v-else>
          <p v-if="job.stage === 'bad'" class="problem" role="alert">升级失败：{{ job.why }}</p>
          <p v-if="wrong" class="soft">检查更新失败：{{ wrong }}</p>
          <p v-else-if="fresh === undefined && !sure" class="soft">连接服务器后可检查更新</p>
          <i v-else-if="fresh === undefined" class="ghost" />
          <p v-else-if="!fresh" class="soft">服务器上暂无固件</p>
          <p v-else-if="other" class="soft even">{{ num(fresh.size / 1_048_576, 1) }} MB，{{ wall(fresh.time) }} 由{{ fresh.who }}上传</p>
          <p v-else class="soft">当前已是最新版本</p>
          <footer>
            <button v-if="other && session.owner" v-block="session.whySend" class="btn main" @click="start">{{ verb }}至 {{ fresh!.version }}</button>
            <button v-else v-block="session.away" class="btn" @click="look">检查更新</button>
            <label v-if="session.owner" class="btn" :class="{ off: uploading || session.away }"><AppIcon name="update" :size="20" />{{ uploading ? '正在上传' : '上传固件' }}<input class="sr" type="file" accept=".bin" :disabled="uploading || !!session.away" @change="upload"></label>
          </footer>
        </template>
      </section>
      <p v-if="!session.owner" class="under">仅管理员可升级固件</p>
    </template>
    <NoData v-else class="sheet" />
  </SubPage>
</template>

<style scoped>
.top { min-height: 5rem; }
.top i { display: grid; place-items: center; width: 3.25rem; height: 3.25rem; border-radius: 50%; background: #5b5462; color: #fff; }
.top .on { background: #dcefe2; color: #20613a; }
.top span { display: grid; font-size: 1.125rem; line-height: 1.35; }
small { font: 400 var(--t2) var(--font); color: var(--ink-2); }
.sheet { display: grid; gap: var(--s3); padding-block: 1.25rem; }
.ghost { width: 60%; height: 1rem; }
footer { display: flex; flex-wrap: wrap; gap: var(--s2) var(--s3); }
label:has(:focus-visible) { outline: 3px solid var(--gold); outline-offset: 2px; }
label { cursor: pointer; }
.off { opacity: .5; }
ol { display: grid; gap: var(--s3); }
li { display: flex; align-items: center; gap: var(--s3); color: var(--ink-2); }
li i { width: .875rem; height: .875rem; border-radius: 50%; box-shadow: inset 0 0 0 2px #aaa1b0; }
.done i { background: var(--purple); box-shadow: none; }
.now { color: var(--ink); font-weight: 650; }
.now i { border: 2.5px solid rgb(99 6 95 / .2); border-top-color: var(--purple); box-shadow: none; animation: turn .8s linear infinite; }
@keyframes turn { to { rotate: 1turn; } }
@media (max-width: 959px) { footer .btn { flex: 1 1 100%; min-height: 3rem; } }
</style>
