<!-- 分区湿度传感器状态：当前偏差、近 7 日趋势、上次校准时间 -->
<script setup lang="ts">
import { computed } from 'vue'
import { vBlock } from '../lib/block'
import { useCommand } from '../lib/command'
import { ago, DAY, dayOf, fmt, num } from '../lib/format'
import { useHistory } from '../lib/history'
import { LEVELS, offBy, offText, REPLACE, WATCH } from '../lib/sensor'
import { useHouse } from '../stores/house'
import { useSession } from '../stores/session'
import ChartBox from './ChartBox.vue'
import SayResult from './SayResult.vue'

const p = defineProps<{ zone: number }>()
const house = useHouse(), session = useSession(), { run, busy, bad, text } = useCommand()
const z = computed(() => house.state!.zones[p.zone - 1]), off = computed(() => offBy(z.value)), level = computed(() => LEVELS[off.value.level])
const checked = computed(() => house.events.list.find(e => e.type === 'check' && e.zone === p.zone))

// 7 日数据量较大，每小时更新一次
const till = computed(() => (house.now === null ? 0 : Math.ceil(house.now / 60) * 60))
const { data, wrong } = useHistory(() => (till.value ? { key: 'week', zone: p.zone, from: till.value - 7 * DAY, to: till.value } : null))
const trend = computed(() => {
  const h = data.value
  return h && h.t.length > 1 ? { t: h.t, lines: [{ name: '偏差', color: 'var(--purple)', values: h.RH.map((v, i) => (v == null || h.RHfix[i] == null ? null : v - h.RHfix[i]!)) }] } : null
})
const rules = computed(() => { const k = off.value.rh < 0 ? -1 : 1; return [{ value: WATCH * k, text: '需关注', mild: true }, { value: REPLACE * k, text: '建议更换' }] })
</script>

<template>
  <article class="sheet">
    <header><h2>{{ house.name(zone) }}</h2><span class="badge" :class="level.tone">{{ level.name }}</span></header>
    <p class="figure even big">{{ off.level === 'lost' ? '无数据' : offText(off.rh) }}</p>
    <p class="soft small">{{ level.say }}</p>
    <dl class="even">
      <div><dt>上次校准</dt><dd>{{ checked ? ago((house.now ?? 0) - checked.t) : '暂无记录' }}</dd></div>
      <div><dt>估计误差</dt><dd>±{{ fmt.RH(z.sd) }}</dd></div>
      <div><dt>CO₂ 偏差</dt><dd>{{ off.level === 'lost' ? '—' : `${off.co2 > 0 ? '+' : ''}${num(off.co2)} ppm` }}</dd></div>
    </dl>
    <ChartBox v-if="trend" title="近 7 日偏差/%RH" :t="trend.t" :lines="trend.lines" :digits="1" :least="4" :high="104" :now="house.now ?? dayOf(0)" :rules="rules" />
    <p v-else-if="wrong" class="soft small">趋势加载失败：{{ wrong }}</p>
    <i v-else class="ghost" />
    <footer v-if="session.hands">
      <SayResult :text="text" :busy="busy" :bad="bad" />
      <button v-block="session.whySend || (house.online.car ? '' : '小车离线，无法派车')" class="btn" :disabled="busy" @click="run({ type: 'car', zone })">派小车校准</button>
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
