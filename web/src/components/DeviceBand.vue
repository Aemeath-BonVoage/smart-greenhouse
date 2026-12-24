<!-- 设备开度色带，颜色越深开度越大 -->
<script setup lang="ts">
import { onMounted, useTemplateRef, watch } from 'vue'
import { nearest } from '../data/history'
import { mix } from '../lib/wet'
import type { Column } from '../types'

const p = defineProps<{ values: Column; t: number[]; width: number }>()
const canvas = useTemplateRef<HTMLCanvasElement>('canvas')

function draw() {
  const c = canvas.value, n = Math.round(p.width), { t, values } = p
  if (!c || n <= 0 || !t.length) return
  c.width = n
  c.height = 1
  const g = c.getContext('2d')!, from = t[0], to = t[t.length - 1]
  for (let x = 0; x < n; x++) {
    const v = values[nearest(t, from + (to - from) * x / (n - 1 || 1))]
    if (v == null) continue
    g.fillStyle = mix('#ece6ef', '#63065f', v < 0.005 ? 0 : 0.14 + 0.86 * Math.min(1, v))
    g.fillRect(x, 0, 1, 1)
  }
}
onMounted(draw)
watch(() => [p.values, p.width], draw, { flush: 'post' })
</script>

<template><canvas ref="canvas" aria-hidden="true" /></template>

<style scoped>
canvas { display: block; width: 100%; height: .75rem; border-radius: var(--cap); background: #f4f0f6; }
</style>
