import { ref } from 'vue'

/** 是否运行在手机 APP 中。原生外壳在页面加载前注入同名全局对象 */
export const inApp = () =>
  (globalThis as { Capacitor?: { isNativePlatform?(): boolean } }).Capacitor?.isNativePlatform?.() ?? false

/** 可更新的 APP 版本号，由 lib/update.ts 写入，无更新时为空 */
export const fresh = ref('')
