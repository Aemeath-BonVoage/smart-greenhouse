<!-- 修改当前账号的密码 -->
<script setup lang="ts">
import { computed, ref } from 'vue'
import AppIcon from '../../components/AppIcon.vue'
import SubPage from '../../components/SubPage.vue'
import { sayError } from '../../data/source'
import { vBlock } from '../../lib/block'
import { say } from '../../lib/toast'
import { useHouse } from '../../stores/house'
import { useSession } from '../../stores/session'

const house = useHouse(), session = useSession()
const old = ref(''), fresh = ref(''), again = ref(''), bare = ref(false), busy = ref(false), wrong = ref('')
const ready = computed(() => !!old.value && !!fresh.value && !!again.value)

async function save() {
  wrong.value = fresh.value.length < 8 ? '新密码长度不能少于 8 位' : fresh.value !== again.value ? '两次输入的新密码不一致' : fresh.value === old.value ? '新密码不能与原密码相同' : ''
  if (wrong.value) return
  busy.value = true
  await house.source!.password(old.value, fresh.value).then(() => {
    old.value = fresh.value = again.value = ''
    say('密码已修改，其他设备需重新登录')
  }, e => { wrong.value = sayError(e) })
  busy.value = false
}
</script>

<template>
  <SubPage title="修改密码" up="/me">
    <p v-if="house.film" class="sheet soft">演示模式不支持修改密码</p>
    <form v-else @submit.prevent="save">
      <input class="sr" type="text" autocomplete="username" :value="session.name" tabindex="-1" aria-hidden="true" readonly>
      <div class="list">
        <label class="row"><span>原密码</span><input v-model="old" :type="bare ? 'text' : 'password'" autocomplete="current-password"></label>
        <label class="row"><span>新密码</span><input v-model="fresh" :type="bare ? 'text' : 'password'" autocomplete="new-password" placeholder="至少 8 位"></label>
        <label class="row"><span>确认新密码</span><input v-model="again" :type="bare ? 'text' : 'password'" autocomplete="new-password"></label>
      </div>
      <button type="button" class="see" :aria-pressed="bare" @click="bare = !bare"><AppIcon :name="bare ? 'hide' : 'eye'" :size="20" />{{ bare ? '隐藏密码' : '显示密码' }}</button>
      <p v-if="wrong" class="problem small" role="alert">{{ wrong }}</p>
      <button v-block="session.away" class="btn main" :disabled="busy || !ready">修改密码</button>
      <p class="soft small">忘记原密码时，请联系管理员重置</p>
    </form>
  </SubPage>
</template>

<style scoped>
form { display: grid; gap: var(--s3); max-width: 30rem; }
.see { justify-self: end; display: flex; align-items: center; gap: .375rem; min-height: 2.75rem; padding: 0 var(--s4); color: var(--purple); font-size: var(--t2); font-weight: 600; }
.main { min-height: 3rem; }
</style>
