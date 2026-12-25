<!-- 关于：版本信息与开源许可 -->
<script setup lang="ts">
import { computed, defineAsyncComponent, ref, watch } from 'vue'
import { dependencies, version } from '../../../package.json'
import SubPage from '../../components/SubPage.vue'
import { useHouse } from '../../stores/house'
import { inApp } from '../../lib/app'
import { useSession } from '../../stores/session'

const house = useHouse(), session = useSession(), icon = `${import.meta.env.BASE_URL}icon.svg`
const UpdateCard = defineAsyncComponent(() => import('../../components/UpdateCard.vue'))        // 仅 APP 使用
const server = ref('')
watch(() => house.link.up, up => { if (up && !house.film) session.health().then(h => { server.value = h.version }, () => {}) }, { immediate: true })
const rows = computed(() => [
  [inApp() ? 'APP' : '网页', version],
  ...(house.film ? [] : [['服务器', server.value || '未知']]),
  ...(inApp() && !house.film ? [['服务器地址', session.server.replace(/^http:\/\//, '')]] : []),
  ['控制器', house.info?.version ?? '未连接'],
])

const LIBS = [
  { name: 'Vue', key: 'vue', by: 'Copyright (c) 2018-present, Yuxi (Evan) You' }, { name: 'Vue Router', key: 'vue-router', by: 'Copyright (c) 2019-present Eduardo San Martin Morote' },
  { name: 'Pinia', key: 'pinia', by: 'Copyright (c) 2019-present Eduardo San Martin Morote' }, { name: 'three.js', key: 'three', by: 'Copyright © 2010-2025 three.js authors' }, { name: 'Capacitor', key: '@capacitor/core', by: 'Copyright (c) 2017-present Drifty Co.' },
] as const
const MIT = `Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.`
</script>

<template>
  <SubPage title="关于" up="/me">
    <div class="face"><img :src="icon" alt="" width="76" height="76"><b>智慧大棚</b><p class="soft lines">大棚环境监测与控制系统</p></div>
    <div class="list"><p v-for="[k, v] in rows" :key="k" class="row"><b>{{ k }}</b><span class="end even">{{ v }}</span></p></div>
    <UpdateCard v-if="inApp()" />
    <h2>开源组件</h2>
    <div class="list"><p v-for="l in LIBS" :key="l.key" class="row lib"><b>{{ l.name }}</b><span class="end even">{{ dependencies[l.key] }}</span><small lang="en">{{ l.by }}</small></p></div>
    <details class="sheet"><summary>MIT 许可证全文</summary><p lang="en">{{ MIT }}</p></details>
  </SubPage>
</template>

<style scoped>
.face { display: grid; justify-items: center; gap: .25rem; padding: var(--s4) 0; text-align: center; }
.face img { border-radius: 1.3rem; margin-bottom: var(--s2); box-shadow: 0 .25rem .875rem rgb(34 24 44 / .14); }
.face p { max-width: 20rem; }
.face b { font-size: 1.375rem; }
h2 { margin: var(--s2) 0 calc(-1 * var(--s1)) 1.125rem; font-size: var(--t2); color: var(--ink-2); }
.lib { flex-wrap: wrap; padding-block: .625rem; align-content: center; gap: 0 var(--s3); }
small { flex-basis: 100%; font-size: .8125rem; color: var(--ink-2); }
summary { min-height: 1.75rem; cursor: pointer; font-weight: 600; }
details p { margin-top: var(--s3); font-size: .8125rem; color: var(--ink-2); white-space: pre-line; }
</style>
