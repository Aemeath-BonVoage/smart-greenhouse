<!-- 传感器状态：各分区湿度传感器的偏差与更换建议 -->
<script setup lang="ts">
import { computed } from 'vue'
import NoData from '../../components/NoData.vue'
import SensorCard from '../../components/SensorCard.vue'
import SubPage from '../../components/SubPage.vue'
import { offBy } from '../../lib/sensor'
import { useHouse } from '../../stores/house'

const house = useHouse()
const headline = computed(() => {
  const all = (house.state?.zones ?? []).map((z, i) => ({ name: house.name(i + 1), level: offBy(z).level }))
  const of = (l: string) => all.filter(s => s.level === l).map(s => s.name).join('、')
  return [of('lost') && `${of('lost')}传感器通信中断`, of('old') && `${of('old')}传感器建议更换`, of('watch') && `${of('watch')}传感器需关注`].filter(Boolean).join('，') || '各分区湿度传感器均正常'
})
</script>

<template>
  <SubPage title="传感器状态" up="/me">
    <template v-if="house.state">
      <p class="say"><b>{{ headline }}</b></p>
      <div class="cards"><SensorCard v-for="(_, i) in house.state.zones" :key="`${house.id}/${i}`" :zone="i + 1" /></div>
    </template>
    <NoData v-else class="sheet" />
  </SubPage>
</template>

<style scoped>
.say b { font-size: 1.125rem; }
.cards { display: grid; gap: var(--s4); grid-template-columns: repeat(auto-fill, minmax(min(22rem, 100%), 1fr)); }
</style>
