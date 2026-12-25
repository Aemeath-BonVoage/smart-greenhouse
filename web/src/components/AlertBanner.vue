<!-- 新报警的顶部横幅，点击进入详情 -->
<script setup lang="ts">
import { useRoute, useRouter } from 'vue-router'
import { ALARMS, alarmDetail } from '../lib/alarms'
import { hm } from '../lib/format'
import { useHouse } from '../stores/house'
import { useNotice } from '../stores/notice'
import AppIcon from './AppIcon.vue'

const notice = useNotice(), house = useHouse(), route = useRoute(), router = useRouter()
function look() {
  const a = notice.shown!
  notice.close()
  house.pick(a.house)
  router.push(`/messages/alarms/${a.id}`)
}
</script>

<template>
  <Transition name="drop">
    <div v-if="notice.shown" class="pane" :class="{ mild: !notice.shown.level, side: route.path === '/' }" role="alert">
      <span><AppIcon :name="ALARMS[notice.shown.kind].icon" :size="24" /></span>
      <button class="go" @click="look"><b>{{ notice.title(notice.shown) }}</b><time class="even">{{ hm(notice.shown.t) }}</time><p>{{ alarmDetail(notice.shown) }}</p></button>
      <button class="round press" aria-label="关闭" @click="notice.close()"><AppIcon name="close" :size="20" /></button>
    </div>
  </Transition>
</template>

<style scoped>
div { position: fixed; z-index: 30; top: var(--head); left: 50%; translate: -50%; display: flex; align-items: center; width: min(26rem, 100vw - 1.5rem); padding: .5rem .25rem .5rem .75rem; --pane: .9; }
span { flex: none; display: grid; place-items: center; width: 2.75rem; height: 2.75rem; border-radius: 50%; background: var(--alert); color: #fff; }
.mild span { background: var(--gold-ink); }
.go { flex: 1; min-width: 0; padding: .125rem var(--s3); text-align: left; }
.go::after { content: ""; position: absolute; inset: 0 3rem 0 0; }
time { margin-left: var(--s2); font-size: var(--t2); color: var(--ink-2); }
p { font-size: var(--t2); color: var(--ink-2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.drop-enter-active { transition: translate var(--spring), scale var(--spring), opacity var(--quick); }
.drop-leave-active { transition: translate 220ms ease-in, opacity 220ms ease-in; }
.drop-enter-from, .drop-leave-to { opacity: 0; translate: -50% -130%; }
.drop-enter-from { scale: .8; }
.cut div { top: calc(var(--head) + 6.5rem); }                   /* 位于连接中断提示条下方 */
@media (min-width: 960px) {
  .cut div { top: 4.5rem; }
  .side, .cut .side { top: 12.75rem; }                          /* 避开总览页顶部的事件卡片和提示条 */
  .side { left: auto; right: 1.25rem; translate: none; }
  .side.drop-enter-from, .side.drop-leave-to { translate: calc(100% + 1.25rem); }
}
</style>
