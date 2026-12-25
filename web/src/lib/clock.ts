/** 本机时间，每 20 s 更新一次 */
import { ref } from 'vue'
import { localMinutes } from './format'

export const minute = ref(localMinutes())
setInterval(() => { minute.value = localMinutes() }, 20_000)
