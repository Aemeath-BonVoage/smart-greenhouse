<!-- 角色选择 -->
<script setup lang="ts">
import { ROLES } from '../lib/words'
import type { Role } from '../types'
import AppIcon from './AppIcon.vue'

const role = defineModel<Role>({ required: true })
defineProps<{ disabled?: boolean }>()
</script>

<template>
  <fieldset class="list" :disabled="disabled"><legend class="sr">角色</legend>
    <label v-for="(r, k) in ROLES" :key="k" class="row"><input v-model="role" class="sr" type="radio" name="role" :value="k"><b>{{ r.name }}<small>{{ r.text }}</small></b><AppIcon v-if="role === k" name="check" /></label>
  </fieldset>
</template>

<style scoped>
.row { cursor: pointer; min-height: 3.75rem; }
.row:has(:focus-visible) { outline: 3px solid var(--gold); outline-offset: -3px; border-radius: var(--r); }
b { display: grid; line-height: 1.4; }
small { font: 400 var(--t2)/1.4 var(--font); color: var(--ink-2); }
svg { margin-left: auto; color: var(--purple); }
</style>
