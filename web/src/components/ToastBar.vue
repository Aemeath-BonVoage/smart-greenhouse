<!-- 底部消息条，置于最上层，弹层打开时仍可见 -->
<script setup lang="ts">
import { nextTick, useTemplateRef, watch } from 'vue'
import { hush, toast } from '../lib/toast'
import AppIcon from './AppIcon.vue'

const box = useTemplateRef<HTMLElement>('box')
watch(toast, async t => {
  await nextTick()
  if (box.value?.matches(':popover-open')) box.value.hidePopover()
  if (t) box.value?.showPopover()
})
function act() {
  const act = toast.value?.act                                   // 连续点击时，消息条可能已关闭
  hush()
  act?.run()
}
</script>

<template>
  <div ref="box" popover="manual" class="pane" :class="{ bad: toast?.bad }" role="status">
    <AppIcon :name="toast?.bad ? 'info' : 'check'" :size="20" />{{ toast?.text }}
    <button v-if="toast?.act" class="btn main" @click="act">{{ toast.act.text }}</button>
  </div>
</template>

<style scoped>
div { position: fixed; inset: auto 0 calc(var(--edge-bottom) + 5.75rem); margin: 0 auto; width: fit-content; max-width: calc(100vw - 2rem); min-height: 2.875rem; padding: .5rem 1.25rem .5rem 1rem; border: 0; border-radius: 1.5rem; color: var(--ink); font-size: .9375rem; font-weight: 600; transition: bottom 240ms; --pane: .93; }
div:popover-open { display: flex; align-items: center; gap: var(--s2); animation: up 320ms cubic-bezier(.2, .8, .25, 1); }
svg { color: var(--purple); }
.bad svg { color: var(--gold-ink); }
.btn { min-height: 2.5rem; margin: 0 -.75rem 0 var(--s2); }
@keyframes up { from { opacity: 0; translate: 0 1rem; scale: .94; } }
@media (min-width: 960px) { div { bottom: 2rem; } }
@media (max-width: 959px) { body:has(.afloat:not(.pop-leave-active)):not(:has(dialog[open])) div { bottom: calc(var(--edge-bottom) + 9.5rem); } }       /* 避开悬浮的保存栏和添加按钮 */
</style>
