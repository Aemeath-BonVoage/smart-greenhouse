<!-- 总览页。桌面端场景铺满窗口，面板悬浮；手机端场景在上，各分区数据在下 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useTemplateRef, watch } from 'vue'
import AppIcon from '../components/AppIcon.vue'
import HousePicker from '../components/HousePicker.vue'
import HousePlan from '../components/HousePlan.vue'
import HouseView from '../components/HouseView.vue'
import NoData from '../components/NoData.vue'
import PickOne from '../components/PickOne.vue'
import SceneLegend from '../components/SceneLegend.vue'
import SlideThumb from '../components/SlideThumb.vue'
import StoryCard from '../components/StoryCard.vue'
import ZoneSlot from '../components/ZoneSlot.vue'
import { alarmTitle } from '../lib/alarms'
import { troubles } from '../lib/devices'
import { dayOf, fmt, hm, md, weekday } from '../lib/format'
import { vLens } from '../lib/lens'
import { marksOf } from '../lib/sensor'
import { drifted } from '../lib/story'
import { useHouse } from '../stores/house'
import { useStage } from '../stores/stage'

const house = useHouse(), stage = useStage()

const views = [{ value: 'all', text: '全景', icon: 'whole' }, { value: 'zone', text: '分区', icon: 'near' }, { value: 'car', text: '跟随小车', icon: 'car' }] as const
const busyWith = (type: 'door' | 'splash') => {
  const t = house.now ?? 0
  return house.acts.filter(a => a.type === type && a.from <= t && t < a.to).map(a => a.zone)
}
const doors = computed(() => busyWith('door')), wet = computed(() => busyWith('splash'))
/** 小车离线后停留在最近一次的位置，不再显示行驶和测量动画 */
const car = computed(() => (house.car && !house.online.car ? { ...house.car, v: 0, state: 'idle' as const } : house.car))
const names = computed(() => (house.state?.zones ?? []).map((_, i) => house.name(i + 1)))
const bad = computed(() => (house.state?.zones ?? []).map((z, i) => troubles(z, i + 1, house.active)))
const limit = computed(() => house.wetLimit ?? 100)
/** 最近一次校准后的校正量，偏差已消除时不显示 */
const fixed = (zone: number) => {
  const e = house.events.list.find(x => x.type === 'check' && x.zone === zone)
  return e?.type === 'check' && drifted(e) && Math.abs(e.after) > marksOf(house.settings?.alarms.bias.limit).watch && (house.now ?? 0) - e.t < 20 ? Math.abs(e.after) : null
}
const night = computed(() => (house.state?.out.G ?? 1) < 1)

// 场景中未被遮挡的区域，镜头据此取景
const over = useTemplateRef<HTMLElement>('over'), clock = useTemplateRef<HTMLElement>('clock'), pad = ref({ top: 60, bottom: 230, left: 96 })
function measure() {
  const el = over.value, top = clock.value, rem = parseFloat(getComputedStyle(document.documentElement).fontSize)
  if (!el || !top) return
  const next = matchMedia('(min-width: 960px)').matches
    ? { top: (house.story ? 10 : 3.5) * rem, bottom: el.offsetHeight + 1.75 * rem, left: 6 * rem }
    : matchMedia('(orientation: landscape)').matches ? { top: 3 * rem, bottom: 4 * rem, left: top.offsetLeft + top.offsetWidth }                // 手机横屏时时间显示在场景左侧
      : { top: top.offsetTop + top.offsetHeight - 0.5 * rem, bottom: 4 * rem, left: 0 }
  if (JSON.stringify(next) !== JSON.stringify(pad.value)) pad.value = next
}
const size = new ResizeObserver(measure)
watch([over, clock], all => { size.disconnect(); for (const el of all) if (el) size.observe(el) })
watch(() => !!house.story, measure)
onMounted(measure)
onBeforeUnmount(() => size.disconnect())
</script>

<template>
  <div v-if="house.state" class="overview" :class="{ dark: stage.dark && !stage.flat, flat: stage.flat }">
    <div class="picture">
      <HousePlan v-if="stage.flat" class="scene" :state="house.state" :car="car" :zone="house.zone" :bad="bad" :names="names" :limit="limit" @pick="house.zone = $event" />
      <HouseView v-else class="scene" :state="house.state" :car="car" :zone="house.zone" :view="stage.view" :pad="pad" :doors="doors" :wet="wet" :bad="bad" :names="names" :limit="limit"
        @pick="house.zone = $event" @dark="stage.dark = $event" @fail="stage.flat = true"
        @touched="stage.view !== 'car' && (stage.view = null)" />
      <div ref="clock" class="when">
        <HousePicker />
        <time class="figure even">{{ hm(house.state.t) }}</time>
        <p>{{ md(dayOf(house.state.t)) }} {{ weekday(dayOf(house.state.t)) }}</p>
        <p class="even"><AppIcon :name="night ? 'moon' : 'sun'" :size="20" />室外 {{ fmt.T(house.state.out.T) }}<span>{{ fmt.RH(house.state.out.RH) }}</span><span class="sunny">日照 {{ fmt.G(house.state.out.G) }}</span></p>
      </div>
      <div v-if="!stage.flat" v-lens class="glass views"><PickOne v-model="stage.view" label="视角" :options="[...views]" /></div>
    </div>

    <RouterLink v-if="house.unseen.length" to="/messages/alarms" class="pane news" :class="{ mild: house.mild }">
      <span><AppIcon name="alarm" :size="22" /></span>
      <div><b>{{ house.unseen.length }} 条报警未处理</b><p class="soft small">{{ alarmTitle(house.unseen[0], house.name) }}</p></div><AppIcon name="arrow" :size="20" />
    </RouterLink>
    <StoryCard class="story" :story="house.story" :car="house.car" />

    <div ref="over" class="over">
      <div class="tools">
        <div v-if="!stage.flat" v-lens class="glass views"><PickOne v-model="stage.view" label="视角" :options="[...views]" /></div>
        <div v-if="house.wetLimit !== null" v-lens class="glass key"><SceneLegend :limit="house.wetLimit" /></div>
        <RouterLink v-if="house.film" v-lens to="/me/desk" class="glass desk press"><AppIcon name="stage" :size="22" />仿真控制台</RouterLink>
      </div>
      <div v-lens class="pane dock">
        <div class="rail">
          <SlideThumb :at="house.zone - 1" :of="house.state.zones.length" />
          <ZoneSlot v-for="(z, i) in house.state.zones" :key="i" :name="names[i]" :crop="house.settings?.zones[i]?.crop ?? ''" :z="z" :picked="house.zone === i + 1" :bad="bad[i]" :limit="house.wetLimit" :fixed="fixed(i + 1)" @pick="house.zone = i + 1" />
        </div>
      </div>
    </div>
  </div>
  <NoData v-else class="none" />
