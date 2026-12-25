<!-- 仿真控制台：触发扰动、调节仿真速度、对比真值。演示模式下跳转到录像中的对应时刻 -->
<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import ActArt from '../../components/ActArt.vue'
import AppIcon from '../../components/AppIcon.vue'
import ListState from '../../components/ListState.vue'
import PickOne from '../../components/PickOne.vue'
import PlayBar from '../../components/PlayBar.vue'
import SubPage from '../../components/SubPage.vue'
import TruthChart from '../../components/TruthChart.vue'
import { sayError } from '../../data/source'
import { ACTS, actOf, simOf } from '../../lib/acts'
import { vBlock } from '../../lib/block'
import { GAP, hm } from '../../lib/format'
import { say } from '../../lib/toast'
import { useHouse } from '../../stores/house'
import { useSession } from '../../stores/session'
import { useStage } from '../../stores/stage'
import type { Act } from '../../types'

const house = useHouse(), session = useSession(), stage = useStage(), router = useRouter()
const zones = computed(() => (house.state?.zones ?? []).map((_, i) => ({ value: i + 1, text: house.name(i + 1) })))
const speeds = [{ value: 0, text: '暂停' }, ...[0.1, 0.5, 1, 2, 5, 10].map(value => ({ value, text: String(value) }))]
const did = ref('')                                              // 最近一次触发的扰动，提供跳转按钮

const recorded = (type: Act['type']) => house.film?.acts.find(a => a.type === type)
const tiles = computed(() => ACTS.filter(a => !house.film || recorded(a.type)))      // 演示模式只列出录像中包含的操作
/** 所选分区中进行中的扰动及剩余时间 */
const left = (type: Act['type']) => {
  const now = house.now ?? 0, a = house.film ? undefined : house.acts.findLast(x => x.type === type && x.zone === house.zone && x.from <= now && now < x.to)
  return a && Math.ceil(a.to - now)
}
async function go(type: Act['type']) {
  const a = recorded(type)
  if (a) { stage.visit(a); return router.push('/') }
  await house.sim(simOf(type, house.zone)).then(() => { did.value = `已触发：${house.name(house.zone)}，${actOf(type).title}` }, e => say(sayError(e), true))
}
function watchIt() {
  stage.view = 'zone'
  router.push('/')
}
/** 控制器启动 60 分钟后开始检测突变；某一分区检测到突变或恢复通信后，45 分钟内不再重复检测 */
const WARM = 60, QUIET = 45
const noJump = computed(() => {
  const now = house.now ?? 0, level = house.sensors[house.zone - 1]?.level, wait = (since: number, long: number) => Math.ceil(since + long - now)
  const boot = house.events.list.find(e => e.type === 'boot'), last = house.events.list.find(e => (e.type === 'doubt' || e.type === 'found') && e.zone === house.zone)
  if (level === 'lost') return '该分区通信中断，恢复后方可触发'
  if (level === 'old' || Math.abs(house.sensors[house.zone - 1]?.rh ?? 0) > 5) return '该分区传感器偏差过大，请先更换传感器'
  if (boot && wait(boot.t, WARM) > 0) return `控制器启动 60 分钟后方可检测突变，还需 ${wait(boot.t, WARM)} 个仿真分钟`
  if (last && wait(last.t, QUIET) > 0) return `该分区 45 分钟内发生过突变或通信恢复，${wait(last.t, QUIET)} 个仿真分钟后可再次检测突变`
  return ''
})
const speed = computed({ get: () => house.speed, set: value => { if (value !== null) house.sim({ type: 'speed', value }).catch(e => say(sayError(e), true)) } })
const no = (type: Act['type']) => (house.film ? '' : session.why || (type === 'jump' ? noJump.value : type === 'swap' && left('swap') ? '正在更换，请等待通信恢复' : ''))
</script>

<template>
  <SubPage title="仿真控制台" up="/me">
    <div v-if="!house.state || !house.film && !house.online.sim" class="sheet"><ListState :busy="!house.ready"><b>仿真程序未连接</b></ListState></div>
    <template v-else>
      <section class="sheet bar"><PlayBar v-if="house.film" :film="house.film" />
        <template v-else>
          <div><h2>仿真速度</h2><p class="soft small">分钟/秒</p></div><PickOne v-model="speed" label="仿真速度，分钟/秒" :options="speeds" :disabled="!!session.why" />
          <div><h2>分区</h2></div><PickOne v-model="house.zone" label="分区" :options="zones" />
        </template>
      </section>
      <div class="tiles">
        <button v-for="a in tiles" :key="a.type" v-block="no(a.type)" class="sheet" :class="[a.type, { on: left(a.type) }]" @click="go(a.type)">
          <ActArt :type="a.type" />
          <div>
            <h3>{{ a.title }}</h3>
            <p v-if="recorded(a.type)" class="when even">{{ house.name(recorded(a.type)!.zone) }}，{{ hm(recorded(a.type)!.from) }}</p>
            <p v-else-if="left(a.type)" class="when even">剩余 {{ left(a.type) }}{{ GAP }}分钟</p>
            <p v-else class="soft small">{{ a.text }}</p>
          </div>
        </button>
      </div>
      <Transition name="pop"><p v-if="did" class="did" role="status"><AppIcon name="check" :size="22" />{{ did }}<button class="btn main" @click="watchIt">查看总览</button></p></Transition>
      <TruthChart />
    </template>
  </SubPage>
</template>

<style scoped>
.bar { padding-block: var(--s3); }
.bar:not(:has(.line)) { display: grid; grid-template-columns: 8rem minmax(0, 1fr); align-items: center; gap: var(--s3); padding-block: 1.125rem; }
h2 { font-size: var(--t3); }
.tiles { display: grid; gap: var(--s4); grid-template-columns: repeat(4, minmax(0, 1fr)); }
.tiles button { display: grid; align-content: start; gap: .125rem; padding: var(--s4) 1.125rem; text-align: left; transition: scale var(--spring), background var(--quick); }
.tiles button:hover { background: #fff; }
.tiles button:active { scale: .97; }
.tiles > .swap { grid-column: 1 / -1; grid-template-columns: 7rem 1fr; align-items: center; gap: var(--s4); padding-block: var(--s3); }      /* 更换传感器不属于扰动，单独占一行 */
.tiles .on { box-shadow: inset 0 0 0 2px var(--gold); }
.tiles > :not(.swap) > svg { margin-bottom: var(--s3); }
.when { font-size: var(--t2); font-weight: 600; color: var(--purple); }
.on .when { color: var(--gold-ink); }
.did { display: flex; align-items: center; gap: var(--s3); padding: .375rem .375rem .375rem 1.125rem; border-radius: var(--cap); background: #f1e4f0; font-weight: 600; }
.did svg { color: var(--purple); }
.did .btn { margin-left: auto; }
@media (max-width: 1199px) { .tiles { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--s3); } }
@media (max-width: 959px) { .bar:not(:has(.line)) { grid-template-columns: minmax(0, 1fr); } .bar :deep(label) { padding: 0; } }
</style>
