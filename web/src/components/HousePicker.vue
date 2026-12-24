<!-- 大棚名称。接入多个大棚时可切换 -->
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { fmt } from '../lib/format'
import { useHouse } from '../stores/house'
import type { HouseItem } from '../types'
import AppIcon from './AppIcon.vue'
import SheetBox from './SheetBox.vue'

const house = useHouse(), open = ref(false)
const title = computed(() => house.settings?.name ?? house.houses?.find(h => h.id === house.id)?.name ?? '智慧大棚')
const many = computed(() => (house.houses?.length ?? 0) > 1)

/** 各分区平均温湿度，不含通信中断的分区 */
function brief(h: HouseItem) {
  const ok = h.state?.zones.filter(z => !z.lost) ?? [], mean = (k: 'T' | 'RHfix') => ok.reduce((a, z) => a + z[k], 0) / ok.length
  return !h.online.esp32 ? '控制器离线' : ok.length ? `${fmt.T(mean('T'))}　${fmt.RH(mean('RHfix'))}` : '暂无数据'
}
watch([() => house.link.up, open], () => { if (house.link.up) house.refreshHouses() }, { immediate: true })                // 新大棚接入时没有推送，打开页面或选择列表时主动查询
function pick(id: string) {
  house.pick(id)
  open.value = false
}
</script>

<template>
  <h1><button v-if="many" class="press" aria-haspopup="dialog" @click="open = true">{{ title }}<AppIcon name="down" :size="18" /></button><template v-else>{{ title }}</template></h1>
  <SheetBox v-if="many" v-model="open" title="选择大棚">
    <div class="list">
      <button v-for="h in house.houses" :key="h.id" class="row" :aria-pressed="h.id === house.id" @click="pick(h.id)">
        <div><b>{{ h.name }}</b><p class="soft small even">{{ brief(h) }}</p></div>
        <span v-if="h.alarms" class="badge end"><AppIcon name="alarm" :size="16" />{{ h.alarms }} 条报警</span>
        <AppIcon v-if="h.id === house.id" class="on" name="check" />
      </button>
    </div>
  </SheetBox>
</template>

<style scoped>
h1 { font: 650 1.125rem/1.3 var(--font); letter-spacing: 0; }
h1 button { display: inline-flex; align-items: center; gap: .25rem; min-height: 2.75rem; margin: -.625rem 0; font: inherit; pointer-events: auto; }
.row { min-height: 4rem; padding-left: 1.375rem; }
.row p { white-space: nowrap; }
.row .badge.end { color: #fff; }
.row > .on { margin-left: auto; color: var(--purple); }
.row > .badge + .on { margin-left: 0; }
</style>
