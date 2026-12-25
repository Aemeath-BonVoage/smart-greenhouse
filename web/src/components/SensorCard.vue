<!-- 分区湿度传感器状态：当前偏差、近 7 日趋势、上次校准时间 -->
<script setup lang="ts">
import { computed } from 'vue'
import { sayError } from '../data/source'
import { simOf } from '../lib/acts'
import { vBlock } from '../lib/block'
import { useCommand } from '../lib/command'
import { ago, DAY, fmt, num } from '../lib/format'
import { useHistory } from '../lib/history'
import { errorOf, LEVELS, marksOf, offText } from '../lib/sensor'
import { say } from '../lib/toast'
import { carText } from '../lib/words'
import { useHouse } from '../stores/house'
import { useSession } from '../stores/session'
import ChartBox from './ChartBox.vue'
import DriftScale from './DriftScale.vue'
import SayResult from './SayResult.vue'

const p = defineProps<{ zone: number }>()
const house = useHouse(), session = useSession(), { run, busy, bad, text } = useCommand()
const z = computed(() => house.state!.zones[p.zone - 1]), off = computed(() => house.sensors[p.zone - 1]), level = computed(() => LEVELS[off.value.level])
const checked = computed(() => house.events.list.find(e => e.type === 'check' && e.zone === p.zone))

// 7 日数据量较大，每小时更新一次，末尾补充当前值
const till = computed(() => (house.now === null ? 0 : Math.ceil(house.now / 60) * 60))
const { data, wrong } = useHistory(() => (till.value ? { key: 'week', zone: p.zone, from: till.value - 7 * DAY, to: till.value } : null))
const trend = computed(() => {
  const h = data.value, now = house.now ?? 0
  if (!h || h.t.length < 2) return null
  const values = h.RH.map((v, i) => (v == null || h.RHfix[i] == null ? null : v - h.RHfix[i]!)), known = off.value.level !== 'lost' && off.value.level !== 'check' && now > h.t.at(-1)!
  return { t: known ? [...h.t, now] : h.t, lines: [{ name: '偏差', color: 'var(--purple)', values: known ? [...values, off.value.rh] : values }] }
})
/** 参考线绘制在 7 日内偏差较大的一侧 */
const rules = computed(() => {
  const far = trend.value?.lines[0].values.reduce<number>((m, v) => (v != null && Math.abs(v) > Math.abs(m) ? v : m), 0) ?? 0
  const k = far < 0 ? -1 : 1, { watch, replace } = marksOf(house.settings?.alarms.bias.limit)
  return [{ value: watch * k, text: '需关注', mild: true }, { value: replace * k, text: '建议更换' }]
})

/** 连接仿真程序时可模拟更换：期间通信中断，恢复后控制器自动派小车校准 */
const swapping = computed(() => house.acts.some(a => a.type === 'swap' && a.zone === p.zone && a.from <= (house.now ?? 0) && (house.now ?? 0) <= a.to))
const swap = () => house.sim(simOf('swap', p.zone)).catch(e => say(sayError(e), true))
/** 更换传感器、小车处理该分区的进度 */
const doing = computed(() => {
  const c = house.online.car ? house.car : null
  return swapping.value ? '正在更换，恢复通信后自动校准' : c && c.zone === p.zone && c.state !== 'dock' ? `小车${carText(c, house.name)}` : ''
})
const no = computed(() => session.whySend || (house.online.car ? off.value.level === 'lost' ? '该分区通信中断，恢复后方可校准' : '' : '小车离线，无法派车'))
</script>

<template>
  <article class="sheet">
    <header><h2>{{ house.name(zone) }}</h2><span class="badge" :class="level.tone">{{ level.name }}</span></header>
    <p class="figure even big">{{ off.level === 'lost' ? '无数据' : off.level === 'check' ? '待校准' : offText(off.rh) }}</p>
    <p class="soft small">{{ level.say }}</p>
    <dl class="even">
      <div><dt>上次校准</dt><dd>{{ checked ? ago(house.time - checked.t) : !house.events.loaded ? '—' : house.events.end ? '暂无记录' : '近期无记录' }}</dd></div>
      <div><dt>估计误差</dt><dd>±{{ fmt.RH(errorOf(z.sd)) }}</dd></div>
      <div><dt>CO₂ 偏差</dt><dd>{{ off.level === 'lost' ? '—' : `${off.co2 > 0 ? '+' : ''}${num(off.co2)} ppm` }}</dd></div>
    </dl>
    <DriftScale v-if="checked?.type === 'check'" :before="checked.before" :after="checked.after" />
    <ChartBox v-if="trend" title="近 7 日偏差/%RH" :t="trend.t" :lines="trend.lines" :digits="1" :least="4" :high="104" :now="house.time" :rules="rules" />
    <p v-else-if="wrong" class="soft small">趋势加载失败：{{ wrong }}</p>
    <i v-else class="ghost" />
    <footer v-if="session.hands">
      <SayResult :text="bad || busy ? text : doing || text" :busy="busy || !bad && !!doing" :bad="bad" />
      <button v-if="off.level === 'old' && !swapping && house.online.sim && !house.film" v-block="session.why" class="btn main" @click="swap">模拟更换</button>
      <button v-block="no" class="btn" :disabled="busy" @click="run({ type: 'car', zone })">派小车校准</button>
    </footer>
  </article>
</template>

<style scoped>
article { display: grid; gap: var(--s2); align-content: start; padding-block: 1.125rem; }
header, footer { display: flex; align-items: center; justify-content: space-between; gap: var(--s3); }
.fine { background: #dcefe2; color: #20613a; }
.badge { padding-inline: .75rem; }
.big { font-size: 1.75rem; line-height: 1.2; }
dl { display: grid; grid-template-columns: repeat(3, auto); justify-content: space-between; gap: var(--s2); margin: var(--s2) 0; font-size: var(--t2); }
dt { color: var(--ink-2); font-size: .8125rem; }
dd { font-weight: 650; white-space: nowrap; }
.ghost { height: 9.5rem; border-radius: var(--r); }
footer { flex-wrap: wrap; justify-content: flex-end; margin-top: var(--s2); }
footer p { margin-right: auto; }
</style>