</template>

<style scoped>
.none { height: 100%; }
.overview { padding-bottom: calc(6.5rem + var(--edge-bottom)); }
.picture { position: relative; height: clamp(21rem, 58dvh, 36rem); }
.scene { position: absolute; inset: 0; }
@media (max-width: 959px) { .overview:not(.flat) .scene { mask: linear-gradient(#000 82%, transparent); } }      /* 底边渐隐，与下方内容衔接 */
.picture::after { content: ""; position: absolute; inset: 0 auto auto 0; width: min(32rem, 100%); height: 16rem; pointer-events: none; opacity: .8; background: radial-gradient(farthest-side at 20% 20%, rgb(255 255 255 / .75), transparent); transition: opacity .8s; }
.flat .picture::after { display: none; }
.dark .picture::after { background: radial-gradient(farthest-side at 20% 20%, rgb(20 18 48 / .8), transparent); }
.when { position: absolute; z-index: 1; top: var(--head); left: max(1.25rem, var(--edge-left)); pointer-events: none; transition: color .8s; }
.dark .when { color: #fff; }
.when time { display: block; margin-top: .25rem; font-size: 3.5rem; line-height: 1; letter-spacing: -.03em; }
.when p { display: flex; align-items: center; gap: .375rem; font-size: var(--t2); font-weight: 600; white-space: nowrap; }
.when p span { margin-left: .375rem; }
.views { width: fit-content; }
.views :deep(.pick) { background: none; }
.picture .views { position: absolute; inset: auto 0 .75rem; margin: 0 auto; }
.picture .views :deep(svg) { display: none; }
.over, .story, .news { margin: var(--s3) var(--side-r) 0 var(--side-l); }
.over { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--s3); }
.tools { display: contents; }
.tools .views { display: none; }
.key, .desk { --thin: .66; }
.key { order: 1; justify-self: center; padding: 0 var(--s4); min-height: 2.25rem; display: grid; place-items: center; }
.desk { order: 2; justify-self: center; display: flex; align-items: center; gap: var(--s2); min-height: 2.75rem; padding: 0 1.25rem 0 var(--s4); color: var(--purple); font-size: var(--t2); font-weight: 600; text-decoration: none; }
.news { display: flex; align-items: center; gap: var(--s3); padding: .625rem var(--s4) .625rem .75rem; color: var(--ink); text-decoration: none; }
.news > span { flex: none; display: grid; place-items: center; width: 2.75rem; height: 2.75rem; border-radius: 50%; background: var(--alert); color: #fff; }
.news.mild > span { background: var(--gold-wash); color: var(--gold-ink); }
.news > svg { margin-left: auto; color: var(--ink-2); }
.dock { padding: .375rem; }
.rail { position: relative; display: grid; --x: 0; --y: 1; --thumb-r: 1.375rem; --thumb: rgb(255 255 255 / .62); }

@media (min-width: 960px) {
  .overview { position: relative; height: 100%; padding: 0; }
  .picture { position: absolute; inset: 0; height: auto; }
  .picture .views { display: none; }
  .when { top: 1.25rem; left: 7.75rem; }
  .when time { font-size: var(--t6); }
  .story { position: absolute; top: 1.25rem; left: calc(50% + 5.625rem); translate: -50%; margin: 0; --taken: 42.75rem; }       /* taken：左侧时间与右侧状态栏占用的宽度，后者按“控制器离线”计 */
  .over { position: absolute; inset: auto 1.25rem 1.25rem; margin: 0; pointer-events: none; }
  .over > .dock, .tools > * { pointer-events: auto; }
  .tools { display: flex; align-items: center; gap: var(--s3); }
  .tools .views { display: block; }
  .key { order: 0; min-height: 2.75rem; }
  .desk { margin-left: auto; }
  .news { display: none; }                                       /* 桌面端右上角已有相同信息 */
  .rail { grid-template-columns: repeat(4, minmax(0, 1fr)); --x: 1; --y: 0; }
}
@media (max-width: 959px) and (orientation: landscape) { .picture { height: max(15rem, 100dvh - 4.75rem - var(--edge-bottom)); } }       /* 横屏：场景延伸至导航栏 */
@media (max-width: 1239px) { .sunny { display: none; } }
@media (min-width: 960px) and (max-width: 1239px) { .story { left: calc(50% + 1.875rem); --taken: 35.25rem; } }
</style>
