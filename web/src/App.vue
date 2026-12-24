<script setup lang="ts">
import { computed, onMounted, ref, useTemplateRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AlertBanner from './components/AlertBanner.vue'
import AskBox from './components/AskBox.vue'
import NavBar from './components/NavBar.vue'
import StatusBar from './components/StatusBar.vue'
import ToastBar from './components/ToastBar.vue'
import { inApp } from './lib/app'
import { skyAt } from './lib/sky'
import { mix } from './lib/wet'
import LoginPage from './pages/LoginPage.vue'
import { useHouse } from './stores/house'
import { useSession } from './stores/session'
import { useStage } from './stores/stage'

const main = useTemplateRef<HTMLElement>('main'), cut = ref(false)      // cut：连接中断，顶部显示提示条
const session = useSession(), house = useHouse(), stage = useStage(), route = useRoute(), router = useRouter()
watch(() => session.inside, inside => router.replace(inside ? '/' : '/login'))
const night = computed(() => route.path === '/' && stage.dark && !stage.flat)              // 当前画面为深色
onMounted(async () => { if (inApp()) (await import('./lib/phone')).settle(router, () => night.value) })

/** 页面底色随大棚当前时刻的天色变化，与白色混合 */
const quarter = computed(() => Math.floor((house.now ?? 600) / 15) * 15)
const sky = computed(() => {
  const s = skyAt(quarter.value, 420), moon = 0.85 * s.night, k = 0.66 + 0.04 * s.night        // 夜间天色与白色混合后偏灰，先与月光色混合
  return `linear-gradient(165deg, ${mix(mix(s.top, '#7189c9', moon), '#f4f2f8', k)}, ${mix(mix(s.low, '#b7add6', moon), '#f6f4f7', k)} 55%, #f3f1f5)`
})
</script>

<template>
  <Transition name="door" mode="out-in">
    <div v-if="session.inside" class="shell" :class="{ cut, night }" :style="{ background: sky }">
      <main ref="main">
        <RouterView v-slot="{ Component, route: r }">
          <Transition name="turn" mode="out-in" @before-enter="main?.scrollTo(0, 0)"><component :is="Component" v-if="r.path !== '/login'" /></Transition>
        </RouterView>
      </main>
      <StatusBar @cut="cut = $event" />
      <NavBar />
      <AlertBanner />
    </div>
    <LoginPage v-else />
  </Transition>
  <AskBox />
  <ToastBar />
</template>

<style scoped>
.shell, main { height: 100dvh; }
main { overflow: hidden auto; overscroll-behavior: contain; scrollbar-width: thin; scrollbar-color: rgb(42 36 48 / .22) transparent; }
@media (max-width: 959px) { main { scrollbar-width: none; } }
.night { --thin: .74; --pane: .84; }
/* 由登录页进入时的转场动画 */
.door-enter-active, .door-leave-active { transition: opacity 240ms ease-out, scale 320ms cubic-bezier(.4, 0, .6, 1); }
.door-leave-to { opacity: 0; scale: 1.06; }
.door-enter-from { opacity: 0; }
</style>
