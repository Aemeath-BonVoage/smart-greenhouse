<!-- APP 在线更新的状态与开关，用于“关于”页 -->
<script setup lang="ts">
import { computed } from 'vue'
import { apply, check, install, setAuto, update } from '../lib/update'
import OnOff from './OnOff.vue'

const fresh = computed(() => update.step === 'ready' || update.step === 'apk' || update.step === 'load')
const text = computed(() => ({
  idle: '版本更新', look: '正在检查更新', latest: '当前已是最新版本', load: `正在下载 ${update.to}，${Math.round(update.part * 100)} %`,
  ready: `新版本 ${update.to} 已下载`, apk: `新版本 ${update.to}`, bad: update.why,
})[update.step])
</script>

<template>
  <div class="list">
    <p class="row"><b role="status" :class="{ problem: update.step === 'bad' }">{{ text }}</b>
      <button v-if="update.step === 'ready'" class="btn main end" @click="apply">立即更新</button>
      <button v-else-if="update.step === 'apk'" class="btn main end" @click="install">下载并安装</button>
      <button v-else class="btn end" :disabled="update.step === 'look' || update.step === 'load'" @click="check(true)">检查更新</button>
    </p>
    <ul v-if="fresh && update.notes.length"><li v-for="n in update.notes" :key="n">{{ n }}</li></ul>
    <p class="row"><b>自动更新</b><OnOff class="end" label="自动更新" :on="update.auto" @flip="setAuto" /></p>
  </div>
</template>

<style scoped>
.btn.end { min-height: 2.5rem; color: inherit; }
.btn.main.end { color: #fff; }
ul { display: grid; gap: var(--s1); padding: var(--s3) 1.125rem var(--s3) 2.25rem; list-style: disc; font-size: var(--t2); color: var(--ink-2); }
</style>
