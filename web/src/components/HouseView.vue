<!-- 三维场景容器。进入时加载三维库，离开时释放资源。plain：仅作背景，不显示标牌、不响应点击 -->
<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, useTemplateRef, watch } from 'vue'
import { alertOf, type Trouble } from '../lib/devices'
import { num } from '../lib/format'
import { type Sky, skyCss } from '../lib/sky'
import type { HouseScene, Pad, View } from '../scene'
import type { CarState, State } from '../types'
import AppIcon from './AppIcon.vue'

const p = defineProps<{ state: State; car: CarState | null; zone: number; view: View | null; pad: Pad; doors: number[]; wet: number[]; bad?: Trouble[][]; names?: string[]; limit?: number; plain?: boolean }>()
const emit = defineEmits<{ pick: [zone: number]; dark: [on: boolean]; touched: []; fail: [] }>()

const host = useTemplateRef<HTMLElement>('host'), tags = useTemplateRef<HTMLElement[]>('tags')
const ready = ref(false)
let scene: HouseScene | null = null, off = () => {}, gone = false

function sky(s: Sky) {
  host.value!.style.background = skyCss(s)
  emit('dark', s.dark)
}

onMounted(async () => {
  try {
    const { HouseScene } = await import('../scene')
    if (gone) return
    scene = new HouseScene(host.value!, p.pad, {
      phone: matchMedia('(max-width: 959px), (pointer: coarse)').matches, calm: matchMedia('(prefers-reduced-motion: reduce)').matches, closed: p.plain,
      tags: tags.value!, pick: z => emit('pick', z), touched: () => emit('touched'), sky, lost: () => emit('fail'),
    })
  } catch (e) {
    console.warn('三维场景初始化失败，改用平面图', e)
    return emit('fail')
  }
  update()
  if (p.car) scene.car(p.car)
  scene.select(p.zone)
  if (p.view) scene.look(p.view, p.zone)

  // 页面不可见或滚出视口时停止渲染
  let seen = true
  const run = () => scene?.run(seen && !document.hidden)
  const eye = new IntersectionObserver(([e]) => { seen = e.isIntersecting; run() })
  eye.observe(host.value!)
  document.addEventListener('visibilitychange', run)
  off = () => { eye.disconnect(); document.removeEventListener('visibilitychange', run) }
  run()
  ready.value = true
})
onBeforeUnmount(() => { gone = true; off(); scene?.dispose(); scene = null })

/** 标牌内容：优先显示异常，无异常时显示湿度 */
const said = (rh: number, i: number) =>
  [alertOf(p.bad?.[i])?.text, p.doors.includes(i + 1) && '侧门开启', p.wet.includes(i + 1) && '地面洒水'].filter(Boolean).join('，') || `${num(rh, 1)} %RH`

const update = () => scene?.update(p.state, p.doors, p.wet, (p.bad ?? []).map(b => b.find(x => x.tone === 'bad' || x.tone === 'mild')?.tone ?? null), p.limit ?? 90)
watch(() => [p.state, p.doors, p.wet, p.bad, p.limit], update)
watch(() => p.car, c => scene?.car(c ?? { t: 0, x: 0, v: 0, state: 'dock', zone: 0, id: 0 }))            // 切换至没有小车数据的大棚时，回到充电点
watch(() => p.zone, z => scene?.select(z))
watch(() => [p.view, p.zone] as const, ([view, zone], [old]) => { if (view && (view !== old || view === 'zone')) scene?.look(view, zone) })
watch(() => p.pad, x => scene?.setPad(x))
</script>

<template>
  <div ref="host" class="host" :class="{ ready, plain }" role="img" aria-label="大棚三维场景，从左至右依次为 1～4 区">
    <div v-for="(z, i) in state.zones" :key="i" ref="tags" class="tag" :class="[alertOf(bad?.[i])?.tone, { busy: doors.includes(i + 1) || wet.includes(i + 1) }]">
      <span><b>{{ names?.[i] }}</b><AppIcon v-if="alertOf(bad?.[i])" :name="alertOf(bad?.[i])!.icon" :size="14" />
        {{ said(z.RHfix, i) }}</span>
    </div>
  </div>
</template>

<style scoped>
.host { overflow: hidden; }                                      /* 定位由外部指定，标牌以此为参照 */
.host :deep(canvas) { display: block; opacity: 0; transition: opacity .6s; }
.host.ready :deep(canvas) { opacity: 1; }
.plain { pointer-events: none; }
.plain .tag { display: none; }
.tag { position: absolute; left: 0; top: 0; visibility: hidden; pointer-events: none; }
.tag span {
  display: flex; align-items: center; gap: .3125rem; translate: -50% -50%; padding: .1875rem .75rem; border-radius: var(--cap); white-space: nowrap;
  background: rgb(255 255 255 / .82); font-size: .8125rem; font-variant-numeric: tabular-nums; box-shadow: inset 0 0 0 1px rgb(255 255 255 / .8), 0 2px 10px rgb(34 24 44 / .16);
}
.tag.bad span { background: var(--alert); color: #fff; box-shadow: none; }
.tag:is(.busy, .mild):not(.bad) span { background: rgb(255 240 208 / .94); }
.tag.lost span { background: #5b5662; color: #fff; box-shadow: none; }
</style>
