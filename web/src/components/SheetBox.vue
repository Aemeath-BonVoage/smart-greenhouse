<!-- 弹层：手机端自底部弹出，桌面端居中。返回键、Esc 或点击外部区域均可关闭 -->
<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, useTemplateRef, watch } from 'vue'
import { pushLayer } from '../lib/layers'
import AppIcon from './AppIcon.vue'

defineProps<{ title: string; wide?: boolean }>()
const open = defineModel<boolean>({ required: true })
const box = useTemplateRef<HTMLDialogElement>('box')
const live = ref(false)                                          // 内容是否挂载。关闭时待动画结束后卸载
let leave = () => {}, timer: ReturnType<typeof setTimeout> | undefined, outside = false

/** 按下与松开均在弹层之外时关闭。在输入框内拖选文字至弹层之外时不关闭 */
const press = (e: PointerEvent) => { outside = e.target === box.value }
const lift = () => { if (outside) open.value = false }

function sync(on: boolean) {
  clearTimeout(timer)
  if (on) {
    live.value = true
    if (!box.value!.open) box.value!.showModal()
    leave = pushLayer(() => { open.value = false })
  } else if (box.value?.open) {
    leave()
    box.value.close()
    timer = setTimeout(() => { live.value = false }, 260)
  }
}
onMounted(() => { if (open.value) sync(true) })
watch(open, sync, { flush: 'post' })
onBeforeUnmount(() => { clearTimeout(timer); leave() })
</script>

<template>
  <Teleport to="body">
    <dialog ref="box" class="pane" :class="{ wide }" :aria-label="title" @cancel.prevent="open = false" @pointerdown="press" @click.self="lift">
      <div v-if="live" class="in">
        <header><h2>{{ title }}</h2><button class="btn round" aria-label="关闭" @click="open = false"><AppIcon name="close" :size="20" /></button></header>
        <div class="body"><slot /></div>
        <footer v-if="$slots.foot"><slot name="foot" /></footer>
      </div>
    </dialog>
  </Teleport>
</template>

<style scoped>
dialog {
  position: fixed; inset: auto .5rem calc(var(--edge-bottom) + .5rem); width: auto; max-width: none; max-height: calc(100dvh - var(--edge-top) - 2rem); margin: 0; padding: 0; border: 0;
  overflow: hidden; border-radius: 2.25rem; color: var(--ink); background: rgb(244 242 247 / .95); translate: 0 110%; transition: translate 340ms cubic-bezier(.2, .8, .25, 1), scale var(--spring), opacity 200ms, overlay 340ms allow-discrete, display 340ms allow-discrete;
}
dialog:focus-visible { outline: 0; }                              /* 内部按钮禁用后焦点会落到弹层本身 */
dialog[open] { translate: 0 0; }
@starting-style { dialog[open] { translate: 0 110%; } }
dialog::backdrop { background: rgb(28 20 38 / .3); opacity: 0; transition: opacity 260ms, overlay 260ms allow-discrete, display 260ms allow-discrete; }
dialog[open]::backdrop { opacity: 1; }
@starting-style { dialog[open]::backdrop { opacity: 0; } }
.in { display: grid; grid-template-rows: auto minmax(0, 1fr) auto; max-height: inherit; }
header { display: flex; align-items: center; justify-content: space-between; gap: var(--s4); padding: 1.125rem 1.125rem .5rem 1.5rem; }
.body { display: grid; align-content: start; gap: var(--s4); padding: .25rem 1.25rem 1.25rem; overflow: hidden auto; overscroll-behavior: contain; }
footer { display: flex; flex-wrap: wrap; align-items: center; gap: var(--s2) var(--s3); padding: .875rem 1.25rem 1.25rem; border-top: 1px solid var(--hair); }
footer :deep(.btn.main) { flex: 1; min-height: 3.125rem; }
@media (min-width: 700px) {
  dialog { inset: 0; margin: auto; width: min(27rem, 100vw - 3rem); height: fit-content; max-height: calc(100dvh - 4rem); translate: none; scale: .92; opacity: 0; }
  dialog.wide { width: min(46rem, 100vw - 3rem); }
  dialog[open] { translate: none; scale: 1; opacity: 1; }
  @starting-style { dialog[open] { translate: none; scale: .92; opacity: 0; } }
  footer { justify-content: flex-end; }
  footer :deep(.btn.main) { flex: none; min-width: 9rem; }
}
</style>
